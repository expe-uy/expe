"""El reinicio automático de la instancia.

Una función Lambda de AWS, programada cada pocos minutos, mira la web DESDE AFUERA y reinicia la instancia de Lightsail por API cuando la web deja de contestar tres veces seguidas, como mucho una vez por
hora, y avisa por correo. **No corre en el servidor ni la importa nada de `expe`**: vive en `despliegue/aws/reinicio_automatico/` y se carga a mano en la consola de AWS. Todo lo que depende de la cuenta (la URL, el nombre de la instancia, el tema del aviso, el parámetro del estado) entra por variables de entorno
de la función: **en el repo no hay ninguna clave ni identificador real**.

Qué es «contesta»: la web contesta si `/salud` devuelve un JSON con la clave `al_dia`, con 200 o con 503. **El 503 con JSON es el proceso diciendo que corre código más viejo que el disco**
(un despliegue a mitad de camino), no una web caída: reiniciar la máquina ahí sería peor que esperar. No contesta si no hay respuesta (tiempo agotado, conexión rechazada) o si lo que vuelve no es ese JSON
(la página de error de nginx cuando el servicio no está).

Por qué se guarda estado: una Lambda no recuerda nada entre dos llamadas, y «tres fallas seguidas» y «una vez por hora» son memoria. Se guarda en un parámetro de SSM Parameter Store
(`{"fallas": n, "ultimo_reinicio": segundos}`), con permiso de leer y escribir SOLO ese parámetro.

La lógica está en `decidir`, que es pura: recibe el estado, si la web contestó y la hora, y devuelve el estado nuevo y qué hacer. Es lo que prueban los tests, sin AWS.
"""
import json
import logging
import os
import time
import urllib.error
import urllib.request

log = logging.getLogger()
log.setLevel(logging.INFO)

UMBRAL_FALLAS = 3  # Fallas seguidas antes de reiniciar
ESPERA_ENTRE_REINICIOS = 3600  # Segundos: como mucho un reinicio por hora
TIMEOUT = 10  # Segundos para que la web conteste

REINICIAR = "reiniciar"
SIN_REINICIAR = "sin_reiniciar"  # Tres fallas, pero ya se reinició hace menos de una hora
RECUPERADA = "recuperada"  # Volvió a contestar después de un aviso


def web_responde(url, abrir=urllib.request.urlopen, timeout=TIMEOUT):
    """True si `url` devuelve un JSON con la clave `al_dia` (200 o 503); False si no hay respuesta o no es eso. Nunca levanta."""
    try:
        pedido = urllib.request.Request(url, headers={"User-Agent": "expe-vigilante-externo/1"})
        with abrir(pedido, timeout=timeout) as r:
            cuerpo = r.read(4096)
    except urllib.error.HTTPError as e:
        try:
            cuerpo = e.read(4096)
        except Exception:  # noqa: BLE001 - sin cuerpo no hay JSON: no contesta
            return False
    except Exception:  # noqa: BLE001 - tiempo agotado, conexión rechazada, DNS: la web no contesta
        return False
    try:
        return "al_dia" in json.loads(cuerpo)
    except (ValueError, TypeError):
        return False


def decidir(estado, contesta, ahora, umbral=UMBRAL_FALLAS, espera=ESPERA_ENTRE_REINICIOS):
    """(estado_nuevo, accion). `estado` = {"fallas": n, "ultimo_reinicio": segundos o None}; `ahora` en segundos.

    - Contesta: las fallas vuelven a cero; si había llegado al umbral, se avisa que se recuperó.
    - No contesta: suma una falla. Al llegar al umbral se reinicia, salvo que el último reinicio sea de hace menos de `espera`: ahí se avisa una sola vez (al llegar al umbral) que no se reinicia,
      y las fallas siguientes no repiten el aviso. Después de reiniciar las fallas vuelven a cero: otra vez hacen falta tres seguidas."""
    fallas = int(estado.get("fallas") or 0)
    ultimo = estado.get("ultimo_reinicio")
    if contesta:
        return {"fallas": 0, "ultimo_reinicio": ultimo}, (RECUPERADA if fallas >= umbral else None)
    fallas += 1
    if fallas < umbral:
        return {"fallas": fallas, "ultimo_reinicio": ultimo}, None
    if ultimo is None or ahora - ultimo >= espera:
        return {"fallas": 0, "ultimo_reinicio": ahora}, REINICIAR
    return {"fallas": fallas, "ultimo_reinicio": ultimo}, (SIN_REINICIAR if fallas == umbral else None)


def leer_estado(ssm, nombre):
    """El estado guardado, o uno vacío si el parámetro no existe todavía o no se puede leer (el primer reinicio exige tres fallas igual)."""
    try:
        valor = ssm.get_parameter(Name=nombre)["Parameter"]["Value"]
        estado = json.loads(valor)
        return estado if isinstance(estado, dict) else {}
    except Exception:  # noqa: BLE001 - sin estado se parte de cero
        return {}


MENSAJES = {
    REINICIAR: ("expe: se reinició la instancia", "La web no contestó {n} veces seguidas desde afuera y se reinició la instancia. Si vuelve a pasar en menos de una hora, no se reinicia otra vez."),
    SIN_REINICIAR: ("expe: la web no contesta y NO se reinicia", "La web no contestó {n} veces seguidas, pero la instancia ya se reinició hace menos de una hora y no se reinicia otra vez. Hace falta que mires."),
    RECUPERADA: ("expe: la web volvió a contestar", "La web volvió a contestar."),
}


def lambda_handler(event=None, context=None, *, ssm=None, lightsail=None, sns=None, abrir=urllib.request.urlopen, ahora=None):
    """El punto de entrada. Las variables de entorno: `URL_SALUD`, `NOMBRE_INSTANCIA`, `TEMA_AVISO` (ARN del tema de SNS con el correo suscripto), `PARAMETRO_ESTADO`.
    Los clientes se arman acá y se pueden inyectar (así lo prueban los tests, sin AWS). Devuelve la acción tomada (o None) para que se vea en el log."""
    if ssm is None or lightsail is None or sns is None:
        import boto3  # Solo está en el entorno de Lambda; los tests inyectan dobles
        ssm = ssm or boto3.client("ssm")
        lightsail = lightsail or boto3.client("lightsail")
        sns = sns or boto3.client("sns")
    url = os.environ["URL_SALUD"]
    instancia = os.environ["NOMBRE_INSTANCIA"]
    tema = os.environ["TEMA_AVISO"]
    parametro = os.environ["PARAMETRO_ESTADO"]
    ahora = int(time.time()) if ahora is None else ahora

    estado = leer_estado(ssm, parametro)
    contesta = web_responde(url, abrir=abrir)
    nuevo, accion = decidir(estado, contesta, ahora)

    if accion == REINICIAR:
        lightsail.reboot_instance(instanceName=instancia)
    ssm.put_parameter(Name=parametro, Value=json.dumps(nuevo), Type="String", Overwrite=True)
    if accion:
        asunto, cuerpo = MENSAJES[accion]
        try:
            sns.publish(TopicArn=tema, Subject=asunto, Message=cuerpo.format(n=UMBRAL_FALLAS))
        except Exception as exc:  # noqa: BLE001 - el aviso no puede deshacer el reinicio
            log.error("no se pudo mandar el aviso: %s", type(exc).__name__)
    log.info("contesta=%s fallas=%s accion=%s", contesta, nuevo.get("fallas"), accion)
    return accion

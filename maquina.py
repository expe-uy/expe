"""
En qué máquina está habilitado mandar mensajes.

**Una instantánea de Lightsail es del disco entero**, así que una instancia
restaurada trae adentro el token del bot, las credenciales de SES y los timers
cargados: si arranca con todo prendido, **le manda mensajes reales a usuarios
reales desde una máquina que nadie está mirando**. Y el momento en que
eso pasaría es el peor: alguien restaurando a las apuradas porque algo se
rompió, que es justo cuando no se revisa qué arranca solo.

**Lo que distingue una copia de la original no está en el disco —es el mismo—
sino en el nombre de la máquina**, que Lightsail cambia al restaurar. Por eso
el entorno declara en qué host está habilitado mandar, y los dos procesos que
mandan lo comparan **al arrancar**, que es donde muere toda falla de
configuración: nunca "no mandó y siguió".

**Sin la variable no frena nada**, y es a propósito: una máquina de desarrollo y
cualquier entorno de prueba no la declaran, y ahí no hay a quién proteger. La
declara `/etc/expe/env` en el servidor, o sea el único lugar donde hay usuarios
del otro lado.

**El límite, escrito: quien restaure con el mismo nombre no queda cubierto.**
Esto no reemplaza al procedimiento —una instancia restaurada arranca con todo
lo que manda apagado, y se prende a mano solo si va a reemplazar a la de
producción—, lo respalda.

**Y lo que no cubre, para no atribuirle lo que no hace:** frena lo que MANDA,
no lo que consulta. Una copia restaurada con los timers cargados le sigue
pidiendo al Poder Judicial, y eso se frena apagando los timers, que es el
procedimiento.

**Es un límite conocido y no algo a resolver**. Lo que
esa copia consulta **no le llega a nadie**: escribe en su propia base, y el
sender y el bot no arrancan. Lo que sí hace es **pedidos que nadie pidió**, o
sea tráfico al Poder Judicial de una máquina que nadie está mirando, y eso
cuenta para la relación que se cuida. Mientras la copia viva horas y
no semanas, el costo es chico; si alguna vez hay que taparlo, el lugar es el
mismo —el arranque del worker— y la decisión sería distinta, porque ahí lo que
se frena no es un mensaje sino una consulta.
"""

import os
import socket
import sys
import urllib.request

VARIABLE = "MAQUINA_QUE_MANDA"


def revisar(entorno=None, hostname=None):
    """None si se puede mandar, o el motivo por el que no, para morir con él.

    Devuelve el motivo en vez de levantar o de imprimir: quien llama decide
    cómo muere, y el texto queda en un solo lugar.
    """
    entorno = os.environ if entorno is None else entorno
    declarada = (entorno.get(VARIABLE) or "").strip()
    if not declarada:
        return None
    actual = (hostname if hostname is not None else socket.gethostname()).strip()
    if actual == declarada:
        return None
    return (f"Esta máquina se llama {actual!r} y {VARIABLE} declara "
            f"{declarada!r}: no se manda nada. Si es una copia restaurada, así "
            f"tiene que ser. Si de verdad reemplaza a la de producción, "
            f"cambiá {VARIABLE} a mano.")


# ───────────────────────────────────────────────────────────────────────────
# La guarda por instancia. Las dos guardas apuntan a la copia restaurada: la de
# arriba la reconoce por el hostname, y esta por el `instance-id`, que el disco
# no puede traer consigo.
# Por qué otra guarda y no arreglar la de arriba. El hostname es lo que la red le
# da a la máquina al arrancar, y quien restaura puede dejarlo igual o fijarlo a
# mano: la guarda depende de algo que el disco puede traer consigo. **El
# `instance-id` de la metadata NO viaja con el disco**: lo pone AWS desde afuera
# y cambia en cada instancia, así que es más fuerte que el hostname aunque
# cloud-init lo regenere al restaurar.
# Sin la variable no frena nada, igual que la de arriba y por el mismo motivo
# (una máquina de desarrollo y el banco no la declaran). Lo que la hace servir para una copia es que
# **la copia hereda el env de producción con la variable adentro**: «permitido
# por defecto» alcanza, y no hay que distinguir la máquina de desarrollo por otro camino.
# **y si la metadata no responde, se trata como «no es la instancia».** Fuera de AWS no responde,
# y ahí la variable no está declarada, así que no se pregunta.
# Donde sí está declarada y la metadata calla, lo seguro es no correr: una
# guarda que ante la duda deja pasar es la que falla en silencio.
# Lo que no cubre, escrito: no frena `expe-web` (nadie llega a una copia, decidido)
# ni los timers que solo limpian o miden en local; y si alguien restaura y
# EDITA `/etc/expe/env` para sacar la variable, la guarda no frena nada. Eso no
# lo cubre ninguna guarda que viva en el disco.
# ───────────────────────────────────────────────────────────────────────────

VARIABLE_INSTANCIA = "INSTANCIA_QUE_MANDA"

# El código con que se sale. Distinto de 1 y de 2, que son los de las otras
# fallas de configuración, para que la unidad pueda declarar que ESTE no se
# reintenta (`RestartPreventExitStatus` en `expe-telegram.service`): una copia
# que se reinicia cada 10 segundos para volver a negarse es ruido, no una guarda.
CODIGO_INSTANCIA = 3

_METADATA = "http://169.254.169.254/latest"


def instancia_de_la_metadata(timeout=2):
    """El `instance-id` que AWS le da a ESTA máquina, o None si no lo pudo leer.

    IMDSv2: un PUT que da un token y un GET con él. Todo lo que falle —fuera de AWS
    no hay metadata, un timeout, una respuesta rara— es None, y quien llama
    decide qué hacer con eso (acá: no correr).
    """
    try:
        pedido = urllib.request.Request(
            f"{_METADATA}/api/token", method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
        with urllib.request.urlopen(pedido, timeout=timeout) as r:
            token = r.read().decode().strip()
        pedido = urllib.request.Request(
            f"{_METADATA}/meta-data/instance-id",
            headers={"X-aws-ec2-metadata-token": token})
        with urllib.request.urlopen(pedido, timeout=timeout) as r:
            return r.read().decode().strip() or None
    except Exception:
        return None


def revisar_instancia(entorno=None, leer=None):
    """None si corre, o el motivo (UNA línea) por el que no, para morir con él.

    `leer` es de dónde sale el id de esta máquina; en los tests es un valor
    fijo, y por defecto es la metadata. Se resuelve acá y no en la firma para
    que un parche sobre `instancia_de_la_metadata` también lo alcance.
    """
    entorno = os.environ if entorno is None else entorno
    declarada = (entorno.get(VARIABLE_INSTANCIA) or "").strip()
    if not declarada:
        return None
    actual = (leer or instancia_de_la_metadata)()
    if actual is None:
        return (f"No se pudo leer el instance-id de la metadata y "
                f"{VARIABLE_INSTANCIA} declara {declarada!r}: se trata como que "
                f"no es la instancia, no corre.")
    if actual.strip() == declarada:
        return None
    return (f"Esta instancia es {actual.strip()!r} y {VARIABLE_INSTANCIA} declara "
            f"{declarada!r}: no corre. Si es una copia restaurada, así tiene que "
            f"ser; si reemplaza a la de producción, cambiá {VARIABLE_INSTANCIA}.")


def exigir_instancia(entorno=None, leer=None):
    """La llamada de los arranques: None si sigue, o el código con que salir.

    Una sola función para todos los arranques: el motivo se imprime acá y el
    que llama solo hace `if codigo: return codigo`. Una copia del `print` y del
    código por arranque sería un lugar más donde cambiar uno y olvidar los otros.
    """
    motivo = revisar_instancia(entorno, leer)
    if not motivo:
        return None
    print(motivo, file=sys.stderr)
    return CODIGO_INSTANCIA

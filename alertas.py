"""
Avisarle a quien opera, en el momento, por el bot de prueba.

Por qué existe como módulo: el canal (token y chat en el entorno, un
`sendMessage`) lo usan el vigía y la tanda de edictos, que avisa antes de
llegar al tope del día. Dos copias del mismo envío serían dos ideas de a quién se le avisa y con qué,
así que el envío vive acá y el vigía lo usa.

El canal es el bot de prueba: el de
producción es de usuarios, y un mensaje de sistema no se mezcla con lo que
recibe la gente.

Qué puede llevar un mensaje: cantidades, estados, horas y nombres de procesos.
**Nada de nadie**: ni una IUE, ni un chat, ni una dirección, ni un nombre
buscado (R8: ni nombres ni IUE en lo que se envía).

Un solo canal es un solo punto de falla. Los avisos críticos salen
TAMBIÉN por correo (SES, a `ADMIN_EMAIL`) cuando el entorno trae `REMITENTE` y `ADMIN_EMAIL`. Los dos caminos son independientes: si Telegram
falla, el correo sale igual, y al revés. El asunto es siempre el mismo y NO lleva nada de nadie (R1/R8): el cuerpo es el mismo mensaje de
Telegram, que tampoco lleva datos. El dedupe es el de quien llama: quien pregunta `if not avisar(...)` para no repetir (el vigía)
recibe `salio=True` si salió por CUALQUIERA de los dos, así que no repite el aviso (ni el correo) cada pasada porque Telegram esté caído.

Y si no se puede avisar, se dice en el log. Un aviso que falla en silencio se ve
igual que uno que no tenía nada que decir, y nadie lo nota. Acá el que llama
decide si además le importa el False.
"""

import dataclasses
import logging
import os

log = logging.getLogger("alertas")


@dataclasses.dataclass(frozen=True)
class Aviso:
    """Si el aviso salió, y el id con que Telegram lo acusó.

    **Por qué no alcanza con devolver el ID a secas.** «Salió» y «cuál es su id»
    son dos hechos distintos, y un solo valor para los dos no los separa:
    Telegram puede contestar bien y sin `message_id`, y entonces un id vacío
    como valor de retorno se leería como «no salió» — el vigía no guardaría el
    estado y repetiría el aviso. Con dos campos, «salió sin id» se puede decir.

    **`__bool__` deja que cada llamador use el valor como quiera:** el vigía pregunta
    `if not alertas.avisar(...)` y la tanda ignora el valor, y los dos pueden
    además pedir el id.

    **Para qué sirve el ID:** sin él, lo único que prueba que un aviso salió
    es **la ausencia del error**, que es una afirmación sobre lo que no pasó.
    El id es la afirmación positiva, y `telegram.api.enviar` la devuelve.
    """

    salio: bool
    message_id: str = ""

    def __bool__(self):
        return self.salio


ASUNTO_CORREO = "Expe: aviso del sistema"


def bajo_pytest():
    """Si esto corre adentro de una prueba, o en un proceso que una prueba lanzó (la variable se hereda).

    Mira `os.environ` y no el `entorno` que se le pase a `avisar`: ese puede venir armado a mano.
    """
    return "PYTEST_CURRENT_TEST" in os.environ


def correo_configurado(entorno=None):
    """Si el entorno trae a quién y desde dónde mandar el correo del aviso."""
    entorno = os.environ if entorno is None else entorno
    return bool(entorno.get("REMITENTE") and entorno.get("ADMIN_EMAIL"))


def _por_correo(mensaje, entorno, transporte):
    """True si el correo salió. Nunca revienta y nunca loguea la dirección ni el error del proveedor (lleva la dirección)."""
    if not correo_configurado(entorno):
        return False
    if transporte is None and bajo_pytest():
        log.warning("alertas: bajo pytest no se manda ningún correo")
        return False
    try:
        from sender import transporte as t
        msg = t.armar_mensaje_simple(entorno["REMITENTE"], entorno["ADMIN_EMAIL"], ASUNTO_CORREO, mensaje)
        r = (transporte or t.TransporteSES()).enviar(msg)
    except Exception as e:
        log.error("alertas: no se pudo avisar por correo (%s)", type(e).__name__)
        return False
    if not r.ok:
        log.error("alertas: el correo del aviso no salió")
        return False
    log.info("alertas: avisado también por correo")
    return True


def _por_telegram(mensaje, api, entorno):
    token = entorno.get("ALERTAS_TELEGRAM_TOKEN")
    chat = entorno.get("ALERTAS_CHAT_ID")
    if not token or not chat:
        log.warning("alertas: sin ALERTAS_TELEGRAM_TOKEN o ALERTAS_CHAT_ID, "
                    "no se avisó por Telegram: %s", mensaje)
        return Aviso(False)
    if api is None and bajo_pytest():
        log.warning("alertas: bajo pytest no se manda nada por Telegram")
        return Aviso(False)
    try:
        if api is None:
            from telegram.api import API
            api = API(token=token)
        r = api.enviar(chat, mensaje)
    except Exception as e:
        log.error("alertas: no se pudo avisar (%s): %s", type(e).__name__, mensaje)
        return Aviso(False)
    # El ID sale del mismo lugar que el del sender (una sola idea de cuál
    # es el id de un mensaje): `enviar` devuelve la respuesta del ÚLTIMO trozo, y
    # `sender/transporte.py` guarda ese mismo `message_id` como el del envío.
    # Y `r` puede ser None: `enviar` lo inicializa así y lo devuelve si no mandó
    # ningún trozo, así que esto no es una concesión a un doble.
    mid = str((r or {}).get("message_id", ""))
    log.info("alertas: avisado, message_id %s", mid or "SIN ID")
    return Aviso(True, mid)


def avisar(mensaje, api=None, entorno=None, transporte=None):
    """Manda el mensaje al chat de alertas Y por correo. Devuelve un `Aviso`.

    NO REVIENTA: lo llama la tanda, y un aviso que no sale no puede tumbar una
    corrida que sí hizo su trabajo. Lo que no hace es callarse: sin credenciales
    o con un error del canal, queda en el log con el motivo.

    `salio` es True si salió por Telegram O por correo. Con los dos
    caídos (o sin configurar), devuelve falso.
    """
    entorno = os.environ if entorno is None else entorno
    tg = _por_telegram(mensaje, api, entorno)
    correo = _por_correo(mensaje, entorno, transporte)
    if tg.salio:
        return tg
    if correo:
        return Aviso(True, "")
    return Aviso(False)

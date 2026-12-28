"""Avisarle a quien opera, en el momento, por el bot de prueba y por correo. Lo usan el vigía y la tanda de edictos.
Los mensajes llevan cantidades, estados, horas y nombres de procesos. Nada de nadie: ni IUE, ni chat, ni dirección, ni nombre
buscado (R1, R8), y el asunto del correo es siempre el mismo.
El correo sale cuando el entorno trae `REMITENTE` y `ADMIN_EMAIL`, y es independiente de Telegram: si sale por cualquiera de los
dos cuenta como enviado, para que quien deduplica no lo repita en cada pasada. Si no sale por ninguno, queda en el log.
"""

import dataclasses
import logging
import os

log = logging.getLogger("alertas")


@dataclasses.dataclass(frozen=True)
class Aviso:
    """Si el aviso salió, y el id con que Telegram lo acusó.
    Son dos campos porque Telegram puede contestar bien y sin `message_id`: con un solo valor eso se leería como «no salió» y el
    vigía repetiría el aviso. `__bool__` responde si salió.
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
    """Manda el mensaje al chat de alertas y por correo. Devuelve un `Aviso`, con `salio` en True si salió por alguno.
    No lanza: un aviso que no sale no puede tumbar la corrida de quien llama. Sin credenciales o con error del canal, queda en
    el log.
    """
    entorno = os.environ if entorno is None else entorno
    tg = _por_telegram(mensaje, api, entorno)
    correo = _por_correo(mensaje, entorno, transporte)
    if tg.salio:
        return tg
    if correo:
        return Aviso(True, "")
    return Aviso(False)

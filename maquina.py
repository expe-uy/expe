"""En qué máquina está habilitado mandar mensajes. Una instancia restaurada de una instantánea trae el token, las credenciales y
los timers, y le escribiría a usuarios reales.
El entorno declara el hostname habilitado y el bot y el sender lo comparan al arrancar; sin la variable no frena (desarrollo y
pruebas). No cubre una restauración con el mismo nombre ni frena las consultas al Poder Judicial, solo lo que manda.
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


# --- La guarda por instancia ---
# Compara el `instance-id` de la metadata de AWS, que no viaja con el disco (el hostname sí puede). La copia hereda la variable
# de producción; sin variable no frena, y con variable y sin respuesta de la metadata no corre. No frena `expe-web` ni timers
# locales, ni si alguien saca la variable de `/etc/expe/env`.

VARIABLE_INSTANCIA = "INSTANCIA_QUE_MANDA"

# El código con que se sale. Distinto de 1 y de 2, que son los de las otras
# fallas de configuración, para que la unidad pueda declarar que ESTE no se
# reintenta (`RestartPreventExitStatus` en `expe-telegram.service`): una copia
# que se reinicia cada 10 segundos para volver a negarse es ruido, no una guarda.
CODIGO_INSTANCIA = 3

_METADATA = "http://169.254.169.254/latest"


def instancia_de_la_metadata(timeout=2):
    """El `instance-id` que AWS le da a ESTA máquina, o None si no lo pudo leer.

    IMDSv2: un PUT que da un token y un GET con él. Todo lo que falle (fuera de AWS
    no hay metadata, un timeout, una respuesta rara) es None, y quien llama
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

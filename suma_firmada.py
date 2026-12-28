"""La suma del formulario de contacto: dos números en la etiqueta y una ficha firmada con un HMAC del resultado. Es un filtro para
programas ingenuos, una capa más.
Un solo uso: se gasta en `topes_por_hora` con `suma:<azar>` y la hora de emisión, también con respuesta equivocada, para que no
se prueben las sumas. Clave de `firmas.py`.
"""

import secrets
from datetime import datetime

import firmas
import politicas
import topes

FALTA = firmas.FALTA
INVALIDA = firmas.INVALIDA
VENCIDA = firmas.VENCIDA
USADA = firmas.USADA
INCORRECTA = "incorrecta"

_VERSION = "v1"


def _firma(texto):
    return firmas.firmar("suma-contacto", texto)


def nueva(ahora=None):
    """(a, b, ficha): los dos sumandos que se muestran y la ficha firmada que viaja en el formulario."""
    ahora = ahora or datetime.now(politicas.TZ)
    a, b = secrets.randbelow(9) + 1, secrets.randbelow(9) + 1
    cuerpo = f"{_VERSION}.{int(ahora.timestamp())}.{secrets.token_hex(8)}"
    return a, b, f"{cuerpo}.{_firma(cuerpo)}.{_firma(f'{cuerpo}|{a + b}')}"


def verificar(conn, ficha, respuesta, ahora=None):
    """None si la suma está bien (y gasta la ficha); si no, por qué: falta, invalida, vencida, usada o INCORRECTA."""
    ahora = ahora or datetime.now(politicas.TZ)
    ficha = (ficha or "").strip()
    respuesta = (respuesta or "").strip()
    if not ficha or not respuesta:
        return FALTA
    partes = ficha.split(".")
    if len(partes) != 5 or partes[0] != _VERSION or not respuesta.isdigit() or len(respuesta) > 2:
        return INVALIDA
    cuerpo = ".".join(partes[:3])
    if not firmas.iguales(partes[3], _firma(cuerpo)):
        return INVALIDA
    try:
        emitido = int(partes[1])
    except ValueError:
        return INVALIDA
    edad = ahora.timestamp() - emitido
    if edad < 0 or edad > politicas.SUMA_VENCE_SEGUNDOS:
        return VENCIDA
    # El único paso que toca la base: gastar la ficha, con la hora de la emisión. Se gasta ANTES de mirar si la suma está bien.
    if not topes.consumir(conn, f"suma:{partes[2]}", 1, datetime.fromtimestamp(emitido, politicas.TZ)):
        return USADA
    if not firmas.iguales(partes[4], _firma(f"{cuerpo}|{int(respuesta)}")):
        return INCORRECTA
    return None

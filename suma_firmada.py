"""La suma del formulario de contacto.

QUÉ ES. El servidor elige dos números del 1 al 9 en cada carga y los escribe en la etiqueta del campo («¿cuánto es 3 + 4?»). En el formulario viaja una FICHA firmada: `v1.<emitido>.<azar>.<mac de la ficha>.<mac de la respuesta>`.
La segunda firma es un HMAC de la suma verdadera, así que el resultado no se lee del HTML (solo los dos números, que la persona ve). Es un filtro para programas ingenuos y no una barrera: un programa que lee la etiqueta
y suma la pasa. Es una capa más junto con la prueba de trabajo, el campo trampa y los topes del formulario, y no pretende ser otra cosa.

Un solo uso, sin migración: la ficha se gasta en `topes_por_hora` con la clave `suma:<azar>` y la hora de SU EMISIÓN (como `prueba_de_trabajo.py`). Una respuesta equivocada GASTA la ficha igual: si no, un programa probaba las
diecisiete sumas posibles con la misma ficha. La persona recibe otra suma y los demás campos conservan lo escrito.

LA CLAVE es la de `firmas.py` (`EXPE_CLAVE_FIRMAS`), con una subclave propia de este uso. No lleva nada de la persona.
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

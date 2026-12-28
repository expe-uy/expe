"""La prueba de trabajo de la búsqueda por nombre sin cuenta: el navegador busca un `n` tal que SHA-256(`desafio:n`) empiece con
`bits` ceros. Encarece recorrer miles de nombres sin impedirlo (R8), junto con `topes.py`. Propia, sin cookies ni servicios
externos.
Desafío: `v1.<emitido>.<azar>.<bits>.<mac>`, firmado con una subclave de `firmas.py`, sin nada de la persona. Un solo uso sin
migración: se gasta en `topes_por_hora` con `pow:<azar>` y la hora de emisión. Se verifica lo barato primero y al final la base.
"""

import hashlib
import secrets
from datetime import datetime

import firmas
import politicas
import topes

FALTA = firmas.FALTA
INVALIDA = firmas.INVALIDA
VENCIDA = firmas.VENCIDA
USADA = firmas.USADA

_VERSION = "v1"


def _firma(cuerpo):
    return firmas.firmar("prueba-de-trabajo", cuerpo)


def nuevo_desafio(ahora=None, bits=None):
    """Un desafío nuevo, firmado. `bits` por defecto es el de `politicas`."""
    ahora = ahora or datetime.now(politicas.TZ)
    bits = politicas.PRUEBA_TRABAJO_BITS if bits is None else bits
    cuerpo = f"{_VERSION}.{int(ahora.timestamp())}.{secrets.token_hex(8)}.{bits}"
    return f"{cuerpo}.{_firma(cuerpo)}"


def empieza_con_ceros(desafio, solucion, bits):
    """True si SHA-256(`desafio:solucion`) tiene al menos `bits` bits en cero al principio."""
    digest = hashlib.sha256(f"{desafio}:{solucion}".encode()).digest()
    return int.from_bytes(digest, "big") >> (256 - bits) == 0


def resolver(desafio, limite=10_000_000):
    """La solución, buscada en Python. Solo para probar y medir: quien la resuelve es el navegador."""
    bits = int(desafio.split(".")[3])
    for n in range(limite):
        if empieza_con_ceros(desafio, n, bits):
            return n
    raise RuntimeError("sin solución dentro del límite")


def verificar(conn, desafio, solucion, ahora=None):
    """None si la prueba es válida (y la gasta); si no, por qué se rechazó: falta, invalida, vencida o USADA."""
    ahora = ahora or datetime.now(politicas.TZ)
    desafio = (desafio or "").strip()
    solucion = (solucion or "").strip()
    if not desafio or not solucion:
        return FALTA
    partes = desafio.split(".")
    if len(partes) != 5 or partes[0] != _VERSION or not solucion.isdigit() or len(solucion) > 12:
        return INVALIDA
    cuerpo = ".".join(partes[:4])
    if not firmas.iguales(partes[4], _firma(cuerpo)):
        return INVALIDA
    try:
        emitido, bits = int(partes[1]), int(partes[3])
    except ValueError:
        return INVALIDA
    edad = ahora.timestamp() - emitido
    if edad < 0 or edad > politicas.PRUEBA_TRABAJO_VENCE_SEGUNDOS:
        return VENCIDA
    if bits < politicas.PRUEBA_TRABAJO_BITS or bits > 40:
        return INVALIDA
    if not empieza_con_ceros(desafio, solucion, bits):
        return INVALIDA
    # El único paso que toca la base: gastar el desafío. La fila lleva la hora de la emisión, así un segundo uso cae en la misma.
    if not topes.consumir(conn, f"pow:{partes[2]}", 1, datetime.fromtimestamp(emitido, politicas.TZ)):
        return USADA
    return None

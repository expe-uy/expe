"""
La prueba de trabajo de la búsqueda de edictos por nombre sin cuenta.

QUÉ ES. El servidor entrega junto con el formulario un DESAFÍO firmado; antes de mandar la búsqueda el navegador busca un número `n` tal que
SHA-256(`desafio:n`) empieza con `bits` ceros; el servidor lo verifica (un solo hash) y gasta el desafío. Cuesta uno o dos segundos a quien busca
un nombre, y a quien quiere recorrer miles se los cobra uno por uno: es la misma idea de Hashcash y de ALTCHA, escrita acá en unas 60 líneas
(servidor) y unas 40 (navegador) en vez de traer un componente de terceros. Lo que no hace: no impide la cosecha, la vuelve más cara (R8). Un
atacante con más cómputo la paga con cómputo. Es una capa más junto con los topes de `topes.py`, no un reemplazo.

Por qué así y no con un servicio: sin dependencias nuevas, sin cookies, sin servicio externo, y el estado de espera
accesible lo controlamos nosotros.

EL DESAFÍO: `v1.<emitido>.<azar>.<bits>.<mac>`, con `mac` = HMAC-SHA256 de los cuatro primeros. LA CLAVE es la de `firmas.py` (`EXPE_CLAVE_FIRMAS`), con una subclave propia de este uso (cambiarla invalida los desafíos en vuelo, que es
inofensivo: la persona vuelve a enviar). No lleva nada de la persona ni de lo buscado: ni IP, ni nombre.

Un solo uso, sin migración: el desafío se gasta en `topes_por_hora` con la clave `pow:<azar>` y la hora de SU EMISIÓN (no la de ahora), así dos usos
caen siempre en la misma fila aunque crucen una hora. Las filas se barren con los demás contadores.

Qué se verifica, y en este orden (lo barato primero; recién lo último toca la base): que venga, que tenga la forma, que la firma sea nuestra, que no
haya vencido ni venga del futuro, que tenga al menos los bits de hoy, que la solución sea válida y que no se haya usado.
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
    """La solución, buscada en Python. Solo para probar y medir: quien la resuelve de verdad es el navegador."""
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

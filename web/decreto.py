"""
Trae el texto del decreto en vivo, en cada carga.

R2: NO se escribe en ningún lado. Ni en la base, ni en un cache, ni en el log.
El detalle técnico de una falla sí se loggea, pero nunca el texto: un decreto
menciona a terceros que no son usuarios del sistema, y un log es persistencia
igual que una tabla.
"""

import logging
from dataclasses import dataclass

from scripts import consulta_expedientes as pj
from worker import reglas

log = logging.getLogger("web.decreto")

# La marca que devuelve el WS cuando el decreto está reservado. Se compara
# NORMALIZADA, como todo texto del PJ: si lo escribieran
# ":: Decreto Reservado::", la comparación literal fallaría y la persona vería
# esa cadena como si fuera el texto de la resolución.
MARCA_RESERVADO = ":: DECRETO RESERVADO ::"

OK, RESERVADO, NO_DISPONIBLE = "ok", "reservado", "no_disponible"
# La consulta en vivo falló (mantenimiento, error o sin respuesta). Se distingue de «el servicio
# contestó y no hay texto» porque a la persona se le dice que el Poder Judicial no responde, en vez del genérico.
CAIDO = "caido"


@dataclass(frozen=True)
class Resolucion:
    estado: str
    texto: str = ""


def traer(session, iue, nro_decreto, timeout=None):
    """Nunca lanza. Si algo sale mal, la página muestra el movimiento sin el
    texto: la persona no puede hacer nada con un timeout, y un error técnico
    la deja creyendo que el problema es suyo."""
    try:
        # El tope se pasa solo si se pidió (el worker): la página llama como siempre.
        crudo = (pj.consultar_decreto(session, pj.EP_DECRETO, iue, nro_decreto) if timeout is None
                 else pj.consultar_decreto(session, pj.EP_DECRETO, iue, nro_decreto, timeout=timeout))
    except Exception as e:
        # Solo la clase: el mensaje de una excepción de la consulta puede traer pedazos de la respuesta
        # del Poder Judicial, que es el texto del decreto (R2).
        log.warning("decreto %s de %s no disponible: %s",
                    nro_decreto, iue, type(e).__name__)
        return Resolucion(CAIDO)

    limpio = (crudo or "").strip()
    if not limpio:
        return Resolucion(NO_DISPONIBLE)
    if MARCA_RESERVADO in reglas.normalizar(limpio):
        return Resolucion(RESERVADO)
    return Resolucion(OK, limpio)

"""Qué se puede loguear de una excepción de base: clase, SQLSTATE, restricción, tabla y línea del código. Nunca el mensaje, el
`DETAIL` ni los parámetros, que traen valores (psycopg pone el nombre buscado en una `UniqueViolation`; R8).
Vale para todo lo que loguee una excepción, y un test prohíbe `log.exception` y `exc_info=True`. No cubre excepciones que no son
de base y llevan un dato en el mensaje.
"""
import logging
import traceback

log = logging.getLogger(__name__)


def es_de_base(exc):
    """Si es una excepción de psycopg. Importa perezosamente, igual que el resto.

    Sin `psycopg` instalado devuelve falso y no revienta: esto corre en el
    camino de manejo de errores, y una pieza que vive ahí no puede sumar un
    error nuevo (una protección que vive en el manejo de errores).
    """
    try:
        import psycopg
    except Exception:                                   # pragma: no cover
        return False
    return isinstance(exc, psycopg.Error)


def motivo(exc):
    """El motivo de un fallo para guardar en una COLUMNA (`envios.error`): de una excepción de base, lo que `resumen` permite (clase, SQLSTATE, restricción, tabla); de cualquier otra, solo la clase.
    El mensaje entero puede traer el `DETAIL` con los valores de una clave, una dirección o un token."""
    return resumen(exc) if es_de_base(exc) else type(exc).__name__


def resumen(exc):
    """Lo único que se puede decir de una excepción de base.

    `diag` es el diagnóstico de PostgreSQL: trae el SQLSTATE, el nombre de la
    restricción y la tabla, y NO los valores. El `DETAIL` también está ahí
    (`diag.message_detail`) y es justo lo que no se toca.
    """
    partes = [type(exc).__name__]
    diag = getattr(exc, "diag", None)
    for campo, etiqueta in (("sqlstate", "sqlstate"),
                            ("constraint_name", "restriccion"),
                            ("table_name", "tabla")):
        valor = getattr(diag, campo, None) if diag is not None else None
        if valor:
            partes.append(f"{etiqueta}={valor}")
    return " ".join(partes)


def _cadena(exc):
    """La excepción y sus causas, sin dar vueltas en un ciclo."""
    cadena, vistas, actual = [], set(), exc
    while actual is not None and id(actual) not in vistas:
        vistas.add(id(actual))
        cadena.append(actual)
        actual = actual.__cause__ or actual.__context__
    return cadena


def traza(exc):
    """El texto que va al log: solo los marcos del traceback. Si hay una excepción de base en la cadena se limpia toda, porque las
    que la envuelven suelen repetir los valores.
    """
    cadena = _cadena(exc)
    if not any(es_de_base(e) for e in cadena):
        return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    trozos = []
    for e in reversed(cadena):
        trozos.extend(traceback.format_tb(e.__traceback__))
        trozos.append((resumen(e) if es_de_base(e) else type(e).__name__) + "\n")
    return "".join(trozos)


def loguear(logger, mensaje, exc, *args):
    """Reemplaza a `log.exception`: el mismo mensaje, la traza filtrada.

    NO USA `exc_info`, y ahí está todo: `exc_info=True` deja que logging formatee
    la excepción, o sea que imprime su mensaje con el `DETAIL` adentro. La traza
    la arma `traza` y entra como un argumento más.
    """
    logger.error(mensaje + "\n%s", *args, traza(exc))

"""Qué se puede loguear de una excepción, y en particular de una de base.

Psycopg pone en el mensaje de una `UniqueViolation` un `DETAIL` **con los
valores de la clave**. Si esa excepción se loguea entera, el journal del
servidor queda con el nombre vigilado al lado del `usuario_id`: **la asociación
que R8 existe para no guardar, escrita por un mensaje de error automático que
nadie decidió.**

LA REGLA: de una excepción de base se loguean **clase, SQLSTATE, nombre de la
restricción y tabla** —lo que trae el diagnóstico— y la línea del código.
**Nunca el mensaje completo, nunca el `DETAIL`, nunca los parámetros de la
consulta ni el SQL con valores.**

Por qué es estructural y no un `try` por consulta: el que escribe un `insert`
no sabe qué va a traer el error de la base, y el que lo loguea está a cinco
marcos de distancia, en un manejador genérico que no sabe de qué tabla viene.
Un filtro por consulta protege la consulta que alguien se acordó de proteger;
este protege **todo lo que loguee una excepción**, y lo que lo sostiene es el
test que prohíbe `log.exception` y `exc_info=True` en el código de producción.

Lo que esto no cubre, dicho: una excepción que NO es de base y que lleve un dato
en su mensaje —un `KeyError` con un nombre como clave— se sigue logueando
entera. La regla es sobre las de base, que son las que
traen valores por diseño; lo otro queda anotado acá y sin resolver.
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
    """El texto que va al log: los marcos del traceback y nada del mensaje.

    Si hay una de base en la cadena, se limpia la cadena entera. Una excepción
    nuestra envolviendo a una de base suele repetir los mismos valores en su
    propio mensaje, así que alcanzaría con limpiar la de abajo para que el dato
    saliera por arriba. Se pierde el mensaje de las otras, y es a propósito.

    `format_tb` da solo los marcos —archivo, línea y la línea de código— y
    nunca el mensaje, que es lo que `format_exception` agrega al final.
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

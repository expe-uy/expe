"""Leer el código del repo desde un test: lo que comparten los escaneos.

SE SEPARÓ, CON EL SEGUNDO USUARIO. La definición vivía en `tests/test_garantias.py` y el escaneo de
`log.exception` necesitaba la misma pregunta (qué líneas son docstring): copiarla serían dos respuestas para lo
mismo (14.4), y la segunda envejecería sola."""
import ast


def lineas_de_docstring(fuente):
    """Las líneas de los docstrings, por `ast`: una regex no los distingue de una cadena multilínea con SQL."""
    try:
        arbol = ast.parse(fuente)
    except SyntaxError:
        return set()
    lineas = set()
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
            continue
        cuerpo = getattr(nodo, "body", None)
        if not cuerpo:
            continue
        primero = cuerpo[0]
        if (isinstance(primero, ast.Expr)
                and isinstance(primero.value, ast.Constant)
                and isinstance(primero.value.value, str)):
            lineas.update(range(primero.lineno, (primero.end_lineno or
                                                 primero.lineno) + 1))
    return lineas

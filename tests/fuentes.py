"""Leer el código del repo desde un test: lo que comparten los escaneos.

SE SEPARÓ EL 16/10/2026, CON EL SEGUNDO USUARIO (B370). La definición vivía
en `tests/test_garantias.py` y el escaneo de `log.exception` necesitaba la
misma pregunta —qué líneas son docstring—: copiarla serían dos respuestas
para lo mismo (14.4), y la segunda envejecería sola.
"""
import ast


def lineas_de_docstring(fuente):
    """Las líneas que ocupan los docstrings del módulo, por `ast`.

    UN FILTRO POR `#` NO LAS VE, Y AHÍ ESTABA EL CASO (07/10/2026). La primera
    versión de esto salteaba solo las líneas de comentario, y el docstring de
    `web.repositorio.apagar_edictos` nombraba la tabla muerta: el test dio rojo
    sobre una explicación y no sobre un lector. **El rojo era correcto** —el
    docstring estaba viejo— pero por el motivo equivocado, que es la
    verificación que grita por nada (14.3).

    CON `ast` Y NO CON UNA REGEX DE TRIPLE COMILLA: una regex no distingue un
    docstring de una cadena multilínea con SQL adentro, que es justo lo que este
    test tiene que encontrar.
    """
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

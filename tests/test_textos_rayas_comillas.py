"""Los textos de usuario no llevan raya larga y citan con «».

Es la convención de la cabecera de `textos.py`. Se mira el VALOR de cada cadena
del módulo, sin los docstrings, que son para quien lee el código.
"""
import ast
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _cadenas_de_usuario():
    arbol = ast.parse((RAIZ / "textos.py").read_text(encoding="utf-8"))
    docstrings = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Module, ast.FunctionDef, ast.ClassDef)) and nodo.body:
            primero = nodo.body[0]
            if isinstance(primero, ast.Expr) and isinstance(primero.value, ast.Constant):
                docstrings.add(id(primero.value))
    for nodo in ast.walk(arbol):
        if (isinstance(nodo, ast.Constant) and isinstance(nodo.value, str)
                and id(nodo) not in docstrings):
            yield nodo.lineno, nodo.value


def test_ningun_texto_lleva_raya_larga():
    con_raya = [linea for linea, v in _cadenas_de_usuario() if "—" in v]
    assert not con_raya, f"textos.py con raya larga en las líneas {con_raya}"


def test_ningun_texto_cita_con_comillas_rectas():
    rectas = [linea for linea, v in _cadenas_de_usuario() if '"' in v]
    assert not rectas, f"textos.py con comillas rectas en las líneas {rectas}"


def test_el_recorrido_ve_los_textos():
    # Si el AST dejara de encontrar cadenas, los dos de arriba pasarían sin mirar.
    valores = [v for _, v in _cadenas_de_usuario()]
    assert len(valores) > 500
    assert any("«" in v for v in valores)

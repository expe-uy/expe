"""B1096: una respuesta que es igual con y sin edictos se escribe una sola vez."""
import ast
from pathlib import Path

import textos


def test_las_respuestas_iguales_son_el_mismo_objeto():
    con = {r: r for _, r in textos.FAQ_CON_EDICTOS}
    for lista in (textos.FAQ, textos.FAQ_SIN_EDICTOS):
        iguales = [(p, r) for p, r in lista if r in con]
        assert iguales, "no hay respuestas compartidas: el test no mira nada"
        assert [p for p, r in iguales if con[r] is not r] == []


def test_sin_edictos_no_vuelve_a_escribir_una_respuesta_igual():
    """Python unifica dos literales idénticos de un módulo, así que la identidad no ve un copiar y pegar: se mira el
    código. Una respuesta de `_SIN_EDICTOS` igual a la de `_FAQ` tiene que ser una referencia (`...[pregunta]`)."""
    arbol = ast.parse(Path(textos.__file__).read_text(encoding="utf-8"))
    dicc = next(n.value for n in arbol.body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "_SIN_EDICTOS")
    originales = {p: r for _, p, r in textos._FAQ}
    claves = list(textos._SIN_EDICTOS)
    assert len(claves) == len(dicc.values)
    copiadas = [clave for clave, par in zip(claves, dicc.values)
                if textos._SIN_EDICTOS[clave][1] == originales[clave] and not isinstance(par.elts[1], ast.Subscript)]
    assert copiadas == []

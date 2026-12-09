"""El esquema no guarda carátula ni texto de decreto (B1010, hallazgo 2 de B1005).

R1: la carátula no se guarda, se trae en vivo. R2: el texto de los decretos no se
persiste. Hasta acá lo sostenía el test del parser (`test_garantias`), que cubre lo
que trae el WS y no lo que alguien agregue a una migración. Este lee `db/schema.sql`
y las migraciones y falla si aparece una columna con ese nombre.

Sin Postgres: es lectura de texto. Los comentarios SQL y los docstrings no cuentan
(el esquema explica justamente que no existe `caratula`).
"""

import ast
import pathlib
import re
import unicodedata

import esquema

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SCHEMA = RAIZ / "db" / "schema.sql"

PROHIBIDO = re.compile(
    r"\b\w*caratula\w*\b"
    r"|\b(decreto_texto|texto_decreto|texto_del_decreto|decreto_contenido|"
    r"contenido_decreto|cuerpo_decreto|decreto_cuerpo)\b")


def _normal(s):
    return unicodedata.normalize("NFD", s.lower()).encode("ascii", "ignore").decode()


def _sql_sin_comentarios(texto):
    return "\n".join(l.split("--", 1)[0] for l in texto.splitlines())


def _cadenas_de_migracion(ruta):
    """Las cadenas del módulo que no son docstring: ahí vive el SQL."""
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    docstrings = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            cuerpo = nodo.body
            if (cuerpo and isinstance(cuerpo[0], ast.Expr)
                    and isinstance(cuerpo[0].value, ast.Constant)
                    and isinstance(cuerpo[0].value.value, str)):
                docstrings.add(id(cuerpo[0].value))
    return [_sql_sin_comentarios(n.value) for n in ast.walk(arbol)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings]


def _fuentes():
    yield "db/schema.sql", _sql_sin_comentarios(SCHEMA.read_text(encoding="utf-8"))
    for ruta in sorted(esquema.DIRECTORIO.glob("[0-9][0-9][0-9]_*.py")):
        for cadena in _cadenas_de_migracion(ruta):
            yield f"db/migraciones/{ruta.name}", cadena


def encontrar(fuentes):
    return [(donde, m.group(0)) for donde, texto in fuentes
            for m in PROHIBIDO.finditer(_normal(texto))]


def test_el_esquema_no_tiene_columna_de_caratula_ni_de_texto_de_decreto():
    hallados = encontrar(_fuentes())
    assert not hallados, (
        f"Aparece una columna de carátula o de texto de decreto: {hallados}. "
        f"R1 y R2: la carátula se trae en vivo y el texto del decreto no se "
        f"persiste.")


def test_el_detector_ve_una_columna_agregada_a_proposito():
    """Sin esto, el test de arriba podría estar pasando porque no mira nada."""
    for sql in ("create table x (id int, caratula text);",
                "alter table expedientes add column Carátula text;",
                "alter table audiencias add column texto_decreto text;"):
        assert encontrar([("prueba", _sql_sin_comentarios(sql))]), sql
    assert not encontrar([("prueba", _sql_sin_comentarios(
        "create table x (decreto text); -- sin caratula"))])


def test_las_fuentes_leidas_no_estan_vacias():
    fuentes = list(_fuentes())
    assert any(d == "db/schema.sql" and len(t) > 1000 for d, t in fuentes)
    assert len({d for d, _ in fuentes}) > 13

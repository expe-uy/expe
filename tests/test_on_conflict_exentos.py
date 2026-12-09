"""Todo `on conflict` contra el índice del tope diario arma su `where` desde la constante.

Postgres usa el índice parcial `envios_uno_por_dia_idx` como árbitro solo si el
`where` del `on conflict` implica el del índice. Una lista copiada a mano con
un motivo de menos no lo implica, y el insert falla contra la base aunque los
tests con dobles pasen. Por eso ningún `where motivo not in` del código lleva
la lista escrita: la toma de `politicas.MOTIVOS_EXENTOS_SQL`.
"""
import pathlib
import re

import politicas

RAIZ = pathlib.Path(__file__).resolve().parents[1]
# Las migraciones están aplicadas y no se reescriben; los tests y el catálogo
# de mutaciones escriben la lista a propósito.
AFUERA = ("tests", "db", "scripts", ".venv", "local", "informes")
_WHERE = re.compile(r"where\s+motivo\s+not\s+in\s*(.{0,40})", re.I | re.S)


def _codigo():
    for ruta in RAIZ.rglob("*.py"):
        rel = ruta.relative_to(RAIZ)
        if rel.parts[0] in AFUERA:
            continue
        yield rel, ruta.read_text(encoding="utf-8")


def _on_conflict_con_where(texto):
    for m in re.finditer(r"on\s+conflict\s*\(", texto, re.I):
        tramo = texto[m.end():m.end() + 200]
        w = _WHERE.search(tramo)
        if w:
            yield texto.count("\n", 0, m.start()) + 1, w.group(1)


def test_ningun_on_conflict_escribe_la_lista_de_motivos_a_mano():
    encontrados, a_mano = [], []
    for rel, texto in _codigo():
        for linea, despues in _on_conflict_con_where(texto):
            encontrados.append(f"{rel}:{linea}")
            if despues.lstrip().startswith("("):
                a_mano.append(f"{rel}:{linea}")
    assert not a_mano, f"lista de motivos escrita a mano: {a_mano}"
    # Si el recorrido no encuentra el que existe, el test no mira nada.
    assert "worker/repositorio.py" in {e.split(":")[0] for e in encontrados}, encontrados


def test_el_encolado_de_inactividad_usa_el_del_worker():
    """Un solo `on conflict` contra el índice del tope diario: el de inactividad
    llama al del worker en vez de copiar el `insert`."""
    fuente = (RAIZ / "inactividad" / "repositorio.py").read_text(encoding="utf-8")
    assert not re.search(r"on\s+conflict\s*\(", fuente, re.I)
    assert "worker_repositorio.encolar_envio(" in fuente


def test_el_indice_del_esquema_excluye_los_mismos_motivos():
    esquema = (RAIZ / "db" / "schema.sql").read_text(encoding="utf-8")
    m = re.search(r"create unique index envios_uno_por_dia_idx.*?where motivo not in\s*\((.*?)\);",
                  esquema, re.S)
    assert m, "no está el índice envios_uno_por_dia_idx en db/schema.sql"
    motivos = tuple(re.findall(r"'([^']+)'", m.group(1)))
    assert motivos == politicas.MOTIVOS_EXENTOS_TOPE_DIARIO
    assert politicas.MOTIVOS_EXENTOS_SQL == "(" + ", ".join(repr(x) for x in motivos) + ")"

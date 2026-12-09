"""B925 (1 a, bandeja 26/11/2026 13:45): el PJ inventado del banco muestra lo que ve una persona. «Escrito» no apareció
nunca en datos reales, y en el banco hacía salir «Todavía no tenemos la explicación de esta oficina» en todo expediente
de prueba. Cada movimiento de los escenarios es de un tipo que el diccionario explica."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "scripts"))

import escenarios_pj  # noqa: E402
import movimientos  # noqa: E402
import textos  # noqa: E402


def _tipos():
    for esc in escenarios_pj.ESCENARIOS.values():
        for paso in esc["pasos"]:
            for mov in paso:
                yield mov["tipo"]


def test_ningun_movimiento_del_banco_es_escrito():
    assert "Escrito" not in set(_tipos())
    assert escenarios_pj._INICIO[0]["tipo"] == "Mesa De Entrada"


def test_todo_tipo_del_banco_tiene_explicacion():
    sin = sorted({t for t in _tipos()
                  if not movimientos.clasificar(t).get("explicacion")
                  or movimientos.clasificar(t)["detalle"] == textos.OFICINA_SIN_EXPLICACION})
    assert not sin, f"tipos del banco sin explicación: {sin}"

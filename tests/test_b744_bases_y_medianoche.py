"""B744 (24/11/2026): dos rojos de la suite que no eran del cambio que se cerraba.

1. Ocho tests creaban y borraban bases (y un rol) con nombre fijo, el mismo en todas las carpetas: el catálogo de otro
   worktree, corriendo a la vez, le borró `expe_migrar_prueba` a la suite del cierre.
2. `tests/test_recorrido_correo.py` armaba el movimiento «de hoy» con `HOY`, que se fija al importar: la suite cruzó la
   medianoche y el aviso no salió."""
import ast
import pathlib
import re

import bases

RAIZ = pathlib.Path(__file__).resolve().parent.parent
FIJO = re.compile(r"^expe_\w+_(prueba|test|integracion)$")


def test_ningun_test_crea_una_base_con_nombre_fijo():
    fijos = []
    for p in sorted((RAIZ / "tests").glob("test_*.py")):
        fuente = p.read_text(encoding="utf-8")
        # Solo lo que se crea: un nombre que se usa para probar la guarda (`es_base_de_prueba`) no pisa a nadie.
        if not re.search(r"(?i)create (database|role)|EXPE_BASE", fuente):
            continue
        for nodo in ast.walk(ast.parse(fuente)):
            if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
                v = nodo.value.split("///")[-1]
                if FIJO.match(v):
                    fijos.append((p.name, v))
    assert not fijos, f"usá bases.propia_de_la_carpeta(...): {fijos}"


def test_el_nombre_es_de_la_carpeta_y_pasa_la_guarda(tmp_path):
    uno = bases.propia_de_la_carpeta("migrar", tmp_path / "a")
    otro = bases.propia_de_la_carpeta("migrar", tmp_path / "b")
    assert uno != otro and uno.startswith("expe_migrar_") and len(uno) < 63
    assert bases.es_base_de_prueba(f"postgresql:///{uno}")
    assert bases.propia_de_la_carpeta("migrar") == bases.propia_de_la_carpeta("migrar"), "estable dentro de la carpeta"


def test_el_recorrido_por_correo_no_usa_la_fecha_del_import():
    fuente = (RAIZ / "tests" / "test_recorrido_correo.py").read_text(encoding="utf-8")
    assert not re.search(r"\bHOY\b", fuente), "la fecha va con el paso (`_hoy()`), no con el import"

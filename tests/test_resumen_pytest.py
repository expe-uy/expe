"""B404: el resumen de pytest que el CI deja legible por la API (nombres y total, nunca mensajes)."""
import pathlib
import subprocess
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import resumen_pytest  # noqa: E402

SALIDA = """\
..F.E
=========================== short test summary info ============================
SKIPPED [1] tests/test_x.py:3: sin Postgres
FAILED tests/test_a.py::test_uno - AssertionError: el mensaje trae 02-12345/2020 y un nombre
FAILED tests/test_a.py::test_uno - AssertionError: repetido
ERROR tests/test_b.py::test_dos
1 failed, 2 passed, 1 error, 1 skipped in 3.21s
"""


def test_lee_los_fallidos_una_vez_cada_uno_y_el_total():
    fallos, total = resumen_pytest.leer(SALIDA)
    assert fallos == {"FAILED": ["tests/test_a.py::test_uno"], "ERROR": ["tests/test_b.py::test_dos"]}
    assert total.startswith("1 failed, 2 passed") and "in 3.21s" in total


def test_el_mensaje_de_la_asercion_nunca_sale():
    fallos, total = resumen_pytest.leer(SALIDA)
    md = resumen_pytest.markdown(fallos, total)
    assert "02-12345" not in md and "un nombre" not in md and "AssertionError" not in md
    assert "`tests/test_a.py::test_uno` (FAILED)" in md and "Tests que fallan (2)" in md
    notas = resumen_pytest.anotaciones(fallos)
    assert "::error file=tests/test_a.py::FAILED tests/test_a.py::test_uno" in notas
    assert "02-12345" not in notas


def test_sin_fallos_y_sin_total_lo_dice():
    fallos, total = resumen_pytest.leer("....\n")
    assert resumen_pytest.markdown(fallos, total).count("Ningún test falló") == 1
    assert "no llegó al final" in resumen_pytest.markdown(fallos, total)


def test_el_ci_guarda_el_resumen_y_conserva_el_codigo_de_salida_de_pytest():
    ci = (RAIZ / ".github" / "workflows" / "ci.yml").read_text()
    assert "-rsfE" in ci and "$GITHUB_STEP_SUMMARY" in ci and "scripts/resumen_pytest.py" in ci
    assert "codigo=${PIPESTATUS[0]}" in ci and "exit $codigo" in ci


def test_corre_de_verdad_como_script(tmp_path):
    f = tmp_path / "salida.txt"
    f.write_text(SALIDA)
    r = subprocess.run([sys.executable, str(RAIZ / "scripts" / "resumen_pytest.py"), str(f)],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "Tests que fallan (2)" in r.stdout


def test_el_ci_instala_el_cliente_de_postgres_de_la_version_del_servicio():
    """B404: el runner trae el cliente 16 y el servicio es 17; `pg_dump` no vuelca un servidor más nuevo."""
    ci = (RAIZ / ".github" / "workflows" / "ci.yml").read_text()
    servicio = ci.split("image: postgres:")[1].split()[0]
    assert f"postgresql-client-{servicio}" in ci
    assert f"/usr/lib/postgresql/{servicio}/bin" in ci
    assert ci.index("postgresql-client-") < ci.index("La suite entera")

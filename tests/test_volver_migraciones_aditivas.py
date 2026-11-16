"""B597 (ensayo del 30/10/2026, B4): `volver.sh --migraciones-aditivas 032 033` acepta SOLO migraciones agregadas y nombradas.

Se corre de verdad la función del guion (entre sus marcas) contra un repo git real. LO QUE NO CUBRE: el flujo entero (sudo, systemd, el
sitio); eso se ensaya en el primer despliegue con migraciones."""
import pathlib
import subprocess
import textwrap

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
VOLVER = (RAIZ / "despliegue" / "volver.sh").read_text()


def _git(raiz, *a):
    return subprocess.run(["git", "-C", str(raiz), *a], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    raiz = tmp_path / "repo"
    raiz.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(raiz)], check=True)
    _git(raiz, "config", "user.email", "p@p")
    _git(raiz, "config", "user.name", "p")
    (raiz / "db" / "migraciones").mkdir(parents=True)
    (raiz / "db" / "migraciones" / "031_vieja.py").write_text("v = 1\n")
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-q", "-m", "base")
    return raiz


def _commit(raiz, escribir=(), borrar=()):
    for nombre, texto in escribir:
        (raiz / "db" / "migraciones" / nombre).write_text(texto)
    for nombre in borrar:
        (raiz / "db" / "migraciones" / nombre).unlink()
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-q", "-m", "m")
    return _git(raiz, "rev-parse", "HEAD")


def _aditivas(tmp_path, raiz, desde, hasta, *numeros):
    i = VOLVER.index("# MIGRACIONES-INICIO")
    funcion = VOLVER[i:VOLVER.index("# MIGRACIONES-FIN")]
    guion = tmp_path / "p.sh"
    guion.write_text(textwrap.dedent(f'''\
        REPO={raiz}
        g() {{ git -C "$REPO" "$@"; }}
        ''') + funcion + f"\nmigraciones_solo_aditivas {desde} {hasta} {' '.join(numeros)}\n")
    return subprocess.run(["sh", str(guion)], capture_output=True, text=True).returncode == 0


def test_migraciones_agregadas_y_nombradas_se_aceptan(tmp_path, repo):
    base = _git(repo, "rev-parse", "HEAD")
    nuevo = _commit(repo, [("032_a.py", "a\n"), ("033_b.py", "b\n"), ("034_c.py", "c\n")])
    assert _aditivas(tmp_path, repo, base, nuevo, "032", "033", "034")


def test_una_migracion_agregada_que_no_se_nombro_frena(tmp_path, repo):
    base = _git(repo, "rev-parse", "HEAD")
    nuevo = _commit(repo, [("032_a.py", "a\n"), ("033_b.py", "b\n")])
    assert not _aditivas(tmp_path, repo, base, nuevo, "032")


def test_una_migracion_modificada_frena_aunque_se_la_nombre(tmp_path, repo):
    base = _git(repo, "rev-parse", "HEAD")
    nuevo = _commit(repo, [("031_vieja.py", "v = 2\n")])
    assert not _aditivas(tmp_path, repo, base, nuevo, "031")


def test_una_migracion_borrada_frena(tmp_path, repo):
    base = _git(repo, "rev-parse", "HEAD")
    nuevo = _commit(repo, borrar=["031_vieja.py"])
    assert not _aditivas(tmp_path, repo, base, nuevo, "031")


def test_sin_cambios_en_las_migraciones_pasa(tmp_path, repo):
    base = _git(repo, "rev-parse", "HEAD")
    assert _aditivas(tmp_path, repo, base, base, "032")


def test_el_freno_sin_la_opcion_sigue_y_la_opcion_pide_numeros():
    freno = VOLVER[VOLVER.index('if ! g diff --quiet "$destino" "$actual" -- db/migraciones db/schema.sql; then'):]
    assert 'if [ -n "$aditivas" ] && migraciones_solo_aditivas "$destino" "$actual" $aditivas; then' in freno[:300]
    assert "exit 3" in freno[:700], "sin la opción, o con una migración no aceptada, sigue frenando con 3"
    assert "necesita los números" in VOLVER and VOLVER.index("--migraciones-aditivas") < VOLVER.index('g reset -q --hard "$destino"')

"""B471 (23/10/2026): `desplegar.sh` se re-ejecuta con la versión que trae `origin/main`.

Se corre DE VERDAD el bloque del guion (entre `REEJECUCION-INICIO` y `-FIN`) con la limpieza de copias
real del mismo archivo, contra un repo git de verdad con su `origin`. El «guion viejo» y el «nuevo» son
archivos distintos que traen el bloque y dicen cuál de los dos llegó a imprimir. LO QUE NO CUBRE: el
cambio de usuario (`sudo -u expe`) ni `/run` real; eso se mira en el primer despliegue."""

import pathlib
import subprocess
import textwrap

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUION = (RAIZ / "despliegue" / "desplegar.sh").read_text()


def _entre(inicio, fin):
    i = GUION.index(inicio)
    return GUION[i:GUION.index(fin, i) + len(fin)]


BLOQUE = _entre("# REEJECUCION-INICIO", "# REEJECUCION-FIN")
LIMPIEZA = _entre("# COPIA-LIMPIEZA-INICIO", "# COPIA-LIMPIEZA-FIN")


def _guion(cola):
    return textwrap.dedent('''\
        set -eu
        REPO=${PRUEBA_REPO}
        g() { git -C "$REPO" "$@"; }
        ''') + LIMPIEZA + "\n" + BLOQUE + "\n" + cola + "\n"


def _git(raiz, *a):
    return subprocess.run(["git", "-C", str(raiz), *a], capture_output=True, text=True, check=True)


@pytest.fixture
def entorno(tmp_path):
    origen = tmp_path / "origen.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origen)], check=True)
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(origen), str(repo)], check=True, capture_output=True)
    _git(repo, "config", "user.email", "p@p")
    _git(repo, "config", "user.name", "p")
    (repo / "despliegue").mkdir()
    copias = tmp_path / "run"
    copias.mkdir()
    return tmp_path, repo, copias


def _publicar(repo, texto):
    (repo / "despliegue" / "desplegar.sh").write_text(texto)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "x")
    _git(repo, "push", "-q", "origin", "main")


def _correr(tmp_path, repo, copias, viejo, *args, extra_env=None):
    ruta = tmp_path / "viejo.sh"
    ruta.write_text(viejo)
    import os
    env = dict(os.environ, PRUEBA_REPO=str(repo), EXPE_COPIA_DIR=str(copias), **(extra_env or {}))
    env.pop("EXPE_DESPLEGAR_REEJECUTADO", None)
    return subprocess.run(["sh", str(ruta), *args], capture_output=True, text=True, env=env)


def test_una_opcion_nueva_se_acepta_en_el_mismo_despliegue_que_la_trae(entorno):
    tmp_path, repo, copias = entorno
    _publicar(repo, _guion('echo "NUEVO $* [$EXPE_DESPLEGAR_REEJECUTADO]"'))
    r = _correr(tmp_path, repo, copias, _guion('echo "VIEJO $*"'), "--con-textos", "--con-units")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "NUEVO --con-textos --con-units [si]"


def test_si_el_guion_es_el_mismo_sigue_con_el_que_corre(entorno):
    tmp_path, repo, copias = entorno
    mismo = _guion('echo "SIGUE $*"')
    _publicar(repo, mismo)
    r = _correr(tmp_path, repo, copias, mismo, "--migrar")
    assert r.stdout.strip() == "SIGUE --migrar", r.stderr


def test_se_re_ejecuta_una_sola_vez_aunque_la_nueva_difiera_de_nuevo(entorno):
    """El corte del bucle: la nueva trae el bloque y `origin/main` no coincide con ella
    (`$0` es la copia, con otro texto), pero la variable le dice que ya es la re-ejecutada."""
    tmp_path, repo, copias = entorno
    _publicar(repo, _guion('echo "NUEVO"'))
    r = _correr(tmp_path, repo, copias, _guion('echo "VIEJO"'))
    assert r.stdout.split() == ["NUEVO"]


def test_sin_el_script_en_origin_sigue_con_el_que_corre(entorno):
    tmp_path, repo, copias = entorno
    (repo / "otro.txt").write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "sin desplegar.sh")
    _git(repo, "push", "-q", "origin", "main")
    r = _correr(tmp_path, repo, copias, _guion('echo "VIEJO"'))
    assert r.stdout.strip() == "VIEJO", r.stderr


def test_no_deja_copias_en_run(entorno):
    tmp_path, repo, copias = entorno
    # como en el servidor: la corrida vieja corre desde SU copia en /run, que el guion nuevo tiene que borrar
    vieja = copias / "expe-desplegar.VIEJA"
    vieja.write_text("copia\n")
    _publicar(repo, _guion('echo "NUEVO"'))
    _correr(tmp_path, repo, copias, _guion('echo "VIEJO"'), extra_env={"EXPE_COPIA_PROPIA": str(vieja)})
    assert list(copias.iterdir()) == []
    mismo = _guion('echo "SIGUE"')
    _publicar(repo, mismo)
    vieja.write_text("copia\n")
    _correr(tmp_path, repo, copias, mismo, extra_env={"EXPE_COPIA_PROPIA": str(vieja)})
    assert list(copias.iterdir()) == []


def test_el_bloque_va_antes_de_leer_las_opciones():
    """Si fuera después, la versión vieja rechazaría la opción nueva antes de llegar acá."""
    assert GUION.index("# REEJECUCION-INICIO") < GUION.index("for arg in \"$@\"; do")

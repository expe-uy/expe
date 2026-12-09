"""B472 (23/10/2026): TODO despliegue deja una copia legible de la base antes de tocar el código.

Se corre DE VERDAD `respaldar_base` (extraída del guion) contra una base de prueba, con `sudo` transparente. LO QUE NO
CUBRE: el cambio de usuario (`sudo -u postgres`) ni los permisos de `/var/lib/postgresql`; eso se mira en el servidor."""

import os
import pathlib
import subprocess
import textwrap

import psycopg
import pytest

import bases

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUION = (RAIZ / "despliegue" / "desplegar.sh").read_text()
BASE = bases.propia_de_la_carpeta("respaldo")
DSN = f"postgresql:///{BASE}"
FUNCION = GUION[GUION.index("# RESPALDO-INICIO"):GUION.index("# RESPALDO-FIN")]


@pytest.fixture
def base():
    assert bases.es_base_de_prueba(DSN)
    try:
        admin = psycopg.connect("postgresql:///postgres", autocommit=True)
    except psycopg.Error:
        pytest.skip("sin Postgres")
    with admin:
        admin.execute(f'drop database if exists "{BASE}"')
        admin.execute(f'create database "{BASE}"')
        try:
            with psycopg.connect(DSN) as conn:
                conn.execute((RAIZ / "db" / "schema.sql").read_text())
            yield DSN
        finally:
            admin.execute(f'drop database if exists "{BASE}"')


def _correr(tmp_path, base_nombre=BASE, extra=""):
    respaldos = tmp_path / "respaldos"
    guion = tmp_path / "p.sh"
    guion.write_text(textwrap.dedent('''\
        sudo() { if [ "$1" = -u ]; then shift 2; fi; "$@"; }
        RESPALDOS=${EXPE_RESPALDOS}
        BASE_MIGRAR=${EXPE_BASE}
        MIN_TABLAS_RESPALDO=16
        respaldo_hecho=no
        ''') + FUNCION + extra + '\nrespaldar_base; echo "salida=$? hecho=$respaldo_hecho"\n')
    env = {**os.environ, "EXPE_RESPALDOS": str(respaldos), "EXPE_BASE": base_nombre}
    r = subprocess.run(["sh", str(guion)], capture_output=True, text=True, env=env)
    return r, respaldos


def test_deja_una_copia_legible_y_marca_que_ya_la_hizo(base, tmp_path):
    r, respaldos = _correr(tmp_path)
    assert "salida=0 hecho=si" in r.stdout, r.stdout + r.stderr
    copias = list(respaldos.glob("expe-*.sql"))
    assert len(copias) == 1 and copias[0].read_text().count("CREATE TABLE") >= 16
    assert oct(copias[0].stat().st_mode & 0o777) == "0o600", "con umask 077, como las de --migrar"


def test_si_la_copia_falla_dice_que_no_y_no_marca_hecho(tmp_path):
    r, _ = _correr(tmp_path, base_nombre="no_existe_esta_base_b472")
    assert "salida=1 hecho=no" in r.stdout
    assert "NO: el respaldo" in r.stderr


def test_una_copia_que_no_se_lee_no_vale(base, tmp_path):
    r, _ = _correr(tmp_path, extra="\nMIN_TABLAS_RESPALDO=9999\n")
    assert "salida=1 hecho=no" in r.stdout and "no se lee bien" in r.stderr


def test_el_despliegue_hace_su_copia_antes_del_merge_y_sin_repetirla_si_migrar_ya_la_hizo():
    antes_del_merge = GUION.index('if [ "$respaldo_hecho" = no ]; then')
    assert antes_del_merge < GUION.index("g merge -q --ff-only origin/main")
    assert GUION.count("respaldar_base") >= 3, "la definición, `--migrar` y el paso previo al merge"
    # y migrar_pendientes usa la misma función, no una copia de su cuerpo
    migrar = GUION[GUION.index("migrar_pendientes() {"):GUION.index("migrar_pendientes() {") + 4000]
    assert "respaldar_base" in migrar and "pg_dump" not in migrar


def test_B676_el_sh_c_como_root_no_interpreta_la_ruta_ni_el_nombre_de_la_base(tmp_path):
    """`respaldar_base` corre un `sh -c` como postgres: la ruta y la base van como argumentos, nunca pegadas al guion."""
    marca = tmp_path / "INYECTADO"
    r, _ = _correr(tmp_path, base_nombre=f"nada; touch {marca}")
    assert not marca.exists(), "el nombre de la base se ejecutó como comando"
    assert "salida=1 hecho=no" in r.stdout


def test_B676_una_ruta_con_espacios_deja_la_copia_donde_dice(base, tmp_path):
    destino = tmp_path / "con espacio"
    guion = tmp_path / "p.sh"
    guion.write_text('sudo() { if [ "$1" = -u ]; then shift 2; fi; "$@"; }\n'
                     f'RESPALDOS="{destino}"\nBASE_MIGRAR={BASE}\nMIN_TABLAS_RESPALDO=16\nrespaldo_hecho=no\n'
                     + FUNCION + '\nrespaldar_base; echo "salida=$? hecho=$respaldo_hecho"\n')
    r = subprocess.run(["sh", str(guion)], capture_output=True, text=True)
    assert "salida=0 hecho=si" in r.stdout, r.stdout + r.stderr
    assert len(list(destino.glob("expe-*.sql"))) == 1

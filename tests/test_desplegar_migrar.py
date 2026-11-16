"""B400: `desplegar.sh --migrar` aplica las migraciones que faltan, con respaldo, y nada más.

Se corre DE VERDAD la función del guion (extraída del archivo) contra una base de prueba, con
`sudo` y `git archive` reemplazados por stubs: el 20/09/2026 el error no estaba en el texto sino
en lo que el guion hacía, y un test que busca cadenas habría pasado igual (14.3).
LO QUE NO CUBRE: el cambio de usuario real (`sudo -u postgres` / `-u expe`) ni los permisos de
`/var/lib/postgresql`; eso pide el servidor y se mira en el primer despliegue.
"""

from tests.taller_marca import solo_en_el_taller
import os
import pathlib
import re
import stat
import subprocess
import sys
import textwrap

import psycopg
import pytest

import bases

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUION = (RAIZ / "despliegue" / "desplegar.sh").read_text()
BASE = "expe_migrar_prueba"
DSN = f"postgresql:///{BASE}"

I = GUION.index("RESPALDOS=${EXPE_RESPALDOS")
J = GUION.index("\n}\n", GUION.index("migrar_pendientes() {")) + 3
# `ENV_EXPE` se define al principio del guion, antes de su primer uso.
ENV_LINEA = "ENV_EXPE=${EXPE_ENV:-/etc/expe/env}\n"
assert ENV_LINEA in GUION[:GUION.index("# CLAVE-INICIO")]
FUNCION = ENV_LINEA + GUION[I:J]

JUGUETE_BIEN = textwrap.dedent('''\
    import os, sys
    APLICADA = "select to_regclass('public.juguete_b400') is not null"
    REVERTIR = "drop table if exists juguete_b400"
    def main():
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"]) as c:
            c.execute("create table if not exists juguete_b400 (x int)")
        return 0
    if __name__ == "__main__":
        sys.exit(main())
''')
JUGUETE_SIN_REVERTIR = JUGUETE_BIEN.replace('REVERTIR = "drop table if exists juguete_b400"\n', "")
JUGUETE_ROTO = JUGUETE_BIEN.replace('c.execute("create table if not exists juguete_b400 (x int)")',
                                    'raise RuntimeError("falla de prueba")')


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


def _correr(tmp_path, migracion=None, pg_dump_falso=None):
    """Corre `migrar_pendientes` con el árbol de HEAD (+ la migración de juguete, si hay)."""
    arbol = tmp_path / "arbol"
    arbol.mkdir()
    subprocess.run(f"git -C {RAIZ} archive HEAD | tar -x -C {arbol}", shell=True, check=True)
    if migracion is not None:
        (arbol / "db" / "migraciones" / "999_juguete_b400.py").write_text(migracion)
    entorno = tmp_path / "env"
    entorno.write_text(f"DATABASE_URL={DSN}\n")
    respaldos = tmp_path / "respaldos"
    # B404 (18/10/2026): EL INTÉRPRETE NO SE ASUME EN EL REPO. El guion corre
    # "$REPO/.venv/bin/python"; en el CI de GitHub no hay `.venv` y los seis tests
    # fallaban ahí mientras en la Mac daban verde (14.1). Un repo de mentira con su
    # propio `.venv/bin/python` apuntando al intérprete que corre los tests.
    repo = tmp_path / "repo"
    (repo / ".venv" / "bin").mkdir(parents=True)
    # UN ENVOLTORIO Y NO UN ENLACE: un enlace simbólico pierde el `pyvenv.cfg` que
    # está al lado del intérprete y Python deja de ver los paquetes del entorno.
    falso = repo / ".venv" / "bin" / "python"
    falso.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    falso.chmod(0o755)
    guion = tmp_path / "prueba.sh"
    guion.write_text(textwrap.dedent(f'''\
        set -eu
        REPO={repo}
        g() {{ if [ "$1" = archive ]; then tar -c -C {arbol} .; fi; }}
        sudo() {{ shift 2; "$@"; }}
        {FUNCION}
        migrar_pendientes
        echo TERMINO
    '''))
    path = os.environ["PATH"]
    if pg_dump_falso is not None:
        bin_ = tmp_path / "bin"
        bin_.mkdir()
        falso = bin_ / "pg_dump"
        falso.write_text(f"#!/bin/sh\n{pg_dump_falso}\n")
        falso.chmod(0o755)
        path = f"{bin_}:{path}"
    env = {**os.environ, "EXPE_RESPALDOS": str(respaldos), "EXPE_BASE": BASE,
           "EXPE_ENV": str(entorno), "PATH": path}
    r = subprocess.run(["sh", str(guion)], capture_output=True, text=True, env=env)
    return r, respaldos


def _existe_juguete():
    with psycopg.connect(DSN) as c:
        return c.execute("select to_regclass('public.juguete_b400')").fetchone()[0] is not None


def test_aplica_la_que_falta_con_respaldo_legible_y_privado(base, tmp_path):
    r, respaldos = _correr(tmp_path, JUGUETE_BIEN)
    assert r.returncode == 0 and "TERMINO" in r.stdout, r.stderr
    assert _existe_juguete()
    archivos = list(respaldos.glob("expe-*.sql"))
    assert len(archivos) == 1
    assert stat.S_IMODE(archivos[0].stat().st_mode) == 0o600
    assert archivos[0].read_text().count("\nCREATE TABLE") >= 16


def test_una_migracion_sin_revertir_frena_ANTES_del_respaldo(base, tmp_path):
    r, respaldos = _correr(tmp_path, JUGUETE_SIN_REVERTIR)
    assert r.returncode == 3 and "TERMINO" not in r.stdout
    assert "999_juguete_b400" in r.stderr and "REVERTIR" in r.stderr
    assert not _existe_juguete()
    assert not respaldos.exists() or not list(respaldos.glob("expe-*.sql"))


def test_si_la_migracion_falla_no_sigue_y_dice_donde_quedo_el_respaldo(base, tmp_path):
    r, respaldos = _correr(tmp_path, JUGUETE_ROTO)
    assert r.returncode == 3 and "TERMINO" not in r.stdout
    assert "falló" in r.stderr and "Respaldo" in r.stderr
    assert len(list(respaldos.glob("expe-*.sql"))) == 1


def test_un_respaldo_que_no_se_lee_frena_ANTES_de_aplicar(base, tmp_path):
    """Un respaldo con una sola tabla es un archivo, no un respaldo (R6 + 14.3)."""
    r, respaldos = _correr(tmp_path, JUGUETE_BIEN, pg_dump_falso="echo 'CREATE TABLE una (x int);'")
    assert r.returncode == 3 and "TERMINO" not in r.stdout
    assert "no se lee bien" in r.stderr
    assert not _existe_juguete()


def test_si_pg_dump_falla_sale_con_3_y_no_aplica(base, tmp_path):
    """Verificador, 18/10/2026: sin esto `set -e` cortaba con el código de `sudo`."""
    r, _ = _correr(tmp_path, JUGUETE_BIEN, pg_dump_falso="exit 1")
    assert r.returncode == 3 and "TERMINO" not in r.stdout
    assert "el respaldo falló" in r.stderr
    assert not _existe_juguete()


def test_sin_migraciones_pendientes_no_toca_nada(base, tmp_path):
    r, respaldos = _correr(tmp_path, None)
    assert r.returncode == 0 and "nada que aplicar" in r.stdout
    assert not respaldos.exists() or not list(respaldos.glob("expe-*.sql"))


def test_sin_la_bandera_el_freno_de_siempre_sigue_y_va_despues_del_migrar():
    """`migrar_pendientes` solo se llama con --migrar; sin él, sale 3 como antes."""
    llamada = GUION.index("        migrar_pendientes\n        migraciones_aplicadas=si")
    cond = GUION.rfind('if [ "$migrar" = si ]', 0, llamada)
    assert cond != -1 and cond > J - 1
    freno = GUION.index("NO: trae migraciones.")
    assert llamada < freno
    # y está ADENTRO del freno de migraciones, que es el único lugar donde se decide con el pathspec
    assert GUION.rfind("if ! g diff --quiet HEAD origin/main -- db/migraciones", 0, llamada) >= J
    assert "exit 3" in GUION[freno:freno + 700]


@solo_en_el_taller
def test_la_forma_del_respaldo_es_la_que_admite_la_barrera():
    """El respaldo es el de `barreras.RESPALDO` con las variables expandidas."""
    sys.path.insert(0, str(RAIZ / ".claude" / "hooks"))
    import barreras
    cmd = ("umask 077 && mkdir -p /var/lib/postgresql/respaldos && "
           "pg_dump expe > /var/lib/postgresql/respaldos/expe-20261018-150000.sql")
    assert barreras.RESPALDO.match(cmd)
    # B676: el `sh -c` de `desplegar.sh` recibe ruta, base y sello como `$1 $2 $3`; con esos valores es el mismo comando.
    guion = re.search(r"sudo -u postgres sh -c '([^']+)' sh \"\$RESPALDOS\" \"\$BASE_MIGRAR\" \"\$sello\"", FUNCION)
    assert guion, "el respaldo ya no pasa ruta, base y sello como argumentos"
    expandido = (guion.group(1).replace('"$1', '"/var/lib/postgresql/respaldos').replace('"$2"', '"expe"')
                 .replace("$3", "20261018-150000").replace('"', ""))
    assert expandido == cmd, expandido


@solo_en_el_taller
def test_correr_fila_agrega_migrar_solo_si_la_fila_trae_migraciones():
    sys.path.insert(0, str(RAIZ / "scripts"))
    import correr_fila
    base_cmd = correr_fila.DESPLEGAR
    assert correr_fila.comando_desplegar(base_cmd, False) == base_cmd
    assert correr_fila.comando_desplegar(base_cmd, True) == base_cmd + " --migrar"


def test_el_pathspec_de_espera_esta_una_sola_vez():
    """Dos copias del freno son dos respuestas (14.4): mutar la original no rompía el test de espera."""
    assert GUION.count("':(exclude)db/migraciones/espera/*'") == 1

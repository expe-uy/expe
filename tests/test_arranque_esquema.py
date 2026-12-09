"""La web y el bot no arrancan contra una base de prueba sin migrar (B143).

ES EL CONTROL, NO LA FUNCIÓN. `tests/test_esquema.py` verifica qué contesta
`esquema.revisar`; esto verifica que los dos procesos efectivamente lo llamen
al arrancar. Sin esto, la función puede estar perfecta y no llamarla nadie, que
es el caso sin productor de la 14.3.

CORRE EL PROCESO DE VERDAD, en otro intérprete, contra una base de prueba real
a la que le falta exactamente lo que deja la 009: el caso del 19/09/2026.
"""

import bases
import os
import pathlib
import subprocess
import sys

import psycopg
import pytest

BASE = bases.propia_de_la_carpeta("arranque")
DSN = f"postgresql:///{BASE}"


@pytest.fixture
def base_sin_la_009():
    """El esquema entero menos lo que deja la 009."""
    try:
        admin = psycopg.connect("postgresql:///postgres", autocommit=True)
    except psycopg.Error:
        pytest.skip("sin Postgres: no se puede arrancar contra una base de verdad")
    with admin:
        admin.execute(f'drop database if exists "{BASE}"')
        admin.execute(f'create database "{BASE}"')
        try:
            with psycopg.connect(DSN) as conn:
                with open("db/schema.sql") as f:
                    conn.execute(f.read())
                conn.execute("alter table expedientes drop column ultimo_fallo_at")
                conn.commit()
            yield DSN
        finally:
            admin.execute(f'drop database if exists "{BASE}"')


def _arranca(codigo, extra):
    entorno = {k: v for k, v in os.environ.items()
               if k not in ("BASE_URL", "DATABASE_URL")}
    entorno.update({"DATABASE_URL": DSN,
                    "BASE_URL": "https://expe.com.uy", **extra})
    return subprocess.run([sys.executable, "-c", codigo], env=entorno,
                          capture_output=True, text=True, cwd=os.getcwd(),
                          timeout=120)


def test_la_web_revisa_el_esquema_al_arrancar(base_sin_la_009):
    r = _arranca("import web.app", {})
    assert r.returncode != 0
    assert "009_ultimo_fallo" in r.stderr + r.stdout


def test_el_bot_revisa_el_esquema_al_arrancar(base_sin_la_009):
    r = _arranca("import sys; from telegram import adaptador; sys.argv=['x']; "
                 "sys.exit(adaptador.main())",
                 {"TELEGRAM_TOKEN": "123456:<token>"})
    assert r.returncode != 0
    assert "009_ultimo_fallo" in r.stderr + r.stdout


def test_con_el_esquema_al_dia_el_control_no_dice_nada():
    """La dirección que falta: con todo aplicado, no frena a nadie.

    Contra la base de prueba del proyecto, que se mantiene al día. Si no está,
    se saltea: lo que este test no puede es dar verde inventando una base.
    """
    import esquema
    dsn = bases.dsn_de_prueba(pathlib.Path(__file__).resolve().parents[1])
    try:
        bases.migrar_pendientes(dsn)
        with psycopg.connect(dsn) as conn:
            if not conn.execute("select to_regclass('public.expedientes')").fetchone()[0]:
                pytest.skip(f"{dsn} sin esquema: todavía no la armó ningún test")
            faltan = esquema.faltan(conn)
    except psycopg.Error:
        pytest.skip(f"sin {dsn}")
    assert faltan == [], (
        f"la base de prueba del proyecto está atrasada: le faltan {faltan}")


def test_la_base_de_pruebas_se_migra_sola_y_solo_si_termina_en_test():
    """B1030: una migración nueva no frena el cierre por la base local atrasada; con otra base, no migra nada."""
    propia = bases.dsn_de_prueba(pathlib.Path(__file__).resolve().parents[1])
    # En el CI la base es `expe_integracion` (DATABASE_URL_TEST): no termina en _test y no se migra.
    sufijo = next((x for x in bases.SUFIJOS_DE_PRUEBA if bases.nombre_de_base(propia).endswith(x)), None)
    assert sufijo
    if sufijo != "_test":
        assert bases.migrar_pendientes(propia) == []
    base = propia[: -len(sufijo)]
    for dsn in (base + "_otra", base + "_testigo", base):
        assert bases.migrar_pendientes(dsn) == []

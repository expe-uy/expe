"""La web y el bot no arrancan contra una base de prueba sin migrar (B143).

ES EL CONTROL, NO LA FUNCIÓN. `tests/test_esquema.py` verifica qué contesta
`esquema.revisar`; esto verifica que los dos procesos efectivamente lo llamen
al arrancar. Sin esto, la función puede estar perfecta y no llamarla nadie, que
es el caso sin productor de la 14.3.

CORRE EL PROCESO DE VERDAD, en otro intérprete, contra una base de prueba real
a la que le falta exactamente lo que deja la 009: el caso del 19/09/2026.
"""

import os
import subprocess
import sys

import psycopg
import pytest

BASE = "expe_arranque_prueba"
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
    dsn = os.environ.get("DATABASE_URL_TEST", "postgresql:///expe_prueba")
    try:
        with psycopg.connect(dsn) as conn:
            faltan = esquema.faltan(conn)
    except psycopg.Error:
        pytest.skip(f"sin {dsn}")
    assert faltan == [], (
        f"la base de prueba del proyecto está atrasada: le faltan {faltan}")

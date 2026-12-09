"""El permiso va con la tabla (13/10/2026).

EL CASO: `edictos_busquedas` la creó la migración 021 como `postgres` y no le dio
nada al rol del servicio. `APLICADA` decía «está» —la tabla existe— y cada
pedido de búsqueda hacia atrás del bot de producción daba `permission denied`.
El banco, donde todo es del mismo usuario, no podía mostrarlo.
"""

import bases
import psycopg
import pytest

import alertas
import esquema

BASE = bases.propia_de_la_carpeta("permisos")
ROL = bases.propia_de_la_carpeta("rol_sin_permiso")


@pytest.fixture
def admin():
    try:
        conn = psycopg.connect("postgresql:///postgres", autocommit=True)
    except psycopg.Error:
        pytest.skip("sin Postgres")
    with conn:
        conn.execute(f'drop database if exists "{BASE}"')
        conn.execute(f'drop role if exists {ROL}')
        conn.execute(f'create database "{BASE}"')
        conn.execute(f'create role {ROL} login')
        try:
            yield conn
        finally:
            conn.execute(f'drop database if exists "{BASE}"')
            conn.execute(f'drop role if exists {ROL}')


def test_una_tabla_creada_por_otro_rol_sin_grant_se_detecta(admin):
    with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as due:
        due.execute("create table con_grant (id bigserial primary key)")
        due.execute("create table sin_grant (id bigserial primary key)")
        due.execute(f"grant usage on schema public to {ROL}")
        due.execute(f"grant select, insert, update, delete on con_grant to {ROL}")
        due.execute(f"grant usage, select on sequence con_grant_id_seq to {ROL}")
    with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as conn:
        conn.execute(f"set role {ROL}")
        assert esquema.sin_permiso(conn) == ["sin_grant", "sin_grant_id_seq"]


def test_un_rol_con_todo_no_reporta_nada(admin):
    with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as conn:
        conn.execute("create table propia (id bigserial primary key)")
        assert esquema.sin_permiso(conn) == []


def test_contra_una_base_de_prueba_el_permiso_que_falta_no_deja_arrancar(
        admin, monkeypatch):
    with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as due:
        due.execute("create table sin_grant (id bigserial primary key)")
        due.execute(f"grant usage on schema public to {ROL}")
    with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as conn:
        conn.execute(f"set role {ROL}")
        motivo = esquema._revisar_permisos(conn, f"postgresql:///{BASE}")
    assert motivo and "sin_grant" in motivo


def test_en_produccion_avisa_fuerte_y_no_se_niega_a_arrancar(admin, monkeypatch):
    avisos = []
    monkeypatch.setattr("alertas.avisar",
                        lambda m, **k: avisos.append(m) or alertas.Aviso(True, "1"))
    with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as due:
        due.execute("create table sin_grant (id bigserial primary key)")
        due.execute(f"grant usage on schema public to {ROL}")
    with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as conn:
        conn.execute(f"set role {ROL}")
        # un nombre de base que no es de prueba
        assert esquema._revisar_permisos(conn, "postgresql:///expe") is None
    assert avisos and "sin_grant" in avisos[0]


def test_la_migracion_021_le_da_el_permiso_al_rol_del_servicio(admin):
    """La 021 corre como el dueño de la base y el servicio es otro rol."""
    import importlib.util
    import os
    existia = admin.execute(
        "select 1 from pg_roles where rolname = 'expe'").fetchone()
    if not existia:
        admin.execute("create role expe")
    try:
        with psycopg.connect(f"postgresql:///{BASE}", autocommit=True) as conn:
            with open("db/schema.sql") as f:
                conn.execute(f.read())
            conn.execute("drop table edictos_busquedas")
        spec = importlib.util.spec_from_file_location(
            "m021", "db/migraciones/021_busquedas_de_edictos.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        os.environ["DATABASE_URL"] = f"postgresql:///{BASE}"
        try:
            assert m.main() == 0
        finally:
            del os.environ["DATABASE_URL"]
        with psycopg.connect(f"postgresql:///{BASE}") as conn:
            assert conn.execute(
                "select has_table_privilege('expe', 'edictos_busquedas',"
                " 'select,insert,update,delete')").fetchone()[0]
            assert conn.execute(
                "select has_sequence_privilege('expe',"
                " 'edictos_busquedas_id_seq', 'usage')").fetchone()[0]
    finally:
        if not existia:
            admin.execute(f'drop database if exists "{BASE}"')
            admin.execute("drop role if exists expe")

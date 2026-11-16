"""B607 punto 1: la migración 036 reemplaza el texto libre de `optin_texto` por la constante, sin imprimir ni guardar el texto viejo."""
import importlib.util
import os
import pathlib

import psycopg
import pytest

import metricas
import politicas
import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent
RUTA = RAIZ / "db" / "migraciones" / "036_optin_texto_a_la_constante.py"
LIBRE = "texto libre que alguien escribio"


def _migracion():
    spec = importlib.util.spec_from_file_location("m036", RUTA)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def conn():
    dsn = os.environ.get("DATABASE_URL_TEST", "postgresql:///expe_prueba")
    try:
        c = psycopg.connect(dsn)
    except psycopg.Error:
        pytest.skip(f"sin {dsn}")
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def _destino(conn, tipo, valor, optin):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    return conn.execute("insert into destinos (usuario_id, tipo, valor, optin_texto) values (%s, %s, %s, %s) returning id",
                        (uid, tipo, valor, optin)).fetchone()[0]


def _optin(conn, id_):
    return conn.execute("select optin_texto from destinos where id = %s", (id_,)).fetchone()[0]


def test_la_lista_de_aceptados_es_la_que_el_codigo_guarda():
    m = _migracion()
    esperado = {"/start", *(f"/start {o}" for o in politicas.ORIGENES_START), f"/start {metricas.ORIGEN_OTRO}",
                textos.OPTIN_TELEGRAM_PRIMER_MENSAJE}
    assert set(m.ACEPTADOS) == esperado and m.CONSTANTE == textos.OPTIN_TELEGRAM_PRIMER_MENSAJE


def test_texto_libre_pasa_a_la_constante_y_lo_demas_queda_igual(conn):
    m = _migracion()
    libre = _destino(conn, "telegram", "9990001", LIBRE)
    constante = _destino(conn, "telegram", "9990002", m.CONSTANTE)
    nula = _destino(conn, "telegram", "9990003", None)
    email = _destino(conn, "email", "x@example.com", LIBRE)  # no es telegram: no se toca
    cambiadas = m.aplicar(conn)
    assert cambiadas >= 1
    assert _optin(conn, libre) == m.CONSTANTE
    assert _optin(conn, constante) == m.CONSTANTE
    assert _optin(conn, nula) is None
    assert _optin(conn, email) == LIBRE


def test_reaplicarla_no_cambia_nada(conn):
    m = _migracion()
    _destino(conn, "telegram", "9990004", LIBRE)
    m.aplicar(conn)
    assert m.aplicar(conn) == 0


def test_la_salida_no_tiene_como_imprimir_un_texto():
    """`main` solo conoce el número de filas: el texto viejo no sale de `aplicar`."""
    fuente = RUTA.read_text(encoding="utf-8")
    assert "rowcount" in fuente and "returning" not in fuente and "optin_texto from" not in fuente

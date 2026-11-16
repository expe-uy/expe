"""`scripts/avisar_cierre.py` (B398, 21/10/2026), contra Postgres real.

Lo que importa: que cuente bien, que en seco no mande nada, que una cuenta dada de
baja no reciba nada, que respete el tope por segundo y que el registro sea solo
conteos.
"""
import importlib.util
import pathlib

import pytest

from sender import transporte
from tests.test_integracion import base  # noqa: F401  (la fixture)

_RUTA = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "avisar_cierre.py"
_spec = importlib.util.spec_from_file_location("avisar_cierre", _RUTA)
avisar_cierre = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(avisar_cierre)

TEXTO = "texto de prueba del aviso de cierre"


def _usuario(conn, chat, *, verificado=True, bloqueado=False, suscripcion=None,
             seguimiento=None):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at, bloqueado_at)"
        " values (%s, 'telegram', %s, case when %s then now() end, case when %s then now() end)",
        (uid, chat, verificado, bloqueado))
    if suscripcion is not None:
        eid = conn.execute(
            "insert into expedientes (iue, iue_original) values (%s, %s) returning id",
            (f"999-{99000 + uid}/2099", f"999-{99000 + uid}/2099")).fetchone()[0]
        conn.execute(
            "insert into suscripciones (usuario_id, expediente_id, alias, activa, optin_texto)"
            " values (%s, %s, 'expediente 1', %s, 'si')", (uid, eid, suscripcion))
    if seguimiento is not None:
        conn.execute(
            "insert into edictos_seguimientos (usuario_id, apellidos, nombres, solo_busqueda, alias)"
            " values (%s, 'Zorbatel', 'Dalmo', %s, 'nombre 1')", (uid, seguimiento))
    return uid


def _mundo(conn):
    _usuario(conn, "111", suscripcion=True)                       # activa
    _usuario(conn, "222", seguimiento=False)                      # vigila un nombre
    _usuario(conn, "333", suscripcion=False)                      # dada de baja
    _usuario(conn, "444", seguimiento=True)                       # solo una búsqueda
    _usuario(conn, "555", suscripcion=True, bloqueado=True)       # bloqueó el bot
    _usuario(conn, "666", suscripcion=True, verificado=False)     # sin verificar


def test_los_destinatarios_son_solo_las_cuentas_activas(base):
    _mundo(base)
    assert [c for _, c in avisar_cierre.destinatarios(base)] == ["111", "222"]


def test_en_seco_cuenta_y_no_manda_nada(base):
    _mundo(base)
    falso = transporte.TransporteFalso()
    conteo = avisar_cierre.avisar(base, falso, TEXTO, en_seco=True)
    assert conteo["destinatarios"] == 2 and conteo["enviados"] == 0 and conteo["en_seco"]
    assert falso.enviados == []


def test_enviar_llega_solo_a_las_activas_y_espera_entre_mensajes(base):
    _mundo(base)
    falso = transporte.TransporteFalso()
    pausas = []
    conteo = avisar_cierre.avisar(base, falso, TEXTO, en_seco=False,
                                  dormir=pausas.append, pausa=1.0)
    assert conteo["enviados"] == 2 and conteo["fallidos"] == 0
    assert [m[0] for m in falso.enviados] == ["111", "222"]
    assert all(m[1] == TEXTO for m in falso.enviados)
    assert pausas == [1.0], "una pausa entre dos mensajes, ninguna antes del primero"


def test_un_destino_que_bloqueo_el_bot_se_marca_y_se_cuenta(base):
    _mundo(base)

    class Bloquea:
        enviados = []

        def enviar(self, mensaje):
            return transporte.Resultado(ok=False, error="403", permanente=True, bloquea=True)

    conteo = avisar_cierre.avisar(base, Bloquea(), TEXTO, en_seco=False, dormir=lambda s: None)
    assert conteo["fallidos"] == 2 and conteo["bloqueados"] == 2
    assert avisar_cierre.destinatarios(base) == []


def test_el_registro_son_conteos_y_nada_de_nadie(base, caplog):
    _mundo(base)
    import logging
    with caplog.at_level(logging.INFO, logger="avisar_cierre"):
        avisar_cierre.log.info("avisar_cierre: %s",
                               avisar_cierre.avisar(base, None, TEXTO, en_seco=True))
    registro = caplog.text
    assert "111" not in registro and "222" not in registro and TEXTO not in registro
    assert "destinatarios" in registro

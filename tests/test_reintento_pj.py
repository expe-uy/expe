"""B464 (23/10/2026): el reintento cada 20 minutos mientras el Poder Judicial está caído.

Contra Postgres real y con el reloj en la mano (`ahora` se pasa, no se espera)."""

from worker import reglas
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

import archivo_edictos as ae
import fuentes_pj as fp
import politicas
import reintento_pj
import vigia
from bot import repositorio as bot_repo
from tests.test_archivo_edictos import PAGINA, Resp, Sesion
from tests.test_fuentes_pj import ApiFalsa, MANT, canal, mins, T0  # noqa: F401
from tests.test_integracion import base  # noqa: F401  (fixture)
from worker import chequeo


def _expediente(conn, n, fallos, ultimo_fallo):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'email', %s, now())", (uid, f"p{n}@ejemplo.uy"))
    iue = f"999-{99990 + n}/2099"
    bot_repo.alta(conn, uid, iue, iue, None, "si")
    conn.execute("update expedientes set fallos = %s, ultimo_fallo_at = %s where iue = %s",
                 (fallos, ultimo_fallo, iue))
    return iue


def _caida(conn, fuente=fp.EXPEDIENTES, tipo=fp.MANTENIMIENTO, desde=0):
    for m in (desde, desde + 6, desde + 12):
        fp.registrar(conn, fuente, tipo, mins(m))


def _fallos(conn):
    return dict(conn.execute("select iue, fallos from expedientes").fetchall())


class PJ:
    """`consultar_iue` falso: cuenta los pedidos y contesta lo que se le dijo."""

    def __init__(self, monkeypatch, cae=True):
        self.cae, self.pedidos = cae, 0
        monkeypatch.setattr(chequeo.pj, "consultar_iue", self)

    def __call__(self, s, u, iue, timeout=None):
        self.pedidos += 1
        if self.cae:
            raise chequeo.pj.Mantenimiento("m")
        return {"estado": reglas.ESTADO_OK, "iue_consultada": iue, "movimientos": []}


# --- una sola prueba cada 20 minutos por fuente ---------------------------------------

def test_sin_fuente_caida_no_hay_prueba(base):
    assert fp.reclamar_prueba(base, fp.EXPEDIENTES, mins(30)) is False


def test_a_lo_sumo_una_prueba_cada_20_minutos_por_fuente(base):
    _caida(base)
    assert fp.reclamar_prueba(base, fp.EXPEDIENTES, mins(20)) is True
    assert fp.reclamar_prueba(base, fp.EXPEDIENTES, mins(39)) is False
    assert fp.reclamar_prueba(base, fp.EXPEDIENTES, mins(40)) is True


def test_cada_fuente_tiene_su_propia_cola(base):
    _caida(base, fp.EXPEDIENTES)
    _caida(base, fp.EDICTOS)
    assert fp.reclamar_prueba(base, fp.EXPEDIENTES, mins(20)) is True
    assert fp.reclamar_prueba(base, fp.EDICTOS, mins(20)) is True


# --- expedientes -----------------------------------------------------------------------

def test_mientras_sigue_caida_se_pide_uno_solo_cada_20_minutos(base, monkeypatch):
    for n in (1, 2, 3):
        _expediente(base, n, 2, mins(1))
    _caida(base)
    pj = PJ(monkeypatch, cae=True)
    assert reintento_pj.probar_expedientes(base, None, T0 + timedelta(minutes=20)) == "sigue caída"
    assert reintento_pj.probar_expedientes(base, None, T0 + timedelta(minutes=30)) == "no toca"
    assert pj.pedidos == 1
    assert reintento_pj.probar_expedientes(base, None, T0 + timedelta(minutes=41)) == "sigue caída"
    assert pj.pedidos == 2


def test_al_volver_los_que_fallaron_en_la_caida_quedan_al_dia_y_los_demas_no(base, monkeypatch):
    durante = _expediente(base, 1, 3, mins(5))                 # falló DURANTE la caída
    antes = _expediente(base, 2, 4, T0 - timedelta(days=2))    # falla por otro motivo, de antes
    _caida(base)
    PJ(monkeypatch, cae=False)
    assert reintento_pj.probar_expedientes(base, None, T0 + timedelta(minutes=20)) == "volvió"
    f = _fallos(base)
    assert f[durante] == 0
    assert f[antes] == 4
    assert fp.fallando_desde(base, fp.EXPEDIENTES) is None


def test_el_pendiente_sobrevive_a_un_reinicio(base, monkeypatch):
    """Los pendientes son los datos: otro proceso, sin memoria, ve lo mismo."""
    _expediente(base, 1, 2, mins(1))
    _caida(base)
    assert fp.pendientes(base) == (1, 0)


def test_si_no_hay_nada_pendiente_no_se_le_pide_nada_al_servicio(base, monkeypatch):
    _caida(base)
    pj = PJ(monkeypatch)
    assert reintento_pj.probar_expedientes(base, None, T0 + timedelta(minutes=20)) == "nada pendiente"
    assert pj.pedidos == 0


# --- edictos ----------------------------------------------------------------------------

def _cliente(s):
    return ae.Cliente(s, dormir=lambda x: None)


def _dia_no_leido(conn, fecha, intentos):
    conn.execute("insert into edictos_dias (fecha, estado, intentos) values (%s, 'no_leida', %s)",
                 (fecha, intentos))


def test_la_prueba_de_edictos_no_gasta_intentos_y_no_escribe_el_dia(base, tmp_path):
    _dia_no_leido(base, date(2026, 10, 22), 2)
    _caida(base, fp.EDICTOS)
    s = Sesion(Resp(text=MANT))
    r = reintento_pj.probar_edictos(base, s, T0 + timedelta(minutes=20), tmp_path, _cliente)
    assert r == "sigue caída"
    assert base.execute("select intentos, estado from edictos_dias").fetchone() == (2, "no_leida")


def test_al_volver_la_fuente_la_bajada_retoma_los_dias_que_faltan(base, tmp_path):
    _dia_no_leido(base, date(2026, 10, 22), 2)
    _caida(base, fp.EDICTOS)
    s = Sesion(Resp(text=json.dumps({"gxProps": []})))
    r = reintento_pj.probar_edictos(base, s, T0 + timedelta(minutes=20), tmp_path, _cliente)
    assert r == "volvió"
    assert base.execute("select estado from edictos_dias where fecha = %s",
                        (date(2026, 10, 22),)).fetchone()[0] == "sin_publicacion"
    assert fp.fallando_desde(base, fp.EDICTOS) is None


def test_en_mantenimiento_la_bajada_normal_tampoco_gasta_el_intento(base, tmp_path):
    hoy = date(2026, 10, 23)
    ae.bajar_dia(base, _cliente(Sesion(Resp(text=MANT))), tmp_path, hoy - timedelta(days=1), hoy)
    ae.bajar_dia(base, _cliente(Sesion(Resp(text=MANT))), tmp_path, hoy - timedelta(days=1), hoy)
    assert base.execute("select intentos from edictos_dias").fetchone()[0] == 0


def test_con_un_error_comun_si_se_gasta_el_intento(base, tmp_path):
    hoy = date(2026, 10, 23)
    ae.bajar_dia(base, _cliente(Sesion(Resp(status=401, text=""))), tmp_path,
                 hoy - timedelta(days=1), hoy)
    assert base.execute("select intentos from edictos_dias").fetchone()[0] == 1


# --- el aviso lleva lo pendiente y la caída larga se recuerda ----------------------------

def test_el_aviso_dice_que_quedo_pendiente(base, canal):
    _expediente(base, 1, 2, mins(1))
    _dia_no_leido(base, date(2026, 10, 22), 1)
    _caida(base)
    api = ApiFalsa()
    vigia.pasada_pj(base, api, mins(13))
    assert "1 expediente sin consultar" in api.enviados[0]
    assert "1 día de edictos sin leer" in api.enviados[0]


def test_una_caida_de_mas_de_24_horas_se_recuerda_una_vez_por_dia(base, canal):
    _caida(base)
    api = ApiFalsa()
    vigia.pasada_pj(base, api, mins(13))
    assert len(api.enviados) == 1
    vigia.pasada_pj(base, api, mins(13 + 60 * 23))
    assert len(api.enviados) == 1                       # todavía no pasó un día
    vigia.pasada_pj(base, api, mins(13 + 60 * 25))
    assert len(api.enviados) == 2 and "más de un día" in api.enviados[1]
    vigia.pasada_pj(base, api, mins(13 + 60 * 26))
    assert len(api.enviados) == 2                       # y no se repite el mismo día
    vigia.pasada_pj(base, api, mins(13 + 60 * 50))
    assert len(api.enviados) == 3


def test_el_aviso_de_vuelta_dice_lo_que_falta_recuperar(base, canal):
    _caida(base)
    api = ApiFalsa()
    vigia.pasada_pj(base, api, mins(13))
    _expediente(base, 1, 2, mins(30))
    fp.registrar(base, fp.EXPEDIENTES, fp.OK, mins(40))
    vigia.pasada_pj(base, api, mins(41))
    assert "Falta recuperar: 1 expediente sin consultar" in api.enviados[-1]

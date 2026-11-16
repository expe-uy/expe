"""B463 (23/10/2026): el estado de cada fuente del Poder Judicial, sus episodios y el aviso al responsable.

El SQL se prueba contra Postgres real (los dobles no agarran un `on conflict`); la clasificación y los
textos, puros. Nada de nadie: ni IUE ni nombres en ningún mensaje ni columna."""

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import requests

import alertas
import archivo_edictos as ae
import dobles
import fuentes_pj as fp
import politicas
import vigia
from tests.test_archivo_edictos import CON_PDF, PAGINA, Resp, Sesion, cliente
from tests.test_integracion import base  # noqa: F401  (fixture)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import consulta_expedientes as ce  # noqa: E402

T0 = datetime(2026, 10, 23, 10, 0, tzinfo=politicas.TZ)
MANT = ("<html><body>Estamos realizando tareas de actualización en nuestros sistemas. "
        "Este servicio se encuentra temporalmente no disponible.<br></body></html>")


def mins(n):
    return T0 + timedelta(minutes=n)


# --- la clasificación ---------------------------------------------------------

@pytest.mark.parametrize("exc,tipo", [
    (ce.Mantenimiento("x"), fp.MANTENIMIENTO),
    (requests.Timeout("t"), fp.SIN_RESPUESTA),
    (requests.ConnectionError("c"), fp.SIN_RESPUESTA),
    (requests.HTTPError("503"), fp.ERROR),
    (ce.RespuestaSinResultado("vacía"), fp.ERROR),
    (ValueError("xml roto"), fp.ERROR),
])
def test_cada_excepcion_se_clasifica(exc, tipo):
    assert fp.clasificar_excepcion(exc) == tipo


class R:
    def __init__(self, codigo, cuerpo):
        self.status_code, self.content = codigo, cuerpo.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class S:
    def __init__(self, r):
        self.r = r

    def post(self, *a, **k):
        return self.r


@pytest.mark.parametrize("codigo", [200, 503])
def test_la_pagina_de_mantenimiento_se_reconoce_con_200_o_con_503(codigo):
    with pytest.raises(ce.Mantenimiento):
        ce.post_soap(S(R(codigo, MANT)), "u", "<x/>", "a")


def test_una_respuesta_del_servicio_que_dice_esas_palabras_no_es_mantenimiento():
    """Un decreto puede decir cualquier cosa: la marca vale solo para lo que no trae `Envelope`."""
    cuerpo = ("<Envelope><Body><texto_decreto>El sistema estuvo temporalmente no disponible"
              "</texto_decreto></Body></Envelope>")
    assert ce.post_soap(S(R(200, cuerpo)), "u", "<x/>", "a") is not None


# --- el registro, contra Postgres ----------------------------------------------

def episodios(conn):
    return conn.execute("select fuente, tipo, inicio, fin from pj_episodios order by id").fetchall()


def test_tres_fallas_en_segundos_no_abren_un_episodio(base):
    for s in range(3):
        fp.registrar(base, fp.EXPEDIENTES, fp.ERROR, T0 + timedelta(seconds=s))
    assert episodios(base) == []


def test_tres_fallas_que_abarcan_diez_minutos_abren_uno_con_inicio_en_la_primera(base):
    fp.registrar(base, fp.EXPEDIENTES, fp.MANTENIMIENTO, mins(0))
    fp.registrar(base, fp.EXPEDIENTES, fp.MANTENIMIENTO, mins(5))
    assert episodios(base) == []
    fp.registrar(base, fp.EXPEDIENTES, fp.MANTENIMIENTO, mins(10))
    assert episodios(base) == [(fp.EXPEDIENTES, fp.MANTENIMIENTO, mins(0), None)]
    # y las fallas siguientes no abren otro
    fp.registrar(base, fp.EXPEDIENTES, fp.MANTENIMIENTO, mins(30))
    assert len(episodios(base)) == 1


def test_dos_fallas_aunque_pasen_mucho_tiempo_no_abren_un_episodio(base):
    fp.registrar(base, fp.EXPEDIENTES, fp.ERROR, mins(0))
    fp.registrar(base, fp.EXPEDIENTES, fp.ERROR, mins(30))
    assert episodios(base) == []


def test_un_exito_en_el_medio_empieza_la_cuenta_de_nuevo(base):
    fp.registrar(base, fp.EDICTOS, fp.ERROR, mins(0))
    fp.registrar(base, fp.EDICTOS, fp.ERROR, mins(4))
    fp.registrar(base, fp.EDICTOS, fp.OK, mins(5))
    fp.registrar(base, fp.EDICTOS, fp.ERROR, mins(9))
    fp.registrar(base, fp.EDICTOS, fp.ERROR, mins(20))
    assert episodios(base) == []


def test_cada_fuente_lleva_su_cuenta(base):
    for m in (0, 6, 12):
        fp.registrar(base, fp.EXPEDIENTES, fp.ERROR, mins(m))
    fp.registrar(base, fp.EDICTOS, fp.OK, mins(12))
    assert [e[0] for e in episodios(base)] == [fp.EXPEDIENTES]


def test_el_exito_cierra_el_episodio(base):
    for m in (0, 6, 12):
        fp.registrar(base, fp.EXPEDIENTES, fp.SIN_RESPUESTA, mins(m))
    fp.registrar(base, fp.EXPEDIENTES, fp.OK, mins(50))
    assert episodios(base) == [(fp.EXPEDIENTES, fp.SIN_RESPUESTA, mins(0), mins(50))]


def test_el_aviso_sale_una_vez_por_episodio_y_el_de_vuelta_al_cerrar(base):
    for m in (0, 6, 12):
        fp.registrar(base, fp.EXPEDIENTES, fp.ERROR, mins(m))
    pendientes = fp.por_avisar(base)
    assert [(p[1], p[2]) for p in pendientes] == [("caida", fp.EXPEDIENTES)]
    fp.marcar_avisado(base, pendientes[0][0], "caida", mins(13))
    assert fp.por_avisar(base) == []                      # una sola vez mientras dura
    fp.registrar(base, fp.EXPEDIENTES, fp.OK, mins(40))
    vuelta = fp.por_avisar(base)
    assert [(p[1], p[2]) for p in vuelta] == [("vuelta", fp.EXPEDIENTES)]
    fp.marcar_avisado(base, vuelta[0][0], "vuelta", mins(41))
    assert fp.por_avisar(base) == []


def test_un_episodio_que_termino_sin_aviso_no_se_avisa_a_destiempo(base):
    for m in (0, 6, 12):
        fp.registrar(base, fp.EDICTOS, fp.ERROR, mins(m))
    fp.registrar(base, fp.EDICTOS, fp.OK, mins(20))
    fp.cerrar_sin_aviso(base, mins(21))
    assert fp.por_avisar(base) == []


def test_la_poda_borra_lo_terminado_hace_mas_de_treinta_dias(base):
    base.execute("insert into pj_episodios (fuente, tipo, inicio, fin) values "
                 "('edictos','error',%s,%s), ('edictos','error',%s,%s)",
                 (T0 - timedelta(days=40), T0 - timedelta(days=39),
                  T0 - timedelta(days=10), T0 - timedelta(days=9)))
    fp.podar(base, T0)
    assert base.execute("select count(*) from pj_episodios").fetchone()[0] == 1


def test_las_tablas_no_guardan_nada_de_nadie(base):
    columnas = {r[0] for r in base.execute(
        "select column_name from information_schema.columns "
        "where table_name in ('pj_fuentes','pj_episodios')").fetchall()}
    assert columnas == {"fuente", "fallas_seguidas", "primera_falla_at", "ultima_falla_at",
                        "ultimo_tipo", "ultimo_ok_at", "id", "tipo", "inicio", "fin",
                        "avisado_at", "vuelta_avisada_at", "ultima_prueba_at", "recordado_at"}


# --- el aviso del vigía ----------------------------------------------------------

class ApiFalsa:
    def __init__(self, falla=False):
        self.enviados, self.falla = [], falla

    def enviar(self, chat, texto):
        if self.falla:
            raise RuntimeError("sin canal")
        self.enviados.append(texto)
        return {"message_id": 1}


@pytest.fixture(autouse=False)
def canal(monkeypatch):
    monkeypatch.setenv("ALERTAS_TELEGRAM_TOKEN", "t")
    monkeypatch.setenv("ALERTAS_CHAT_ID", "1")


def test_la_pasada_avisa_la_caida_una_vez_y_la_vuelta(base, canal):
    for m in (0, 6, 12):
        fp.registrar(base, fp.EXPEDIENTES, fp.MANTENIMIENTO, mins(m))
    api = ApiFalsa()
    assert vigia.pasada_pj(base, api, mins(13)) == 0
    assert vigia.pasada_pj(base, api, mins(18)) == 0       # no se repite
    assert len(api.enviados) == 1
    assert "la consulta de expedientes" in api.enviados[0] and "mantenimiento" in api.enviados[0]
    assert "10:00" in api.enviados[0]
    fp.registrar(base, fp.EXPEDIENTES, fp.OK, mins(50))
    assert vigia.pasada_pj(base, api, mins(55)) == 0
    assert len(api.enviados) == 2 and "50 minutos" in api.enviados[1]


def test_si_el_aviso_no_sale_no_se_marca_y_se_reintenta(base, canal):
    for m in (0, 6, 12):
        fp.registrar(base, fp.EDICTOS, fp.ERROR, mins(m))
    assert vigia.pasada_pj(base, ApiFalsa(falla=True), mins(13)) == 1
    api = ApiFalsa()
    assert vigia.pasada_pj(base, api, mins(18)) == 0
    assert len(api.enviados) == 1


def test_el_mensaje_no_lleva_ninguna_iue():
    import re
    for cual in ("caida", "vuelta"):
        for fuente in fp.FUENTES:
            for tipo in fp.FALLAS:
                t = vigia.textos_pj(cual, fuente, tipo, mins(0), mins(30))
                assert not re.search(r"\d{1,4}-\d{1,6}/\d{4}", t), t


# --- quién registra --------------------------------------------------------------

def _insertos(conn):
    return [p for s, p in conn.ejecutado if "insert into pj_fuentes" in s]


def test_la_bajada_de_edictos_registra_la_fuente(monkeypatch):
    conn = dobles.ConexionFalsa()
    s = Sesion(Resp(text=MANT), pagina=PAGINA)
    c = cliente(s)
    ae.bajar_dia(conn, c, Path("/nada"), date(2099, 1, 5), date(2099, 1, 6))
    ins = _insertos(conn)
    assert ins and ins[0][0] == fp.EDICTOS and ins[0][-1] == fp.MANTENIMIENTO


def test_la_bajada_que_sale_bien_registra_ok(monkeypatch):
    conn = dobles.ConexionFalsa()
    c = cliente(Sesion(Resp(text=json.dumps({"gxProps": []}))))
    ae.bajar_dia(conn, c, Path("/nada"), date(2099, 1, 5), date(2099, 1, 6))
    assert any("ultimo_ok_at" in s for s, _ in conn.ejecutado if "pj_fuentes" in s)


def test_el_worker_registra_el_tipo_de_la_falla(monkeypatch):
    from tests.test_chequeo import EXP, HOY, RepoFalso
    from worker import chequeo
    monkeypatch.setattr(chequeo, "repo", RepoFalso())
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda *a, **k: (_ for _ in ()).throw(ce.Mantenimiento("m")))
    conn = dobles.ConexionFalsa()
    chequeo.procesar(conn, object(), EXP, HOY)
    ins = _insertos(conn)
    assert ins and ins[0][0] == fp.EXPEDIENTES and ins[0][-1] == fp.MANTENIMIENTO


def test_un_registro_que_falla_no_tumba_la_consulta():
    class Rota(dobles.ConexionFalsa):
        def execute(self, *a, **k):
            raise RuntimeError("base caída")
    fp.registrar_si_puede(Rota(), fp.EXPEDIENTES, fp.ERROR)       # no lanza

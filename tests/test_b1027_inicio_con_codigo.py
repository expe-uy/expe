"""B1027: «Seguir por Telegram» con un código de un solo uso (el responsable, 01/12/2026 19:18: «sí, con los límites: 15 min, se borra al usar,
limpieza cada hora»).

Lo que se promete, y dónde se prueba:
  - sin tocar el botón no se guarda NADA de lo buscado (la búsqueda no crea códigos);
  - con el botón, el código y el dato viven a lo sumo 75 minutos, se borran al canjear y nunca van junto a un correo, una IP o una cuenta;
  - el enlace al bot no lleva ni el nombre ni la IUE;
  - la llave `EXPE_INICIO_CON_CODIGO` está apagada por defecto: sin ella todo queda como antes.
Datos inventados enteros (R5).
"""
import logging
import pathlib
import re
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import codigos_inicio
import politicas
from telegram import adaptador
from tests.test_alta import montar  # noqa: F401  (fixture)
from tests.test_integracion import base  # noqa: F401  (fixture)
from tests.test_alta_edictos_resultado_primero import (  # noqa: F401  (fixtures)
    ENTRADA, _buscar, archivo_con, puerta)
from tests.test_alta_resultado_primero import _con_base_compartida

RAIZ = pathlib.Path(__file__).resolve().parent.parent
IUE = "1-12345/2025"
CODIGO = "A" * 43
AHORA = datetime(2099, 1, 5, 12, 0, tzinfo=politicas.TZ)


# --- la forma del código y del /start ---------------------------------------

def test_la_llave_nace_apagada():
    assert politicas.INICIO_CON_CODIGO is False
    assert politicas._inicio_con_codigo_activo({"EXPE_INICIO_CON_CODIGO": "1"}) is True
    with pytest.raises(RuntimeError):
        politicas._inicio_con_codigo_activo({"EXPE_INICIO_CON_CODIGO": "si"})


def test_el_start_con_codigo_se_reconoce_y_lo_demas_no():
    assert adaptador.codigo_del_start(f"/start c_{CODIGO}") == CODIGO
    for no in ("/start", "/start edictos", "/start c_corto", f"/start c_{CODIGO}x", f"/start c_{CODIGO} extra", f"c_{CODIGO}", None):
        assert adaptador.codigo_del_start(no) is None, no


# --- la base: canjear borra, vence, limpia y tiene techo ---------------------

@pytest.fixture
def conn(base):
    """La base de pruebas con el esquema recién armado (`schema.sql`), la misma de los demás tests de integración."""
    return base


def _cuantos(conn):
    return conn.execute("select count(*) from codigos_inicio").fetchone()[0]


def test_se_canjea_una_vez_y_la_fila_se_borra(conn):
    codigo = codigos_inicio.crear_de_expediente(conn, IUE, AHORA)
    assert codigos_inicio.canjear(conn, codigo, AHORA + timedelta(minutes=1)) == ("expediente", IUE)
    assert _cuantos(conn) == 0
    assert codigos_inicio.canjear(conn, codigo, AHORA + timedelta(minutes=2)) is None


def test_un_nombre_vuelve_como_estaba(conn):
    codigo = codigos_inicio.crear_de_nombre(conn, "Inventado Ejemplo", "Ana", AHORA)
    assert codigos_inicio.canjear(conn, codigo, AHORA) == ("edictos", {"apellidos": "Inventado Ejemplo", "nombres": "Ana"})


def test_vence_a_los_15_minutos_y_el_intento_tardio_borra_la_fila(conn):
    codigo = codigos_inicio.crear_de_expediente(conn, IUE, AHORA)
    assert codigos_inicio.canjear(conn, codigo, AHORA + timedelta(minutes=15)) is None
    assert _cuantos(conn) == 0


def test_a_los_14_minutos_todavia_vale(conn):
    codigo = codigos_inicio.crear_de_expediente(conn, IUE, AHORA)
    assert codigos_inicio.canjear(conn, codigo, AHORA + timedelta(minutes=14)) is not None


def test_la_limpieza_borra_lo_de_mas_de_15_minutos_y_deja_lo_nuevo(conn):
    codigos_inicio.crear_de_expediente(conn, IUE, AHORA)
    nuevo = codigos_inicio.crear_de_expediente(conn, IUE, AHORA + timedelta(minutes=14))
    assert _cuantos(conn) == 2
    assert codigos_inicio.borrar_vencidos(conn, AHORA + timedelta(minutes=16)) == 1
    assert codigos_inicio.canjear(conn, nuevo, AHORA + timedelta(minutes=16)) is not None


def test_el_mantenimiento_horario_la_corre():
    assert "codigos_inicio.borrar_vencidos" in (RAIZ / "mantenimiento.py").read_text(encoding="utf-8")
    timer = (RAIZ / "despliegue/systemd/expe-mantenimiento.timer").read_text(encoding="utf-8")
    assert "*-*-* *:00:00" in timer


def test_la_tabla_tiene_techo(conn, monkeypatch):
    monkeypatch.setattr(politicas, "TOPE_CODIGOS_INICIO", 2)
    assert codigos_inicio.crear_de_expediente(conn, IUE, AHORA)
    assert codigos_inicio.crear_de_expediente(conn, IUE, AHORA)
    assert codigos_inicio.crear_de_expediente(conn, IUE, AHORA) is None


def test_la_tabla_no_guarda_correo_ip_ni_cuenta(conn):
    columnas = {f[0] for f in conn.execute(
        "select column_name from information_schema.columns where table_name = 'codigos_inicio'").fetchall()}
    assert columnas == {"codigo", "tipo", "dato", "creado_at"}


# --- la web: la búsqueda no crea nada, el botón sí --------------------------

def _toca_codigos(repo):
    return [s for c in repo.conexiones for s, _ in c.ejecutado if "codigos_inicio" in s]


def test_sin_la_llave_el_resultado_lleva_el_enlace_de_siempre_y_el_post_no_existe(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    assert "start=edictos" in cuerpo and "/edictos/alta/telegram" not in cuerpo
    assert cliente.post("/edictos/alta/telegram", data={"apellidos": "Inventado", "nombres": "Ana"}).status_code == 404
    assert cliente.post("/alta/telegram", data={"iue": IUE}).status_code == 404


def test_con_la_llave_la_busqueda_por_nombre_no_guarda_nada_y_el_boton_no_lleva_el_nombre_en_ninguna_direccion(
        montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    monkeypatch.setattr(politicas, "INICIO_CON_CODIGO", True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    assert _toca_codigos(repo) == [], "buscar sin tocar el botón no guarda nada de lo buscado"
    assert 'action="/edictos/alta/telegram"' in cuerpo
    assert not [e for e in re.findall(r'href="([^"]*)"', cuerpo) if "t.me" in e]
    for e in re.findall(r'(?:href|action|src)="([^"]*)"', cuerpo):
        for dato in ("inventado", "ana", "999-99999"):
            assert dato not in e.lower(), e


def test_el_boton_deja_un_codigo_y_manda_al_bot_con_el_codigo_y_sin_el_dato(montar, monkeypatch):
    monkeypatch.setattr(politicas, "INICIO_CON_CODIGO", True)
    visto = []
    monkeypatch.setattr(codigos_inicio, "crear_de_expediente", lambda c, iue, ahora: visto.append(iue) or CODIGO)
    cliente, *_ = montar()
    r = cliente.post("/alta/telegram", data={"iue": IUE})
    assert r.status_code == 303 and visto == [IUE]
    destino = r.headers["Location"]
    assert destino.endswith(f"?start=c_{CODIGO}") and "12345" not in destino
    assert cliente.get("/alta/telegram").status_code == 405, "un GET nunca crea un código"


def test_el_boton_de_nombre_valida_el_nombre_y_manda_al_bot_sin_el_nombre(montar, monkeypatch):
    monkeypatch.setattr(politicas, "INICIO_CON_CODIGO", True)
    visto = []
    monkeypatch.setattr(codigos_inicio, "crear_de_nombre", lambda c, a, n, ahora: visto.append((a, n)) or CODIGO)
    cliente, *_ = montar()
    r = cliente.post("/edictos/alta/telegram", data={"apellidos": "  Inventado   Ejemplo ", "nombres": "Ana"})
    assert r.status_code == 303 and visto == [("Inventado Ejemplo", "Ana")]
    assert "nventado" not in r.headers["Location"] and "Ana" not in r.headers["Location"]
    assert cliente.get("/edictos/alta/telegram").status_code == 405


def test_sin_un_dato_valido_o_si_la_base_falla_el_boton_lleva_al_enlace_comun(montar, monkeypatch):
    monkeypatch.setattr(politicas, "INICIO_CON_CODIGO", True)
    cliente, *_ = montar()
    assert cliente.post("/alta/telegram", data={"iue": "no es un número"}).headers["Location"].endswith("?start=expediente")
    assert cliente.post("/edictos/alta/telegram", data={"apellidos": "", "nombres": ""}).headers["Location"].endswith("?start=edictos")

    def falla(*a, **k):
        raise RuntimeError("base caída")
    monkeypatch.setattr(codigos_inicio, "crear_de_expediente", falla)
    assert cliente.post("/alta/telegram", data={"iue": IUE}).headers["Location"].endswith("?start=expediente")


def test_el_codigo_y_el_nombre_no_van_a_ningun_log(montar, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(politicas, "INICIO_CON_CODIGO", True)
    monkeypatch.setattr(codigos_inicio, "crear_de_nombre", lambda c, a, n, ahora: CODIGO)
    cliente, *_ = montar()
    cliente.post("/edictos/alta/telegram", data={"apellidos": "Inventado Ejemplo", "nombres": "Ana"})
    registro = caplog.text.lower()
    for secreto in (CODIGO.lower(), "inventado"):
        assert secreto not in registro


# --- el bot: un código que no vale cae en el /start común; uno que vale sigue la máquina de /edictos -------------------------------

def test_un_codigo_que_no_vale_no_devuelve_nada_y_no_dice_cual_fue_el_motivo(conn):
    assert adaptador._canjear_codigo(conn, f"/start c_{CODIGO}") is None
    assert adaptador._canjear_codigo(conn, "/start") is None


def test_un_codigo_de_nombre_deja_la_conversacion_en_el_alias_sin_repetir_las_preguntas_del_nombre(conn, monkeypatch):
    from bot import repositorio as bot_repo
    from bot import sesion
    from telegram import repositorio as tg_repo
    import textos
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    usuario_id = tg_repo.crear_usuario_con_chat(conn, 900001, "start")
    respuesta = sesion.edictos_con_nombre(conn, bot_repo, usuario_id, "Inventado Ejemplo", "Ana")
    assert respuesta == textos.EDICTOS_PREGUNTA_ALIAS
    estado = bot_repo.estado(conn, usuario_id)
    assert estado["eligiendo"] == sesion.EDICTOS_ALIAS
    assert "Inventado Ejemplo" in estado["eligiendo_arg"]


def test_con_edictos_apagado_el_codigo_de_nombre_no_activa_nada(conn, monkeypatch):
    from bot import repositorio as bot_repo
    from bot import sesion
    from telegram import repositorio as tg_repo
    import textos
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    usuario_id = tg_repo.crear_usuario_con_chat(conn, 900002, "start")
    assert sesion.edictos_con_nombre(conn, bot_repo, usuario_id, "Inventado Ejemplo", "Ana") == textos.BOT_NO_ENTENDI

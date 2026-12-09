"""B576 (29/10/2026, decisión del responsable: «activemos resultado primero, yo tomo la decisión»): `ALTA_RESULTADO_PRIMERO` VALE TRUE EN PRODUCCIÓN.

Estos tests NO usan la llave apagada ni prendida a mano: ponen en el módulo EL VALOR QUE DA PRODUCCIÓN (`politicas._alta_resultado_primero({})`, sin ninguna variable de prueba)
y las dos puertas del alta (`ALTA_WEB_ACTIVA`, `BOT_PUBLICO`) como estén en producción hoy: apagadas. Datos inventados (R5)."""
import re

import pytest

import politicas
import textos
from tests.test_alta import montar, IUE  # noqa: F401  (fixture)
from tests.test_alta_resultado_primero import _con_base_compartida, _plano
from tests.test_alta_edictos_resultado_primero import (  # noqa: F401  (fixtures)
    APELLIDOS, ENTRADA, NOMBRES, _buscar, archivo_con,
)


def _produccion(monkeypatch, web=False, bot=False):
    """Las llaves como las deja el código en producción, más lo que cada test prenda."""
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", politicas._alta_resultado_primero({}))
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", web)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_IP_DIA", 1000)


# --- (1) LA LLAVE -------------------------------------------------------------------------------------

def test_en_produccion_la_llave_vale_true_y_es_un_valor_del_codigo():
    assert politicas.ALTA_RESULTADO_PRIMERO_EN_PRODUCCION is True
    assert politicas._alta_resultado_primero({}) is True


def test_para_apagarla_se_cambia_la_constante_y_no_el_entorno(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO_EN_PRODUCCION", False)
    assert politicas._alta_resultado_primero({}) is False


def test_la_puerta_de_prueba_sigue_validando_la_base_y_el_valor():
    with pytest.raises(RuntimeError):
        politicas._alta_resultado_primero({"ALTA_RESULTADO_PRIMERO_PRUEBA": "1", "DATABASE_URL": "postgresql://x/expe"})
    with pytest.raises(RuntimeError):
        politicas._alta_resultado_primero({"ALTA_RESULTADO_PRIMERO_PRUEBA": "si"})
    assert politicas._alta_resultado_primero({"ALTA_RESULTADO_PRIMERO_PRUEBA": "1", "DATABASE_URL": "postgresql://x/expe_prueba"}) is True


# --- (2) LOS DOS POST, CON LAS DOS PUERTAS APAGADAS ----------------------------------------------------

def test_con_las_dos_puertas_apagadas_el_post_de_expedientes_da_200_con_resultado(montar, monkeypatch):
    _produccion(monkeypatch)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    r = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"})
    assert r.status_code == 200
    assert "encontramos" in _plano(r.get_data(as_text=True))


def test_con_las_dos_puertas_apagadas_el_post_de_edictos_da_200_con_resultado(montar, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    _produccion(monkeypatch)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    r = cliente.post("/edictos/alta/buscar", data=_buscar())
    assert r.status_code == 200
    assert "encontramos al menos un edicto" in _plano(r.get_data(as_text=True))


def test_con_las_dos_puertas_apagadas_la_pagina_que_ofrece_el_formulario_sigue_redirigiendo(montar, monkeypatch):
    """Las puertas abren el 7/11 (B579): hasta entonces nadie llega a estas búsquedas desde la portada ni desde una dirección conocida."""
    _produccion(monkeypatch)
    cliente, *_ = montar()
    assert cliente.get("/alta").status_code == 303
    assert cliente.get("/edictos/alta").status_code == 303


def test_sin_edictos_prendido_la_busqueda_de_edictos_no_existe(montar, monkeypatch):
    _produccion(monkeypatch)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    cliente, *_ = montar()
    assert cliente.post("/edictos/alta/buscar", data=_buscar()).status_code == 404


# --- (3) EL PASO SIGUIENTE ------------------------------------------------------------------------------

def _enlaces(cuerpo):
    return re.findall(r'(?:href|action|src)="([^"]*)"', cuerpo)


def test_expediente_con_el_bot_y_el_correo_ofrece_los_dos_y_el_enlace_al_bot_no_lleva_el_numero(montar, monkeypatch):
    _produccion(monkeypatch, web=True, bot=True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"}).get_data(as_text=True)
    enlaces = _enlaces(cuerpo)
    bot = [e for e in enlaces if "t.me" in e]
    assert bot and all("start=expediente" in e for e in bot), enlaces
    assert not [e for e in enlaces if IUE in e or IUE.replace("/", "%2F") in e], "el número no va en ninguna dirección"
    plano = _plano(cuerpo)
    assert "se abre telegram. tocá iniciar (abajo de todo, o start si tu telegram está en inglés) y seguimos ahí." in plano   # B653 rehecha: una sola línea de ayuda
    assert 'action="/alta"' in cuerpo


def test_expediente_solo_con_el_bot_no_pide_el_correo(montar, monkeypatch):
    _produccion(monkeypatch, web=False, bot=True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"}).get_data(as_text=True)
    assert 'name="email"' not in cuerpo and "t.me" in cuerpo


def test_expediente_con_las_dos_puertas_apagadas_conserva_el_correo_de_siempre(montar, monkeypatch):
    _produccion(monkeypatch)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"}).get_data(as_text=True)
    assert 'name="email"' in cuerpo and "t.me" not in cuerpo


def test_edictos_con_las_dos_puertas_apagadas_no_ofrece_un_paso_que_no_puede_cumplir(montar, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    _produccion(monkeypatch)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    main = re.search(r"<main.*?</main>", cuerpo, re.S).group(0)
    assert 'name="email"' not in main and "t.me" not in main and "¿te avisamos" not in _plano(main) and "¿te mandamos" not in _plano(main)


def test_edictos_con_el_bot_y_el_correo_ofrece_los_dos_sin_el_nombre_en_ninguna_direccion(montar, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    _produccion(monkeypatch, web=True, bot=True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    enlaces = _enlaces(cuerpo)
    bot = [e for e in enlaces if "t.me" in e]
    assert bot and all("start=edictos" in e for e in bot), enlaces
    for e in enlaces:
        for dato in (APELLIDOS.split()[0].lower(), NOMBRES.lower(), "999-99999"):
            assert dato not in e.lower(), f"{dato!r} en {e}"
    assert 'action="/edictos/alta"' in cuerpo


def test_edictos_solo_con_el_bot_funciona_y_ofrece_solo_telegram(montar, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    _produccion(monkeypatch, web=False, bot=True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    r = cliente.post("/edictos/alta/buscar", data=_buscar())
    assert r.status_code == 200
    cuerpo = r.get_data(as_text=True)
    assert "t.me" in cuerpo and 'name="email"' not in cuerpo


# --- LO QUE EL documento del despliegue DEL SEXTO DESPLIEGUE LE PIDE AL RESPONSABLE MEDIR EN PRODUCCIÓN -------------------------------

def test_un_post_vacio_da_400_en_las_dos_busquedas_con_las_llaves_de_produccion(montar, monkeypatch):
    """Con la llave prendida y las dos puertas cerradas, un POST sin datos NO es 404 (la ruta existe) sino 400 (rechaza el pedido vacío). Es la prueba
    que el documento del despliegue de este despliegue hace con `curl -X POST`: si diera 404, la llave no quedó prendida."""
    _produccion(monkeypatch)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert cliente.post("/alta/buscar").status_code == 400
    assert cliente.post("/edictos/alta/buscar").status_code == 400


def test_con_la_llave_apagada_el_mismo_post_vacio_da_404(montar, monkeypatch):
    _produccion(monkeypatch)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)
    cliente, *_ = montar()
    assert cliente.post("/alta/buscar").status_code == 404
    assert cliente.post("/edictos/alta/buscar").status_code == 404

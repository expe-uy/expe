"""El resultado pregunta por dónde: «Por Telegram» abre Telegram directo y «Por correo» abre el formulario, sin textos entre los dos.
Vale para `/alta`, `/alta/buscar` y el resultado de `/edictos`. Datos inventados enteros (R5). Textos escritos acá (14.3)."""
import pathlib
import re
import sys
import threading

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import _base_css
import politicas
from tests.test_alta import montar  # noqa: F401 (fixture)
from tests.test_alta_edictos_resultado_primero import (  # noqa: F401 (fixtures)
    ENTRADA, _buscar, archivo_con, puerta)
from tests.test_alta_resultado_primero import BUSCAR, _con_base_compartida

RAIZ = pathlib.Path(__file__).resolve().parent.parent
AYUDA = "Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y seguimos ahí."
PREGUNTA = {"alta": "¿Por dónde querés ver el detalle y recibir los avisos?", "edictos": "¿Por dónde querés ver el detalle?"}
GUARDA = "Si seguís por Telegram, guardamos unos minutos lo que buscaste."
# «alta-paso-1» (GET /alta) ya no pregunta el canal: va directo el número; la elección es en el resultado.
PAGINAS = [("alta", "expediente"), ("edictos", "edictos")]


@pytest.fixture
def pagina(montar, puerta, archivo_con, monkeypatch):
    def pedir(cual, con_codigo=False, correo=True):
        archivo_con(ENTRADA)
        for llave, valor in (("BOT_PUBLICO", True), ("ALTA_WEB_ACTIVA", correo), ("ALTA_RESULTADO_PRIMERO", True),
                             ("INICIO_CON_CODIGO", con_codigo)):
            monkeypatch.setattr(politicas, llave, valor)
        cliente, repo, *_ = montar()
        _con_base_compartida(repo, monkeypatch)
        if cual == "edictos":
            r = cliente.post("/edictos/alta/buscar", data=_buscar())
        elif cual == "alta":
            r = cliente.post("/alta/buscar", data=BUSCAR)
        else:
            r = cliente.get("/alta")
        assert r.status_code == 200
        return r.get_data(as_text=True)
    return pedir


@pytest.mark.parametrize("cual,inicio", PAGINAS)
def test_por_telegram_es_un_enlace_directo_al_bot_y_el_correo_un_boton_que_abre_el_formulario(pagina, cual, inicio):
    html = pagina(cual)
    assert PREGUNTA[cual] in html[:html.index("medio-telegram")], "la pregunta va arriba de los dos botones"
    assert re.search(rf'<a class="boton boton-accion medio-telegram" href="https://t\.me/ExpeUYbot\?start={inicio}"[^>]*>'
                     r'<svg.*?</svg>Por Telegram</a>', html, re.S)
    assert re.search(r'<button type="button" class="boton secundario boton-accion medio-correo-boton" '
                     r'aria-controls="formulario-correo" aria-expanded="false"><svg.*?</svg>Por correo</button>', html, re.S)
    assert '<div id="formulario-correo" class="formulario-correo" hidden>' in html
    assert "dejá tu correo" not in html, "el correo se pide recién al elegirlo"


@pytest.mark.parametrize("cual,_inicio", PAGINAS)
def test_con_los_dos_medios_no_hay_textos_debajo_de_los_botones(pagina, cual, _inicio):
    html = pagina(cual)
    for fuera in (AYUDA, GUARDA, "Abrir Telegram"):
        assert fuera not in html
    parte = html[html.index("medio-telegram"):html.index('id="formulario-correo"')]
    assert '<p class="ayuda">' not in parte and '<p class="tenue">' not in parte


@pytest.mark.parametrize("cual,accion", [("alta", "/alta/telegram"), ("edictos", "/edictos/alta/telegram")])
def test_con_el_inicio_con_codigo_por_telegram_es_el_unico_boton_que_envia(pagina, cual, accion):
    html = pagina(cual, con_codigo=True)
    assert html.count(f'action="{accion}"') == 1
    assert re.search(r'<button type="submit" class="boton boton-accion medio-telegram"><svg.*?</svg>Por Telegram</button>', html, re.S)


@pytest.mark.parametrize("cual", ["alta", "edictos"])
def test_con_solo_telegram_se_dice_antes_del_boton_que_se_guarda(pagina, cual):
    html = pagina(cual, correo=False)
    assert "seguí por Telegram." in html and "dejá tu correo" not in html
    assert html.count(GUARDA) == 1 and html.index(GUARDA) < html.index("medio-telegram")


def test_el_primer_paso_no_lo_dice_porque_todavia_no_se_busco_nada(pagina):
    assert GUARDA not in pagina("alta-paso-1")


def test_sin_el_script_queda_el_formulario_y_no_el_boton_del_correo():
    css = _base_css.leer(RAIZ / "web" / "plantillas" / "base.html")
    assert ".pantalla-paso .medios:not(.con-medios-js) .medio-correo-boton { display: none; }" in css
    assert ".pantalla-paso .medios:not(.con-medios-js) .formulario-correo[hidden] { display: block; }" in css


@pytest.mark.parametrize("con_js", [True, False])
def test_en_un_navegador_el_correo_abre_el_formulario_y_telegram_sigue_siendo_un_enlace(monkeypatch, con_js):
    """A 412 px, con el script. Sin Playwright o sin Chromium se salta con su motivo."""
    sync_api = pytest.importorskip("playwright.sync_api", reason="B1121: playwright solo está en la Mac")
    from werkzeug.serving import make_server

    from scripts import axe_paginas
    for llave in ("ALTA_WEB_ACTIVA", "BOT_PUBLICO"):
        monkeypatch.setattr(politicas, llave, True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)  # Con «resultado primero» /alta ya no pregunta el canal
    srv = make_server("127.0.0.1", 0, axe_paginas._montar_alta(monkeypatch), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_api.sync_playwright() as pw:
            try:
                nav = pw.chromium.launch()
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"B1121: no hay Chromium instalado: {type(e).__name__}")
            p = nav.new_context(viewport={"width": 412, "height": 780}, java_script_enabled=con_js).new_page()
            p.goto(f"http://127.0.0.1:{srv.server_port}/alta")
            telegram, correo, campo = p.locator(".medio-telegram"), p.locator(".medio-correo-boton"), p.locator("#iue")
            assert telegram.is_visible() and telegram.get_attribute("href").startswith("https://t.me/")
            if not con_js:
                assert campo.is_visible() and not correo.is_visible()
            else:
                assert not campo.is_visible() and correo.get_attribute("aria-expanded") == "false"
                correo.click()
                assert campo.is_visible() and correo.get_attribute("aria-expanded") == "true"
                correo.click()
                assert not campo.is_visible()
            nav.close()
    finally:
        srv.shutdown()

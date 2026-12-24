"""B1121 (la prueba en el teléfono, 04/12/2026, y su ampliación de las 03:05): «Por Telegram / Por correo» es una elección
entre dos. Nada viene elegido, el elegido se marca con algo más que el color y recién ahí sale lo suyo; con Telegram,
«Abrir Telegram». Vale para `/alta`, `/alta/buscar` y el resultado de `/edictos`. Datos inventados enteros (R5). Textos
escritos acá (14.3)."""
import pathlib
import re
import sys
import threading

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import _base_css
import politicas
from tests.test_alta import montar  # noqa: F401  (fixture)
from tests.test_alta_edictos_resultado_primero import (  # noqa: F401  (fixtures)
    ENTRADA, _buscar, archivo_con, puerta)
from tests.test_alta_resultado_primero import BUSCAR, _con_base_compartida

RAIZ = pathlib.Path(__file__).resolve().parent.parent
AYUDA = "Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y seguimos ahí."
PREGUNTA = "¿Por dónde querés que te avisemos?"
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


def _paso(html):
    """El contenido del paso de Telegram."""
    m = re.search(r'<div id="paso-telegram" class="paso-telegram" hidden>(.*?)<div id="formulario-correo"', html, re.S)
    assert m, "el paso de Telegram va antes del formulario del correo, y escondido hasta elegir"
    return m.group(1)


@pytest.mark.parametrize("cual,_inicio", PAGINAS)
def test_llega_con_la_pregunta_y_sin_nada_elegido(pagina, cual, _inicio):
    html = pagina(cual)
    assert PREGUNTA in html[:html.index("medio-telegram-boton")], "la pregunta va arriba de los dos botones"
    assert html.count('aria-pressed="false"') == 2 and 'aria-pressed="true"' not in html
    assert html.count('<span class="elegido-marca" aria-hidden="true">✓</span>') == 2
    assert '<div id="formulario-correo" class="formulario-correo" hidden>' in html
    _paso(html)
    assert "Con correo," not in html


@pytest.mark.parametrize("cual,inicio", PAGINAS)
def test_abrir_telegram_es_un_enlace_al_bot_con_su_start_y_arriba_de_la_ayuda(pagina, cual, inicio):
    contenido = _paso(pagina(cual))
    assert re.search(rf'<a class="boton boton-accion abrir-telegram" href="https://t\.me/ExpeUYbot\?start={inicio}"[^>]*>'
                     r'<svg.*?</svg>Abrir Telegram</a>', contenido, re.S)
    assert contenido.index("Abrir Telegram") < contenido.index(AYUDA)
    assert not re.search(r"<[^>]*\shidden[\s>=]", contenido), "nada adentro del paso va escondido"
    assert "correo" not in contenido.lower()


@pytest.mark.parametrize("cual,accion", [("alta", "/alta/telegram"), ("edictos", "/edictos/alta/telegram")])
def test_con_el_inicio_con_codigo_abrir_telegram_es_el_unico_boton_que_envia(pagina, cual, accion):
    html = pagina(cual, con_codigo=True)
    contenido = _paso(html)
    assert f'action="{accion}"' in contenido and html.count(f'action="{accion}"') == 1
    assert re.search(r'<button type="submit" class="boton boton-accion abrir-telegram"><svg.*?</svg>Abrir Telegram</button>', contenido, re.S)


GUARDA = "Si seguís por Telegram, guardamos unos minutos lo que buscaste."
RESULTADOS = ["alta", "edictos"]


@pytest.mark.parametrize("cual", RESULTADOS)
def test_con_telegram_elegido_se_dice_que_se_guarda_antes_de_abrirlo(pagina, cual):
    html = pagina(cual)
    contenido = _paso(html)
    assert html.count(GUARDA) == 1
    assert contenido.index(GUARDA) < contenido.index("Abrir Telegram")


@pytest.mark.parametrize("cual", RESULTADOS)
def test_con_el_correo_elegido_nada_habla_de_telegram(pagina, cual):
    """B1126. Lo que queda a la vista: todo menos el paso de Telegram (escondido) y el botón que lo elige."""
    pantalla = re.search(r"<main\b.*?</main>", pagina(cual), re.S).group(0)
    pantalla, pasos = re.subn(r'<div id="paso-telegram".*?(?=<div id="formulario-correo")', "", pantalla, flags=re.S)
    pantalla, botones = re.subn(r'<button type="button"[^>]*medio-telegram-boton.*?</button>', "", pantalla, flags=re.S)
    assert (pasos, botones) == (1, 1)
    visible = re.sub(r"<!--.*?-->|<script\b.*?</script>|<[^>]+>", " ", pantalla, flags=re.S)
    assert "Telegram" not in visible


@pytest.mark.parametrize("cual", RESULTADOS)
def test_con_solo_telegram_tambien_se_dice_antes_del_boton(pagina, cual):
    html = pagina(cual, correo=False)
    assert html.count(GUARDA) == 1 and html.index(GUARDA) < html.index("medio-telegram")


def test_el_primer_paso_no_lo_dice_porque_todavia_no_se_busco_nada(pagina):
    assert GUARDA not in pagina("alta-paso-1")


def test_el_tilde_se_ve_solo_en_el_elegido_y_sin_el_script_quedan_las_dos_opciones():
    css = _base_css.leer(RAIZ / "web" / "plantillas" / "base.html")
    assert ".pantalla-paso .elegido-marca { display: none; }" in css
    assert '.pantalla-paso [aria-pressed="true"] .elegido-marca { display: inline; }' in css
    assert ".pantalla-paso .medios:not(.con-medios-js) .medio-telegram-boton { display: none; }" in css
    assert ".pantalla-paso .medios:not(.con-medios-js) .medio-correo-boton { display: none; }" in css
    assert ".pantalla-paso .medios:not(.con-medios-js) .paso-telegram[hidden] { display: block; }" in css
    assert ".pantalla-paso .medios:not(.con-medios-js) .formulario-correo[hidden] { display: block; }" in css


@pytest.mark.parametrize("con_js", [True, False])
def test_en_un_navegador_al_elegir_sale_lo_del_elegido_y_nada_mas(monkeypatch, con_js):
    """A 412 px, con el script de verdad. Sin Playwright o sin Chromium se salta con su motivo."""
    sync_api = pytest.importorskip("playwright.sync_api", reason="B1121: playwright solo está en la Mac")
    from werkzeug.serving import make_server

    from scripts import axe_paginas
    for llave in ("ALTA_WEB_ACTIVA", "BOT_PUBLICO"):
        monkeypatch.setattr(politicas, llave, True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)  # con «resultado primero» /alta ya no pregunta el canal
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
            abrir, campo = p.get_by_role("link", name="Abrir Telegram"), p.locator("#iue")
            por_telegram, por_correo = p.locator(".medio-telegram-boton"), p.locator(".medio-correo-boton")
            if not con_js:
                assert abrir.is_visible() and campo.is_visible()
                assert not por_telegram.is_visible() and not por_correo.is_visible()
            else:
                assert not abrir.is_visible() and not campo.is_visible()
                for boton, otro, se_ve, no_se_ve in ((por_telegram, por_correo, abrir, campo),
                                                     (por_correo, por_telegram, campo, abrir),
                                                     (por_telegram, por_correo, abrir, campo)):
                    boton.click()
                    assert se_ve.is_visible() and not no_se_ve.is_visible()
                    assert boton.get_attribute("aria-pressed") == "true" and otro.get_attribute("aria-pressed") == "false"
                    assert boton.locator(".elegido-marca").is_visible() and not otro.locator(".elegido-marca").is_visible()
                por_telegram.click()
                assert abrir.is_visible(), "tocar el elegido otra vez lo deja elegido"
            nav.close()
    finally:
        srv.shutdown()

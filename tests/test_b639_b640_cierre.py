"""B639 y B640 (el responsable, 02/11/2026): la línea de las fuentes del edicto, alineada a la izquierda y como texto de apoyo, y el cierre de las páginas con enlace:
la línea del abogado como NOTA con fondo y UN SOLO pie con una sola raya.

HERRAMIENTA DE TALLER (Playwright y Chromium, solo en la Mac): sin ellos se SALTA con su motivo."""
import threading

import pytest

pytest.importorskip("playwright", reason="B639/B640: playwright solo está en la Mac (requirements-dev.txt)")

import textos  # noqa: E402


def _sin_chromium():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B639/B640: no hay Chromium instalado: {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")


def _abrir(nombre_escenario, ancho=390, tema="light"):
    from _pytest.monkeypatch import MonkeyPatch
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    import politicas
    from scripts import axe_paginas

    mp = MonkeyPatch()
    for k in ("ALTA_WEB_ACTIVA", "EDICTOS_ACTIVO", "BOT_PUBLICO"):
        mp.setattr(politicas, k, True)
    nombre, ruta, preparar = next(e for e in axe_paginas.escenarios() if e[0] == nombre_escenario)
    app = preparar(mp)
    app.config["TESTING"] = True
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pw = sync_playwright().start()
    nav = pw.chromium.launch()
    ctx = nav.new_context(viewport={"width": ancho, "height": 900}, color_scheme=tema)
    pag = ctx.new_page()
    pag.goto(f"http://127.0.0.1:{srv.server_port}{ruta}")
    return pag, lambda: (nav.close(), pw.stop(), srv.shutdown(), mp.undo())


PAGINAS = ["el expediente", "lista de resoluciones", "un decreto", "edicto que nombra un expediente que la persona no sigue"]


@pytest.mark.parametrize("escenario", PAGINAS)
def test_B640_la_linea_del_abogado_es_una_nota_sin_caja_con_su_raya_y_hay_un_solo_pie(escenario):
    """B640 (02/11/2026) la hizo una nota con fondo y sin raya. LA REGLA CAMBIÓ el 29/11/2026 (B975: B973, E5, con el
    «todo con tus sugerencias»): abajo había cinco bloques del mismo peso, y la nota pasa a ser texto sin caja
    —sin fondo ni radio— con una raya arriba que la separa de lo de arriba. Sigue habiendo un solo pie, con su raya."""
    pag, cerrar = _abrir(escenario)
    try:
        nota = pag.locator(".nota-abogado")
        assert nota.count() == 1
        estilo = nota.evaluate("e => { const c = getComputedStyle(e); return [c.backgroundColor, c.borderTopWidth, c.borderTopLeftRadius]; }")
        assert estilo[0] in ("rgba(0, 0, 0, 0)", "transparent"), "la nota no lleva fondo"
        assert estilo[1] == "1px", "la nota lleva una raya arriba"
        assert estilo[2] == "0px", "sin radio: no es una caja"
        assert " ".join(textos.PIE_PAGINA.split()) in " ".join(nota.inner_text().split())
        rayas = pag.evaluate("() => [...document.querySelectorAll('.nota-abogado, .pie-sitio, .pie')].filter(e => parseFloat(getComputedStyle(e).borderTopWidth) > 0).map(e => e.className)")
        assert rayas == ["nota-abogado", "pie-sitio"], rayas
        assert pag.evaluate("() => !document.querySelector('.pie')"), "ya no hay un `.pie` aparte"
    finally:
        cerrar()


def test_B640_el_pie_dice_expe_y_debajo_la_hora_pegada_alineados_a_la_izquierda():
    pag, cerrar = _abrir("el expediente")
    try:
        texto = pag.locator(".pie-sitio__texto").bounding_box()
        hora = pag.locator(".pie-sitio .generada").bounding_box()
        assert texto["y"] < hora["y"], "primero el texto de expe y debajo la hora"
        assert abs(texto["x"] - hora["x"]) <= 1, "los dos alineados a la izquierda"
        assert hora["y"] - (texto["y"] + texto["height"]) <= 12, "pegada debajo"
        assert pag.locator(".pie-sitio .generada").inner_text().startswith("Abriste esta página el ")
        assert pag.locator(".pie-sitio").evaluate("e => getComputedStyle(e).textAlign") in ("left", "start")
    finally:
        cerrar()


@pytest.mark.parametrize("tema", ["light", "dark"])
def test_B639_la_linea_de_las_fuentes_va_a_la_izquierda_con_el_tamano_y_el_color_del_texto_de_apoyo(tema):
    pag, cerrar = _abrir("edicto que nombra un expediente que la persona no sigue", tema=tema)
    try:
        fuentes = pag.locator("p.fuentes").first
        assert fuentes.evaluate("e => getComputedStyle(e).textAlign") in ("left", "start")
        apoyo = pag.locator(".tenue").first.evaluate("e => [getComputedStyle(e).fontSize, getComputedStyle(e).color]")
        propio = fuentes.evaluate("e => [getComputedStyle(e).fontSize, getComputedStyle(e).color]")
        assert propio == apoyo, "mismo tamaño y color que los textos de apoyo"
        assert " ".join(fuentes.inner_text().split()).startswith("También podés verlo en el Poder Judicial: en Edictos, buscando el número ")
    finally:
        cerrar()

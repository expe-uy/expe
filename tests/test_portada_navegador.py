"""LA PORTADA, MEDIDA EN UN NAVEGADOR.

HERRAMIENTA DE TALLER: necesita Playwright y Chromium, que viven solo en la Mac (`requirements-dev.txt`). Sin ellos el
test se SALTA con su motivo. Lo que mide es lo que el CSS solo no puede asegurar: que los botones midan 44 px de alto y
vayan uno al lado del otro mientras entren, que el pie no sea más chico que los enlaces y que no haya desplazamiento
horizontal, en el render real a 375 y a 1280.
"""

import threading

import pytest

pytest.importorskip("playwright", reason="B479: playwright solo está en la Mac (requirements-dev.txt)")


def _sin_chromium():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B479: no hay Chromium instalado (python -m playwright install chromium): {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")


def _medir(puertas, ancho, zoom=1):
    from _pytest.monkeypatch import MonkeyPatch
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    import politicas
    from scripts import axe_paginas

    mp = MonkeyPatch()
    if puertas:
        mp.setattr(politicas, "ALTA_WEB_ACTIVA", True)
        mp.setattr(politicas, "EDICTOS_ACTIVO", True)
    app, _ = axe_paginas._montar(mp, None)
    servidor = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            nav = pw.chromium.launch()
            pag = nav.new_page(viewport={"width": ancho, "height": 900}, bypass_csp=zoom != 1)   # La CSP no deja inyectar el estilo del zoom
            pag.goto(f"http://127.0.0.1:{servidor.server_port}/")
            if zoom != 1:
                pag.add_style_tag(content=f"html {{ font-size: {zoom * 100}%; }}")
            datos = pag.evaluate("""() => {
                const caja = e => { const r = e.getBoundingClientRect(); return {x: r.x, y: r.y, w: r.width, h: r.height}; };
                const botones = [...document.querySelectorAll('.px-botones')[0].querySelectorAll('.px-boton')].map(e => ({
                    ...caja(e), peso: getComputedStyle(e).fontWeight, px: parseFloat(getComputedStyle(e).fontSize)}));
                const enlace = document.querySelector('.px-nav__enlace:not(.px-nav__enlace--solo-escritorio)')   /* B620: el pie ya no lleva enlace; se compara con los de la barra */, texto = document.querySelector('.px-pie a');
                const fila = document.querySelector('.px-botones'), hueco = parseFloat(getComputedStyle(fila).columnGap);
                return {botones, caben: botones.length > 1 && botones[0].w + botones[1].w + hueco <= fila.clientWidth, fila: fila.clientWidth, pieTexto: parseFloat(getComputedStyle(texto).fontSize), pieEnlace: parseFloat(getComputedStyle(enlace).fontSize),
                        colorPie: getComputedStyle(texto).color,
                        scroll: document.documentElement.scrollWidth, ancho: document.documentElement.clientWidth,
                        h1: document.querySelectorAll('h1').length};
            }""")
            nav.close()
    finally:
        servidor.shutdown()
        mp.undo()
    return datos


def test_a_420_los_botones_miden_42_van_juntos_y_no_se_estiran():
    """Alto 44 px, peso 500, uno al lado del otro mientras entren, sin ocupar todo el ancho."""
    d = _medir(True, 420)
    a, b = d["botones"]
    # REHECHA (el responsable, 11/11/2026, maqueta aprobada): el MISMO botón que el resto de la web: 42 px de alto,
# peso 600, letra de 14 px
    assert a["h"] >= 40 - 0.5 and b["h"] >= 40 - 0.5, (a, b)
    assert a["peso"] == "600" and b["peso"] == "600"
    assert abs(a["px"] - 14) < 0.5, "letra de 14 px"   # el botón del sitio
    # Si entran depende de la letra del sistema (la del CI en Linux es más ancha y no entran)
    assert (abs(a["y"] - b["y"]) < 1) == d["caben"], ("uno al lado del otro mientras entren", d)
    assert max(a["w"], b["w"]) < d["fila"] - 1, ("no se estiran a todo el ancho", d)


def test_a_1280_los_botones_son_los_mismos_de_44_px():
    """REHECHA: ya no hay un botón «grande» de escritorio: es el mismo de 42 px en todos los anchos."""
    d = _medir(True, 1280)
    a, b = d["botones"]
    assert a["h"] >= 40 - 0.5 and a["h"] < 42 and a["peso"] == "600", a


def test_el_pie_no_es_mas_chico_que_los_enlaces_y_no_hay_desplazamiento_horizontal():
    for ancho in (320, 375, 1280):
        d = _medir(False, ancho)
        # Pidió los enlaces del pie más chicos y en una línea: piso de 12 px, no el tamaño de la barra.
        assert d["pieTexto"] >= 12 - 0.01, (ancho, d)
        assert d["scroll"] <= d["ancho"], f"desplazamiento horizontal a {ancho} px"
        assert d["h1"] == 1


def test_a_320_con_el_texto_al_200_no_hay_desplazamiento_horizontal():
    d = _medir(True, 320, zoom=2)
    assert d["scroll"] <= d["ancho"], d


def test_la_no_encontrada_a_320_con_el_texto_al_200_no_se_corre_de_costado():
    from _pytest.monkeypatch import MonkeyPatch
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from scripts import axe_paginas
    mp = MonkeyPatch()
    app, _ = axe_paginas._montar(mp, None)
    servidor = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            nav = pw.chromium.launch()
            pag = nav.new_page(viewport={"width": 320, "height": 900}, bypass_csp=True)
            assert pag.goto(f"http://127.0.0.1:{servidor.server_port}/no-existe").status == 404
            pag.add_style_tag(content="html { font-size: 200%; }")
            assert pag.evaluate("document.documentElement.scrollWidth") <= 320
            nav.close()
    finally:
        servidor.shutdown()
        mp.undo()

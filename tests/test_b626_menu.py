"""B626 (el responsable, 01/11/2026): el menú ☰ de la barra en el celular, y el orden de los enlaces.

HERRAMIENTA DE TALLER (Playwright y Chromium, solo en la Mac): sin ellos se SALTA con su motivo. El orden se prueba sobre el HTML servido (no sobre la plantilla)."""
import threading

import pytest

pytest.importorskip("playwright", reason="B626: playwright solo está en la Mac (requirements-dev.txt)")

import textos  # noqa: E402


def _sin_chromium():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B626: no hay Chromium instalado: {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")

# B936 suma «Seguir un expediente» primero, con el alta abierta (como la sirven estos escenarios).
ENLACES = ["Seguir un expediente", "Preguntas frecuentes", "Sobre expe", "Contacto", "Entrar"]   # B1346; «Entrar», 19/12/2026


def _servir(ruta):
    from _pytest.monkeypatch import MonkeyPatch
    from werkzeug.serving import make_server

    from scripts import axe_paginas

    mp = MonkeyPatch()
    nombre, _, preparar = next(e for e in axe_paginas.escenarios() if e[1] == ruta)
    app = preparar(mp)
    app.config["TESTING"] = True
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}{ruta}", srv, mp


def _abrir(ruta, ancho, js=True, inyectar=False):
    """`inyectar`: el test agrega un estilo, que la CSP de la página no deja (B1049); solo ese navegador la saltea."""
    from playwright.sync_api import sync_playwright
    url, srv, mp = _servir(ruta)
    pw = sync_playwright().start()
    nav = pw.chromium.launch()
    ctx = nav.new_context(viewport={"width": ancho, "height": 844}, java_script_enabled=js, bypass_csp=inyectar)
    pag = ctx.new_page()
    pag.goto(url)
    return pag, lambda: (nav.close(), pw.stop(), srv.shutdown(), mp.undo())


TEXTOS_ENLACES = "() => [...document.querySelectorAll('#menu-enlaces a:not(.px-nav__enlace--solo-escritorio)')].map(a => a.innerText.trim())"


@pytest.mark.parametrize("ruta", ["/", "/faqs"])
def test_los_enlaces_salen_en_el_orden_que_pidio_responsable_en_el_html_servido(ruta):
    pag, cerrar = _abrir(ruta, 1280, js=False)
    try:
        assert pag.evaluate(TEXTOS_ENLACES) == ENLACES
    finally:
        cerrar()


@pytest.mark.parametrize("ruta", ["/", "/faqs"])
def test_en_el_celular_el_boton_se_ve_y_los_enlaces_se_abren_y_se_cierran_con_el_teclado(ruta):
    pag, cerrar = _abrir(ruta, 390)
    try:
        boton = pag.locator(".menu-boton")
        assert boton.is_visible() and boton.get_attribute("aria-label") == textos.BARRA_MENU
        assert boton.get_attribute("aria-expanded") == "false" and boton.get_attribute("aria-controls") == "menu-enlaces"
        assert not pag.locator("#menu-enlaces").is_visible(), "cerrado: los enlaces no se ven"
        box = boton.bounding_box()
        assert box["width"] >= 44 and box["height"] >= 44
        boton.focus()
        pag.keyboard.press("Enter")
        assert boton.get_attribute("aria-expanded") == "true"
        assert pag.locator("#menu-enlaces").is_visible()
        assert pag.evaluate(TEXTOS_ENLACES) == ENLACES
        # uno debajo del otro
        ys = pag.evaluate("() => [...document.querySelectorAll('#menu-enlaces a')].filter(a => a.offsetParent).map(a => a.getBoundingClientRect().top)")
        assert ys == sorted(ys) and len(set(round(y) for y in ys)) == len(ys)
        pag.locator("#menu-enlaces a").first.focus()
        pag.keyboard.press("Escape")
        assert boton.get_attribute("aria-expanded") == "false"
        assert not pag.locator("#menu-enlaces").is_visible()
        assert "menu-boton" in pag.evaluate("() => document.activeElement.className").split()
    finally:
        cerrar()


@pytest.mark.parametrize("ruta", ["/", "/faqs"])
def test_en_escritorio_no_hay_boton_y_los_enlaces_van_en_fila(ruta):
    pag, cerrar = _abrir(ruta, 1280)
    try:
        assert not pag.locator(".menu-boton").is_visible()
        assert pag.locator("#menu-enlaces").evaluate("e => getComputedStyle(e).display") == "contents"
        ys = pag.evaluate("() => [...document.querySelectorAll('#menu-enlaces a')].filter(a => a.offsetParent).map(a => Math.round(a.getBoundingClientRect().top))")
        assert len(set(ys)) == 1, ys
    finally:
        cerrar()


@pytest.mark.parametrize("ruta", ["/", "/faqs"])
def test_sin_javascript_tambien_son_las_tres_rayas_a_la_derecha_y_abren_y_cierran(ruta):
    """en el celular nunca un menú horizontal."""
    pag, cerrar = _abrir(ruta, 390, js=False)
    try:
        abrir, cierre = pag.locator(".menu-ancla:not(.menu-ancla--cerrar)"), pag.locator(".menu-ancla--cerrar")
        assert abrir.is_visible() and not cierre.is_visible() and not pag.locator(".menu-boton").is_visible()
        assert not pag.locator("#menu-enlaces").is_visible()
        borde = pag.evaluate("() => document.querySelector('.marca__fila, .px-barra__marca').getBoundingClientRect().right")
        caja = abrir.bounding_box()
        assert abs((caja["x"] + caja["width"]) - borde) <= 1.5
        abrir.click()
        assert pag.locator("#menu-enlaces").is_visible() and cierre.is_visible()
        assert pag.evaluate(TEXTOS_ENLACES) == ENLACES
        cierre.click()
        assert not pag.locator("#menu-enlaces").is_visible()
    finally:
        cerrar()


# ---------------------------------------------------------------- B638 (el responsable, 02/11/2026): la barra del celular como cabecera de aplicación

RUTAS_B638 = ["/", "/contacto"]


@pytest.mark.parametrize("ancho", [360, 320])
@pytest.mark.parametrize("ruta", RUTAS_B638)
def test_B638_el_boton_esta_en_la_primera_fila_en_el_borde_derecho_a_la_altura_del_isologo(ruta, ancho):
    pag, cerrar = _abrir(ruta, ancho)
    try:
        caja = pag.locator(".menu-boton").bounding_box()
        iso = pag.locator(".marca__iso, .px-iso").first.bounding_box()
        assert caja["y"] < iso["y"] + iso["height"] and caja["y"] + caja["height"] > iso["y"], "el ☰ y el isologo comparten fila"
        borde = pag.evaluate("() => document.querySelector('.marca__fila, .px-barra__marca').getBoundingClientRect().right")
        assert abs((caja["x"] + caja["width"]) - borde) <= 1.5, "el ☰ queda pegado al borde derecho de la barra"
    finally:
        cerrar()


@pytest.mark.parametrize("ruta", RUTAS_B638)
def test_B638_con_el_texto_al_200_por_ciento_el_boton_no_baja_ni_la_pagina_desborda(ruta):
    pag, cerrar = _abrir(ruta, 320, inyectar=True)
    try:
        pag.add_style_tag(content="html { font-size: 200% !important }")
        caja = pag.locator(".menu-boton").bounding_box()
        iso = pag.locator(".marca__iso, .px-iso").first.bounding_box()
        assert caja["y"] < iso["y"] + iso["height"], "el ☰ sigue en la fila del isologo"
        assert pag.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"), "sin desborde horizontal (1.4.10)"
    finally:
        cerrar()


@pytest.mark.parametrize("ruta", RUTAS_B638)
def test_B638_la_barra_queda_fija_arriba_al_bajar_por_la_pagina(ruta):
    pag, cerrar = _abrir(ruta, 390)
    try:
        pag.evaluate("() => window.scrollTo(0, 400)")
        assert pag.evaluate("() => window.scrollY") > 0
        assert abs(pag.locator(".marca, .px-barra").first.bounding_box()["y"]) <= 1, "la barra sigue pegada al borde de arriba"
        assert pag.locator(".menu-boton").is_visible()
    finally:
        cerrar()


@pytest.mark.parametrize("como", ["boton", "escape", "enlace", "afuera"])
@pytest.mark.parametrize("ruta", RUTAS_B638)
def test_B638_el_menu_abierto_se_cierra_con_el_boton_escape_un_enlace_y_un_toque_afuera(ruta, como):
    pag, cerrar = _abrir(ruta, 390)
    try:
        boton = pag.locator(".menu-boton")
        boton.click()
        assert boton.get_attribute("aria-expanded") == "true"
        assert boton.inner_text().strip() == "✕", "abierto, el ícono es ✕"
        assert boton.get_attribute("aria-label") == textos.BARRA_MENU, "el nombre accesible sigue siendo «Menú»"
        if como == "boton":
            boton.click()
        elif como == "escape":
            pag.keyboard.press("Escape")
        elif como == "enlace":
            pag.evaluate("() => document.querySelectorAll('#menu-enlaces a').forEach(a => a.addEventListener('click', e => e.preventDefault()))")
            pag.locator("#menu-enlaces a:visible").first.click()
        else:
            pag.mouse.click(200, 600)
        assert boton.get_attribute("aria-expanded") == "false", como
        assert not pag.locator("#menu-enlaces").is_visible()
        assert boton.inner_text().strip() == "☰", "cerrado, el ícono vuelve a ser ☰"
        if como == "escape":
            assert "menu-boton" in pag.evaluate("() => document.activeElement.className").split()
    finally:
        cerrar()


@pytest.mark.parametrize("ruta", RUTAS_B638)
def test_B638_abierto_los_enlaces_van_a_la_derecha_uno_por_renglon(ruta):
    pag, cerrar = _abrir(ruta, 360)
    try:
        pag.locator(".menu-boton").click()
        cajas = pag.evaluate("() => [...document.querySelectorAll('#menu-enlaces a')].filter(a => a.offsetParent).map(a => { const r = a.getBoundingClientRect(); return [r.x, r.width, r.height, r.top]; })")
        assert len(cajas) == len(ENLACES)
        # a la derecha, debajo del botón, y más juntos (36 px; WCAG 2.2 AA pide 24).
        assert all(36 <= h < 44 for _, _, h, _ in cajas), cajas
        assert pag.evaluate("() => [...document.querySelectorAll('#menu-enlaces a')].filter(a => a.offsetParent && !a.classList.contains('barra-entrar')).every(a => getComputedStyle(a).textAlign === 'right' && getComputedStyle(a).justifyContent === 'flex-end')")
        assert len({round(t) for *_, t in cajas}) == len(ENLACES), "uno debajo del otro"
        # la tarjeta es angosta (13 rem), no de borde a borde.
        assert all(150 <= w < 230 for _, w, _, _ in cajas), "angosto: ni apretado ni a todo el ancho"
    finally:
        cerrar()


@pytest.mark.parametrize("ancho", [1280, 900, 700, 320])
@pytest.mark.parametrize("ruta", ["/", "/faqs"])
def test_B1342_con_la_puerta_de_edictos_abierta_los_cinco_enlaces_entran_sin_desbordar(monkeypatch, ruta, ancho):
    import politicas
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    pag, cerrar = _abrir(ruta, ancho)
    try:
        if pag.locator(".menu-boton").is_visible():
            pag.locator(".menu-boton").click()
        assert pag.evaluate(TEXTOS_ENLACES) == [ENLACES[0], textos.PORTADA_PUERTA_EDICTOS, *ENLACES[1:]]
        assert pag.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"), "sin desborde horizontal (1.4.10)"
    finally:
        cerrar()

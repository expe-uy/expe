"""B627: el formulario de contacto en un navegador de verdad (Playwright y Chromium, solo en la Mac): el campo de la suma se lee por su pregunta, la prueba de trabajo la resuelve el JavaScript de la página, un
mensaje completo sale como UN correo, y con un error los otros campos siguen llenos. Sin Playwright o sin Chromium se SALTA con su motivo."""
import re
import threading

import pytest

pytest.importorskip("playwright", reason="B627: playwright solo está en la Mac (requirements-dev.txt)")

import dobles  # noqa: E402
import textos  # noqa: E402
from sender import transporte  # noqa: E402


def _sin_chromium():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B627: no hay Chromium instalado: {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")


@pytest.fixture
def servido(monkeypatch):
    from werkzeug.serving import make_server

    from web import app as mod_app
    unica = dobles.ConexionFalsa()
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: unica)
    transp = transporte.TransporteFalso()
    app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(), transporte=transp,
                            remitente="avisos@ej.uy", base_url="https://ej.uy")
    app.config["TESTING"] = True
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", transp
    srv.shutdown()


def _pagina(url, ancho=390):
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    nav = pw.chromium.launch()
    pag = nav.new_context(viewport={"width": ancho, "height": 900}).new_page()
    pag.goto(url + "/contacto")
    return pw, nav, pag


def test_la_suma_se_lee_por_su_pregunta_y_un_mensaje_completo_sale_como_un_correo(servido):
    url, transp = servido
    pw, nav, pag = _pagina(url)
    try:
        campo = pag.get_by_label(re.compile(r"Para saber que sos una persona: ¿cuánto es \d \+ \d\?"))
        assert campo.count() == 1, "el nombre accesible del campo de la suma es su pregunta"
        a, b = map(int, re.search(r"cuánto es (\d) \+ (\d)", campo.evaluate("e => document.querySelector(`label[for='${e.id}']`).textContent")).groups())
        pag.get_by_label(textos.CONTACTO_NOMBRE).fill("Persona Inventada")
        pag.get_by_label(textos.CONTACTO_CORREO).fill("persona@ej.uy")
        pag.get_by_label(textos.CONTACTO_COMENTARIO).fill("Un comentario de prueba")
        campo.fill(str(a + b))
        pag.wait_for_timeout(2100)          # el tiempo mínimo del formulario
        pag.get_by_role("button", name=textos.CONTACTO_BOTON).click()
        pag.wait_for_url(re.compile(r".*/contacto$"), timeout=30000)
        pag.get_by_text(textos.CONTACTO_GRACIAS_TITULO).first.wait_for(timeout=30000)
        assert len(transp.enviados) == 1 and transp.enviados[0]["Reply-To"] == "persona@ej.uy"
    finally:
        nav.close(); pw.stop()


def test_con_un_error_los_otros_campos_siguen_llenos_y_el_error_queda_asociado(servido):
    url, transp = servido
    pw, nav, pag = _pagina(url)
    try:
        pag.get_by_label(textos.CONTACTO_NOMBRE).fill("Persona Inventada")
        pag.get_by_label(textos.CONTACTO_CORREO).fill("esto-no-es-un-correo")
        pag.get_by_label(textos.CONTACTO_COMENTARIO).fill("Un comentario de prueba")
        pag.get_by_label(re.compile("Para saber que sos")).fill("9")
        pag.wait_for_timeout(2100)
        pag.get_by_role("button", name=textos.CONTACTO_BOTON).click()
        pag.get_by_role("alert").first.wait_for(timeout=30000)
        assert pag.get_by_label(textos.CONTACTO_NOMBRE).input_value() == "Persona Inventada"
        assert pag.get_by_label(textos.CONTACTO_COMENTARIO).input_value() == "Un comentario de prueba"
        assert pag.get_by_label(textos.CONTACTO_CORREO).get_attribute("aria-invalid") == "true"
        assert textos.ALTA_EMAIL_SIN_ARROBA in pag.get_by_role("alert").first.inner_text()
        assert transp.enviados == []
    finally:
        nav.close(); pw.stop()

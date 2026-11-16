"""B641 (el responsable, 02/11/2026): la galería mostró que «Revisá tu correo» se salía del ancho con el texto al 200 % a 320 px (1.4.10): la dirección del correo,
que escribe la persona, es una palabra sin cortes dentro del párrafo.

HERRAMIENTA DE TALLER (Playwright y Chromium, solo en la Mac): sin ellos se SALTA con su motivo."""
import threading

import pytest

pytest.importorskip("playwright", reason="B641: playwright solo está en la Mac (requirements-dev.txt)")


def _sin_chromium():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B641: no hay Chromium instalado: {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")


def test_revisa_tu_correo_con_una_direccion_larga_no_se_sale_del_ancho_con_el_texto_al_200_por_ciento():
    from _pytest.monkeypatch import MonkeyPatch
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    import politicas
    from scripts import axe_paginas

    mp = MonkeyPatch()
    mp.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    nombre, ruta, preparar = next(e for e in axe_paginas.escenarios() if e[0] == "alta de expediente, revisá tu correo")
    app = preparar(mp)
    app.config["TESTING"] = True
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            nav = pw.chromium.launch()
            ctx = nav.new_context(viewport={"width": 320, "height": 900})
            base = f"http://127.0.0.1:{srv.server_port}"
            datos = dict(ruta[2], email="una.direccion.bastante.larga.de.una.persona@un-dominio-largo-de-ejemplo.invalid")
            resp = ctx.request.post(base + "/alta", form=datos)
            assert resp.status == 200
            pag = ctx.new_page()
            pag.goto(base + "/robots.txt")
            pag.set_content(resp.text())
            pag.add_style_tag(content="html { font-size: 200% !important; }")
            pag.wait_for_timeout(200)
            assert pag.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"), "la página se sale del ancho"
            nav.close()
    finally:
        srv.shutdown()
        mp.undo()

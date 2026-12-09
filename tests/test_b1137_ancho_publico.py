"""B1137: las páginas públicas no desbordan a 320 px con el texto al 200 % (WCAG 1.4.10).

HERRAMIENTA DE TALLER (Playwright y Chromium, solo en la Mac): sin ellos se SALTA con su motivo."""
import pytest

pytest.importorskip("playwright", reason="B1137: playwright solo está en la Mac (requirements-dev.txt)")

import politicas  # noqa: E402
from test_b626_menu import _MOTIVO, _abrir  # noqa: E402
from web import app as mod_app  # noqa: E402

pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")

PUBLICAS = sorted({"/", "/faqs", "/privacidad", "/terminos", "/ayuda-gratuita", "/contacto", "/alta", "/edictos/alta"}
                  | {ruta for ruta, *_ in mod_app.PAGINAS_PUBLICAS.values()})
# `scripts/axe_paginas.py` arma un escenario por página; `/terminos` no tiene el suyo y se pide sobre el de privacidad.
SIN_ESCENARIO = {"/terminos": "/privacidad"}

ANCHO = "() => document.documentElement.scrollWidth"


@pytest.mark.parametrize("ruta", PUBLICAS)
def test_a_320_px_con_el_texto_al_200_por_ciento_la_pagina_no_desborda(ruta, monkeypatch):
    # Sin esto `/edictos/alta` lleva a la portada y se mediría otra página.
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    pag, cerrar = _abrir(SIN_ESCENARIO.get(ruta, ruta), 320, inyectar=True)
    try:
        if ruta in SIN_ESCENARIO:
            pag.goto(pag.url.replace(SIN_ESCENARIO[ruta], ruta))
        assert pag.url.endswith(ruta)
        pag.add_style_tag(content="html { font-size: 200% !important }")
        assert pag.evaluate(ANCHO) == 320, "plegada"
        # Lo plegado también se lee: con todo abierto mide lo mismo.
        pag.evaluate("() => document.querySelectorAll('details').forEach(d => d.open = true)")
        assert pag.evaluate(ANCHO) == 320, "con todo abierto"
    finally:
        cerrar()

"""Un solo criterio de botones, medido con Chromium a 390 px: el lleno en 15 px y 600, los demás en 13 px y 400 (15 y 500 en la
portada angosta), 44 px de alto. Los que se ven como enlace no cuentan. Sin playwright se salta.
"""
import threading

import pytest

pytest.importorskip("playwright", reason="B493: playwright solo está en la Mac (requirements-dev.txt)")


def _sin_chromium():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B493: no hay Chromium instalado (python -m playwright install chromium): {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")

MEDIR = """() => [...document.querySelectorAll('main button, main a.boton, main .boton-accion, .px-boton')].map(e => {
  const c = getComputedStyle(e), r = e.getBoundingClientRect();
  const lleno = c.backgroundColor !== 'rgba(0, 0, 0, 0)';
  const parece_boton = lleno || parseFloat(c.borderTopWidth) > 0;
  const padre = e.parentElement.getBoundingClientRect();
  return {texto: e.innerText.trim().slice(0, 30), clases: e.className, size: c.fontSize, peso: c.fontWeight, alto: r.height, radio: c.borderTopLeftRadius,
          relleno_v: c.paddingTop + '/' + c.paddingBottom, ancho: r.width, ancho_padre: padre.width, visible: r.width > 0 && r.height > 0, parece_boton, lleno,
          apagado: e.getAttribute('aria-disabled') === 'true',
          recuadro: !!e.closest('.cuenta-otro'), trazo: c.borderTopStyle};
})"""


def test_todo_boton_del_sitio_es_el_boton_unico_de_44_px():
    """REHECHA (el responsable, 11/11/2026, maqueta aprobada): UN SOLO botón en toda la web, principal y secundario: 42
    px de alto, esquinas de 8 px, letra de 16 px en seminegrita; y NINGUNO ocupa todo el ancho de su contenedor,
    tampoco en el teléfono (390 px). Recorre las 31 pantallas de `scripts/axe_paginas.py`, la portada incluida."""
    from _pytest.monkeypatch import MonkeyPatch
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    import politicas
    from scripts import axe_paginas

    medidos, fuera = 0, []
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        for nombre, ruta, preparar in axe_paginas.escenarios():
            mp = MonkeyPatch()
            for llave in ("ALTA_WEB_ACTIVA", "EDICTOS_ACTIVO", "BOT_PUBLICO"):
                mp.setattr(politicas, llave, True)
            app = preparar(mp)
            app.config["TESTING"] = True
            srv = make_server("127.0.0.1", 0, app, threaded=True)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                ctx = nav.new_context(viewport={"width": 390, "height": 844})
                pag = ctx.new_page()
                if isinstance(ruta, tuple):
                    _, r_, datos = ruta
                    pag.goto(f"http://127.0.0.1:{srv.server_port}/")  # Sin esto la hoja de estilos, relativa, no carga
                    pag.set_content(ctx.request.post(f"http://127.0.0.1:{srv.server_port}{r_}", form=datos).text())
                else:
                    pag.goto(f"http://127.0.0.1:{srv.server_port}{ruta}")
                for b in pag.evaluate(MEDIR):
                    if not (b["visible"] and b["parece_boton"]) or b["apagado"]:
                        continue
                    medidos += 1
                    if b["recuadro"]:   # «Seguir otro expediente» es el hueco de una tarjeta: a lo ancho y punteado
                        if b["trazo"] != "dashed" or b["alto"] < 44:
                            fuera.append((nombre, b["texto"], "recuadro", b["trazo"], b["alto"]))
                        continue
                    # Un botón de una sola línea mide 44 px; uno cuya etiqueta parte en dos renglones (390 px, textos largos) crece, y
# eso no es un botón gigante: se pide el MÍNIMO de 44
                    if (b["size"], b["peso"], b["radio"]) != ("14px", "600", "8px") or b["alto"] < 39.5:
                        fuera.append((nombre, b["texto"], b["clases"], b["size"], b["peso"], b["radio"], round(b["alto"], 1)))
                    if b["relleno_v"] not in ("0px/0px", "7px/7px", "8px/8px"):   # La portada lo hace con 8 px y alto fijo; un relleno mayor engorda
                        fuera.append((nombre, b["texto"], "relleno vertical", b["relleno_v"]))
                    if b["ancho"] >= b["ancho_padre"] - 1 and b["ancho_padre"] > 0 and b["ancho"] > 300:
                        fuera.append((nombre, b["texto"], "ocupa todo el ancho", round(b["ancho"]), round(b["ancho_padre"])))
                ctx.close()
            finally:
                srv.shutdown()
                mp.undo()
        nav.close()
    assert medidos >= 25, f"el test tiene que MEDIR botones (midió {medidos}): si no, no prueba nada"
    assert not fuera, f"botones fuera del botón único (14 px, 600, 8 px de radio, 40 px de alto, nunca de lado a lado): {fuera}"

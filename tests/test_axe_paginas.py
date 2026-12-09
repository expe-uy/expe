"""axe-core sobre la página del resultado de edictos (B430, 24/10/2026).

HERRAMIENTA DE TALLER: necesita `playwright` y Chromium, que viven solo en la Mac
(`requirements-dev.txt`). SIN ELLOS EL TEST SE SALTA CON SU MOTIVO, y el motivo dice
qué falta (sin saltarlo en silencio, 14.1). Lo que se afirma es lo que el responsable
pidió: cero `critical` y `serious` en las tres páginas de edictos.

LO QUE ESTO NO AFIRMA: que la página sea accesible. Axe ve una parte de los problemas
(`scripts/axe_paginas.py` dice cuáles no ve).
"""

import pytest

pytest.importorskip("playwright", reason="B430: playwright solo está en la Mac (requirements-dev.txt)")
pytest.importorskip("axe_playwright_python", reason="B430: axe-playwright-python solo está en la Mac")


def _sin_chromium():
    """El motivo del skip, o None si Chromium anda."""
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B430: no hay Chromium instalado (python -m playwright install chromium): {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
pytestmark = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")


def test_axe_ve_un_problema_que_existe():
    """El control: sin él un «cero hallazgos» no distingue una página limpia de una
    herramienta que no mira (14.1)."""
    from axe_playwright_python.sync_playwright import Axe
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        pagina = nav.new_page()
        pagina.set_content('<html lang="es"><head><title>x</title></head>'
                           '<body><main><h1>x</h1><img src="a.png"><button></button></main></body></html>')
        ids = {v["id"] for v in Axe().run(pagina).response["violations"]}
        nav.close()
    assert {"image-alt", "button-name"} <= ids


def test_las_paginas_de_edictos_no_tienen_hallazgos_criticos_ni_serios():
    from scripts import axe_paginas
    lista = [e for e in axe_paginas.escenarios() if e[0].startswith("resultado de edictos")]
    assert len(lista) == 4, "las cuatro variantes de la página del resultado"
    por_pagina, sin_auditar = axe_paginas.revisar(lista, None)
    assert not sin_auditar, f"páginas que no se pudieron auditar: {sin_auditar}"
    graves = [(nombre, regla, impacto)
              for nombre, _, _, hall in por_pagina
              for (regla, impacto) in hall if impacto in ("critical", "serious")]
    assert not graves, graves


def _resultado_de_edictos():
    from scripts import axe_paginas
    lista = [e for e in axe_paginas.escenarios() if e[0].startswith("resultado de edictos")]
    assert len(lista) == 4, "las cuatro variantes de la página del resultado"
    return axe_paginas, lista


def _hallazgos(por_pagina):
    return [(nombre, regla, impacto, sorted(donde))
            for nombre, _, _, hall in por_pagina
            for (regla, impacto), donde in ((k, v["donde"]) for k, v in hall.items())]


def test_resultado_de_edictos_sin_violaciones_wcag_a_ni_aa_a_320_y_a_1280():
    """B570 (28/10/2026): cero violaciones de CUALQUIER impacto, de las reglas WCAG 2.0, 2.1 y 2.2 de nivel A y AA que axe sabe mirar.
    LO QUE NO AFIRMA: que la página cumpla WCAG; axe no ve el orden del foco real ni si un texto describe bien."""
    axe_paginas, lista = _resultado_de_edictos()
    por_pagina, sin_auditar = axe_paginas.revisar(lista, None, anchos=(320, 1280),
                                                  etiquetas=axe_paginas.ETIQUETAS_WCAG_A_AA)
    assert not sin_auditar, f"páginas que no se pudieron auditar: {sin_auditar}"
    assert not _hallazgos(por_pagina), _hallazgos(por_pagina)


def test_resultado_de_edictos_con_el_texto_al_200_por_ciento_no_se_sale_del_ancho():
    """B570: WCAG 1.4.4 (texto al 200 %) y 1.4.10 (reflujo a 320 px). Cubre las dos combinaciones: 1280 px y 320 px, con el texto al doble."""
    axe_paginas, lista = _resultado_de_edictos()
    por_pagina, sin_auditar = axe_paginas.revisar(lista, None, anchos=(320, 1280), temas=("light",),
                                                  etiquetas=axe_paginas.ETIQUETAS_WCAG_A_AA, texto_al_200=True)
    assert not sin_auditar, f"páginas que no se pudieron auditar: {sin_auditar}"
    assert not _hallazgos(por_pagina), _hallazgos(por_pagina)


def test_los_estados_despues_de_apretar_no_tienen_violaciones():
    """B1168: la página del edicto plegada, abierta y con el Poder Judicial en error, y «Explicar esta resolución» con resumen,
    sin resumen y cargando, a 1280 y 375 px en los dos temas. Cero violaciones de cualquier impacto."""
    from scripts import axe_paginas
    lista = axe_paginas.estados()
    assert len(lista) == 10
    por_pagina, sin_auditar = axe_paginas.revisar(lista, None)
    assert not sin_auditar, f"páginas que no se pudieron auditar: {sin_auditar}"
    assert len(por_pagina) == len(lista)
    assert not _hallazgos(por_pagina), _hallazgos(por_pagina)

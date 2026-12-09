"""B1160: al apretar «Explicar esta resolución», la respuesta queda marcada para recibir el foco (`data-foco`, que lee
`foco.js`); sin apretarlo, nada se marca. El efecto en un navegador lo mide `scripts/captura_b1154.py`; acá se mira lo que
sale del servidor. No se probó con un lector de pantalla. Los textos son inventados enteros (R5)."""
import re

import textos
from tests.test_b959_llano_ia import RESUMEN, Modelo, con_modelo  # noqa: F401  (fixture)
from tests.test_b972_una_sola_caja import CON_FORMULA, _secciones
from tests.test_b989_caja_y_expediente import RECIENTE, _montar
from tests.test_web import DECRETOS, fila, montar  # noqa: F401  (fixture)

FOCO = r'<script src="/static/foco\.js\?v=[0-9a-f]{10}" defer></script>'


def _marcados(html):
    """Las etiquetas de apertura con `data-foco`: `foco.js` toma la primera."""
    return re.findall(r"<[a-z]+\b[^<>]*\sdata-foco[^<>]*>", html)


def test_la_pagina_de_la_resolucion_marca_la_caja_solo_con_la_respuesta(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CON_FORMULA)
    antes = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert _marcados(antes) == [] and not re.search(FOCO, antes)
    html = cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True)
    assert RESUMEN in html and len(re.findall(FOCO, html)) == 1
    [marcado] = _marcados(html)
    assert 'id="en-llano"' in marcado and 'tabindex="-1"' in marcado
    assert 'aria-labelledby="en-llano-titulo"' in marcado and "aria-describedby" not in marcado


def test_sin_resumen_la_caja_se_anuncia_con_la_linea_que_lo_dice(montar, con_modelo):
    con_modelo(Modelo("El juzgado le da 10 días a la otra parte."))
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CON_FORMULA)
    html = cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True)
    [marcado] = _marcados(html)
    assert 'aria-describedby="en-llano-sin"' in marcado
    assert f'<div id="en-llano-sin"><p>{textos.LLANO_IA_SIN_RESUMEN}</p></div>' in html


def test_en_el_expediente_se_marca_solo_la_caja_pedida(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    assert _marcados(cliente.get("/v/tok").get_data(as_text=True)) == []
    html = cliente.post("/v/tok/explicacion",
                        data={"numero": RECIENTE, "pagina": "aviso", "desde": "0"}).get_data(as_text=True)
    assert len(_secciones(html)) > 1 and len(re.findall(FOCO, html)) == 1
    [marcado] = _marcados(html)
    assert f'id="en-llano-{RECIENTE.replace("/", "-")}"' in marcado


def test_si_no_se_puede_traer_el_texto_el_foco_va_al_aviso(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=None)
    antes = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert _marcados(antes) == []
    html = cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True)
    [marcado] = _marcados(html)
    assert 'class="aviso"' in marcado and 'tabindex="-1"' in marcado
    assert len(re.findall(FOCO, html)) == 1

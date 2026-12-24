"""B518 (bandeja 26/10/2026): los arreglos chicos de la revisión de diseño. El correo tiene su test en
`tests/test_correo_html.py`; acá, lo de la web."""
import _base_css
import re
from pathlib import Path

import pytest

from test_web import fila, montar  # noqa: F401  (el fixture entra por nombre)
import fechas
import textos
from datetime import datetime
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLAS = RAIZ / "web" / "plantillas"
INSTANTE = datetime(2026, 10, 26, 10, 19, tzinfo=ZoneInfo("America/Montevideo"))


def test_la_cabecera_queda_solo_con_la_marca_y_la_hora_baja_al_pie_de_las_paginas_con_token(montar):
    """Hallazgo 3: la hora de armado no compite con la marca; en la página con token va abajo, con su texto."""
    cliente, _ = montar(fila(), ahora=lambda: INSTANTE)
    # B1333: la página del expediente tiene su pie propio; la hora de armado sigue en las demás con token.
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)
    cabecera = re.search(r"<header class=\"marca\">.*?</header>", html, re.S).group(0)
    assert "generada" not in cabecera and fechas.con_hora(INSTANTE) not in cabecera
    # las páginas de resoluciones tienen el mismo pie que la del expediente (la última consulta).
    assert textos.PAGINA_GENERADA.format(fecha=fechas.con_hora(INSTANTE)) not in html


def test_las_pantallas_del_alta_y_los_mensajes_no_llevan_la_hora(montar):
    cliente, _ = montar(None, ahora=lambda: INSTANTE)
    for ruta in ("/faqs", "/v/token-que-no-existe"):
        html = cliente.get(ruta).get_data(as_text=True)
        assert 'class="generada"' not in html and fechas.con_hora(INSTANTE) not in html, ruta


def test_la_barra_del_navegador_sigue_a_la_pagina_y_la_portada_es_como_las_demas(montar):
    """Hallazgo 5: crema (y su par oscuro) en las interiores; el manifiesto arranca en crema. B977: la portada dejó de ser
    negra, así que lleva la misma barra que las demás, y el `theme_color` del manifiesto (que arranca en `/`) es crema."""
    cliente, _ = montar(None)
    interior = cliente.get("/faqs").get_data(as_text=True)
    assert 'content="#f7f5f2" media="(prefers-color-scheme: light)"' in interior
    assert 'content="#12120e" media="(prefers-color-scheme: dark)"' in interior
    assert 'name="theme-color" content="#000000"' not in interior
    portada = cliente.get("/").get_data(as_text=True)
    assert 'content="#f7f5f2" media="(prefers-color-scheme: light)"' in portada
    assert 'content="#12120e" media="(prefers-color-scheme: dark)"' in portada
    assert "#000000" not in portada
    manifiesto = cliente.get("/manifest.json").get_json()
    assert manifiesto["background_color"] == "#f7f5f2" and manifiesto["theme_color"] == "#f7f5f2"


def test_el_hallazgo_del_dia_no_usa_color_mix_y_ninguna_propiedad_lo_usa_sin_respaldo():
    """Hallazgo 8: un navegador viejo descarta la propiedad entera. `.hallazgo` toma el fondo del chip."""
    css = _base_css.leer((PLANTILLAS / "base.html"))
    regla = re.search(r"\.hallazgo \{([^}]*)\}", css).group(1)
    assert "background: var(--acento-2)" in regla and "color-mix" not in regla
    sin_comentarios = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert "color-mix(" not in sin_comentarios


def test_el_reconocimiento_del_expediente_no_ofrece_volver_al_inicio():
    """Hallazgo 13: llegó desde el correo con la dirección verificada; la salida al vacío sobra, y «No estoy
    seguro» ya lleva a «Buscar otro expediente»."""
    plantilla = (PLANTILLAS / "alta_reconocer.html").read_text(encoding="utf-8")
    assert '{% include "_volver.html" %}' not in plantilla

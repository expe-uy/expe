"""B1156: la página del edicto con encabezados, el texto del edicto como cita y la ficha de la sede en una columna.

Sin textos nuevos. Datos inventados (R5)."""
import pathlib
import re

import textos
from tests.test_web import _con_edicto, montar  # noqa: F401  (fixture de la página del edicto)

CSS = (pathlib.Path(__file__).resolve().parents[1] / "web" / "static" / "base.css").read_text(encoding="utf-8")


def _pagina(montar, monkeypatch):
    cliente, *_ = _con_edicto(montar, monkeypatch)
    return cliente.get("/e/tok?completo=1").get_data(as_text=True)


def test_el_texto_del_edicto_es_una_cita(montar, monkeypatch):
    html = _pagina(montar, monkeypatch)
    assert re.search(r'<blockquote class="resolucion"[^>]*>.+?</blockquote>', html, re.S)
    assert '<div class="resolucion"' not in html


def test_la_sede_y_donde_se_publico_tienen_encabezado_bajo_el_del_edicto(montar, monkeypatch):
    html = _pagina(montar, monkeypatch)
    sede = f'<h3 class="solo-lector">{textos.WEB_FICHA_SEDE}</h3>'
    medios = f'<h3 class="rotulo-medios">{textos.EDICTOS_PAGINA_MEDIOS}</h3>'
    assert html.count(sede) == 1 and html.count(medios) == 1
    assert html.index('<h2 class="solo-lector">') < html.index(sede) < html.index('<div class="ficha">')


def test_la_ficha_de_la_sede_va_en_una_columna(montar, monkeypatch):
    assert '<dl class="datos datos--una">' in _pagina(montar, monkeypatch)
    # Después de la grilla de `.datos`: antes, la grilla la pisaría.
    assert CSS.index(".datos {") < CSS.index(".datos--una { grid-template-columns: minmax(0, 1fr); }")

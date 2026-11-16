"""B608 (2): el CSS servido no lleva comentarios; la fuente sí. Mide el peso antes y después."""
import pathlib
import re

import css_servido
from tests.test_alta import montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FUENTE = (RAIZ / "web" / "plantillas" / "base.html").read_text(encoding="utf-8")


def _estilo(html):
    return "".join(m.group(2) for m in re.finditer(r"(<style\b[^>]*>)(.*?)(</style>)", html, re.S | re.I))


def test_la_fuente_conserva_los_comentarios_y_lo_servido_no():
    assert "/*" in _estilo(FUENTE), "la documentación de las decisiones sigue en la fuente"
    assert "/*" not in _estilo(css_servido.quitar_comentarios_css(FUENTE))


def test_quitar_los_comentarios_no_cambia_ninguna_regla():
    def reglas(css):
        return re.sub(r"\s+", "", css)
    sin = css_servido.quitar_comentarios_css(FUENTE)
    assert reglas(_estilo(sin)) == reglas(re.sub(r"/\*.*?\*/", "", _estilo(FUENTE), flags=re.S))
    assert sin.count("{%") == FUENTE.count("{%") and sin.count("{{") == FUENTE.count("{{")


def test_la_pagina_servida_pesa_menos_y_lleva_el_mismo_css_sin_comentarios(montar):
    cliente, *_ = montar()
    html = cliente.get("/").get_data(as_text=True)
    assert "/*" not in _estilo(html)
    antes = len(FUENTE.encode()); servido = len(css_servido.quitar_comentarios_css(FUENTE).encode())
    # Lo servido se ahorra al menos todo lo que pesan los comentarios; un número fijo fallaría al acortarlos.
    comentarios = sum(len(m.group(0).encode()) for m in re.finditer(r"/\*.*?\*/", _estilo(FUENTE), re.S))
    assert comentarios > 0 and antes - servido >= comentarios, (antes, servido, comentarios)
    assert len(html.encode()) < antes


def test_solo_toca_lo_de_adentro_de_style():
    html = "<!-- /* no */ --><p>/* texto */</p><style>a{color:red}/* c */b{x:1}</style>"
    assert css_servido.quitar_comentarios_css(html) == "<!-- /* no */ --><p>/* texto */</p><style>a{color:red}b{x:1}</style>"

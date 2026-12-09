"""Privacidad, términos y «Sobre expe» (bandeja 21/11/2026 16:54): dos frases que ya no se dicen, un solo texto de
cambios, y las tres con la misma forma de documento."""
import pathlib
import re

import pytest

import textos
from tests.test_web import montar  # noqa: F401

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FUERA = ("Si un juez ordena entregar datos, se entregan.",
         "Tus datos salen de Uruguay: el servidor está en Brasil y los avisos pasan por los servidores de Telegram, "
         "que también están fuera del país.")


def test_las_dos_frases_no_estan_en_ningun_texto_ni_plantilla():
    fuentes = [RAIZ / "textos.py", *sorted((RAIZ / "web" / "plantillas").glob("*.html"))]
    for frase in FUERA:
        for f in fuentes:
            assert frase not in f.read_text(encoding="utf-8"), (frase, f.name)


@pytest.mark.parametrize("ruta", ["/privacidad", "/terminos", "/sobre-expe", "/faqs"])
def test_ninguna_pagina_las_muestra(montar, ruta):
    cliente, _ = montar()
    html = cliente.get(ruta).get_data(as_text=True)
    assert "juez ordena" not in html and "salen de Uruguay" not in html


def test_el_texto_de_cambios_es_el_mismo_en_terminos_y_en_privacidad(montar):
    cliente, _ = montar()
    assert textos.CAMBIOS_DE_ESTA_PAGINA.startswith("Si en algún momento cambiamos algo de esta información")
    for ruta, titulo in (("/terminos", "Si estos términos cambian"), ("/privacidad", "Si esto cambia")):
        html = cliente.get(ruta).get_data(as_text=True)
        seccion = html[html.index(f"<h2>{titulo}</h2>"):]
        assert textos.CAMBIOS_DE_ESTA_PAGINA in seccion[:seccion.index("</p>")], ruta


@pytest.mark.parametrize("ruta", ["/privacidad", "/terminos", "/sobre-expe"])
def test_las_tres_tienen_la_forma_de_documento(montar, ruta):
    cliente, _ = montar()
    html = cliente.get(ruta).get_data(as_text=True)
    assert re.search(r'<div class="[^"]*\bdocumento\b', html), ruta


def test_las_otras_paginas_publicas_no_cambian(montar):
    cliente, _ = montar()
    html = cliente.get("/como-ver-un-expediente").get_data(as_text=True)
    assert 'class="documento"' not in html

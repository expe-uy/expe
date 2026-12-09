"""B937 (auditoría de la web con una usuaria externa, bandeja 26/11/2026 14:50): las páginas que se leen enteras no
parten palabras con guion al final del renglón ni justifican el texto. Revisa lo que B729 había decidido."""
import _base_css
import pathlib
import re

import pytest

from tests.test_web import montar  # noqa: F401

RAIZ = pathlib.Path(__file__).resolve().parents[1]
PLANTILLAS = sorted((RAIZ / "web" / "plantillas").glob("*.html"))


def _regla_documento():
    base = _base_css.leer((RAIZ / "web" / "plantillas" / "base.html"))
    regla = re.search(r"\.documento p, \.documento li \{([^}]*)\}", base)
    assert regla, "la regla de los documentos ya no está"
    return regla.group(1)


def test_los_documentos_van_a_la_izquierda_y_sin_partir_palabras():
    regla = _regla_documento()
    assert "text-align: start" in regla and "justify" not in regla
    assert "-webkit-hyphens: manual" in regla and re.search(r"(?<!-)\bhyphens: manual", regla)
    assert "auto" not in regla


def test_ninguna_plantilla_justifica_ni_parte_palabras():
    for f in PLANTILLAS:
        css = f.read_text(encoding="utf-8")
        assert not re.search(r"text-align:\s*justify", css), f.name
        assert not re.search(r"hyphens:\s*auto", css), f.name


@pytest.mark.parametrize("ruta", ["/privacidad", "/terminos", "/sobre-expe", "/ayuda-gratuita"])
def test_las_paginas_de_texto_usan_la_regla(montar, ruta):
    cliente, _ = montar()
    respuesta = cliente.get(ruta)
    assert respuesta.status_code == 200, ruta
    html = respuesta.get_data(as_text=True)
    assert re.search(r'<div class="[^"]*\bdocumento\b', html), ruta
    assert "hyphens: auto" not in html and "text-align: justify" not in html, ruta

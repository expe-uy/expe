"""Ningún texto da el código por publicado hasta que lo esté, y ninguno queda falso después.

Los decide `EXPE_CODIGO_PUBLICADO` (con la dirección en `EXPE_CODIGO_URL`): apagado,
se está preparando la publicación y no se nombra la licencia como hecho; prendido,
el código es software libre (EUPL) y se da la dirección.
"""
import pytest

import politicas
import textos

URL = "https://example.org/expe"
CAMPOS = ("frase", "pagina", "punto_titulo", "punto", "pie")


def test_sin_la_variable_el_codigo_no_esta_publicado():
    assert politicas._codigo_publicado({}) is None


def test_prendido_pide_la_direccion_https():
    assert politicas._codigo_publicado({"EXPE_CODIGO_PUBLICADO": "1", "EXPE_CODIGO_URL": URL}) == URL
    with pytest.raises(RuntimeError):
        politicas._codigo_publicado({"EXPE_CODIGO_PUBLICADO": "1"})
    with pytest.raises(RuntimeError):
        politicas._codigo_publicado({"EXPE_CODIGO_PUBLICADO": "1", "EXPE_CODIGO_URL": "http://example.org"})
    with pytest.raises(RuntimeError):
        politicas._codigo_publicado({"EXPE_CODIGO_PUBLICADO": "si", "EXPE_CODIGO_URL": URL})


def test_apagado_nada_afirma_que_el_codigo_esta_publicado():
    t = textos._textos_codigo(None)
    for campo in CAMPOS:
        texto = t[campo].lower()
        for afirmacion in ("eupl", "código libre", "código abierto", "software libre", "está publicado", "http"):
            assert afirmacion not in texto, (campo, afirmacion)
    assert "preparando la publicación" in t["frase"]
    assert "preparando la publicación" in t["pagina"]


def test_prendido_dice_que_es_software_libre_y_donde_esta():
    t = textos._textos_codigo(URL)
    assert "EUPL" in t["frase"] and URL in t["frase"]
    assert "EUPL" in t["pagina"] and URL in t["pagina"]
    assert "EUPL" in t["punto"]
    assert "código abierto" in t["pie"]
    assert not any("preparando" in t[c] for c in CAMPOS)


def test_los_textos_servidos_salen_del_interruptor():
    t = textos._textos_codigo(politicas.CODIGO_URL)
    assert textos.CODIGO_FRASE == t["frase"]
    assert textos.PORTADA_PIE_TEXTO == t["pie"]
    assert (t["punto_titulo"], t["punto"]) in textos.PORTADA_PUNTOS
    assert (t["punto_titulo"], t["punto"]) in textos.PORTADA_PUNTOS_CON_CORREO
    assert ("El código", t["pagina"]) in textos.PAGINA_SOBRE_SECCIONES

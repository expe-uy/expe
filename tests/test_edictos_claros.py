"""Edictos más claros y corregibles.

(2) El resultado de edictos sin cuenta pone la respuesta como título, el nombre en texto común y el número interno al final (en `test_alta_edictos_resultado_primero.py`).
(3) La página del edicto encontrado lleva la frase que más importa en el bloque amarillo, el título sin tarjeta y las dos preguntas como botones secundarios; con una
    sola publicación dice «Esa publicación figura como la última».
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import re

import pytest

import politicas
import textos
from tests.test_web import _montar_edicto, _token_edicto, IUE_EDICTO
from tests.test_web import montar  # noqa: F401 (fixture de la página del edicto)


def _plano(t):
    return " ".join(t.split())




# --- (3) la página del edicto encontrado -------------------------------------

def test_la_pagina_del_edicto_pone_la_frase_que_importa_en_el_amarillo_y_el_titulo_sin_tarjeta(montar, monkeypatch):
    cliente, _ = _montar_edicto(montar, monkeypatch, _token_edicto())
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    limite = re.search(r'<div class="limite seccion-edicto">(.*?)</div>', html, re.S)
    assert limite and "consultá cuanto antes" in _plano(limite.group(1)).lower()
    assert "puede valer como notificación oficial" in _plano(limite.group(1))
    # El título ya no va solo en una tarjeta
    assert not re.search(r'<div class="ficha ficha--compacta">\s*<h1>', html)
    assert f"<h1>{textos.EDICTOS_PAGINA_TITULO}</h1>" in html
    # Y lo que encontramos queda en texto común, fuera del amarillo
    assert "coincide con el nombre que nos diste" in _plano(html) and "coincide" not in _plano(limite.group(1))


def test_por_iue_la_frase_tambien_va_en_el_amarillo(montar, monkeypatch):
    cliente, _ = _montar_edicto(montar, monkeypatch, _token_edicto(suscripcion_id=1, iue=IUE_EDICTO, motivo="nuevo"))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    limite = re.search(r'<div class="limite">(.*?)</div>', html, re.S)
    assert limite and "Consultá cuanto antes" in _plano(limite.group(1))


def test_la_fecha_del_sitio_se_dice_sin_ultima_y_sin_plazo():
    assert not hasattr(textos, "EDICTOS_PAGINA_ULTIMA_PUBLICACION")
    plantilla = (__import__("pathlib").Path(__file__).parent.parent / "web/plantillas/_edicto_cuerpo.html").read_text(encoding="utf-8")
    assert "EDICTOS_PAGINA_HASTA_SITIO" in plantilla


def test_las_dos_preguntas_son_botones_secundarios():
    plantilla = (__import__("pathlib").Path(__file__).parent.parent / "web/plantillas/_edicto_cuerpo.html").read_text(encoding="utf-8")
    assert 'class="boton secundario boton-accion" data-pj-que' in plantilla
    assert 'class="boton boton-accion" data-pj-que' not in plantilla

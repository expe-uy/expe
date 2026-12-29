"""Textos que trababan a alguien nuevo: el pie dice «Abriste esta página el…», «C/» se explica, se aclara que no es el Poder
Judicial, la portada dice de dónde salen los datos y el alta va sin la sigla. Valores escritos acá.
"""
import pathlib
import re

import pytest

import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_el_pie_dice_cuando_se_abrio_la_pagina_y_no_se_confunde_con_la_revision():
    assert textos.PAGINA_GENERADA == "Abriste esta página el {fecha}"
    for t in (textos.FICHA_CONSULTADO_HOY, textos.FICHA_CONSULTADO):
        assert "revisión" in t and "revisión" not in textos.PAGINA_GENERADA
    assert "actualizada" not in textos.PAGINA_GENERADA


def test_la_portada_dice_de_donde_salen_los_nombres_y_las_resoluciones():
    assert textos.PORTADA_PRIVACIDAD == ("De los expedientes, no guardamos los nombres de las partes ni el texto de las resoluciones: los "
                                         "traemos del Poder Judicial en el momento en que los mirás.")


def test_el_primer_punto_de_la_portada_esta_en_llano():
    for puntos in (textos.PORTADA_PUNTOS, textos.PORTADA_PUNTOS_CON_CORREO):
        titulo, frase = puntos[0]
        assert titulo == "Te avisamos sin que tengas que entrar a mirar"     # 6
        assert frase == "Te avisamos cuando se mueve tu expediente y cuando sale un edicto nuevo con el nombre que nos pidas."
        assert "onitoreo" not in frase and "Alertas" not in titulo


def test_el_alta_dice_seguir_y_no_buscar_y_el_rotulo_va_sin_sigla():
    assert textos.ALTA_CAMPO_IUE == "Número de expediente"
    assert "«IUE»" in textos.ALTA_AYUDA_IUE
    assert textos.ALTA_RP_BOTON_SEGUIR == "Buscar"  # Primero se busca, después se sigue
    alta = (RAIZ / "web/plantillas/alta.html").read_text(encoding="utf-8")
    assert "ALTA_RP_BOTON_SEGUIR" in alta and "ALTA_RP_BOTON_BUSCAR" not in alta
    # Edictos busca un nombre: ahí sigue «Buscar».
    assert "ALTA_RP_BOTON_BUSCAR" in (RAIZ / "web/plantillas/alta_edictos.html").read_text(encoding="utf-8")


def test_con_el_correo_elegido_la_linea_de_telegram_se_esconde():
    js = (RAIZ / "web/static/medios.js").read_text(encoding="utf-8")
    cuerpo = js[js.index("var abrir = function"):js.index("boton.addEventListener")]
    assert re.search(r"ayuda\.hidden = abierto;", cuerpo), "se esconde al abrir y vuelve al cerrar"
    assert 'seccion.querySelector(":scope > .ayuda")' in js, "la línea de la sección, no una del formulario"


def test_volver_del_recordatorio_dice_volver():
    assert textos.VOLVER == "Volver"
    app = (RAIZ / "web/app.py").read_text(encoding="utf-8")
    ruta = app[app.index("def audiencia_recordar"):app.index('@app.post("/v/<token>/renovar")')]
    assert ruta.count("volver_texto=textos.VOLVER") == 3, "el listo, el de sacar (B1329) y el error"

"""B928 (auditoría con una usuaria externa, bandeja 26/11/2026 12:00): textos sueltos que trababan a una usuaria nueva.

- Arriba «La última revisión en el Poder Judicial fue hoy a las …» y al pie «Página actualizada el …»: dos horas que se
  leían como contradictorias. El pie dice ahora lo que pasó del lado de la persona: «Abriste esta página el …».
- «C/» en la carátula: debajo, «“C/” quiere decir “contra”», solo si la carátula lo trae.
- El pie no decía si somos el Poder Judicial: dice «no es una página del Poder Judicial».
- La portada dice que no guardamos nombres ni resoluciones, y después la página los muestra: dice de dónde salen.
- El primer punto de la portada, en llano.
- El alta: el rótulo sin la sigla, el botón «Seguir este expediente», y la línea de Telegram escondida con el correo elegido.
- La confirmación del recordatorio vuelve con «Volver»: el enlace puede ser una resolución.
Los valores se escriben acá y no se leen de `textos` (14.3).
"""
import pathlib
import re

import pytest

import textos
from tests.test_b728_caratula_en_la_ficha import _armar, pj  # noqa: F401  (fixture)
from tests.test_web import fila, montar  # noqa: F401  (fixture)
from web import app as mod_app
from worker import chequeo

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_el_pie_dice_cuando_se_abrio_la_pagina_y_no_se_confunde_con_la_revision():
    assert textos.PAGINA_GENERADA == "Abriste esta página el {fecha}"
    for t in (textos.FICHA_CONSULTADO_HOY, textos.FICHA_CONSULTADO):
        assert "revisión" in t and "revisión" not in textos.PAGINA_GENERADA
    assert "actualizada" not in textos.PAGINA_GENERADA


@pytest.mark.parametrize("url", [None, "https://ejemplo.invalid/expe"])
def test_el_pie_dice_que_no_es_una_pagina_del_poder_judicial(url):
    pie = textos._textos_codigo(url)["pie"]
    assert "no es una página del Poder Judicial" in pie
    assert "ciudadana" not in pie


def test_la_ayuda_del_contra_sale_solo_si_la_caratula_trae_c_barra():
    assert textos.ayuda_caratula("INVENTADO, ANA C/ FICTICIO, BETO - DAÑOS") == "«C/» quiere decir «contra»."
    assert textos.ayuda_caratula("Inventado, Ana c/ Ficticio, Beto") == textos.CARATULA_CONTRA
    # Sin «C/», o con una barra que es de otra cosa: nada.
    for sin in ("INVENTADO, ANA - SUCESIÓN", "ABC/2026 INVENTADO", "VER HTTP://C/ALGO", "", None):
        assert textos.ayuda_caratula(sin) == "", sin


def test_la_ficha_lleva_la_ayuda_debajo_de_la_caratula(montar, pj):
    html = _armar(montar).get("/v/tok").get_data(as_text=True)
    ficha = html[html.index('class="ficha'):]
    assert '<p class="meta ficha__contra">«C/» quiere decir «contra».</p>' in ficha
    assert ficha.index("ficha__caratula") < ficha.index("ficha__contra") < ficha.index("ficha__juzgado")


def test_sin_c_barra_la_ficha_no_lleva_la_ayuda(montar, monkeypatch):
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, i, timeout=None: {
        "estado": "OK", "caratula": "INVENTADO, ANA - SUCESIÓN", "movimientos": [], "pedidos": 1})
    monkeypatch.setattr(mod_app.topes, "permitir_consulta", lambda conn: None)
    cliente, _ = montar(fila())
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "ficha__caratula" in html and "ficha__contra" not in html


def test_la_portada_dice_de_donde_salen_los_nombres_y_las_resoluciones():
    assert textos.PORTADA_PRIVACIDAD == ("No guardamos los nombres de las partes ni el texto de las resoluciones: los "
                                         "traemos del Poder Judicial en el momento en que los mirás.")


def test_el_primer_punto_de_la_portada_esta_en_llano():
    for puntos in (textos.PORTADA_PUNTOS, textos.PORTADA_PUNTOS_CON_CORREO):
        titulo, frase = puntos[0]
        assert titulo == "Te avisamos solos"
        assert frase.startswith("Miramos por vos si se mueve tu expediente y si aparece en un edicto el nombre que nos pidas")
        assert "onitoreo" not in frase and "Alertas" not in titulo


def test_el_alta_dice_seguir_y_no_buscar_y_el_rotulo_va_sin_sigla():
    assert textos.ALTA_CAMPO_IUE == "Número de expediente"
    assert "«IUE»" in textos.ALTA_AYUDA_IUE
    assert textos.ALTA_RP_BOTON_SEGUIR == "Seguir este expediente"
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
    assert ruta.count("volver_texto=textos.VOLVER") == 2, "el listo y el error"

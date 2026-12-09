"""B721: los textos para lo que la gente ya busca y no encuentra (chat de decisiones, 21/11/2026 15:00).

Los textos están escritos acá, no leídos de `textos.py`, para que el test compare contra lo aprobado. No hay páginas
nuevas: cambian la descripción de `/como-ver-un-expediente` y de `/edictos`, se juntan las dos secciones del número y
entra una pregunta frecuente sobre la consulta de audiencias.
"""
import re

import textos
from tests.test_web import montar  # noqa: F401  (fixture)

BASE = "https://ej.uy"  # la URL base del fixture `montar`
DESCRIPCIONES = {
    "/como-ver-un-expediente": ("Para ver un expediente judicial en Uruguay alcanza con su número (IUE): dónde figura, "
                                "cómo consultarlo gratis en la web del Poder Judicial y qué muestra."),
    "/edictos": ("Un edicto judicial es un aviso que publica el juzgado cuando no logra ubicar a una persona. Dónde se "
                 "publican en Uruguay y cómo buscar si hay uno con tu nombre."),
}
TITULOS = {
    "/como-ver-un-expediente": "Cómo ver un expediente judicial en Uruguay",
    "/edictos": "Qué es un edicto judicial y cómo buscar el tuyo",
}
SECCION_NUMERO = "¿Cómo saber el número de expediente?"
TEXTO_NUMERO = ("La IUE es el número que identifica a un expediente, con un código, un número y un año, por ejemplo "
                "1-12345/2025. Está en la citación que recibiste o en cualquier escrito del juicio. Si tenés abogado "
                "o defensor, también se lo podés pedir.")
PREGUNTA_AUDIENCIAS = "¿Cómo consulto las audiencias en el Poder Judicial?"
RESPUESTA_AUDIENCIAS = ("El Poder Judicial tiene una consulta pública de audiencias, donde se elige la materia, la "
                        "sede y un rango de fechas. expe no la usa para avisarte: si una resolución del expediente que "
                        "seguís cita una audiencia, te ofrecemos agregarla a tu calendario.")


def _html(montar, ruta):
    cliente, *_ = montar()
    r = cliente.get(ruta)
    assert r.status_code == 200, ruta
    return r.get_data(as_text=True)


def test_title_description_y_canonical_de_cada_pagina(montar):
    for ruta, desc in DESCRIPCIONES.items():
        h = _html(montar, ruta)
        assert re.findall(r'<meta name="description" content="([^"]+)"', h) == [desc], ruta
        assert re.findall(r'<link rel="canonical" href="([^"]+)"', h) == [BASE + ruta], ruta
        titulo = re.search(r"<title>(.*?)</title>", h, re.S).group(1)
        assert titulo.strip().startswith(TITULOS[ruta]), (ruta, titulo)


def test_el_numero_es_una_sola_seccion_con_el_titulo_de_la_busqueda(montar):
    h = _html(montar, "/como-ver-un-expediente")
    h2 = re.findall(r"<h2[^>]*>(.*?)</h2>", h)
    assert SECCION_NUMERO in h2
    assert "¿Qué es el número de expediente?" not in h2 and "¿Dónde figura el número?" not in h2
    secciones = dict(textos.PAGINA_VER_SECCIONES)
    assert " ".join(secciones[SECCION_NUMERO].split()) == TEXTO_NUMERO


def test_la_pregunta_de_la_consulta_de_audiencias(montar):
    for agrupada in (textos.FAQ_CON_EDICTOS_AGRUPADA, textos.FAQ_SIN_EDICTOS_AGRUPADA):
        preguntas = [p for p, _ in dict(agrupada)["Qué te avisamos y qué no"]]
        assert preguntas[preguntas.index(textos.PREGUNTA_AUDIENCIAS) + 1] == PREGUNTA_AUDIENCIAS
    respuesta = dict(textos.FAQ)[PREGUNTA_AUDIENCIAS]
    assert " ".join(respuesta.split()) == RESPUESTA_AUDIENCIAS
    h = _html(montar, "/faqs")
    assert PREGUNTA_AUDIENCIAS in h
    # La consulta respondió 403 el 21/11/2026: no se enlaza.
    assert "consultaaudiencias" not in h

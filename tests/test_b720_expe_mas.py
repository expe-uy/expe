"""B720: «¿expe es lo mismo que Expe+?», para quien llega buscando Expe+.

El texto está aprobado tal cual (chat de decisiones, 21/11/2026 15:00). La pregunta va en «Empezá por acá», justo
después de «¿Qué es expe y para qué sirve?», y enlaza a la dirección exacta de Expe+; el filtro de enlaces deja pasar
esa dirección y no el sitio entero.
"""
import re

import textos
from tests.test_web import montar  # noqa: F401  (fixture)

PREGUNTA = "¿expe es lo mismo que Expe+?"  # escrita acá: el test no lee la constante para compararla
RESPUESTA = ("No. expe sigue expedientes judiciales del Poder Judicial de Uruguay y avisa cuando se mueven. "
             "Si buscás Expe+, está en expe.edu.uy.")


def test_la_pregunta_va_despues_de_que_es_expe_en_empeza_por_aca():
    for agrupada in (textos.FAQ_CON_EDICTOS_AGRUPADA, textos.FAQ_SIN_EDICTOS_AGRUPADA):
        grupos = dict(agrupada)
        preguntas = [p for p, _ in grupos["Empezá por acá"]]
        assert preguntas[preguntas.index("¿Qué es expe y para qué sirve?") + 1] == PREGUNTA


def test_el_texto_es_el_aprobado_y_enlaza_a_expe_mas():
    respuesta = dict(textos.FAQ)[PREGUNTA]
    assert " ".join(textos.sin_enlaces(respuesta).replace(": https://www.expe.edu.uy", "").split()) == RESPUESTA
    assert "[expe.edu.uy](https://www.expe.edu.uy)" in respuesta
    assert "https://expe.edu.uy" not in respuesta  # sin `www` el enlace no abre (B1119)


def test_la_pagina_muestra_el_enlace(montar):
    cliente, *_ = montar()
    html = cliente.get("/faqs").get_data(as_text=True)
    assert PREGUNTA in html
    assert re.search(r'<a href="https://www\.expe\.edu\.uy" rel="noreferrer">expe\.edu\.uy</a>', html)


def test_el_filtro_deja_pasar_la_direccion_exacta_y_no_el_sitio(montar):
    """Pasa `https://www.expe.edu.uy` tal cual; otra dirección del mismo sitio, o el sitio con credenciales delante, queda
    como texto, igual que cualquier sitio ajeno (B593)."""
    cliente, *_ = montar()
    f = cliente.application.jinja_env.filters["parrafos"]
    assert '<a href="https://www.expe.edu.uy" rel="noreferrer">' in str(f("[x](https://www.expe.edu.uy)"))
    for ajena in ("[x](https://expe.edu.uy)", "[x](https://www.expe.edu.uy/otra)",
                  "[x](https://www.expe.edu.uy@sitio-falso.example)", "[x](https://sub.expe.edu.uy)"):
        assert "<a " not in str(f(ajena)), ajena

"""B943 (el responsable, chat de decisiones, 26/11/2026 17:46, sobre B929): sale «esto no reemplaza la citación del juzgado».

El responsable, textual: «No decir nada en particular… o bien decir que para mayor información contacte al abogado o al Juzgado».
Los tres textos que la decían (la caja de la audiencia con hora, la de la audiencia que se pasó y el pie de /audiencias)
ya no nombran la citación, y cierran con «Para más información, consultá con tu abogado o en el juzgado.»

Las esperas van letra por letra y no armadas con la constante (14.3)."""
from datetime import date, time

import textos
from tests.test_audiencias_web import CON_HORA, _pagina, _plano, falsas  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

CIERRE = "Para más información, consultá con tu abogado o en el juzgado."
IUE = "1-12345/2025"


def _sin_citacion(texto):
    assert "citación" not in texto and "reemplaza" not in texto, texto


def test_la_caja_con_hora_cierra_con_el_abogado_o_el_juzgado():
    frase = textos.audiencia_frase({"fecha": date(2099, 11, 3), "hora": time(10, 30), "anio_inferido": False,
                                    "fecha_anterior": None, "decreto_fecha": date(2099, 10, 1)})
    assert frase == ("Esta resolución convoca a una audiencia el martes 3 de noviembre de 2099 a las 10:30. "
                     "Verificá la fecha y la hora en la resolución. " + CIERRE)
    _sin_citacion(frase)


def test_la_audiencia_que_se_paso_cierra_igual():
    frase = textos.audiencia_frase({"fecha": date(2099, 11, 20), "hora": time(15, 30), "anio_inferido": False,
                                    "fecha_anterior": date(2099, 11, 3), "decreto_fecha": date(2099, 10, 10)})
    assert "se pasó al viernes 20 de noviembre de 2099 a las 15:30" in frase, frase
    assert frase.endswith("Verificá la fecha y la hora en la resolución. " + CIERRE)
    _sin_citacion(frase)


def test_el_pie_de_audiencias_en_el_bot_y_en_la_cuenta():
    lista = textos.audiencias_lista([{"alias": "divorcio", "iue": IUE, "fecha": date(2099, 11, 3), "hora": time(10, 30),
                                      "anio_inferido": False, "decreto_fecha": date(2099, 10, 1)}])
    assert lista.endswith("Verificá siempre en la resolución. Se borran cuando pasa la fecha. " + CIERRE)
    _sin_citacion(lista)
    _sin_citacion(textos.AUDIENCIAS_PIE)


def test_la_pagina_de_la_resolucion_no_nombra_la_citacion(montar, falsas):
    _, html = _pagina(montar, CON_HORA)
    plano = _plano(html)
    assert "Esta resolución convoca a una audiencia el martes 3 de noviembre de 2099 a las 10:30" in plano
    assert CIERRE in plano
    assert "no reemplaza la citación" not in plano

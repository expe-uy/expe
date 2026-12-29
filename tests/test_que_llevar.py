"""Dado vuelta por B1329: la caja de la audiencia ya no dice qué llevar ni cómo confirmar."""
import re
from datetime import date, time

import pytest

import textos
from tests.test_audiencias_web import CON_HORA, SIN_HORA, falsas  # noqa: F401 (fixture)
from tests.test_juzgado_a_la_vista import _caja, _plano, _resolucion, con_sede  # noqa: F401 (fixtures)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401 (fixtures)

AUD = {"fecha": date(2099, 11, 3), "hora": time(10, 0), "decreto_fecha": date(2099, 10, 1)}


@pytest.mark.parametrize("texto", [CON_HORA, SIN_HORA])
def test_la_caja_de_la_audiencia_no_dice_que_llevar_ni_como_confirmar(montar, falsas, con_sede, texto):
    caja = _caja(_resolucion(montar, texto), "audiencia")
    plano = _plano(caja)
    assert textos.AUDIENCIA_ENCABEZADO in plano, "la caja sale: el test no pasa por ausencia"
    for frase in ("Qué llevar", "cédula", "minutos antes", "papeles", "videoconferencia"):
        assert frase not in plano
    assert caja.count("<details") == caja.count('<details class="audiencia__agenda">'), "lo único plegado es el calendario"


def test_el_aviso_de_audiencia_ya_no_dice_que_llevar_ni_escribe_el_numero_en_la_primera_linea():
    """El aviso no aconseja; el que dice qué llevar es la caja de la página. El aviso entero está en `test_aviso_audiencia`."""
    for antes in ("semana", "dia", "hora"):
        t = textos.audiencia_recordatorio(antes, "mi juicio", AUD, "1-12345/2025")
        assert "cédula" not in t and "papel" not in t and "minutos" not in t
        assert not re.search(r"\d+-\d+/\d{4}", t.split("\n")[0])

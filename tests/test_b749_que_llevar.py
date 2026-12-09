"""B749 (B902, situaciones 1 y 2): la audiencia y el recordatorio dicen qué llevar y que conviene llegar con tiempo.

La lista sin mirar (`informes/b902/01-lista.md`) pide la cédula, el número del expediente anotado, los papeles que pida la
resolución y llegar unos 15 a 20 minutos antes. Las esperas van letra por letra y no armadas con la constante: un test
que compara contra la misma constante que verifica no puede fallar (14.3)."""
import re
from datetime import date, time

import pytest

import textos
from tests.test_audiencias_web import CON_HORA, SIN_AUDIENCIA, SIN_HORA, falsas  # noqa: F401  (fixture)
from tests.test_b747_juzgado_a_la_vista import _caja, _plano, _resolucion, con_sede, sin_sede  # noqa: F401  (fixtures)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

QUE_LLEVAR = ("Si es en la sede, llevá tu cédula de identidad y el número del expediente anotado, y llegá unos "
              "15 minutos antes para encontrar la sala.")
PAPELES = "Llevá también los papeles que pida la resolución."
AUD = {"fecha": date(2099, 11, 3), "hora": time(10, 0), "decreto_fecha": date(2099, 10, 1)}


@pytest.mark.parametrize("texto", [CON_HORA, SIN_HORA])
def test_la_caja_de_la_audiencia_dice_que_llevar_y_llegar_con_tiempo(montar, falsas, sin_sede, texto):
    plano = _plano(_caja(_resolucion(montar, texto), "audiencia"))
    assert f"{QUE_LLEVAR} {PAPELES}" in plano


def test_con_la_ficha_del_juzgado_va_despues_de_a_donde_ir(montar, falsas, con_sede):
    """Primero dónde es y agendar, a la vista; qué llevar va debajo, plegado (B1134)."""
    plano = _plano(_resolucion(montar, CON_HORA))
    assert plano.count(QUE_LLEVAR) == 1
    assert plano.index("Calle Inventada 123") < plano.index(textos.AUDIENCIA_CALENDARIO) < plano.index(QUE_LLEVAR)


def test_una_resolucion_sin_audiencia_no_lo_dice(montar, falsas, sin_sede):
    assert "llevá tu cédula" not in _plano(_resolucion(montar, SIN_AUDIENCIA))


def test_el_aviso_de_audiencia_ya_no_dice_que_llevar_ni_escribe_el_numero_en_la_primera_linea():
    """B1068 (el responsable): el aviso no aconseja; el que dice qué llevar es la caja de la página. El aviso entero está en `test_b1068_aviso_audiencia`."""
    for antes in ("semana", "dia", "hora"):
        t = textos.audiencia_recordatorio(antes, "mi juicio", AUD, "1-12345/2025")
        assert "cédula" not in t and "papel" not in t and "minutos" not in t
        assert not re.search(r"\d+-\d+/\d{4}", t.split("\n")[0])

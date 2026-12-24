"""B1021: los textos no prometen instantaneidad que la cadencia no cumple."""
import inspect
import re

import politicas
import textos


def test_cadencia_es_de_horas():
    assert politicas.HORAS_ENTRE_CHEQUEOS >= 1

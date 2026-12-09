"""B1021: los textos no prometen instantaneidad que la cadencia no cumple."""
import inspect
import re

import politicas
import textos


def test_cadencia_es_de_horas():
    assert politicas.HORAS_ENTRE_CHEQUEOS >= 1


def test_faq_no_promete_instante():
    fuente = inspect.getsource(textos)
    for linea in fuente.splitlines():
        if "avisarte" in linea or "te avisamos" in linea:
            assert not re.search(r"al instante|apenas", linea, re.I), linea
    assert "Telegram, que nos deja avisarte sin costo, varias veces al día" in fuente
    assert "Revisamos el sistema del Poder Judicial varias veces al día" in fuente

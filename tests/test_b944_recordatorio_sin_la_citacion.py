"""B944 (el responsable, chat de decisiones, 26/11/2026 16:32: «si cambialo x mi texto»): el recordatorio de la audiencia ya no dice
«si la citación del juzgado dice otra cosa, lo que vale es la citación», que hizo preguntar «¿qué citación?» en la auditoría
de los correos. Dice de dónde sale el dato y cierra igual que la caja de la audiencia (B943).

Las esperas van letra por letra y no armadas con la constante (14.3)."""
import pathlib
from datetime import date, time

import pytest

import textos

CIERRE = "Para más información, consultá con tu abogado o en el juzgado."
RAIZ = pathlib.Path(__file__).resolve().parent.parent


def _aud(hora):
    return {"fecha": date(2099, 11, 3), "hora": hora, "decreto_fecha": date(2099, 10, 1)}


@pytest.mark.parametrize("antes", ["semana", "dia", "hora"])
@pytest.mark.parametrize("hora", [time(10, 0), None])
@pytest.mark.parametrize("correo", [False, True])
def test_los_avisos_ya_no_llevan_ni_el_dato_ni_el_cierre_ni_la_citacion(antes, hora, correo):
    """B1068 (el responsable): «Se sacan todas las frases de la versión de antes»: de dónde sale el dato, «consultá con tu abogado», la
    cédula y los minutos, sede o videoconferencia y «consultá en el juzgado»."""
    t = textos.audiencia_recordatorio(antes, "mi juicio", _aud(hora), "1-12345/2025", None, None, "https://ej.uy/v/x/audiencia/u.ics",
                                      "https://ej.uy/v/x/decretos", correo=correo)
    for frase in ("El dato sale", CIERRE, "abogado", "cédula", "minutos", "sede", "videoconferencia", "consultá", "presencial", "citación", "lo que vale"):
        assert frase not in t, (frase, t)


def test_el_cierre_de_la_caja_de_la_audiencia_sigue_siendo_el_de_la_pagina():
    assert textos.AUDIENCIA_MAS_INFO == CIERRE


def test_ningun_texto_de_produccion_dice_lo_que_vale_es_la_citacion():
    archivos = [RAIZ / "textos.py", *sorted((RAIZ / "web").rglob("*.html")), *sorted((RAIZ / "bot").rglob("*.py")),
                *sorted((RAIZ / "sender").rglob("*.py"))]
    con_la_frase = [str(p.relative_to(RAIZ)) for p in archivos if "lo que vale es la citación" in p.read_text()]
    assert len(archivos) > 3 and con_la_frase == []

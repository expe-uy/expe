"""B929 (auditoría con una usuaria externa, bandeja 26/11/2026 12:00): la caja de la audiencia no se contradice.

Decía «La resolución dice que tenés que ir en persona.» y enseguida «si es en la sede o por videoconferencia» y «Si es en
la sede, llevá…». Con `en_persona`, las dos frases pierden la condición; sin `en_persona`, quedan como estaban (la
modalidad no la sabemos). La sede (dirección, mapa y teléfono) va dentro de la caja en los dos casos.

Las esperas van letra por letra y no armadas con la constante (14.3)."""
import pytest

from tests.test_audiencias_web import CON_HORA, SIN_HORA, falsas  # noqa: F401  (fixture)
from tests.test_b747_juzgado_a_la_vista import _caja, _plano, _resolucion, con_sede, sin_sede  # noqa: F401  (fixtures)
from tests.test_b910_audiencia_en_persona import ENCABEZADO, FIRMA, NO_PIDEN, PIDEN
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

EN_PERSONA = "La resolución dice que tenés que ir en persona."
DONDE_EN_PERSONA = "Para confirmar dónde es, consultá en el juzgado donde está el expediente."
LLEVAR_EN_PERSONA = ("Llevá tu cédula de identidad y el número del expediente anotado, y llegá unos 15 minutos antes "
                     "para encontrar la sala.")
DONDE_SIN_SABER = ("Para confirmar dónde es y si es en la sede o por videoconferencia, consultá en el juzgado donde está "
                   "el expediente.")
LLEVAR_SIN_SABER = ("Si es en la sede, llevá tu cédula de identidad y el número del expediente anotado, y llegá unos "
                    "15 minutos antes para encontrar la sala.")


def test_en_persona_la_caja_no_pregunta_la_modalidad(montar, falsas, con_sede):
    plano = _plano(_caja(_resolucion(montar, ENCABEZADO + PIDEN[0] + FIRMA), "audiencia"))
    assert EN_PERSONA in plano, "sin la línea de ir en persona el test no prueba nada"
    assert "videoconferencia" not in plano
    assert "Si es en la sede" not in plano
    assert DONDE_EN_PERSONA in plano and LLEVAR_EN_PERSONA in plano
    # Primero que hay que ir y la sede, a la vista; qué llevar y cómo confirmar, plegado debajo (B1134).
    assert (plano.index(EN_PERSONA) < plano.index("Calle Inventada 123, Villa Inventada")
            < plano.index(LLEVAR_EN_PERSONA) < plano.index(DONDE_EN_PERSONA))
    assert "9901" in plano


def test_en_persona_sin_datos_de_la_sede_tampoco_se_contradice(montar, falsas, sin_sede):
    plano = _plano(_caja(_resolucion(montar, ENCABEZADO + PIDEN[0] + FIRMA), "audiencia"))
    assert EN_PERSONA in plano
    assert "videoconferencia" not in plano and "Si es en la sede" not in plano
    assert LLEVAR_EN_PERSONA in plano


@pytest.mark.parametrize("texto", [CON_HORA, SIN_HORA, ENCABEZADO + NO_PIDEN["videoconferencia"] + FIRMA,
                                   ENCABEZADO + NO_PIDEN["optativo"] + FIRMA])
def test_sin_en_persona_la_caja_no_afirma_la_modalidad(montar, falsas, con_sede, texto):
    """Con duda, la caja sigue diciendo «si es en la sede»: nunca afirma que hay que ir sin que la resolución lo pida."""
    plano = _plano(_caja(_resolucion(montar, texto), "audiencia"))
    assert "convoca a una audiencia" in plano, "la caja sale igual: el test no prueba nada sin ella"
    assert EN_PERSONA not in plano
    assert DONDE_SIN_SABER in plano and LLEVAR_SIN_SABER in plano
    assert LLEVAR_EN_PERSONA not in plano.replace(LLEVAR_SIN_SABER, "")


def test_la_pagina_del_expediente_tampoco_se_contradice(montar, falsas, con_sede):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=ENCABEZADO + PIDEN[0] + FIRMA)
    html = cliente.get("/v/tok").get_data(as_text=True)
    if 'class="limite audiencia"' not in html:
        pytest.fail("la página del expediente no trae la caja de la audiencia: el test no prueba nada")
    plano = _plano(_caja(html, "audiencia"))
    assert EN_PERSONA in plano and "videoconferencia" not in plano and "Si es en la sede" not in plano

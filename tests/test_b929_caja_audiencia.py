"""B929, después de B1329: la caja ya no habla de la modalidad. Queda la línea de ir en persona, solo
cuando la resolución lo pide, y nada que la contradiga."""
import pytest

from tests.test_audiencias_web import CON_HORA, SIN_HORA, falsas  # noqa: F401  (fixture)
from tests.test_b747_juzgado_a_la_vista import _caja, _plano, _resolucion, con_sede  # noqa: F401  (fixtures)
from tests.test_b910_audiencia_en_persona import ENCABEZADO, FIRMA, NO_PIDEN, PIDEN
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

EN_PERSONA = "La resolución dice que tenés que ir en persona."


def test_en_persona_la_caja_lo_dice_y_no_pregunta_la_modalidad(montar, falsas, con_sede):
    plano = _plano(_caja(_resolucion(montar, ENCABEZADO + PIDEN[0] + FIRMA), "audiencia"))
    assert EN_PERSONA in plano
    assert "videoconferencia" not in plano and "Si es en la sede" not in plano


@pytest.mark.parametrize("texto", [CON_HORA, SIN_HORA, ENCABEZADO + NO_PIDEN["videoconferencia"] + FIRMA,
                                   ENCABEZADO + NO_PIDEN["optativo"] + FIRMA])
def test_sin_en_persona_la_caja_no_afirma_la_modalidad(montar, falsas, con_sede, texto):
    plano = _plano(_caja(_resolucion(montar, texto), "audiencia"))
    assert "convoca a una audiencia" in plano, "la caja sale igual: el test no prueba nada sin ella"
    assert EN_PERSONA not in plano

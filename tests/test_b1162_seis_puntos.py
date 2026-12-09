"""B1162 (bandeja 23:12, la 4203): una resolución de seis puntos con un informe de salud sin dueño se explica sin
atribuir, en lugar de descartarse; y sin resumen la página dice la frase de B1162. Texto inventado entero (R5)."""
import pytest

import llano_ia
import textos
from tests.test_b959_llano_ia import Modelo

SEIS = ("Montevideo, 3 de noviembre de 2099. RESUELVO: 1) Téngase presente lo informado. 2) Agréguese el informe médico "
        "sobre el tratamiento psiquiátrico. 3) Córrase vista a la contraparte. 4) Pásese a la oficina de audiencias. "
        "5) Fíjase audiencia para el 10 de diciembre de 2099. 6) Notifíquese.")

SIN_ATRIBUIR = ("1. El juzgado toma nota de lo que se informó.\n"
                "2. El juzgado agrega el informe médico sobre el tratamiento psiquiátrico.\n"
                "3. El juzgado le muestra lo agregado a la otra parte.\n"
                "4. El expediente pasa a la oficina de audiencias.\n"
                "5. El juzgado fija una audiencia para el 10 de diciembre de 2099.\n"
                "6. El juzgado ordena avisar a las partes.")


def test_seis_puntos_con_informe_de_salud_sin_dueno_salen_sin_atribuir():
    r = llano_ia.explicar(SEIS, Modelo(SIN_ATRIBUIR))
    assert (r.estado, r.motivo) == (llano_ia.OK, "")
    assert "informe médico sobre el tratamiento psiquiátrico" in r.texto


@pytest.mark.parametrize("cambio", ["el informe médico sobre su tratamiento", "el informe médico del tratamiento psiquiátrico que sigue la otra parte"])
def test_el_punto_con_atribucion_no_se_muestra(cambio):
    """Desde B1219 se descarta ese punto y no los seis."""
    salida = SIN_ATRIBUIR.replace("el informe médico sobre el tratamiento psiquiátrico", cambio)
    r = llano_ia.explicar(SEIS, Modelo(salida))
    assert cambio not in r.texto and r.texto.splitlines()[1] == textos.llano_punto_sin_explicar(2)


def test_el_prompt_prohibe_la_atribucion_en_los_puntos():
    assert "«su»" in llano_ia.PROMPT and "informe sobre el trastorno" in llano_ia.PROMPT


def test_la_frase_sin_resumen_de_b1162():
    assert textos.LLANO_IA_SIN_RESUMEN == ("No pudimos explicar esta resolución sin riesgo de equivocarnos. "
                                           "Leé el texto o consultá con tu abogado.")
    assert "Por el momento" not in textos.LLANO_IA_SIN_RESUMEN

"""B1159 (B1154): el resumen mostraba quién tiene que ir, «pierde el juicio», «en su sede» y la parte cambiada sin que el
texto lo dijera. Textos inventados enteros (R5)."""
import pytest

import llano_ia
from tests.test_b959_llano_ia import Modelo

AUDIENCIA = ("Montevideo, 3 de setiembre de 2026. Señálase audiencia para el día 3 de noviembre de 2099 a la hora "
             "10.30, oficiándose a ETEC. Notifíquese.")
INTIMA = ("Intímase a la parte actora a presentar la partida de nacimiento en el término de diez días, bajo "
          "apercibimiento de archivo. Notifíquese.")


@pytest.mark.parametrize("original, salida, motivo", [
    (AUDIENCIA, "El juzgado fija una audiencia. Las partes tienen que ir en persona.", llano_ia.IR_QUE_NO_DICE),
    (AUDIENCIA, "El juzgado fija una audiencia. Las partes deberán concurrir.", llano_ia.IR_QUE_NO_DICE),
    (AUDIENCIA, "El juzgado fija una audiencia. La parte que no vaya pierde el juicio.", llano_ia.PERDIDA_QUE_NO_DICE),
    (INTIMA, "El juzgado le pide la partida a la parte que demandó. Si no la presenta, pierde el juicio.",
     llano_ia.PERDIDA_QUE_NO_DICE),
    (INTIMA, "El juzgado le pide la partida a la parte que demandó. Si no, perderá ese derecho.",
     llano_ia.PERDIDA_QUE_NO_DICE),
    (AUDIENCIA, "El juzgado fija una audiencia en su sede.", llano_ia.LUGAR_QUE_NO_DICE),
    (INTIMA, "El juzgado le exige a la parte demandada que presente la partida de nacimiento.", llano_ia.OTRA_PARTE),
    ("Intímase al demandado a presentar la partida de nacimiento y notifíquese.",
     "El juzgado le pide a la parte que demandó que presente la partida de nacimiento.", llano_ia.OTRA_PARTE),
])
def test_lo_agregado_se_descarta(original, salida, motivo):
    r = llano_ia.explicar(original, Modelo(salida))
    assert (r.estado, r.motivo, r.texto) == (llano_ia.DESCARTADO, motivo, "")


@pytest.mark.parametrize("original, salida", [
    ("Convócase a las partes a audiencia, a la que deberán comparecer personalmente.",
     "El juzgado llama a una audiencia. Las partes tienen que ir en persona."),
    ("Intímase a la parte a contestar bajo apercibimiento de decaimiento del derecho.",
     "El juzgado le pide a la parte que conteste. Si no contesta, pierde ese derecho."),
    ("Señálase audiencia a celebrarse en la Sede y notifíquese a las partes.",
     "El juzgado fija una audiencia en la sede y manda avisar a las partes."),
    (INTIMA, "El juzgado le exige a la parte que demandó que presente la partida de nacimiento."),
    ("De lo que pide la actora, traslado a la parte demandada.",
     "El juzgado le manda a la parte demandada lo que pide la parte que demandó."),
    ("De la demanda, traslado por el término legal.",
     "El juzgado le manda la demanda a la parte demandada para que conteste en el plazo que marca la ley."),
    (INTIMA, "El juzgado pide a la parte que demandó la partida. Tiene que presentarla en diez días."),
])
def test_lo_que_el_texto_dice_pasa(original, salida):
    assert llano_ia.verificar(salida, original) == ""

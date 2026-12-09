"""B979 (el responsable, bandeja 30/11/2026 09:29): tres chequeos de claridad pasan a `llano_ia.verificar` como descarte.

Sobre los 35 resúmenes de la tanda `b959-5` dieron 0 («limpio en todos»): futuro del subjuntivo, oración con dos
gerundios y palabra de juzgado sin traducir en su oración. Si alguien los saca de `verificar`, estos tests fallan.
Textos inventados enteros (R5)."""
import claridad as cl
import llano_ia
from tests.taller_marca import solo_en_el_taller

ORIGINAL = ("Se da traslado de la demanda a la parte demandada por el plazo de 20 días. Si compareciere, podrá "
            "contestar. Se fija audiencia para el 3 de marzo.")
BUENO = "El juzgado le avisa a la otra parte de la demanda y le da 20 días para contestar."


def test_el_resumen_limpio_pasa():
    assert llano_ia.verificar(BUENO, ORIGINAL) == ""


def test_futuro_del_subjuntivo_se_descarta():
    s = "Si la otra parte compareciere, el juzgado le da 20 días para contestar."
    assert llano_ia.verificar(s, ORIGINAL) == "futuro del subjuntivo"


def test_dos_gerundios_en_una_oracion_se_descartan():
    s = "El juzgado avisa pidiendo que conteste y dando 20 días para hacerlo."
    assert llano_ia.verificar(s, ORIGINAL) == "dos gerundios en una oracion"


def test_un_gerundio_solo_pasa():
    assert llano_ia.verificar("El juzgado le da 20 días a la otra parte, avisando de la demanda.", ORIGINAL) == ""


def test_palabra_de_juzgado_sin_traducir_se_descarta():
    s = "El juzgado da traslado de la demanda y le da 20 días a la otra parte."
    assert llano_ia.verificar(s, ORIGINAL) == "palabra de juzgado sin traducir"


def test_palabra_de_juzgado_traducida_en_su_oracion_pasa():
    s = "El juzgado da traslado (le manda la demanda a la otra parte) y le da 20 días para contestar."
    assert llano_ia.verificar(s, ORIGINAL) == ""


def test_las_formas_que_no_son_futuro_ni_gerundio_no_se_marcan():
    assert not cl.futuro_subjuntivo("Quiere que prefiera declarar cuando pueda.")
    assert not cl.gerundio_doble("Cuando llegue el comando, mando el aviso.")


@solo_en_el_taller
def test_el_script_de_medicion_usa_la_misma_definicion():
    from scripts import b979_claridad as b
    assert b.FUTURO_SUBJUNTIVO is cl.FUTURO_SUBJUNTIVO and b.PALABRAS_DE_JUZGADO is cl.PALABRAS_DE_JUZGADO

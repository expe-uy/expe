"""Los abogados del cabezal (B84).

Los nombres de estos casos son inventados enteros (R5): el campo real trae
nombres de terceros y no entra al repo ni en un test. Lo que se copia de lo
medido es la FORMA —el prefijo, la coma separadora, la coma final colgando y
las tres maneras de escribir las mayúsculas—, que es lo único que el parseo
tiene que aguantar.
"""

import abogados


def test_un_solo_abogado_con_el_prefijo_y_la_coma_colgando():
    assert abogados.leer("Dr/Dra. Ramona QUINTANILLA,") == ("Ramona Quintanilla",)


def test_varios_en_el_mismo_campo():
    campo = "Dr/Dra. NIEVES ARAMBURU, Dr/Dra. Anselmo Peñarol,"
    assert abogados.leer(campo) == ("Nieves Aramburu", "Anselmo Peñarol")


def test_lo_que_ya_viene_mezclado_no_se_toca():
    """El juzgado eligió cómo escribirlo y nosotros no sabemos más que él."""
    assert abogados.leer("Dr/Dra. Anselmo McLeod,") == ("Anselmo McLeod",)


def test_las_particulas_quedan_en_minuscula_cuando_no_abren():
    assert abogados.leer("Dr/Dra. RAMONA DE LA QUINTANILLA,") == (
        "Ramona de la Quintanilla",)


def test_una_particula_que_abre_el_nombre_va_con_mayuscula():
    assert abogados.leer("Dr/Dra. DE LA QUINTANILLA RAMONA,") == (
        "De la Quintanilla Ramona",)


def test_sin_prefijo_se_parte_por_coma():
    """El respaldo, que es la regla que quedó escrita al medir."""
    assert abogados.leer("NIEVES ARAMBURU, Anselmo Peñarol") == (
        "Nieves Aramburu", "Anselmo Peñarol")


def test_el_prefijo_manda_sobre_la_coma():
    """Un nombre en la forma «APELLIDO, Nombre» partido por coma daría DOS
    abogados donde hay uno, y con el rótulo al lado eso le atribuye a una parte
    un abogado que no tiene. El prefijo es la marca que separa de verdad."""
    assert abogados.leer("Dr/Dra. ARAMBURU, NIEVES,") == ("Aramburu, Nieves",)


def test_un_campo_vacio_no_da_ningun_nombre():
    for vacio in (None, "", "   ", ","):
        assert abogados.leer(vacio) == (), vacio


def test_el_campo_del_demandado_es_abogado_demandante():
    """EL NOMBRE DEL TAG ESTÁ DADO VUELTA (14.3). Rotular por el nombre del
    campo mostraría al abogado de la contraparte como propio."""
    actor, demandado = abogados.de({
        "abogado_actor": "Dr/Dra. Ramona QUINTANILLA,",
        "abogado_demandante": "Dr/Dra. NIEVES ARAMBURU, Dr/Dra. Anselmo Peñarol,"})
    assert actor == ("Ramona Quintanilla",)
    assert demandado == ("Nieves Aramburu", "Anselmo Peñarol")


def test_una_respuesta_sin_los_campos_no_rompe():
    assert abogados.de({}) == ((), ())
    assert abogados.de(None) == ((), ())

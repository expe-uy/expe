"""B366: una coincidencia es una persona, no dos palabras cercanas.

TODO ES INVENTADO ENTERO Y POR ESTRUCTURA (R5, R8): ninguna persona, ninguna IUE
y ninguna carátula salen de un edicto real. Los apellidos son TORRES, MONTES,
PAREDES y LUGONES, y los nombres Alfa, Beta, Gama, Delta, Epsilon y Zeta.

Los cuatro casos de la fila (A6-b) más los bordes de cada separador y de cada
barrera, porque una mutación sobre un separador solo se pone roja si hay un test
cuya respuesta depende de ESE separador y de ningún otro.
"""
from tests.taller_marca import solo_en_el_taller
import pytest

import edictos
import tanda_edictos

IUE = "IUE 999-99999/2099"


def _entrada(texto):
    return edictos.entradas(texto + "\nEdicto Nro. 700 - Aviso Nro. 7700")[0]


def _hallazgo(texto, apellidos, nombres):
    """(coincide como persona, aparece con sus palabras sueltas)."""
    e = _entrada(texto)
    fuertes = edictos.buscar([e], apellidos, nombres)
    todas = edictos.buscar([e], apellidos, nombres, con_debiles=True)
    return bool(fuertes), bool(todas) and not fuertes


# --- (a) el cuerpo, con grupos de padrón -------------------------------------

PADRONES = ("Cítese a los herederos. Padrón 101: Alfa, Beta y Gama TORRES; "
            "padrón 202: Delta, Epsilon y Zeta MONTES.")


def test_a_el_apellido_de_un_padron_y_el_nombre_del_siguiente_no_son_una_persona():
    assert _hallazgo(PADRONES, "Torres", "Delta") == (False, True)


def test_a_la_persona_que_si_esta_en_su_grupo_es_fuerte():
    assert _hallazgo(PADRONES, "Torres", "Gama") == (True, False)
    assert _hallazgo(PADRONES, "Montes", "Zeta") == (True, False)


@pytest.mark.parametrize("corte", [";", ".", "padrón", "autos", "7"],
                         ids=["punto_y_coma", "punto", "padron", "autos", "numero"])
def test_cada_barrera_del_cuerpo_corta_el_grupo(corte):
    """Con una frase de cuatro palabras que la barrera parte en dos. Sin la
    barrera sería UNA parte de cuatro palabras y saldría fuerte."""
    # TERMINA EN UN NÚMERO a propósito: es lo que corta la frase del cierre
    # «Edicto Nro.», que si no se le pegaría y la dejaría de más de cinco palabras
    # con o sin la barrera que se está probando.
    texto = f"Gama TORRES {corte} Delta MONTES 5."
    assert _hallazgo(texto, "Torres", "Delta") == (False, True), corte


# --- (b) carátula de sucesión: dos causantes unidos por «y» -------------------

def test_b_dos_causantes_unidos_por_y_no_son_una_persona():
    texto = f"en autos caratulados: ALFA TORRES y BETA MONTES {IUE} Cítese."
    assert _hallazgo(texto, "Montes", "Alfa") == (False, True)
    assert _hallazgo(texto, "Torres", "Alfa") == (True, False)


def test_b_la_caratula_se_juzga_por_sus_partes_y_no_tambien_por_el_cuerpo():
    """SIN MARCADOR la carátula es lo que queda antes de la IUE, y esa misma
    línea entera es un grupo del cuerpo de cinco palabras: si el cuerpo se
    tomara desde el principio, el nombre de un causante y el apellido del otro
    saldrían fuertes por ahí."""
    texto = f"ALFA TORRES y BETA MONTES\n{IUE} Cítese a herederos."
    assert edictos.caratula(_entrada(texto).texto) == "ALFA TORRES y BETA MONTES"
    assert _hallazgo(texto, "Montes", "Alfa") == (False, True)


# --- (c) carátula de disolución conyugal: dos cónyuges ------------------------

def test_c_dos_conyuges_no_son_una_persona():
    texto = f"en autos caratulados: DELTA PAREDES - EPSILON LUGONES {IUE} Cítese."
    assert _hallazgo(texto, "Lugones", "Delta") == (False, True)
    assert _hallazgo(texto, "Paredes", "Delta") == (True, False)


# --- (d) carátula de remate: una sola persona ---------------------------------

def test_d_una_sola_persona_con_nombre_y_segundo_apellido_es_fuerte():
    """`ACTOR c/ APELLIDO APELLIDO, NOMBRE`: el actor largo NO es parte de la
    persona. Sin el corte de «c/» la parte entera pasaría de cinco palabras."""
    texto = (f"en autos caratulados: SOCIEDAD ANONIMA INVENTADA c/ LUGONES PAREDES, ZETA"
             f" {IUE} Cítese.")
    assert _hallazgo(texto, "Paredes", "Zeta") == (True, False)


# --- el corte de las seis palabras --------------------------------------------

def test_una_parte_de_seis_o_mas_palabras_no_alcanza_por_contencion_sola():
    """Puede contener dos personas. Con cinco, sí; con seis, no."""
    cinco = f"en autos caratulados: ALFA BETA LUGONES PAREDES, ZETA {IUE} Cítese."
    seis = f"en autos caratulados: ALFA BETA GAMA LUGONES PAREDES, ZETA {IUE} Cítese."
    assert _hallazgo(cinco, "Paredes", "Zeta") == (True, False)
    assert _hallazgo(seis, "Paredes", "Zeta") == (False, True)


# --- el resultado trae la marca y las fuertes van primero ---------------------

def test_con_debiles_trae_las_dos_clases_y_las_fuertes_primero():
    """Un mismo nombre con una aparición débil ANTES de una fuerte: la fuerte
    sale primero, y cada una dice qué es."""
    debil = _entrada(f"en autos caratulados: ALFA MONTES y BETA TORRES {IUE} Cítese.")
    fuerte = _entrada(f"en autos caratulados: ALFA TORRES {IUE} Cítese.")
    assert edictos.buscar([debil, fuerte], "Torres", "Alfa") == [fuerte]
    todas = edictos.buscar([debil, fuerte], "Torres", "Alfa", con_debiles=True)
    assert todas == [fuerte, debil]
    assert [e.fuerte for e in todas] == [True, False]


def test_el_buscador_por_nombre_no_trae_debiles_si_no_se_lo_piden():
    buscador = edictos.PorNombre("Torres", "Delta")
    e = _entrada(PADRONES)
    assert buscador.buscar([e]) == []
    assert [x.fuerte for x in buscador.buscar([e], con_debiles=True)] == [False]


# --- LOS AVISOS SALEN SOLO CON COINCIDENCIA FUERTE ----------------------------

def test_la_tanda_no_ve_una_coincidencia_debil():
    """`tanda_edictos._buscar_en` es el camino de los avisos de `vigilar` y del
    rastreo. Un aviso falso a quien busca su propio nombre es el peor error del
    producto: lo que la tanda recibe son las FUERTES y nada más."""
    debil = _entrada(PADRONES)
    fuerte = _entrada("Cítese. Delta TORRES.")
    hallado = tanda_edictos._buscar_en(iter([debil, fuerte]),
                                       [(0, "Torres", "Delta"), (1, "Torres", "Zeta")])
    assert list(hallado) == [0], "solo el nombre que tiene una coincidencia fuerte"
    assert tanda_edictos._buscar_en([debil], [(0, "Torres", "Delta")]) == {}


def test_una_busqueda_hacia_atras_conserva_las_debiles_hasta_que_haya_donde_plegarlas():
    """B417 es el que las pliega. Mientras tanto la búsqueda al pedirla NO las
    saca: sacarlas diría «no apareció» de algo que sí aparece. Y el aviso que
    llega solo, que es el otro plan de la misma lectura, no las recibe."""
    debil = _entrada(PADRONES)
    pedidos = [(0, "Torres", "Delta"), (1, "Torres", "Zeta")]
    assert list(tanda_edictos._buscar_en([debil], pedidos, rastreos=frozenset({0}))) == [0]
    assert tanda_edictos._buscar_en([debil], pedidos, rastreos=frozenset({0, 1})).keys() == {0, 1}


# --- B418 (1): UNA CARÁTULA CON SALTOS DE LÍNEA SE PARTE IGUAL ----------------
# El PJ rompe la carátula en renglones donde quiere, y el separador queda pegado
# a un salto: «ALFA TORRES y⏎BETA MONTES». Sin normalizar, « y » no coincide, la
# parte es una sola de cinco palabras y el caso (b) de la fila salía FUERTE.

@pytest.mark.parametrize("separador", ["y", "Y", "-", "c/", "C/"])
@pytest.mark.parametrize("como", [" {s}\n", "\n{s} ", "\n{s}\n", "\r\n{s}\r\n", "  {s}\t"],
                         ids=["salto_despues", "salto_antes", "salto_a_los_dos_lados",
                              "crlf", "espacios_y_tabulador"])
def test_los_separadores_de_parte_cortan_aunque_haya_un_salto_de_linea(separador, como):
    from partes_edictos import partes
    caratula = "ALFA TORRES" + como.format(s=separador) + "BETA MONTES"
    assert partes(caratula) == ["ALFA TORRES", "BETA MONTES"], repr(caratula)


def test_el_punto_y_coma_corta_aunque_este_pegado_a_un_salto():
    from partes_edictos import partes
    assert partes("ALFA TORRES;\nBETA MONTES") == ["ALFA TORRES", "BETA MONTES"]


def test_b_con_saltos_de_linea_dos_causantes_siguen_siendo_dos_personas():
    """El caso (b) de la fila tal como lo trae el PJ, con el renglón cortado
    justo en la «y»: el nombre de uno con el apellido del otro es DÉBIL."""
    texto = f"en autos caratulados: ALFA TORRES y\nBETA MONTES {IUE} Cítese."
    assert _hallazgo(texto, "Montes", "Alfa") == (False, True)
    assert _hallazgo(texto, "Torres", "Alfa") == (True, False)


def test_c_con_saltos_de_linea_dos_conyuges_siguen_siendo_dos_personas():
    texto = f"en autos caratulados: DELTA PAREDES\n-\nEPSILON LUGONES {IUE} Cítese."
    assert _hallazgo(texto, "Lugones", "Delta") == (False, True)


def test_un_nombre_partido_en_dos_renglones_sigue_siendo_una_persona():
    """El salto entre el nombre y el apellido de UNA misma parte no la parte: se
    normaliza a un espacio y la contención sigue valiendo."""
    texto = f"en autos caratulados: ALFA\nTORRES {IUE} Cítese."
    assert _hallazgo(texto, "Torres", "Alfa") == (True, False)


# --- B418 (2): LO QUE VA ANTES DE LA CARÁTULA TAMBIÉN ES CANDIDATO ------------
# El juzgado nombra a veces a la persona ANTES de decir los autos («Cítese a ALFA
# TORRES en los autos caratulados…»): esa es la persona del edicto, y solo se
# miraba lo que venía después de la IUE.

def test_una_persona_nombrada_antes_de_la_caratula_es_fuerte():
    texto = (f"Cítese a ALFA TORRES. En autos caratulados: OTRA PERSONA MONTES"
             f" {IUE} Cítese.")
    assert _hallazgo(texto, "Torres", "Alfa") == (True, False)


def test_una_persona_nombrada_antes_de_una_caratula_sin_marcador_es_fuerte():
    """SIN MARCADOR la carátula son las líneas cortas pegadas a la IUE, y lo que
    queda arriba es el texto anterior."""
    texto = f"Cítese a ALFA TORRES.\nOTRA PERSONA MONTES\n{IUE} Cítese."
    assert edictos.caratula(_entrada(texto).texto) == "OTRA PERSONA MONTES"
    assert _hallazgo(texto, "Torres", "Alfa") == (True, False)


def test_el_texto_anterior_no_junta_el_nombre_de_uno_con_el_apellido_de_otro():
    """Lo anterior se corta por las mismas barreras que el cuerpo: el apellido de
    una frase y el nombre de la siguiente no son una persona."""
    texto = (f"Cítese a ALFA TORRES; y a BETA MONTES. En autos caratulados: OTRA"
             f" PERSONA PAREDES {IUE} Cítese.")
    assert _hallazgo(texto, "Torres", "Beta") == (False, True)


# --- B420: LA REGLA DEL CUERPO, MISMO GRUPO ENTRE BARRERAS Y A MENOS DE N -----
# Un grupo del cuerpo casi nunca tiene cinco palabras o menos, y con el corte de
# seis el 91 % de las personas nombradas ahí quedaba sin aviso.

FRASE_LARGA = ("Cítese: el juzgado cita y emplaza por el término de treinta días"
               " a TORRES, ALFA, quien deberá comparecer.")


def test_b420_una_frase_larga_del_juzgado_con_la_persona_es_fuerte():
    """El grupo tiene más de cinco palabras (con la regla de la carátula sería
    débil) y las dos buscadas quedan a una palabra de distancia."""
    assert len(edictos.palabras(FRASE_LARGA)) > 5
    assert _hallazgo(FRASE_LARGA, "Torres", "Alfa") == (True, False)


def test_b420_una_lista_de_hermanos_en_un_grupo_sale_fuerte_y_es_comportamiento_conocido():
    """COMPORTAMIENTO CONOCIDO Y ACEPTADO (decisión del 19/10/2026): en «Alfa
    TORRES y Beta MONTES» el nombre de uno y el apellido del otro no son una
    persona, y sale fuerte igual, porque están en un solo grupo y a menos de N
    palabras. Se eligió el aviso de más: en un edicto el silencio pesa más. Si
    este test se pone rojo, alguien cambió esa decisión."""
    texto = "Cítese a Alfa TORRES y Beta MONTES, herederos."
    assert _hallazgo(texto, "Montes", "Alfa") == (True, False)
    assert _hallazgo(texto, "Torres", "Alfa") == (True, False)


def test_b420_dos_grupos_de_padron_siguen_siendo_debiles_aunque_esten_cerca():
    """El caso original: estaban a cinco palabras, así que la proximidad sola no
    lo resuelve; lo resuelven las barreras."""
    assert _hallazgo(PADRONES, "Torres", "Delta") == (False, True)


def test_b420_dentro_del_grupo_la_distancia_tiene_que_ser_menor_que_n():
    """Mismo grupo, sin ninguna barrera, pero las dos palabras buscadas quedan
    separadas por N o más palabras: no es una persona. Con N-1 entre medio, sí."""
    import politicas
    n = politicas.PALABRAS_ENTRE_PARTES_EDICTOS
    relleno = lambda k: " ".join(["palabra"] * k)
    lejos = f"Cítese a TORRES {relleno(n)} ALFA para comparecer."
    cerca = f"Cítese a TORRES {relleno(n - 1)} ALFA para comparecer."
    assert _hallazgo(lejos, "Torres", "Alfa") == (False, False)
    assert _hallazgo(cerca, "Torres", "Alfa") == (True, False)


def test_b420_la_caratula_no_cambia_una_parte_de_seis_palabras_sigue_debil():
    seis = f"en autos caratulados: ALFA BETA GAMA LUGONES PAREDES, ZETA {IUE} Cítese."
    assert _hallazgo(seis, "Paredes", "Zeta") == (False, True)


def test_b420_la_distancia_se_mide_dentro_del_grupo_y_no_cruzando_una_barrera():
    """El único caso donde la distancia del grupo decide algo que la zona no
    decidió ya: un grupo con las dos palabras LEJOS entre sí y, del otro lado de
    una barrera, una de ellas pegada a la otra. La proximidad cruzando la
    barrera hace que el edicto coincida (débil); el grupo, por sí solo, no es una
    persona."""
    import politicas
    n = politicas.PALABRAS_ENTRE_PARTES_EDICTOS
    relleno = " ".join(["palabra"] * n)
    texto = f"Cítese a TORRES {relleno} ALFA; TORRES para comparecer."
    assert _hallazgo(texto, "Torres", "Alfa") == (False, True)


# --- B426: el instrumento mide el cuerpo, como lo juzga la producción ---------

def _medidor():
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
    import medir_personas
    return medir_personas


@solo_en_el_taller
def test_b426_el_instrumento_no_arma_una_persona_a_traves_de_un_numero():
    # «Alfa TORRES» + número + «Beta» + «MONTES»: sin cortar en el número saldría
    # una persona armada a través de él (Beta TORRES no existe en el texto).
    e = _entrada("Cítese a Alfa 12345 Beta TORRES y a Gama MONTES.")
    assert [p for p in _medidor().personas_del_cuerpo(e)
            if p == (("Alfa",), ("TORRES",))] == []
    assert (("Beta",), ("TORRES",)) in _medidor().personas_del_cuerpo(e)


@solo_en_el_taller
def test_b426_el_instrumento_no_cuenta_las_personas_de_la_caratula():
    texto = ("Autos caratulados \"TORRES, Alfa c/ MONTES, Beta\" IUE 999-99999/2099. "
             "Cítese a Gama PAREDES.")
    e = _entrada(texto)
    c, _antes, _fin = edictos._caratula_con_contexto(e.buscable)
    assert c, "el fixture debe tener carátula"
    pers = _medidor().personas_del_cuerpo(e)
    assert (("Gama",), ("PAREDES",)) in pers
    assert (("Alfa",), ("TORRES",)) not in pers
    assert (("Beta",), ("MONTES",)) not in pers

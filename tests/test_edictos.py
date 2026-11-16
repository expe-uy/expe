"""
El núcleo del seguimiento de edictos, con una publicación inventada.

Los nombres y los números son inventados enteros (R5). La forma sigue la
medición del 14/09/2026: "APELLIDOS, NOMBRE" y el cierre "Edicto Nro. - Aviso Nro.".
"""

import pytest

import edictos
import politicas

PUBLICACION = """JUZGADO LETRADO DE EJEMPLO
RODRIGUEZ SILVA, MARIA (IUE 2-12345/2099)
Emplázase a quien corresponda. Edicto Nro. 101 - Aviso Nro. 9001
PEREZ INVENTADO, JUAN (IUE 2-12346/2099) Última Publicación
Edicto Nro. 102 - Aviso Nro. 9002
GOMEZ RODRIGUEZ, ANA SILVANA (IUE 2-12347/2099)
Edicto Nro. 103 - Aviso Nro. 9003
texto suelto sin cierre"""


def test_parte_la_publicacion_en_entradas_y_marca_la_ultima():
    lista = edictos.entradas(PUBLICACION)
    assert [(e.edicto, e.aviso, e.ultima) for e in lista] == [
        (101, 9001, False), (102, 9002, True), (103, 9003, False)]
    assert "texto suelto" not in lista[-1].texto


def test_coinciden_todos_los_apellidos_y_el_primer_nombre():
    """LA MEDICIÓN: "RODRIGUEZ SILVA, MARIA" es como se escribe a quien declara
    "María Fernanda Rodríguez Silva". Exigir todas las palabras no lo encontraba."""
    lista = edictos.entradas(PUBLICACION)
    encontradas = edictos.buscar(lista, "Rodríguez Silva", "María Fernanda")
    assert [e.edicto for e in encontradas] == [101]


def test_las_palabras_son_enteras():
    """SILVA no es SILVANA."""
    lista = edictos.entradas(PUBLICACION)
    assert edictos.buscar(lista, "Rodríguez Silva", "Ana") == []


def test_todo_tiene_que_estar_en_la_misma_entrada():
    """Apellidos de una entrada y nombre de otra no suman una coincidencia."""
    lista = edictos.entradas(PUBLICACION)
    assert edictos.buscar(lista, "Rodríguez Silva", "Juan") == []


def test_el_primer_nombre_es_el_que_se_declaro_primero():
    lista = edictos.entradas(PUBLICACION)
    assert edictos.buscar(lista, "Rodríguez Silva", "Fernanda María") == []


def test_hacen_falta_apellido_y_nombre_y_un_solo_apellido_se_advierte():
    assert edictos.validar("", "María") == (edictos.SIN_APELLIDOS, None)
    assert edictos.validar("Rodríguez", "  ") == (edictos.SIN_NOMBRES, None)
    assert edictos.validar("Rodríguez", "María") == (None, edictos.UN_SOLO_APELLIDO)
    assert edictos.validar("Rodríguez Silva", "María") == (None, None)


def test_la_advertencia_de_un_apellido_no_cuenta_particulas():
    """"de la Fuente" y "Di Marco" son un apellido, aunque sean varias palabras."""
    assert edictos.validar("de la Fuente", "Juan") == (None, edictos.UN_SOLO_APELLIDO)
    assert edictos.validar("Di Marco", "Lucía") == (None, edictos.UN_SOLO_APELLIDO)
    assert edictos.validar("Pérez de la Fuente", "Juan") == (None, None)


def _una(texto):
    # CON PUNTO ANTES DEL CIERRE (B366): la coincidencia fuerte mira el grupo del
    # cuerpo entre barreras, y sin el punto «Edicto Nro» se le pegaba a la frase
    # y la volvía una parte de más de cinco palabras, como no pasa en un edicto.
    return edictos.entradas(texto + ". Edicto Nro. 900 - Aviso Nro. 9900")


def test_una_particula_que_el_edicto_omite_no_pierde_el_edicto():
    """La falla más cara del feature (sección 5): "de la Fuente, Juan" no
    encontraba "FUENTE, JUAN"."""
    assert edictos.buscar(_una("Emplázase a FUENTE, JUAN"), "de la Fuente", "Juan")


def test_una_particula_que_la_persona_omite_tampoco():
    assert edictos.buscar(_una("Emplázase a DE LA FUENTE, JUAN"), "Fuente", "Juan")
    assert edictos.buscar(_una("Emplázase a PEREZ y MARTINEZ, ANA"), "Pérez Martínez", "Ana")


def test_la_particula_no_alcanza_para_coincidir():
    """Opcional no es ignorada: sin el apellido de verdad no hay coincidencia."""
    assert edictos.buscar(_una("Emplázase a DE LA SILVA, JUAN"), "de la Fuente", "Juan") == []


def test_la_que_trae_las_particulas_va_primero():
    lista = edictos.entradas(
        "Emplázase a FUENTE, JUAN. Edicto Nro. 1 - Aviso Nro. 1\n"
        "Emplázase a DE LA FUENTE, JUAN. Edicto Nro. 2 - Aviso Nro. 2")
    assert [e.edicto for e in edictos.buscar(lista, "de la Fuente", "Juan")] == [2, 1]


def test_una_letra_con_apostrofo_vale_junta_o_separada():
    """No apareció ningún apóstrofo en cinco publicaciones: se cubre igual,
    porque cuesta poco y el falso negativo cuesta mucho."""
    assert edictos.buscar(_una("Emplázase a DALESSANDRO, PABLO"), "D'Alessandro", "Pablo")
    assert edictos.buscar(_una("Emplázase a D'ALESSANDRO, PABLO"), "Dalessandro", "Pablo")


# --- el corte de la firma --------------------------------------------------------

def _entrada(texto):
    return edictos.entradas(texto + "\nEdicto Nro. 900 - Aviso Nro. 9900")[0]


def test_la_firma_del_actuario_se_corta_y_la_fecha_queda():
    e = _entrada("INVENTADO EJEMPLO, NOMBRE (IUE 2-12345/2099).\n"
                 "Emplázase a quien corresponda.\n"
                 "Ciudad Inventada, 3 de setiembre de 2099.\n"
                 "Fulana Inventada, Actuaria Adjunta.")
    cuerpo = edictos.cuerpo_sin_firma(e)
    assert cuerpo.endswith("3 de setiembre de 2099.")
    assert "Actuaria" not in cuerpo and "Fulana" not in cuerpo


def test_una_firma_partida_en_dos_lineas_tambien_se_corta():
    e = _entrada("Emplázase.\nCiudad Inventada, 3 de setiembre de 2099.\n"
                 "Fulana Inventada, Actuaria\nAdjunta.")
    assert "Fulana" not in edictos.cuerpo_sin_firma(e)


def test_la_firma_del_juez_tambien_se_corta():
    """Medido: el juez firma con la misma estructura que el actuario (69 de
    2.943 entradas). Antes esta entrada iba sin texto."""
    e = _entrada("Emplázase.\nCiudad Inventada, 3 de setiembre de 2099.\n"
                 "Fulano Inventado, Juez Letrado.")
    cuerpo = edictos.cuerpo_sin_firma(e)
    assert cuerpo.endswith("3 de setiembre de 2099.") and "Fulano" not in cuerpo


def test_un_cargo_se_reconoce_por_palabra_entera():
    """"ministr" contó "administrativo": una firma con mayúsculas y sin cargo
    reconocido no se corta, aunque la palabra esté adentro de otra."""
    e = _entrada("Emplázase.\nCiudad Inventada, 3 de setiembre de 2099.\n"
                 "Fulana Inventada, Administrativa.")
    assert edictos.cuerpo_sin_firma(e) is None


def test_una_firma_sin_cargo_y_sin_mayusculas_se_corta():
    """Sin ninguna palabra con mayúscula inicial, lo que se corta no puede
    traer un nombre."""
    e = _entrada("Emplázase.\nCiudad Inventada, 3 de setiembre de 2099.\n"
                 "(firmado electrónicamente)")
    cuerpo = edictos.cuerpo_sin_firma(e)
    assert cuerpo.endswith("3 de setiembre de 2099.")


def test_una_firma_sin_cargo_con_una_mayuscula_no_se_corta():
    """La regla se evalúa en cada entrada: una sola palabra con mayúscula
    inicial alcanza para que la entrada vaya sin texto."""
    e = _entrada("Emplázase.\nCiudad Inventada, 3 de setiembre de 2099.\n"
                 "(firmado electrónicamente)\nFulana")
    assert edictos.cuerpo_sin_firma(e) is None


def test_sin_linea_de_fecha_no_hay_texto():
    e = _entrada("Emplázase a quien corresponda.\nFulana Inventada, Actuaria Adjunta.")
    assert edictos.cuerpo_sin_firma(e) is None


def test_una_cola_larga_despues_de_la_fecha_no_se_corta():
    """Si después de la fecha hay más que una firma, no se sabe qué es: sin texto."""
    e = _entrada("Emplázase.\nCiudad Inventada, 3 de setiembre de 2099.\n"
                 "otra línea\notra más\notra más\nFulana Inventada, Actuaria Adjunta.")
    assert edictos.cuerpo_sin_firma(e) is None


def test_se_corta_en_la_ultima_fecha_y_no_en_una_del_cuerpo():
    e = _entrada("Por decreto del 1 de agosto de 2099 se ordena.\n"
                 "Ciudad Inventada, 3 de setiembre de 2099.\n"
                 "Fulana Inventada, Actuaria Adjunta.")
    cuerpo = edictos.cuerpo_sin_firma(e)
    assert "1 de agosto de 2099" in cuerpo and cuerpo.endswith("3 de setiembre de 2099.")


def test_buscar_no_vuelve_a_normalizar_las_entradas(monkeypatch):
    """Las palabras de cada entrada se calculan una vez, al armarla. Volver a
    calcularlas por cada nombre costaba 50 ms por nombre por publicación
    (15/09/2026), y ese costo crece con publicaciones por personas."""
    lista = edictos.entradas("Emplázase a RODRIGUEZ SILVA, MARIA. Edicto Nro. 1 - Aviso Nro. 2")

    def prohibido(texto):
        raise AssertionError("buscar volvió a normalizar una entrada")
    monkeypatch.setattr(edictos, "_formas", prohibido)
    # LO QUE NO COINCIDE NO NORMALIZA NADA: es el costo que importa, el de las
    # cien mil entradas que no son de nadie.
    for _ in range(3):
        assert edictos.buscar(lista, "Otro Apellido", "María") == []
    # Y UNA COINCIDENCIA SÍ NORMALIZA SUS PARTES (B366): decidir si las palabras
    # son una persona obliga a mirar de a una parte, y solo las de quien ya
    # coincidió —decenas sobre cien mil—, así que el costo no crece con las
    # entradas. El resultado, sin tocar las entradas armadas:
    monkeypatch.undo()
    for _ in range(3):
        assert edictos.buscar(lista, "Rodríguez Silva", "María") == lista


# --- el texto de la entrada, sin los cortes de la maquetación del PDF --------

ENTRADA_CORTADA = """JUZGADO LETRADO DE EJEMPLO DE 9º TURNO
EDICTO
Por disposición del Sr/a. Juez Letrado de Ejemplo de 9º Turno, dictada en
autos: "PEREZ INVENTADO, ANA - PRESCRIPCIÓN ADQUISITIVA BIEN INMUEBLE"
IUE 999-99999/2099, en los que surge que con fecha 1/1/2099 se inició acción de
prescripción respecto del bien inmueble Padrón 999, Localidad de Ejemplo, se
cita a todos los interesados.
Ejemplo, 2 de enero de 2099."""


def test_el_texto_de_la_entrada_une_lo_que_corto_el_pdf():
    """18/09/2026, captura del responsable: la página mostraba el texto con los
    saltos del PDF y el navegador además envolvía cada línea, así que quedaban
    renglones partidos a la mitad ("dictada en" / "autos:"). Esos saltos son de
    la MAQUETACIÓN, no del documento: se unen. Los cortos (el juzgado, EDICTO,
    la línea de fecha) son cortes de verdad y quedan."""
    t = edictos.reflujo(ENTRADA_CORTADA)
    lineas = t.split("\n")
    assert lineas[0] == "JUZGADO LETRADO DE EJEMPLO DE 9º TURNO"
    assert lineas[1] == "EDICTO"
    assert "dictada en autos:" in t, "la línea que cortó el ancho se une con la siguiente"
    assert "acción de prescripción" in t
    assert lineas[-1] == "Ejemplo, 2 de enero de 2099."
    assert edictos.reflujo(None) is None


# --- las entradas sin el encabezado ni el pie de página del PDF ---------------

PUBLICACION_CON_PIES = """Edictos en la
Red Informática del Poder Judicial
Poder Judicial
URUGUAY
El art. 89 del C.G.P (en la redacción dada por el art.363 de la Ley 20.075) dispone que
la notificación por edictos se cumplirá con la publicación en el Diario Oficial.
destinado a los Juzgados Letrados con competencia especializada en materia de
violencia hacia las mujeres basada en género.
JUZGADO LETRADO DE EJEMPLO DE 9º TURNO
Se cita a PEREZ INVENTADO, ANA para que comparezca.
N° 9999 | 14 de Septiembre de 2099
213página de1
Ejemplo, 2 de enero de 2099.
Edicto Nro. 111 - Aviso Nro. 222
JUZGADO DE PAZ DE EJEMPLO
Se cita a GOMEZ INVENTADO, LUIS.
Ejemplo, 3 de enero de 2099.
Edicto Nro. 333 - Aviso Nro. 444"""


def test_las_entradas_no_arrastran_el_preambulo_ni_el_pie_de_pagina():
    """18/09/2026, en la página que miró el responsable: el texto del edicto
    traía el preámbulo de la publicación y el pie de página ("N° 1133 | 14 de
    Septiembre de 2026", "213página de1"). Las entradas se cortan entre cierres,
    así que lo que caía en un salto de página entraba. Medido sobre 21
    publicaciones: 4.261 de 20.018 entradas con el pie, 31 con el preámbulo."""
    primera, segunda = edictos.entradas(PUBLICACION_CON_PIES)
    for e in (primera, segunda):
        assert "Red Informática" not in e.texto
        assert "basada en género" not in e.texto
        assert "N° 9999" not in e.texto
        assert "página de" not in e.texto
    assert primera.texto.lstrip().startswith("JUZGADO LETRADO DE EJEMPLO")
    assert (primera.edicto, segunda.edicto) == (111, 333)


# LAS DOS ZONAS DE LA BÚSQUEDA (B229 y B237, 21/09/2026). Nombres inventados.
def _entrada(texto):
    return edictos.entradas(texto + "\nEdicto Nro. 700 - Aviso Nro. 7700")[0]


RELLENO = "uno dos tres cuatro cinco seis siete ocho nueve diez once doce".split()


def test_la_caratula_va_entre_cualquiera_de_los_tres_marcadores_y_la_iue():
    for marcador in ("autos caratulados:", "dictada en autos:", "4º Turno, en autos:"):
        e = _entrada(f"Emplázase en los {marcador} «INVENTADO EJEMPLO, ANA c/ OTRO, LUIS» "
                     "IUE 999-99999/2099 a quienes se consideren con derecho.")
        assert edictos.caratula(e.texto).strip("«»") == "INVENTADO EJEMPLO, ANA c/ OTRO, LUIS"


def test_sin_marcador_la_caratula_es_lo_corto_que_va_antes_de_la_iue():
    """Como se escriben las sucesiones: el juzgado y el departamento no son de la
    carátula, y un párrafo largo antes de la IUE tampoco."""
    e = _entrada("JUZGADO LETRADO DE EJEMPLO\nMONTEVIDEO\nINVENTADO EJEMPLO, ANA\n"
                 "IUE 999-99999/2099 Cítase a herederos.")
    assert edictos.caratula(e.texto) == "INVENTADO EJEMPLO, ANA"
    largo = " ".join(["palabra"] * 20)
    assert edictos.caratula(f"{largo}\nIUE 999-99999/2099") is None
    assert edictos.caratula("sin ninguna marca") is None


def test_en_el_texto_las_partes_tienen_que_estar_a_menos_de_n_palabras():
    cerca = _entrada("Cítase a INVENTADO " + " ".join(RELLENO[:9]) + " ANA.")
    lejos = _entrada("Cítase a INVENTADO " + " ".join(RELLENO[:10]) + " ANA.")
    assert edictos.zona(cerca, "Inventado", "Ana") == edictos.MENCIONADO
    assert edictos.zona(lejos, "Inventado", "Ana") is None
    assert edictos.buscar([lejos], "Inventado", "Ana") == []


def test_n_sale_de_politicas(monkeypatch):
    import politicas
    e = _entrada("Cítase a INVENTADO uno dos tres ANA.")
    assert edictos.zona(e, "Inventado", "Ana") == edictos.MENCIONADO
    monkeypatch.setattr(politicas, "PALABRAS_ENTRE_PARTES_EDICTOS", 3)
    assert edictos.zona(e, "Inventado", "Ana") is None


def test_en_la_caratula_vale_aunque_esten_lejos_y_va_primero():
    en_caratula = _entrada("en autos caratulados: INVENTADO EJEMPLO c/ " + " ".join(RELLENO)
                           + " ANA IUE 999-99999/2099")
    mencionado = _entrada("Cítase a INVENTADO ANA.")
    assert edictos.zona(en_caratula, "Inventado", "Ana") == edictos.CARATULA
    # LEJOS Y EN PARTES DISTINTAS (B366): el apellido de una parte y el nombre de
    # otra son palabras cercanas, no una persona. Sigue siendo carátula, pero
    # DÉBIL: no se avisa y, si se muestra, va después de la fuerte.
    assert edictos.buscar([mencionado, en_caratula], "Inventado", "Ana") == [mencionado]
    todas = edictos.buscar([mencionado, en_caratula], "Inventado", "Ana", con_debiles=True)
    assert todas == [mencionado, en_caratula]
    assert [e.fuerte for e in todas] == [True, False]


def test_entre_dos_fuertes_la_de_la_caratula_va_primero():
    """B237 (4), que B366 dejó sin ejercer (19/10/2026): al ordenar «fuerte primero», el test de arriba pasó a
    tener una carátula DÉBIL y ya no probaba el orden por zona (la mutación que invierte las zonas dejó de
    ponerlo en rojo). Acá las dos son fuertes, y entonces manda la zona: la carátula antes que la mención."""
    en_caratula = _entrada("en autos caratulados: INVENTADO ANA c/ OTRO EJEMPLO IUE 999-99999/2099")
    mencionado = _entrada("Cítase a INVENTADO ANA.")
    assert edictos.zona(en_caratula, "Inventado", "Ana") == edictos.CARATULA
    assert edictos.zona(mencionado, "Inventado", "Ana") == edictos.MENCIONADO
    encontrados = edictos.buscar([mencionado, en_caratula], "Inventado", "Ana")
    assert encontrados == [en_caratula, mencionado]
    assert all(e.fuerte for e in encontrados)


def test_el_apellido_de_uno_y_el_nombre_de_otro_ya_no_coinciden():
    """El caso que motivó B229: dos personas distintas en la misma entrada."""
    e = _entrada("Cítase a INVENTADO, LUIS " + " ".join(RELLENO) + " y a OTRO, ANA.")
    assert edictos.buscar([e], "Inventado", "Ana") == []


def test_palabras_entre_cuenta_el_tramo_mas_corto_en_cualquier_orden():
    pedidas = [frozenset({"PEREZ"}), frozenset({"ANA"})]
    assert edictos.palabras_entre(["ANA", "PEREZ"], pedidas) == 0
    assert edictos.palabras_entre(["PEREZ", "X", "Y", "ANA", "Z", "PEREZ"], pedidas) == 1
    assert edictos.palabras_entre(["PEREZ"], pedidas) is None


# EL TIPO DE EDICTO, DEL TÍTULO DE SU GRUPO (B237 (4) y (5), 21/09/2026).
DIVORCIOS = next(h for h, n in edictos.TIPOS_DE_EDICTO.items() if n == "DIVORCIOS")
VARIOS = next(h for h, n in edictos.TIPOS_DE_EDICTO.items() if n == "VARIOS")


def _con_titulos(*partes):
    return "".join(edictos._MARCA_TIPO.format(p) if len(p) == 10 else p for p in partes)


def test_cada_entrada_toma_el_tipo_del_ultimo_titulo_y_la_marca_no_queda_en_el_texto():
    lista = edictos.entradas(_con_titulos(
        "Primera Publicación\nA. Edicto Nro. 1 - Aviso Nro. 1\n", DIVORCIOS,
        "B. Edicto Nro. 2 - Aviso Nro. 2\nC. Edicto Nro. 3 - Aviso Nro. 3\n", VARIOS,
        "D. Edicto Nro. 4 - Aviso Nro. 4"))
    assert [e.tipo for e in lista] == [None, "DIVORCIOS", "DIVORCIOS", "VARIOS"]
    assert not any("§" in e.texto or "TIPO" in e.texto for e in lista)
    assert [e.primera for e in lista] == [True, False, False, False]


def test_un_titulo_desconocido_deja_el_grupo_sin_tipo_y_no_con_el_anterior():
    """Un tipo equivocado es peor que ninguno."""
    lista = edictos.entradas(_con_titulos(
        DIVORCIOS, "A. Edicto Nro. 1 - Aviso Nro. 1\n", "0000000000",
        "B. Edicto Nro. 2 - Aviso Nro. 2"))
    assert [e.tipo for e in lista] == ["DIVORCIOS", None]


class _Pagina:
    def __init__(self, titulos, texto):
        self.titulos, self.texto = titulos, texto


def test_leyendo_pocas_paginas_se_sabe_el_tipo_que_venia_de_antes(monkeypatch):
    """B128 lee una o dos páginas: la primera entrada es del grupo cuyo título
    se dibujó páginas atrás."""
    paginas = [_Pagina({"/I": DIVORCIOS}, _con_titulos(DIVORCIOS, "x")),
               _Pagina({}, "y"), _Pagina({}, "z")]
    monkeypatch.setattr(edictos, "_titulos", lambda p: p.titulos)
    monkeypatch.setattr(edictos, "_texto_de_pagina", lambda p: p.texto)

    class Lector:
        pages = paginas
    assert edictos._tipo_vigente(Lector, 2) == edictos._MARCA_TIPO.format(DIVORCIOS)
    assert edictos._tipo_vigente(Lector, 0) == ""


# LA TERCERA ZONA: EL TRAMO DONDE EL JUZGADO NOMBRA A LAS PERSONAS DEL CASO
# (B245, 22/09/2026, decisión del responsable). Nombres inventados.
INCAPACIDADES = next(h for h, n in edictos.TIPOS_DE_EDICTO.items()
                     if n == "INCAPACIDADES")


def _con_tipo(texto, huella):
    return edictos.entradas(edictos._MARCA_TIPO.format(huella) + texto +
                            "\nEdicto Nro. 700 - Aviso Nro. 7700")[0]


def test_el_nombre_del_tramo_es_una_zona_propia_y_va_antes_que_el_mencionado():
    """El caso que lo motivó: la curadora designada no está en la carátula,
    porque la carátula es de quien pide la tutela."""
    nombrado = _con_tipo(
        "en autos caratulados: OTRO EJEMPLO, LUIS - INCAPACIDAD IUE 999-99999/2099, "
        "por sentencia de fecha 1/1/2099 se designó curadora a ANA INVENTADO, "
        "quien aceptó el cargo.", INCAPACIDADES)
    mencionado = _con_tipo("Se hace saber a INVENTADO ANA.", INCAPACIDADES)
    assert edictos.zona(nombrado, "Inventado", "Ana") == edictos.NOMBRADO
    assert edictos.zona(mencionado, "Inventado", "Ana") == edictos.MENCIONADO
    assert edictos.buscar([mencionado, nombrado], "Inventado", "Ana") == [nombrado, mencionado]


def test_adentro_del_tramo_no_rige_el_tope_de_palabras():
    """Los 113 nombres que hoy no se encuentran: el tramo es una sola frase del
    juzgado, así que dos partes ahí adentro son la misma persona."""
    lejos = _con_tipo("de fecha 1/1/2099 se designó curadora a INVENTADO, "
                      + " ".join(RELLENO) + " ANA, quien aceptó el cargo.",
                      INCAPACIDADES)
    assert edictos.palabras_entre(
        edictos.palabras(lejos.texto),
        [frozenset({"INVENTADO"}), frozenset({"ANA"})]) >= politicas.PALABRAS_ENTRE_PARTES_EDICTOS
    assert edictos.zona(lejos, "Inventado", "Ana") == edictos.NOMBRADO


def test_sin_los_dos_marcadores_en_orden_no_hay_tramo():
    sin_cierre = _con_tipo("de fecha 1/1/2099 se designó curadora a ANA INVENTADO.",
                           INCAPACIDADES)
    dado_vuelta = _con_tipo("quien aceptó el cargo ANA INVENTADO de fecha 1/1/2099.",
                            INCAPACIDADES)
    assert edictos.tramo(sin_cierre) is None and edictos.tramo(dado_vuelta) is None
    assert edictos.zona(sin_cierre, "Inventado", "Ana") == edictos.MENCIONADO


def test_un_tipo_sin_tramo_no_tiene_la_zona():
    """Las sucesiones son el 72 % de las entradas y no están en `TRAMOS`."""
    e = _con_tipo("de fecha 1/1/2099 a ANA INVENTADO quien aceptó el cargo.", DIVORCIOS)
    assert edictos.tramo(e) is None
    assert edictos.zona(e, "Inventado", "Ana") == edictos.MENCIONADO


def test_cada_tramo_es_de_un_tipo_que_existe():
    """Una clave mal escrita apagaría la zona sin que nada falle."""
    assert set(edictos.TRAMOS) <= set(edictos.TIPOS_DE_EDICTO.values())


# LA FIRMA NO SE BUSCA (B250, 22/09/2026, lo encontró el responsable buscando el
# nombre de una actuaria). Nombres inventados.
FIRMA = ("Montevideo, 23 de abril de 2099.\n"
         "ANA INVENTADO EJEMPLO, Actuario Adjunto.\n")


def test_el_nombre_de_quien_firma_no_coincide():
    """Quien firma es una funcionaria del juzgado y firma TODOS los edictos de su
    sede: decirle que apareció en decenas de edictos es falso, y es la lista que
    R8 existe para no construir."""
    e = _entrada("Cítase a OTRO APELLIDO, LUIS.\n" + FIRMA)
    assert edictos.coincide(e, "Inventado Ejemplo", "Ana") is False
    assert edictos.buscar([e], "Inventado Ejemplo", "Ana") == []
    # Y la persona del edicto se sigue encontrando.
    assert edictos.coincide(e, "Otro Apellido", "Luis") is True


def test_sin_corte_confiable_de_la_firma_se_busca_sobre_todo_el_texto():
    """Mostrar de menos es barato; BUSCAR de menos es un edicto que no
    encontramos, que es la falla más cara (sección 5). Sin corte, se busca sobre
    el texto entero, como siempre."""
    e = _entrada("Cítase a quien corresponda. ANA INVENTADO aparece antes.")
    assert edictos.cuerpo_sin_firma(e) is None
    assert edictos.coincide(e, "Inventado", "Ana") is True


def _precomputado_de_juguete(cuantas):
    """Un precomputado con `cuantas` entradas, sin tocar ningún PDF."""
    entradas = [edictos.Entrada(texto=f"Entrada inventada {i}", edicto=i, aviso=i,
                                ultima=False)
                for i in range(cuantas)]
    return edictos.guardar_precomputado(entradas).split("\n")


def test_el_lector_del_precomputado_va_de_a_una_y_no_materializa():
    """EL STREAM ES UNA GARANTÍA, NO UN DETALLE (26/09/2026, decisión del
    responsable): de él dependen que el paginado no vuelva —la nano tiene 442 MB
    y materializar las 105 mil entradas de la ventana empuja a swap— y que la
    ventana de doce meses no cueste memoria.

    SE EJERCE EL EFECTO Y NO LA DECLARACIÓN (14.3): preguntar
    `inspect.isgenerator` diría cómo está escrito, y alguien puede devolver un
    generador que por dentro ya construyó la lista. Lo que se mide es que leer
    tres entradas haya consumido tres líneas, y que una fuente que revienta más
    adelante no moleste a quien no llegó hasta ahí.
    """
    lineas = _precomputado_de_juguete(50)
    leidas = []

    def contando():
        for l in lineas:
            leidas.append(l)
            yield l

    it = edictos.leer_precomputado(contando())
    primeras = [next(it) for _ in range(3)]
    assert [e.edicto for e in primeras] == [0, 1, 2]
    assert len(leidas) == 3, (
        f"leyó {len(leidas)} líneas para dar 3 entradas: no va de a una")

    # Y la otra dirección: una fuente que revienta en la línea 10 no le molesta
    # a quien pidió cinco. Materializar la haría explotar siempre.
    def revienta():
        for i, l in enumerate(lineas):
            if i == 10:
                raise RuntimeError("no se tenía que leer hasta acá")
            yield l

    cinco = [e.edicto for _, e in zip(range(5), edictos.leer_precomputado(revienta()))]
    assert cinco == [0, 1, 2, 3, 4]


def test_el_precomputado_ida_y_vuelta_no_pierde_nada():
    """Lo que vuelve del precomputado es lo mismo que entró, campo por campo: si
    se perdiera `formas_caratula`, la búsqueda dejaría de distinguir la zona y
    **nada fallaría**, solo cambiaría lo que se le dice a la persona (14.1)."""
    texto = ("Juzgado de ejemplo, en autos caratulados: INVENTADO EJEMPLO, "
             "MARIA C/ OTRO EJEMPLO I.U.E. 999-99999/2099, se llama y emplaza.")
    original = edictos.Entrada(texto=texto, edicto=7, aviso=3, ultima=True,
                               tipo="VARIOS", primera=True,
                               pagina_desde=2, pagina_hasta=3)
    vuelta, = edictos.leer_precomputado(
        edictos.guardar_precomputado([original]).split("\n"))
    for campo in ("texto", "edicto", "aviso", "ultima", "tipo", "primera",
                  "pagina_desde", "pagina_hasta", "formas", "formas_caratula",
                  "formas_tramo", "buscable"):
        assert getattr(vuelta, campo) == getattr(original, campo), campo


def test_una_linea_del_precomputado_con_otra_forma_revienta():
    """Una línea a medias daría una entrada a medias, que después se compara
    contra un nombre y contesta cualquier cosa sin fallar (14.1)."""
    with pytest.raises(ValueError, match="12"):
        list(edictos.leer_precomputado(["1\t2\tde menos"]))


# ------------------------------------------------------------ el índice por IUE

_CON_IUE = ("Juzgado de ejemplo, en autos caratulados: INVENTADO EJEMPLO, MARIA "
            "C/ OTRO EJEMPLO I.U.E. 999-99999/2099, se llama y emplaza.")


def test_la_iue_sale_del_marcador_y_no_del_primer_numero_del_texto():
    """1.079 de 106.181 entradas traen más de un número con forma de IUE —un
    edicto que nombra otro expediente—, y el marcador es lo que dice cuál es la
    del edicto. Tomar el primero del texto devolvería la ajena, y **nada
    fallaría**: la página mostraría otro expediente (14.1)."""
    otra = ("Vistos los autos 02-88888/2088 que se acumulan, en autos "
            "caratulados: INVENTADO EJEMPLO, MARIA I.U.E. 999-99999/2099, cítase.")
    assert edictos.iue_de(otra) == "999-99999/2099"
    assert edictos.iue_de(_CON_IUE) == "999-99999/2099"


def test_sin_marcador_o_con_el_numero_lejos_no_se_inventa_ninguna():
    """Mostrar de menos es barato; atribuirle a una persona el expediente de
    otra, no. Las 223 entradas que no la declaran quedan sin IUE."""
    assert edictos.iue_de("Cítase a quien corresponda, sin ningún número.") is None
    assert edictos.iue_de("") is None
    lejos = "I.U.E. " + "x" * 40 + " 999-99999/2099"
    assert edictos.iue_de(lejos) is None


def test_el_indice_apunta_a_la_linea_del_precomputado():
    """El número del índice es la posición en el `.pre`, así que encontrar una
    IUE cuesta leer UNA entrada y no la publicación entera.

    CON DOS ENTRADAS CON IUE Y NO UNA, a propósito: con una sola, el separador
    de líneas nunca se usa y el archivo sale igual escribiéndolo mal. Es el caso
    simétrico de 14.3, y este test pasó en verde con `"\\n"` literal hasta que
    el índice se generó sobre el archivo de verdad.
    """
    entradas = [edictos.Entrada(texto=f"Sin número, entrada {i}.", edicto=i,
                                aviso=i, ultima=False) for i in range(5)]
    entradas[1] = edictos.Entrada(texto=_CON_IUE, edicto=1, aviso=1, ultima=False)
    entradas[3] = edictos.Entrada(texto=_CON_IUE.replace("999-99999/2099",
                                                         "02-88888/2088"),
                                  edicto=3, aviso=3, ultima=False)
    escrito = edictos.guardar_indice_iue(entradas)
    assert len(escrito.splitlines()) == 2, "una línea por entrada con IUE"
    indice = edictos.buscar_iues(escrito.split("\n"), ["999-99999/2099", "02-88888/2088"])
    assert indice == {"999-99999/2099": [1], "02-88888/2088": [3]}
    pre = edictos.guardar_precomputado(entradas).split("\n")
    encontradas = edictos.entradas_por_linea(pre, indice["02-88888/2088"])
    assert [e.edicto for e in encontradas.values()] == [3]


def test_el_indice_por_iue_no_lleva_ningun_nombre():
    """LO QUE JUSTIFICA QUE EXISTA (B280): el camino por número de expediente no
    tiene por qué leer los nombres de miles de terceros. Si el índice los
    llevara, sería el `.pre` con otro nombre y no habría ganado nada."""
    entradas = [edictos.Entrada(texto=_CON_IUE, edicto=1, aviso=1, ultima=False)]
    escrito = edictos.guardar_indice_iue(entradas)
    for palabra in ("INVENTADO", "EJEMPLO", "MARIA", "Juzgado", "emplaza"):
        assert palabra not in escrito, f"el índice no puede llevar {palabra!r}"
    assert escrito.startswith("999-99999/2099")


def test_leer_una_linea_corta_cuando_ya_la_tiene():
    """Pedir la entrada 2 de una publicación de ochocientas no puede costar
    leer las ochocientas líneas."""
    entradas = [edictos.Entrada(texto=f"Entrada inventada {i}.", edicto=i,
                                aviso=i, ultima=False) for i in range(50)]
    lineas, leidas = edictos.guardar_precomputado(entradas).split("\n"), []

    def contando():
        for l in lineas:
            leidas.append(l)
            yield l

    assert edictos.entradas_por_linea(contando(), [2])[2].edicto == 2
    assert len(leidas) == 3, f"leyó {len(leidas)} líneas para dar la tercera"
    assert edictos.entradas_por_linea(lineas, []) == {}
# --- el cruce por IUE (B269, etapa 1) --------------------------------------

@pytest.mark.parametrize("escrita, clave", [
    ("999-99999/2099", "999-99999/2099"),
    ("0999-99999/2099", "999-99999/2099"),
    ("0002-088888/2088", "2-88888/2088"),
    ("2-88888/2088", "2-88888/2088"),
    (" 999-99999/2099 ", "999-99999/2099"),
])
def test_la_clave_de_la_iue_ignora_los_ceros_a_la_izquierda(escrita, clave):
    """El formato del Poder Judicial es inconsistente entre sedes, y el mismo
    expediente puede venir con relleno en el edicto y sin relleno de boca de la
    persona. Un falso negativo en edictos puede ser un plazo corriendo."""
    assert edictos.clave_iue(escrita) == clave


@pytest.mark.parametrize("basura", ["", None, "hola", "2-1445", "2-1445/26", "x-y/2026"])
def test_lo_que_no_es_una_iue_no_tiene_clave(basura):
    """Y no revienta: lo que valida el formato es el parser, y acá una basura es
    algo que no está."""
    assert edictos.clave_iue(basura) is None


def test_el_cruce_encuentra_la_misma_iue_escrita_con_otro_relleno():
    indice = ["0002-088888/2088\t7", "999-99999/2099\t3"]
    assert edictos.buscar_iues(indice, ["2-88888/2088"]) == {"2-88888/2088": [7]}


def test_el_cruce_devuelve_la_iue_COMO_LA_PIDIERON():
    """La clave es de la comparación; lo que vuelve es lo que quien llama dio,
    para que no tenga que traducir de vuelta."""
    indice = ["0002-088888/2088\t7"]
    assert list(edictos.buscar_iues(indice, ["02-88888/2088"])) == ["02-88888/2088"]


def test_una_iue_con_varias_entradas_las_trae_todas_en_orden():
    indice = ["999-99999/2099\t4", "999-11111/2099\t5", "999-99999/2099\t9"]
    assert edictos.buscar_iues(indice, ["999-99999/2099"]) == {"999-99999/2099": [4, 9]}


def test_el_cruce_recorre_el_indice_UNA_vez_sea_una_iue_o_trescientas():
    """La propiedad que hace que esto no se pague por persona (R8, decisión 2):
    medido, 3 IUE y 300 cuestan lo mismo porque el costo es recorrer el índice.
    Se ejerce contando cuántas veces se pide el iterador, no cronometrando."""
    lineas = [f"999-{n}/2099\t{n}" for n in range(50)]

    def contando():
        contando.vueltas += 1
        yield from lineas
    contando.vueltas = 0

    edictos.buscar_iues(contando(), ["999-7/2099"])
    assert contando.vueltas == 1
    contando.vueltas = 0
    edictos.buscar_iues(contando(), [f"999-{n}/2099" for n in range(300)])
    assert contando.vueltas == 1


def test_sin_ninguna_iue_pedida_no_se_recorre_nada():
    """Con la lista vacía, o con una lista de basura, no se abre el índice: es
    el caso de quien no declaró ningún expediente."""
    def revienta():
        raise AssertionError("recorrió el índice sin tener qué buscar")
        yield
    assert edictos.buscar_iues(revienta(), []) == {}
    assert edictos.buscar_iues(revienta(), ["hola", ""]) == {}


# --- LOS DOS BUSCADORES (ETAPA 3 DE B269) --------------------------------------

def test_el_buscador_por_nombre_es_la_misma_definicion_que_buscar_y_zona():
    """No una copia (14.4): lo que la página usa y lo que usa la tanda tienen que
    ser la misma idea de qué coincide y en qué orden."""
    lista = edictos.entradas(PUBLICACION)
    b = edictos.PorNombre("Rodriguez Silva", "Maria")
    assert b.buscar(lista) == edictos.buscar(lista, "Rodriguez Silva", "Maria")
    assert [b.zona(e) for e in b.buscar(lista)] == [
        edictos.zona(e, "Rodriguez Silva", "Maria") for e in b.buscar(lista)]


def test_el_buscador_por_iue_trae_las_entradas_de_esa_iue_y_ninguna_otra():
    lista = edictos.entradas(PUBLICACION)
    encontradas = edictos.PorIue("2-12346/2099").buscar(lista)
    assert [e.edicto for e in encontradas] == [102]


def test_el_buscador_por_iue_compara_por_clave_y_no_por_texto():
    """El Poder Judicial escribe la misma IUE con ceros a la izquierda y sin
    ellos (sección 2), así que comparar las cadenas perdería la mitad."""
    lista = edictos.entradas(PUBLICACION)
    assert [e.edicto for e in edictos.PorIue("0002-012346/2099").buscar(lista)] == [102]


def test_una_iue_ilegible_NO_ENCUENTRA_NADA_en_vez_de_encontrar_todo():
    """El caso peligroso: con la clave en None, comparar None contra None daría
    todas las entradas sin IUE reconocible, y la página mostraría edictos de
    terceros."""
    lista = edictos.entradas(PUBLICACION + "\nsin iue Edicto Nro. 104 - Aviso Nro. 9004")
    for ilegible in (None, "", "hola", "2-12346"):
        assert edictos.PorIue(ilegible).buscar(lista) == []


def test_por_iue_no_hay_zona_y_eso_no_es_un_hueco():
    """La zona existe para descartar un homónimo, y una IUE no tiene homónimos:
    decir «apareció en la carátula» de un número no significa nada (14.5)."""
    lista = edictos.entradas(PUBLICACION)
    b = edictos.PorIue("2-12346/2099")
    assert [b.zona(e) for e in b.buscar(lista)] == [None]


def test_el_buscador_por_iue_encuentra_LO_QUE_EL_INDICE_SENALA():
    """La consistencia que hace que el camino por IUE cierre: el índice dice en
    qué línea del `.pre` está la entrada, y la página la vuelve a buscar en el
    texto. Si usaran dos criterios, el índice señalaría entradas que la página
    no encuentra, y el aviso llevaría a una página vacía (14.4)."""
    lista = edictos.entradas(PUBLICACION)
    indice = edictos.guardar_indice_iue(lista).splitlines()
    for iue, lineas in edictos.buscar_iues(indice, ["2-12345/2099", "2-12346/2099",
                                                    "2-12347/2099"]).items():
        assert len(edictos.PorIue(iue).buscar(lista)) == len(lineas)


# --- B307: LA LÍNEA DE LA COINCIDENCIA Y SU HUELLA -----------------------------


def _pre_con(entradas):
    """Un precomputado de esas entradas, listo para leer línea por línea."""
    return edictos.guardar_precomputado(entradas).split("\n")


def _con_iue(edicto, iue, cola=""):
    return edictos.Entrada(
        texto=f"Cítase a quien corresponda. I.U.E. {iue} {cola}".strip(),
        edicto=edicto, aviso=edicto * 10, ultima=False)


def test_dos_apariciones_del_mismo_edicto_tienen_la_misma_huella():
    """ES LO QUE HACE QUE B308 CUENTE EDICTOS Y NO APARICIONES, sin ninguna
    columna para contar (decisión del responsable, 03/10/2026): un edicto se
    publica diez días hábiles, así que un aviso de rastreo puede traer diez
    coincidencias de UN edicto, y el texto afirma cuántos edictos hay.
    """
    uno = _con_iue(5, "999-99999/2099", "primer dia")
    otra_vez = _con_iue(5, "999-99999/2099", "otro dia, el mismo edicto")
    distinto = _con_iue(7, "999-99999/2099")

    assert edictos.huella_de(uno) == edictos.huella_de(otra_vez)
    assert edictos.huella_de(uno) != edictos.huella_de(distinto), (
        "dos edictos distintos del mismo expediente son dos edictos")
    # Y el conteo que el aviso va a hacer: huellas distintas.
    assert len({edictos.huella_de(e) for e in (uno, otra_vez, distinto)}) == 2


def test_la_huella_no_lleva_la_iue_ni_el_texto_en_claro():
    """R8, EXTENSIÓN: para el camino por nombre, la IUE al lado de un nombre
    declarado es lo que la prueba campo por campo marca «NO, y no cambia». La
    huella es un hash, así que lo guardado no la contiene ni la deja derivar sin
    tener ya la entrada."""
    iue = "999-99999/2099"
    h = edictos.huella_de(_con_iue(5, iue, "ANA INVENTADO"))
    assert iue not in h and "99999" not in h and "ANA" not in h.upper()
    assert len(h) == 16 and all(c in "0123456789abcdef" for c in h)


def test_sin_iue_legible_la_huella_sale_igual_y_distingue_el_edicto():
    """Son 223 de 199.210 entradas (0,1 %) y ninguna llega por el camino por
    IUE. Lo que la huella tiene que detectar es que la línea apunte a OTRA
    entrada, y el número de edicto ya lo hace dentro de una publicación."""
    sin = edictos.Entrada(texto="Cítase sin número legible", edicto=5, aviso=1,
                          ultima=False)
    otro_sin = edictos.Entrada(texto="Otro, tampoco legible", edicto=9, aviso=2,
                               ultima=False)
    assert edictos.huella_de(sin) != edictos.huella_de(otro_sin)
    # Y no se confunde con la del mismo edicto que SÍ declara su IUE.
    assert edictos.huella_de(sin) != edictos.huella_de(_con_iue(5, "999-99999/2099"))


def test_leer_una_linea_no_parsea_las_anteriores():
    """B307, VARIANTE (c) DEL RESPONSABLE, Y EL MOTIVO NO ES LA VELOCIDAD:
    Lo que había antes armaba una `Entrada` por cada línea hasta la pedida, o
    sea que leer la del medio de una publicación **parseaba unas 480 entradas
    de terceros**; esto cuenta líneas y parsea una. Medido en el servidor con
    el archivo real: 0,185 s contra 0,018 para 50 coincidencias.

    SE EJERCE EL EFECTO (14.3): se cuenta cuántas veces se parseó, con un
    precomputado cuyas líneas anteriores REVIENTAN al parsearse. Preguntar por
    el tipo del retorno diría cómo está escrito y no qué hace.
    """
    buenas = _pre_con([_con_iue(i, "999-99999/2099") for i in range(40)])
    # La línea 20 es la que se pide; las demás se vuelven impares a propósito:
    # si algo las parsea, revienta.
    rotas = [l if i == 20 else "no-son-doce-campos" for i, l in enumerate(buenas)]

    e = edictos.entradas_por_linea(iter(rotas), [20]).get(20)
    assert e is not None and e.edicto == 20

    # Y LA OTRA DIRECCIÓN, que es la que lo vuelve una medición y no una
    # descripción: leer la publicación entera, que es lo que hacía el camino
    # viejo, SÍ parsea las anteriores y revienta con las mismas líneas.
    with pytest.raises(ValueError):
        list(edictos.leer_precomputado(iter(rotas)))


def test_la_linea_se_cuenta_como_la_cuenta_el_lector_del_precomputado():
    """LA NUMERACIÓN TIENE QUE SER LA MISMA O SE MUESTRA LA ENTRADA DE OTRA
    PERSONA. `leer_precomputado` saltea las líneas vacías, así que contar líneas
    del archivo daría otra entrada. Verificado contra `leer_precomputado`, que
    es la numeración que el `.iue` ya guarda."""
    entradas = [_con_iue(i, "999-99999/2099") for i in range(6)]
    pre = _pre_con(entradas)
    # Con vacías intercaladas, como queda un archivo escrito en dos pasadas.
    con_vacias = []
    for l in pre:
        con_vacias += [l, ""]

    por_linea = [edictos.entradas_por_linea(iter(con_vacias), [n])[n].edicto
                 for n in range(6)]
    por_lector = [e.edicto for e in edictos.leer_precomputado(iter(con_vacias))]
    assert por_linea == por_lector == [0, 1, 2, 3, 4, 5]


def test_una_linea_que_no_llega_devuelve_None_y_no_revienta():
    """Es el caso del archivo regenerado con menos entradas: la línea guardada
    puede quedar fuera. Devuelve None y quien llama cae a la lectura por página,
    que es la de hoy (B307)."""
    pre = _pre_con([_con_iue(1, "999-99999/2099")])
    assert edictos.entradas_por_linea(iter(pre), [5]).get(5) is None
    assert edictos.entradas_por_linea(iter(pre), [-1]).get(-1) is None

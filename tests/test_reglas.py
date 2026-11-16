"""Lógica de filtrado. Sin base ni red."""

from datetime import date

import pytest

from worker import reglas
from scripts.movimientos import clasificar
from worker.reglas import (CLAVE, MAS, MENOS, avisa, hash_movimiento,
                           parse_fecha, sede_actual, tiene_texto_detras)


# --- niveles (CLAUDE.md sección 5) -----------------------------------------

@pytest.mark.parametrize("tipo, nivel, esperado", [
    # Resolución del juez: avisa en los tres niveles.
    ("Decreto", MAS, True),
    ("Decreto", CLAVE, True),
    ("Decreto", MENOS, True),
    # B634 (el responsable, 02/11/2026): MENOS avisa SOLO el decreto y el pase a otro juzgado. El casillero de audiencias salió de MENOS
    # (la audiencia que importa vive en el decreto, y el decreto sí avisa en MENOS); sigue avisando en CLAVE y MAS.
    ("Casillero De Audiencias", CLAVE, True),
    ("Casillero De Audiencias", MENOS, False),
    ("Archivo", MENOS, False),
    ("Otro Juzgado (Remite)", MENOS, True),
    # Señal media: entra en CLAVE, no en MENOS.
    ("Notificaciones", CLAVE, True),
    ("Notificaciones", MENOS, False),  # B634: bajó de MENOS (el responsable, 02/11/2026)
    ("Casillero Término", CLAVE, True),
    ("Casillero Término", MENOS, False),
    # ETEC SUBIÓ A ALTA EL 16/09/2026 y el caso se conserva con la expectativa
    # nueva, no se borra (14.3): lo que cambió es la regla, no el caso. Puede
    # ser un turno al que hay que ir, con la citación por la policía, así que
    # es la asimetría de la audiencia y no puede faltarle a quien pidió menos.
    # B634 (02/11/2026) lo saca de MENOS: la regla cambió otra vez, el caso se conserva.
    ("ETEC", CLAVE, True),
    ("ETEC", MENOS, False),
    # El casillero subió de NULA —donde no le llegaba a nadie— al mismo nivel,
    # sin estar confirmado que sea lo mismo: es la pregunta 11 del abogado, y
    # avisar de más cuesta menos que no avisar.
    ("Casillero Solicitudes ETEC", CLAVE, True),
    ("Casillero Solicitudes ETEC", MENOS, False),  # B634
    # Ruido: solo en MAS. Mesa De Giro sola es el 28% de los movimientos.
    ("Mesa De Giro", MAS, True),
    ("Mesa De Giro", CLAVE, False),
    ("Mesa De Giro", MENOS, False),
    ("Oficina Actuaria", CLAVE, False),
    ("Despacho Del Juez", CLAVE, False),
])
def test_niveles(tipo, nivel, esperado):
    assert avisa(tipo, nivel) is esperado


def test_tipo_desconocido_avisa_en_todos_los_niveles():
    """Un falso positivo molesta; un falso negativo pierde una audiencia."""
    for nivel in (MAS, CLAVE, MENOS):
        assert avisa("Zaraza Nunca Vista", nivel) is True


def test_vocabulario_del_manual_en_mayusculas():
    """El manual del PJ usa MAYÚSCULAS y los datos reales Title Case.
    Los tipos del manual no están en el diccionario, así que avisan."""
    assert avisa("PRESENTADO", MENOS) is True
    assert avisa("AL DESPACHO", CLAVE) is True
    # Y un tipo conocido tiene que clasificar igual escrito de las dos formas.
    assert avisa("MESA DE GIRO", CLAVE) == avisa("Mesa De Giro", CLAVE) is False


def test_nivel_invalido_es_error():
    with pytest.raises(ValueError):
        avisa("Decreto", "TODOS")


# --- identidad del movimiento ----------------------------------------------

def test_hash_estable_e_independiente_del_orden_de_claves():
    a = {"fecha": "03/09/2026", "tipo": "Decreto", "decreto": "5/2026", "sede": "Ejemplo 2ºT"}
    b = {"sede": "Ejemplo 2ºT", "decreto": "5/2026", "tipo": "Decreto", "fecha": "03/09/2026"}
    assert hash_movimiento(a) == hash_movimiento(b)


def test_hash_normaliza_espacios():
    a = {"fecha": "03/09/2026", "tipo": "Mesa  De   Giro", "decreto": "", "sede": "X"}
    b = {"fecha": "03/09/2026", "tipo": "Mesa De Giro", "decreto": "", "sede": "X"}
    assert hash_movimiento(a) == hash_movimiento(b)


def test_hash_distingue_mismo_tipo_en_dias_distintos():
    a = {"fecha": "03/09/2026", "tipo": "Mesa De Giro", "decreto": "", "sede": "X"}
    b = {"fecha": "04/09/2026", "tipo": "Mesa De Giro", "decreto": "", "sede": "X"}
    assert hash_movimiento(a) != hash_movimiento(b)


# --- decreto ---------------------------------------------------------------

def test_el_decreto_cuelga_del_campo_no_del_tipo():
    """Manual del PJ pág. 4: el decreto 5/2010 viene en un movimiento
    'BAJO DE DESPACHO'. Filtrar por tipo == 'Decreto' perdería ese texto."""
    mov = {"tipo": "BAJO DE DESPACHO", "decreto": "5/2010"}
    assert tiene_texto_detras(mov) is True
    assert tiene_texto_detras({"tipo": "AL DESPACHO", "decreto": ""}) is False
    assert tiene_texto_detras({"tipo": "Mesa De Giro"}) is False


# --- fechas y sede ---------------------------------------------------------

def test_parse_fecha():
    assert parse_fecha("01/02/2010") == date(2010, 2, 1)
    assert parse_fecha("  03/09/2026 ") == date(2026, 9, 3)
    assert parse_fecha("") is None
    assert parse_fecha(None) is None
    assert parse_fecha("cualquier cosa") is None


def test_sede_actual_es_la_del_movimiento_mas_reciente():
    movs = [
        {"fecha": "01/02/2025", "sede": "Jdo.Ldo. Ejemplo 1ºT"},
        {"fecha": "03/09/2026", "sede": "Jdo.Ldo. Ejemplo 2ºT"},
        {"fecha": "01/06/2025", "sede": "Jdo.Ldo. Ejemplo 1ºT"},
    ]
    assert sede_actual(movs) == "Jdo.Ldo. Ejemplo 2ºT"


def test_sede_actual_ignora_movimientos_sin_sede():
    movs = [{"fecha": "03/09/2026", "sede": ""},
            {"fecha": "01/02/2025", "sede": "Jdo.Ldo. Ejemplo 1ºT"}]
    assert sede_actual(movs) == "Jdo.Ldo. Ejemplo 1ºT"
    assert sede_actual([]) is None


# --- archivo: la oficina no es el estado procesal ---------------------------
#
# Lo marcaron los abogados y es la confusión más probable de todo el
# diccionario: en castellano común "archivo" significa que algo terminó y se
# guardó. El error original del proyecto fue traducir el pase por la oficina
# como si fuera el estado de la causa.

def test_el_titulo_de_archivo_no_afirma_que_la_causa_termino():

    titulo = clasificar("Archivo")["titulo"].lower()
    for palabra in ("se archivó", "terminó", "terminado", "cerró", "cerrado",
                    "finalizó", "concluyó"):
        assert palabra not in titulo, f"el título afirma un estado: {titulo!r}"


def test_el_detalle_de_archivo_desarma_la_confusion():
    """No alcanza con que el título sea una ubicación: la palabra "Archivo"
    trae el significado del castellano común puesta, así que el detalle tiene
    que negarlo explícitamente."""
    from scripts.movimientos import clasificar

    detalle = clasificar("Archivo")["detalle"].lower()
    # B523: con las palabras de la persona («juicio», no «causa»; «no quiere decir», no «no significa»).
    assert "no quiere decir que el juicio terminó" in detalle
    assert "no el estado de tu juicio" in detalle


def test_archivo_ya_no_avisa_en_menos():
    """Estaba en ALTA porque la traducción vieja decía "el expediente se
    archivó", o sea un final de causa. Cuando se descubrió que era un pase por
    una oficina se arregló el TEXTO y nadie volvió a mirar el NIVEL que ese
    texto falso justificaba.

    Como pase es casi siempre trámite interno, y la remisión que suele
    seguirlo ya avisa por su cuenta con `otro juzgado (remite)`."""
    from scripts.movimientos import clasificar
    from worker import reglas

    assert clasificar("Archivo")["nivel"] == "MEDIA"
    assert reglas.avisa("Archivo", "MAS")
    assert reglas.avisa("Archivo", "CLAVE")
    assert not reglas.avisa("Archivo", "MENOS")


def test_el_archivado_de_verdad_sigue_cubierto():
    """El que cierra la causa se resuelve por decreto y vive en el texto de la
    resolución, no en el ruteo. `Decreto` es ALTA, así que avisa en los tres
    niveles y ese caso no se pierde."""
    from worker import reglas

    for nivel in ("MAS", "CLAVE", "MENOS"):
        assert reglas.avisa("Decreto", nivel)


def test_notificaciones_avisa_en_mas_y_en_clave_pero_ya_no_en_menos():
    """B634 (el responsable, 02/11/2026): estaba en los tres niveles por el plazo que puede empezar a correr. Quien pide MENOS recibe solo la
    resolución del juez (y esa sí avisa) y el cambio de juzgado; las Notificaciones bajan a CLAVE y MAS."""
    from worker import reglas

    for nivel in ("MAS", "CLAVE"):
        assert reglas.avisa("Notificaciones", nivel)
    assert not reglas.avisa("Notificaciones", "MENOS")


# --- tolerar cómo escribe el PJ --------------------------------------------
#
# El PJ escribe sin tildes: en el primer decreto real dice "Tengase presente".
# Toda comparación contra texto suyo pasa por la misma normalización, y hasta
# hace poco ninguna lo hacía.

@pytest.mark.parametrize("escrito", [
    "Casillero Término", "Casillero Termino", "CASILLERO TERMINO",
    "casillero  termino ",
])
def test_el_diccionario_reconoce_el_tipo_escrito_de_cualquier_forma(escrito):
    from scripts.movimientos import clasificar

    d = clasificar(escrito)
    assert d["conocido"] is True, f"{escrito!r} cayó como tipo desconocido"
    assert d["nivel"] == "MEDIA"


def test_el_hash_no_cambia_por_una_tilde_ni_por_la_caja():
    """Si cambiara, el mismo movimiento entra como nuevo y se avisa de vuelta.
    En una normalización global del PJ, sería el historial entero de todos."""
    base = {"fecha": "09/09/2026", "tipo": "Casillero Término",
            "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"}
    for variante in ({"tipo": "Casillero Termino"},
                     {"tipo": "CASILLERO TERMINO"},
                     {"sede": "JDO.LDO. EJEMPLO 2ºT"},
                     {"tipo": "Casillero   Término"}):
        assert (reglas.hash_movimiento(base)
                == reglas.hash_movimiento({**base, **variante})), variante


def test_el_hash_sale_igual_desde_el_ws_y_desde_la_fila_guardada():
    """Es lo que hace posible la migración: recalcular desde la base tiene que
    dar exactamente lo mismo que calcular desde la respuesta del WS."""
    from datetime import date

    mov = {"fecha": "09/09/2026", "tipo": "Decreto", "decreto": "3031/2026",
           "sede": "Jdo.Ldo. Ejemplo 2ºT"}
    assert reglas.hash_movimiento(mov) == reglas.hash_de(
        date(2026, 9, 9), "Decreto", "3031/2026", "Jdo.Ldo. Ejemplo 2ºT")


def test_el_hash_sigue_distinguiendo_lo_que_es_distinto():
    """Normalizar no puede volverlo ciego: dos movimientos que difieren de
    verdad tienen que seguir siendo dos."""
    base = {"fecha": "09/09/2026", "tipo": "Decreto", "decreto": "1/2026",
            "sede": "X"}
    for variante in ({"fecha": "10/09/2026"}, {"tipo": "Mesa De Giro"},
                     {"decreto": "2/2026"}, {"sede": "Y"}):
        assert (reglas.hash_movimiento(base)
                != reglas.hash_movimiento({**base, **variante})), variante


@pytest.mark.parametrize("marca", [":: DECRETO RESERVADO ::",
                                   ":: Decreto Reservado ::",
                                   "::  decreto reservado  ::"])
def test_el_decreto_reservado_se_reconoce_escrito_de_cualquier_forma(marca):
    """Si no lo reconoce, la persona ve esa cadena como si fuera el texto de
    la resolución."""
    from web import decreto

    assert decreto.MARCA_RESERVADO in reglas.normalizar(marca)


# --- la carátula NO sale del backend ---------------------------------------
#
# Hubo un fragmento tapado en la confirmación del alta y se revirtió: con
# apellidos cortos no hay recorte posible —"PEREZ, JUAN" tapado deja el
# apellido entero— y con largos el fragmento igual identifica para quien ya
# sospecha, que es el atacante que R1 tiene en mente.
#
# Los tests del recorte se fueron con él. Queda este, que es la garantía:

def test_el_backend_no_arma_ningun_fragmento_de_caratula():
    """Si vuelve a aparecer un recortador, que sea una decisión y no un
    archivo que quedó dando vueltas."""
    import scripts.movimientos as m
    assert not hasattr(m, "resumen_caratula")

# --- el PJ escribe el mismo tipo de dos formas -----------------------------
#
# Dejó de ser hipótesis. En una muestra de 297 movimientos de seis
# expedientes conviven `Mesa de Giro` (46) con `Mesa De Giro` (14),
# `Despacho del Juez` (25) con `Despacho Del Juez` (14) y
# `Casillero de Audiencias` (3) con `Casillero De Audiencias` (1).
#
# Sin normalizar, la mitad de los `Mesa de Giro` del padrón serían tipos
# desconocidos: avisarían en los tres niveles, entrarían en la cola del
# diccionario y degradarían MENOS hacia MAS. Y nada fallaría.
#
# Estaba implementado y NINGÚN TEST LO EJERCÍA: todos los tests usaban una
# sola de las dos formas (sección 14).

VARIANTES_MEDIDAS = [
    ("Mesa de Giro", "Mesa De Giro"),
    ("Despacho del Juez", "Despacho Del Juez"),
    ("Casillero de Audiencias", "Casillero De Audiencias"),
]


@pytest.mark.parametrize("una,otra", VARIANTES_MEDIDAS)
def test_las_dos_cajas_son_el_mismo_tipo(una, otra):
    a, b = clasificar(una), clasificar(otra)
    assert a["conocido"] and b["conocido"], f"{una!r} / {otra!r}"
    assert a["clave"] == b["clave"]
    assert a["titulo"] == b["titulo"]
    assert a["nivel"] == b["nivel"]


@pytest.mark.parametrize("una,otra", VARIANTES_MEDIDAS)
def test_las_dos_cajas_avisan_igual_en_los_tres_niveles(una, otra):
    """Lo que importa de verdad: que la caja no cambie a quién le llega."""
    for nivel in reglas.NIVELES:
        assert reglas.avisa(una, nivel) == reglas.avisa(otra, nivel)


@pytest.mark.parametrize("una,otra", VARIANTES_MEDIDAS)
def test_las_dos_cajas_dan_el_mismo_hash(una, otra):
    """Y no entran como movimientos distintos.

    Es la otra mitad: si el hash distinguiera la caja, el día que el PJ
    cambie una mayúscula el movimiento entra como nuevo y se avisa de vuelta.
    """
    f = date(2026, 9, 9)
    assert (reglas.hash_de(f, una, None, "Jdo.Ldo. Ejemplo 1ºT")
            == reglas.hash_de(f, otra, None, "Jdo.Ldo. Ejemplo 1ºT"))


def test_el_hash_de_la_fila_sigue_a_la_derivacion_de_la_fila():
    """EL MISMO HECHO CALCULADO DOS VECES (14.4, revisión de B107). La fila
    derivaba tipo, decreto y sede del movimiento crudo, y `hash_movimiento` los
    volvía a derivar por su cuenta desde el mismo crudo, sin que ninguna mandara
    sobre la otra. El día que una cambie, el movimiento entra como nuevo y se
    avisa de vuelta, **sin que nada falle**.

    LO QUE ESTE TEST PUEDE ENCONTRAR, Y POR QUÉ ESTÁ ESCRITO ASÍ. Comparar
    `fila[4]` contra `hash_de(fila[0..3])` no serviría: con la derivación
    compartida eso es cierto por construcción y el test no podría fallar nunca,
    que es la clase que la sección 14.3 existe para no escribir. Lo que sí
    puede fallar es cruzar los DOS caminos que el sistema usa de verdad: el de
    la fila y el de `hash_movimiento`, que lee la respuesta del WS. Si se
    separan, la segunda corrida encola el historial entero.

    El caso raro importa: espacios de más, vacíos y `None` son justo donde dos
    derivaciones se van.
    """
    import itertools
    tipos = ["Mesa De Giro", " Mesa  de   Giro ", "Decreto", "", None]
    decretos = ["5/2010", " 5/2010 ", "", None]
    sedes = ["Jdo.Ldo. Ejemplo 2ºT", None, "  "]
    vistos = 0
    for t, d, s in itertools.product(tipos, decretos, sedes):
        mov = {"fecha": "01/09/2026", "tipo": t, "decreto": d, "sede": s}
        fila = reglas.fila_movimiento(mov)
        assert fila is not None
        assert fila[4] == reglas.hash_movimiento(mov), (t, d, s)
        vistos += 1
    assert vistos == len(tipos) * len(decretos) * len(sedes)


# --- B90: la sede el día del traspaso ---------------------------------------

DIA_DEL_TRASPASO = [
    {"fecha": "01/09/2026", "tipo": "Otro Juzgado (Remite)",
     "sede": "Jdo.Ldo. Vieja 1ºT"},
    {"fecha": "01/09/2026", "tipo": "Mesa De Giro", "sede": "Jdo.Ldo. Nueva 2ºT"},
]


@pytest.mark.parametrize("orden", [DIA_DEL_TRASPASO, DIA_DEL_TRASPASO[::-1]])
def test_el_dia_del_traspaso_no_se_nombra_la_sede_que_envia(orden):
    """B90. La sede del movimiento de remisión es LA QUE ENVÍA, el mismo día hay
    filas en las dos sedes, y el web service no da hora: si ese día la remisión
    cae primera, el sistema nombra el juzgado que acaba de dejar de tener el
    expediente, con su dirección y su teléfono, justo el día que cambió.

    LAS DOS ÓRDENES: la remisión se mira última venga primera o última en la
    lista, así que el resultado no puede depender de cuál venga primera.
    """
    assert reglas.sede_actual(orden) == "Jdo.Ldo. Nueva 2ºT"


def test_si_el_dia_solo_tiene_la_remision_se_devuelve_esa():
    """Lo que no cubre, escrito: sin otra cosa que devolver, la sede que envía
    es mejor que ninguna. Mostrar de menos acá deja a la persona sin el juzgado."""
    assert reglas.sede_actual([DIA_DEL_TRASPASO[0]]) == "Jdo.Ldo. Vieja 1ºT"


def test_la_remision_de_un_dia_VIEJO_no_le_gana_al_dia_nuevo():
    """La fecha manda primero: la remisión va última DENTRO de su día, no al
    final de todo. Si no, una remisión vieja podría tapar un día más nuevo."""
    movs = DIA_DEL_TRASPASO + [
        {"fecha": "05/09/2026", "tipo": "Otro Juzgado (Remite)",
         "sede": "Jdo.Ldo. Tercera 3ºT"}]
    assert reglas.sede_actual(movs) == "Jdo.Ldo. Tercera 3ºT"


def test_la_remision_se_reconoce_escrita_de_cualquier_forma():
    """El PJ escribe el mismo tipo de dos formas (sección 5), así que esto se
    compara normalizado o la regla vale para una sola de ellas."""
    for escrito in ("Otro Juzgado (Remite)", "OTRO JUZGADO (REMITE)",
                    "otro juzgado (remite)", "Otro  Juzgado (Remite)"):
        movs = [dict(DIA_DEL_TRASPASO[0], tipo=escrito), DIA_DEL_TRASPASO[1]]
        assert reglas.sede_actual(movs) == "Jdo.Ldo. Nueva 2ºT", escrito


def test_el_casillero_de_edictos_se_destaca_pero_ya_no_avisa_en_menos():
    """B226 (21/09/2026): es el paso previo a una publicación que puede valer como notificación, y por eso lleva su línea propia en el
    correo. B634 (02/11/2026, el responsable) lo saca de MENOS: el nivel decide quién recibe el aviso, `destacar` decide la línea propia."""
    import dias
    from scripts import movimientos
    ficha = movimientos.clasificar("Casillero De Edictos")
    assert ficha["nivel"] == movimientos.MEDIA and ficha["destacar"] is True
    assert reglas.avisa("Casillero De Edictos", "CLAVE")
    assert not reglas.avisa("Casillero De Edictos", "MENOS")
    assert dias._destacada(ficha)
    assert "suele" not in ficha["detalle"], "un caso de uno no sostiene «suele»"


def test_B634_el_nivel_menos_deja_pasar_solo_el_decreto_y_el_cambio_de_juzgado():
    """B634 (el responsable, 02/11/2026): «Solo Decretos del juez a quien pidio menos avisos o cambios de juzgado». Se mira TODA la tabla, y no una
    lista a mano de los casos conocidos: una entrada nueva que avise en MENOS tiene que ser una decisión que ponga este test en rojo."""
    from scripts import movimientos

    avisan = sorted(clave for clave, ficha in movimientos.MOVIMIENTOS.items() if ficha["nivel"] in reglas.PASA[reglas.MENOS])
    assert avisan == ["decreto", "otro juzgado (remite)"], avisan
    assert reglas.avisa("Decreto", "MENOS") and reglas.avisa("Otro Juzgado (Remite)", "MENOS")
    # el que no está en la tabla sigue avisando en los tres niveles (sección 5): no es una entrada
    assert reglas.avisa("TIPO QUE NO EXISTE", "MENOS")


def test_B634_el_texto_de_archivo_dice_que_la_orden_esta_en_el_decreto():
    """B634 (el responsable, 02/11/2026): el archivo de una causa lo ordena antes un decreto del juez y el pase a Archivo lo ejecuta; pasar por
    Archivo sin ese decreto no quiere decir que la causa terminó."""
    from scripts import movimientos

    d = movimientos.clasificar("Archivo")["detalle"]
    assert "lo ordena antes en un decreto" in d
    assert "no quiere decir que el juicio terminó" in d

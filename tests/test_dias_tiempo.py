"""
El tiempo verbal de cada día: presente para la ubicación actual, pasado para
lo demás.

"Pasó por Mesa de Giro" dos líneas abajo de "Ahora está en Mesa De Giro" se
contradice, y "Está en el despacho del juez" en un día de hace un mes es falso.
"""

from datetime import date

import pytest

import dias
import fechas
import marcado
import textos
from scripts.movimientos import MOVIMIENTOS, SIN_NIVEL

HOY, AYER = date(2026, 9, 11), date(2026, 9, 10)


def m(fecha, tipo, decreto=None):
    return {"fecha": fecha, "tipo": tipo, "decreto": decreto}


# EL TIEMPO VERBAL YA NO VIVE EN EL TÍTULO DEL DÍA (19/09/2026, paso 1). El
# título es uno solo y genérico, así que el presente quedó donde sigue
# significando algo: la LÍNEA de una oficina de señal alta, y la ficha, que
# dice "Ahora está en". Los cuatro casos de abajo son los mismos de antes, con
# la expectativa nueva.


def test_con_dos_oficinas_la_pagina_nombra_la_ultima():
    """B228: desde B138 el orden dentro del día es dato, así que la página dice
    el recorrido también con varias oficinas. Los movimientos llegan del primero
    al último.

    LA FORMA CAMBIÓ EL 02/10/2026 (B300, corrección del responsable): decía «El
    expediente quedó en X», y la decidida —la que el aviso, el bot y `/ultimos`
    ya usaban— es «El {fecha} pasó de A a B». **El caso se conserva con la
    expectativa nueva**: lo que cambió es el texto, no qué día se nombra.
    """
    movs = [m(HOY, "Alguacil"), m(HOY, "Mesa De Giro")]
    j = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    assert dias.titulo_pagina(j[0]) == "El 11/09/2026 pasó de Alguacil a Mesa de giro"


def test_con_una_sola_oficina_la_pagina_la_nombra():
    movs = [m(HOY, "Alguacil")]
    j = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    # B927 (auditoría del 26/11): con una sola, la fecha y el nombre; «pasó por Escrito» hacía leer un lugar.
    assert dias.titulo_pagina(j[0]) == "El 11/09/2026: Alguacil"
    # …y el correo y el bot siguen con el genérico: ahí no hay recorrido que
    # tape, y el título de la oficina ya va en su propia línea.
    assert j[0].lineas[0].titulo == textos.DIA_TRAMITE


def test_el_titulo_del_dia_es_UNO_SOLO_y_no_lleva_tiempo_verbal():
    """Convivían cuatro títulos y el genérico venía en dos tiempos. La ficha
    ya dice dónde está; el título del día dejó de competir con ella."""
    movs = [m(HOY, "Casillero Término"), m(AYER, "Casillero Término")]
    j = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    assert j[0].lineas[0].titulo == textos.DIA_TRAMITE
    assert j[1].lineas[0].titulo == textos.DIA_TRAMITE
    assert not hasattr(textos, "DIA_TRAMITE_AHORA")


def test_sin_ubicacion_actual_el_titulo_es_el_mismo():
    movs = [m(HOY, "Casillero Término")]
    assert dias.agrupar(movs, "MAS")[0].lineas[0].titulo == textos.DIA_TRAMITE


def test_la_oficina_de_senal_alta_SI_va_en_presente_el_dia_actual():
    """Es lo único que conserva el tiempo verbal, y ahí sigue sirviendo: esa
    línea nombra UNA oficina, así que puede decir si el expediente está o
    estuvo en ella."""
    # `Alguacil` y no `Otro Juzgado (Remite)`: el presente se DERIVA del título
    # (B45) y el de la remisión no entra en la regla, así que devuelve None y
    # queda el pasado, que es cierto siempre.
    movs = [m(HOY, "Alguacil"), m(AYER, "Alguacil")]
    j = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    assert j[0].lineas[1].titulo.startswith("Está")
    assert j[1].lineas[1].titulo.startswith("Estuvo")


def test_otra_oficina_del_mismo_dia_sigue_en_pasado():
    """Por las oficinas que no son la actual, pasó. Desde la opción (a), con
    dos oficinas el mismo día ninguna es la actual: las dos en pasado."""
    movs = [m(HOY, "Alguacil"), m(HOY, "Mesa De Giro")]
    j = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    assert j[0].lineas[1].titulo == "Estuvo con el alguacil"


def test_con_varias_oficinas_el_ultimo_dia_esta_en_la_ultima():
    """OPCIÓN (a), 14/09/2026. El orden dentro del día no consta: nada va en
    presente y la línea nombra todas las oficinas."""
    movs = [m(HOY, "Notificaciones"), m(HOY, "Mesa De Giro"), m(AYER, "Oficina Actuaria")]
    # B228, 21/09/2026: la dirección del orden está confirmada (decisión del
    # responsable), así que dice dónde está aunque el día tenga varias oficinas.
    # El caso es el mismo y la expectativa es la nueva (14.3).
    assert dias.donde_esta(movs) == ("Mesa de giro", HOY)
    assert dias.paso_por(movs) == (["Notificaciones", "Mesa de giro"], HOY)


def test_con_una_oficina_y_un_decreto_tampoco_se_afirma():
    movs = [m(HOY, "Despacho Del Juez"), m(HOY, "Decreto", "5/2026")]
    assert dias.donde_esta(movs) is None
    assert dias.paso_por(movs) == (["Despacho del juez"], HOY)


def test_la_misma_oficina_escrita_distinto_es_una_sola():
    movs = [m(HOY, "Mesa de Giro"), m(HOY, "Mesa De Giro")]
    assert dias.donde_esta(movs) == ("Mesa de giro", HOY)
    assert dias.paso_por(movs) is None


def test_solo_decretos_no_hay_linea():
    movs = [m(HOY, "Decreto", "5/2026")]
    assert dias.donde_esta(movs) is None and dias.paso_por(movs) is None


def test_enumerar():
    assert dias.enumerar(["A"]) == "A"
    assert dias.enumerar(["A", "B"]) == "A y B"
    assert dias.enumerar(["A", "B", "C"]) == "A, B y C"
    import marcado
    assert dias.enumerar(["A", "B<"], marcado.negrita) == "<b>A</b> y <b>B&lt;</b>"


def test_cada_ubicacion_del_diccionario_tiene_pasado_y_presente():
    """Desde el 14/09/2026 la tabla trae también tipos sin nivel, que no tienen
    título y se presentan como desconocidos. Para los clasificados, la regla
    es la misma de antes."""
    # EL PRESENTE SE DERIVA, no se escribe (B45, 16/09/2026): era el mismo hecho
    # en dos lugares, quince veces. El caso viejo se conserva con la expectativa
    # nueva, que es lo que pide 14.3.
    import scripts.movimientos as movimientos_mod
    clasificados = {k: f for k, f in MOVIMIENTOS.items() if f["nivel"] is not SIN_NIVEL}
    for clave, ficha in clasificados.items():
        assert not ficha["titulo"].startswith("Está"), clave
        ahora = movimientos_mod.titulo_ahora(ficha)
        if ahora is not None:
            assert ahora.startswith("Está"), clave
    # Los únicos sin presente, y por DOS motivos distintos: los dos primeros
    # describen un hecho y no un lugar, así que la regla no los toca sola; el
    # tercero lo declara la entrada, y el motivo es la sección 5.
    sin_presente = {k for k, f in clasificados.items()
                    if movimientos_mod.titulo_ahora(f) is None}
    assert sin_presente == {"decreto", "otro juzgado (remite)", "archivo"}


def test_archivo_no_se_dice_nunca_en_presente():
    """LA ENTRADA MÁS PELIGROSA DEL DICCIONARIO (sección 5). En castellano común
    "archivo" ya quiere decir que algo terminó: "Pasó por la oficina de Archivo"
    deja ver que fue un pase, y "Está en la oficina de Archivo" empuja hacia "el
    expediente está archivado", que es lo que el detalle de esa entrada existe
    para negar.

    Lo agarró la derivación de B45: la regla le inventaba un presente que nadie
    había escrito. Ahora lo declara la entrada, no una lista aparte (14.6).
    """
    import scripts.movimientos as movimientos_mod
    ficha = MOVIMIENTOS["archivo"]
    assert ficha.get("sin_presente") is True
    assert movimientos_mod.titulo_ahora(ficha) is None


def test_el_decreto_no_cuenta_las_oficinas_que_muestra_el_recorrido():
    """LA REGLA CAMBIÓ el 14/09/2026. Contaba oficinas distintas ("pasó por 2
    oficinas"), y con el recorrido a la vista era repetirlo. Mismo caso, con
    la expectativa nueva."""
    movs = [m(HOY, "Decreto", "5/2026"), m(HOY, "Mesa De Giro"),
            m(HOY, "Mesa De Giro"), m(HOY, "Oficina Actuaria")]
    dia = dias.agrupar(movs, "MAS")[0]
    assert dia.lineas[0].detalle == ""
    assert dia.recorrido == ["Mesa De Giro", "Mesa De Giro", "Oficina Actuaria"]


def test_paso_por_va_en_orden_y_no_saca_la_vuelta_repetida():
    """B228: el 27/08 del responsable, con dos pasadas por Mesa De Giro. Sacar
    la repetida haría falso «en ese orden»; dos pasadas SEGUIDAS sí se juntan."""
    movs = [m(HOY, "Decreto"), m(HOY, "Mesa De Giro"), m(HOY, "Notificaciones"),
            m(HOY, "Oficina Actuaria"), m(HOY, "Mesa De Giro"), m(HOY, "Casillero Término")]
    for x in movs:
        x["decreto"] = "5/2099" if x["tipo"] == "Decreto" else ""
    nombres, _ = dias.paso_por(movs)
    # SIN «la oficina» NI ARTÍCULO DESDE B323 (07/10/2026): los nombres tal como
    # los escribe el Poder Judicial. **«en ese orden» también se fue**: el «de … a
    # …» ya dice el orden, y lo que se verifica acá es que la vuelta repetida a
    # Mesa De Giro sigue en la frase y no se junta con la primera.
    assert nombres == ["Mesa de giro", "Notificaciones", "Oficina actuaria",
                       "Mesa de giro", "Casillero término"]
    assert dias.frase_paso(nombres) == (
        "de Mesa de giro a Notificaciones, a Oficina actuaria, a Mesa de giro "
        "y por último a Casillero término")
    assert dias.frase_paso(["A", "B"]) == "de A a B"
    assert dias.secuencia([m(HOY, "A"), m(HOY, "A"), m(HOY, "B")]) == ["A", "B"]


def test_el_titulo_del_dia_en_la_pagina_dice_el_numero_del_decreto():
    """22/09/2026, decisión del responsable: el número va en el título, no
    «Resolución del juzgado:».

    **Y DESDE EL 06/10/2026 VA PRIMERO LA FECHA** (B310, tercera vuelta): la
    historia se ordena por fecha y esta era la única tarjeta que encabezaba con
    otra cosa, así que había que leer el cuerpo para ubicarla en el tiempo.
    """
    import fechas as _f
    hoy = _f.corta(HOY)
    uno = dias.agrupar([m(HOY, "Decreto", "5/2026")], "MAS")[0]
    assert dias.titulo_pagina(uno) == f"Resolución del {hoy} · nº 5/2026"
    dos = dias.agrupar([m(HOY, "Decreto", "5/2026"), m(HOY, "Decreto", "6/2026")], "MAS")[0]
    assert dias.titulo_pagina(dos) == f"Resoluciones del {hoy} · nº 5/2026 y 6/2026"


def test_el_titulo_de_la_pagina_va_sin_punto_final():
    """B247 (22/09/2026, pedido del responsable): en la página son títulos y no
    oraciones. En el correo y en el bot el mismo texto conserva su punto."""
    # Con dos oficinas, que es el camino que usa la constante del bot (B927: con una sola, la página dice
    # «El {fecha}: {oficina}», que no lleva punto).
    movs = [m(HOY, "Alguacil"), m(HOY, "Mesa De Giro")]
    dia = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))[0]
    assert dias.titulo_pagina(dia) == "El 11/09/2026 pasó de Alguacil a Mesa de giro"
    # El texto no cambió: el punto se saca en la página, no en la constante,
    # porque en el correo y en el bot la oración termina de verdad. Y desde
    # B300 la página usa LA MISMA constante que el bot, así que esto lo ejerce
    # de verdad: si el punto no se sacara, el título lo traería.
    assert textos.BOT_PASO_POR.format(fecha="x", recorrido="y", habiles="").endswith(".")
    assert dias.render_mail(dia).splitlines()[0].endswith(".")


def test_ningun_nombre_de_oficina_lleva_articulo_ni_la_palabra_oficina_antepuesta():
    """B323 (07/10/2026, decisión del responsable): **DEROGA B294** (01/10/2026),
    que anteponía «la oficina» o «la» al nombre para que «Oficios» suelto no se
    leyera como un sustantivo común. Un solo criterio para todas: el nombre tal
    como lo escribe el Poder Judicial.

    SE VERIFICA SOBRE TODO EL DICCIONARIO y no sobre tres ejemplos: el viejo
    criterio salía del diccionario, así que si algún tipo conservara la
    decoración por otro camino lo vería el recorrido entero. Y se verifica que
    `nombre_oficina` ya no existe: dejarla como una función que devuelve su
    argumento era dejar el lugar donde alguien vuelva a decorar sin que nada se
    entere (14.4).

    **EL RIESGO QUE B294 RESOLVÍA SIGUE EXISTIENDO Y SE ACEPTÓ**: «pasó de Oficios
    a Oficina Actuaria» se lee con un sustantivo común en el medio. Queda escrito
    en `dias.oficinas_de` y en `textos.py`, con la fecha al lado.
    """
    assert not hasattr(dias, "nombre_oficina"), "la decoración de B294 está derogada"
    for crudo in ("Oficios", "Notificaciones", "Oficina Actuaria", "Mesa De Giro",
                  "Despacho Del Juez", "Casillero Término", "Archivo"):
        # B1134 (g): las mismas palabras, sin nada antepuesto; solo cambian las mayúsculas.
        assert [n.lower() for n in dias.oficinas_de([crudo])] == [crudo.lower()]
    for clave in MOVIMIENTOS:
        tipo = clave.title()
        assert dias.frase_paso(dias.oficinas_de([tipo, "Zzz Final"])).lower() == (
            f"de {tipo} a Zzz Final").lower(), tipo
    # Y con el recorrido entero: ningún nombre trae «la» ni «la oficina» pegado.
    todos = [c.title() for c in MOVIMIENTOS if c.title() != "Decreto"]
    frase = dias.frase_paso(dias.oficinas_de(todos[:6]))
    assert " la " not in frase and "la oficina" not in frase, frase


def test_el_recorrido_del_dia_se_dice_igual_con_dos_tres_y_cuatro_oficinas():
    """B323 (07/10/2026, **texto literal del responsable**): «El 09/09/2026 pasó
    de Mesa De Giro a oficina Notificaciones y por último a Oficina Actuaria».

    LA FORMA ES UNA REGLA: «de {primera} a {segunda}», cada una de las del medio
    con «, a {x}», y la última con « y por último a {z}». Con dos no hay medio ni
    «por último»; con tres hay un «por último» y ningún medio; con cuatro hay uno
    del medio. **Las frases están ESCRITAS ACÁ y no leídas de ninguna constante**:
    comparar contra lo que se verifica no puede fallar (14.3).

    **EL EJEMPLO LITERAL DEL RESPONSABLE TRAE «oficina Notificaciones» Y SU
    DECISIÓN (2) DICE QUE LA PALABRA «oficina» DESAPARECE**: se siguió la decisión,
    que es explícita, y la discrepancia se reportó (el ejemplo es de una edición a
    medias).

    SE EJERCE POR LOS TRES CANALES, porque la frase sale de una sola función y lo
    que cambia es dónde se arma: el título de la página, el correo y el aviso de
    Telegram, con y sin marcas.
    """
    casos = [
        (["Mesa De Giro", "Notificaciones"],
         "de Mesa de giro a Notificaciones"),
        (["Mesa De Giro", "Notificaciones", "Oficina Actuaria"],
         "de Mesa de giro a Notificaciones y por último a Oficina actuaria"),
        (["Mesa De Giro", "Notificaciones", "Oficina Actuaria", "Despacho Del Juez"],
         "de Mesa de giro a Notificaciones, a Oficina actuaria y por último a Despacho del juez"),
    ]
    for nombres, esperado in casos:
        assert dias.frase_paso(dias.oficinas_de(nombres)) == esperado
        movs = [m(HOY, n) for n in nombres]
        dia = dias.agrupar(movs, "MAS")[0]
        fecha = fechas.corta(HOY)
        # LA PÁGINA, el correo y el bot dicen lo mismo, cada uno con su forma.
        assert dias.titulo_pagina(dia) == f"El {fecha} pasó {esperado}"
        # EL CORREO Y EL BOT ARMAN LA ORACIÓN CON MAYÚSCULA INICIAL («Pasó de…»,
        # la línea del día) o con la fecha adelante: la frase de adentro es la misma.
        assert f"Pasó {esperado}." in dias.render_mail(dia)
        assert f"Pasó {esperado}." in marcado.sin_marcas(dias.render_bot(dia))
        # Y NO QUEDA NADA DE LA FORMA VIEJA.
        for vieja in ("en ese orden", "la oficina", " la Oficina"):
            assert vieja not in dias.titulo_pagina(dia), vieja
            assert vieja not in dias.render_mail(dia), vieja
    # El lector de pantalla dice la MISMA frase, no una segunda redacción.
    for nombres, esperado in casos:
        assert dias.frase_lector(nombres) == f"Ese día pasó {esperado}."
    # Con una oficina no hay recorrido que contar, y no cambia.
    assert dias.frase_paso(["Mesa de giro"]) == "por Mesa de giro"


@pytest.mark.parametrize("tipo", ["", "   ", None])
def test_un_dia_con_el_tipo_en_blanco_no_rompe_ningun_canal(tipo):
    """B330 (a), 07/10/2026: **UNA REGRESIÓN LATENTE** que la revisión
    independiente de B323 encontró y se midió acá. Un movimiento que no es
    decreto y trae el `tipo` vacío dejaba `recorrido` en `['']`; los llamadores
    preguntan `if dia.recorrido`, `oficinas_de` lo filtra a `[]`, y
    `frase_paso([])` lanzaba `IndexError`.

    Medido: con ese solo día **reventaban los cuatro canales** —el aviso, la
    página, `/ultimos` y el bot—, o sea que un aviso no se armaba (14.1). En
    producción hoy son 0 de 247, pero lo que trae el Poder Judicial no lo
    controlamos.

    LO QUE SE EXIGE ES QUE NINGUNA SALIDA LANCE, y que la pregunta «¿hay
    recorrido?» y la frase salgan del mismo dato.
    """
    dia = dias.agrupar([m(HOY, tipo)], "MAS")[0]
    assert dia.recorrido == [], "los blancos no son oficinas"
    for armar in (dias._titulo_aviso, dias.titulo_pagina, dias.hecho_de,
                  dias.render_bot, dias.render_mail):
        armar(dia)   # no lanza
    # y con una oficina de verdad en el mismo día, la frase es la de siempre
    mixto = dias.agrupar([m(HOY, tipo), m(HOY, "Mesa De Giro")], "MAS")[0]
    assert mixto.recorrido == ["Mesa De Giro"]
    # B333 (08/10/2026): la lista de `/ultimos` dice solo el nombre. Mismo caso,
    # expectativa nueva (14.3).
    assert dias.hecho_de(mixto) == "Mesa de giro"


def test_la_frase_del_recorrido_no_lanza_sin_nombres():
    """La función que arma texto para un canal no puede ser la que lo deje sin
    salir: sin nombres devuelve vacío en vez de reventar."""
    assert dias.frase_paso([]) == ""
    assert dias.frase_paso([], marcado.negrita) == ""


def test_la_frase_con_marcas_es_la_misma_con_una_tres_y_cuatro_oficinas():
    """B330 (b): el docstring del test de arriba dice «con y sin marcas» y solo
    ejercía dos nombres. Con marcas la frase sale de la misma regla, y cada
    nombre queda marcado una sola vez. **Escritas acá y no leídas de ninguna
    constante** (14.3)."""
    assert marcado.a_html(dias.frase_paso(["A"], marcado.negrita)) == "por <b>A</b>"
    assert marcado.a_html(dias.frase_paso(["A", "B", "C"], marcado.negrita)) == (
        "de <b>A</b> a <b>B</b> y por último a <b>C</b>")
    assert marcado.a_html(dias.frase_paso(["A", "B", "C", "D"], marcado.negrita)) == (
        "de <b>A</b> a <b>B</b>, a <b>C</b> y por último a <b>D</b>")


def test_el_lector_dice_la_misma_frase_y_con_una_oficina_dice_donde_estuvo():
    """B330 (b): `frase_lector` con una oficina tomaba la rama de
    `RECORRIDO_LECTOR_UNA` y nadie la ejercía."""
    assert dias.frase_lector(["Mesa de giro"]) == "Ese día estuvo en Mesa de giro."
    # B328 (3): las pasadas seguidas por la misma oficina se juntan, como en el
    # título. Los valores esperados van escritos acá, no leídos del código.
    assert dias.frase_lector(["Mesa de giro", "Mesa de giro", "Notificaciones"]) == (
        "Ese día pasó de Mesa de giro a Notificaciones.")
    assert dias.frase_lector(["Mesa de giro", "Mesa de giro"]) == (
        "Ese día estuvo en Mesa de giro.")
    # Y una oficina que vuelve DESPUÉS de otra no se junta: es otro paso.
    assert dias.frase_lector(["Mesa de giro", "Notificaciones", "Mesa de giro"]) == (
        "Ese día pasó de Mesa de giro a Notificaciones y por último a Mesa de giro.")
    assert dias.frase_lector(["Mesa de giro", "Notificaciones"]) == (
        "Ese día pasó de Mesa de giro a Notificaciones.")


@pytest.mark.parametrize("nombres, esperado", [
    (["Mesa De Giro", "Notificaciones"], "de Mesa de giro a Notificaciones"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria"],
     "de Mesa de giro a Notificaciones y por último a Oficina actuaria"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria", "Despacho Del Juez"],
     "de Mesa de giro a Notificaciones, a Oficina actuaria y por último a Despacho del juez"),
])
def test_ultimos_une_las_oficinas_con_la_frase_en_el_orden_del_recorrido(
        nombres, esperado):
    """B624 M5 (01/11/2026): SIN FLECHA. «→» se anunciaba en cada renglón («flecha
    derecha»), y un día con tres oficinas decía «flecha» tres veces; ahora el
    hecho es la frase de siempre (`frase_paso`). B333 (08/10/2026) lo había
    dejado en los nombres unidos con « → ». **Era la única
    excepción a la frase «de A a B»** de B323, y ya no es uno de los lugares con
    una sola redacción que B330 (b) sostenía: esa expectativa era «Pasó de A a B…»
    y los tres casos (dos, tres y cuatro oficinas) son los mismos con la nueva.
    **La forma está escrita acá** (14.3)."""
    dia = dias.agrupar([m(HOY, n) for n in nombres], "MAS")[0]
    assert dias.hecho_de(dia) == esperado


def test_ultimos_junta_la_oficina_repetida_seguida_igual_que_el_titulo():
    """B333. Las pasadas seguidas por la misma oficina se juntan (`oficinas_de`):
    «Mesa De Giro → Mesa De Giro → Notificaciones» se leería como si hubiera
    pasado dos veces, que es lo que el título de la página ya evita (B328 (3))."""
    nombres = ["Mesa De Giro", "Mesa De Giro", "Notificaciones"]
    dia = dias.agrupar([m(HOY, n) for n in nombres], "MAS")[0]
    assert dias.hecho_de(dia) == "de Mesa de giro a Notificaciones"


def test_ultimos_dice_el_hecho_de_la_resolucion_y_del_edicto_y_el_plural():
    """B333. Un día con resolución dice «Resolución» —«Resoluciones» con más de
    una, que el pedido no nombra y sin el plural se leería como una sola (14.5)— y
    gana a las oficinas del mismo día; un edicto es un día aparte y dice «Edicto»."""
    una = dias.agrupar([m(HOY, "Mesa De Giro"), m(HOY, "Decreto", "5/2026")], "MAS")[0]
    assert dias.hecho_de(una) == "Resolución"
    dos = dias.agrupar([m(HOY, "Decreto", "5/2026"), m(HOY, "Decreto", "6/2026")],
                       "MAS")[0]
    assert dias.hecho_de(dos) == "Resoluciones"
    jornadas = dias.con_edictos([una], [{"fecha": HOY, "hasta": HOY,
                                         "publicaciones": 1, "token": "t"}])
    edicto = next(d for d in jornadas if d.edicto is not None)
    assert dias.hecho_de(edicto) == "Edicto"


def test_un_rango_de_dias_en_la_misma_oficina_dice_solo_el_nombre():
    """B333. Antes decía «Estuvo en…» para distinguir el rango de un día suelto;
    sin esa frase lo dice la fecha («04/09 al 05/09»). Mismo caso que el de
    siempre —días seguidos en una oficina, el actual aparte— con la nueva
    expectativa (14.3)."""
    movs = [m(date(2026, 9, 4), "Alguacil"), m(date(2026, 9, 5), "Alguacil"),
            m(date(2026, 9, 9), "Despacho Del Juez")]
    jornadas = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    rango = next(d for d in jornadas if d.hasta)
    assert dias.hecho_de(rango) == "Alguacil"
    texto = marcado.sin_marcas(dias.render_ultimos_bot(jornadas))
    assert "04/09 al 05/09: Alguacil" in texto, texto


def test_el_dia_sin_decreto_dice_por_donde_paso_y_no_el_generico():
    """B294: el genérico «El expediente estuvo en trámite» no decía nada que la
    persona no supiera. En el aviso, el título del día es su recorrido.

    **LA FRASE CAMBIÓ EL 07/10/2026 (B323)**: sin «la oficina» ni artículo, que
    es lo que B323 derogó de B294. El caso es el mismo y la expectativa es la
    nueva (14.3): lo que sigue verificándose es que el título cuente el recorrido
    y no el genérico."""
    movs = [m(HOY, "Oficios"), m(HOY, "Oficina Actuaria")]
    dia = dias.agrupar(movs, "MAS")[0]
    titulo, _ = dias._renglones_aviso(dia)
    assert titulo == "Pasó de Oficios a Oficina actuaria."
    assert textos.DIA_TRAMITE not in dias.render_mail(dia)
    assert textos.DIA_TRAMITE not in dias.render_bot(dia)


def test_con_una_sola_oficina_su_explicacion_es_el_titulo_del_dia():
    """B294: si no, el día salía con la oficina dos veces —«Pasó por Casillero
    Término.» y debajo «Está en el casillero de término»—, que son el nombre
    crudo del Poder Judicial y su explicación."""
    movs = [m(HOY, "Casillero Término")]
    dia = dias.agrupar(movs, "CLAVE", actual=dias.donde_esta(movs))[0]
    titulo, lineas = dias._renglones_aviso(dia)
    assert titulo == "Está en el casillero de término."
    assert lineas == []
    assert dias.render_mail(dia).count("casillero de término") == 1


def test_lo_que_la_ubicacion_ya_dijo_no_se_repite_en_la_lista():
    """B294, «repite la fecha»: se omite el TÍTULO del día, no el día, porque
    sus líneas dicen algo que la ubicación no dice."""
    movs = [m(HOY, "Oficios"), m(HOY, "Oficina Actuaria")]
    dia = dias.agrupar(movs, "MAS")[0]
    assert dias.render_mail(dia, sin_titulo=True) == ""
    assert dias.render_bot(dia, sin_titulo=True) == ""
    # Con algo más que decir, el día se queda sin título y conserva su línea.
    con_linea = dias.agrupar([m(HOY, "Casillero Término"), m(HOY, "Mesa De Giro")],
                             "CLAVE")[0]
    salida = dias.render_mail(con_linea, sin_titulo=True)
    assert "casillero de término" in salida
    assert dias.fechas.corta(HOY) not in salida


# --- el edicto como un día más (B313 (5), 05/10/2026) ----------------------

def test_un_edicto_es_un_dia_mas_fechado_el_PRIMER_dia():
    """Las otras apariciones son el mismo edicto repitiéndose: se publica diez
    días hábiles (artículo 89), así que el día es cuando SALIÓ."""
    from datetime import date
    d = dias.dia_de_edicto({"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                            "publicaciones": 10, "token": "tok"})
    assert d.fecha == date(2026, 9, 30)
    # EL TEXTO VA EN EL TÍTULO DE LA LÍNEA Y NO EN SU DETALLE: `render_bot`
    # omite los detalles a propósito —el bot señala y la página explica—, y acá
    # el texto es el contenido del día.
    assert "10 publicaciones" in d.lineas[0].titulo
    assert d.titulo == textos.DIA_EDICTO_TITULO, "el día tiene título propio"
    assert "30/09" in d.lineas[0].titulo and "13/10" in d.lineas[0].titulo


def test_con_UNA_sola_publicacion_el_dia_del_edicto_usa_su_propio_texto():
    """07/10/2026, visto en la captura del volcado: el texto de varias decía
    «Salió en 1 publicaciones, del 07/10 al 07/10», o sea el plural con uno y un
    rango de un día contra sí mismo.

    ES EL PRIMER DÍA DE TODO EDICTO, así que no es un caso de borde: lo ve
    cualquiera que abra la página el día que le salió, que es cuando más mira.
    """
    from datetime import date
    d = dias.dia_de_edicto({"fecha": date(2026, 10, 7), "hasta": date(2026, 10, 7),
                            "publicaciones": 1, "token": "tok"})
    assert "1 publicaciones" not in d.lineas[0].titulo
    assert "07/10" in d.lineas[0].titulo
    # Y NO SE REPITE LA FECHA: el rango contra sí mismo era la otra mitad.
    assert d.lineas[0].titulo.count("07/10") == 1


def test_el_dia_de_un_edicto_no_lleva_la_iue_ni_ningun_nombre():
    """R1: lo que identifica vive detrás del token, igual que en el aviso."""
    from datetime import date
    d = dias.dia_de_edicto({"fecha": date(2026, 9, 30), "hasta": date(2026, 9, 30),
                            "publicaciones": 1, "token": "tok"})
    texto = d.lineas[0].titulo + " " + d.lineas[0].detalle
    assert "999-99999" not in texto and "tok" not in texto
    # LO QUE NO VA ES LA IUE, NO LOS NÚMEROS: el conteo de publicaciones y las
    # fechas sí van, y son lo que la línea existe para decir. Un test que
    # prohibiera todo dígito estaría prohibiendo el contenido.
    import re
    assert not re.search(r"\d{1,4}\s*-\s*\d{1,6}\s*/\s*\d{4}", texto)


def test_los_edictos_se_mezclan_con_los_movimientos_POR_FECHA():
    """Es una fuente más y no una sección aparte: para la persona, que salga un
    edicto es algo que pasó ese día, igual que un decreto."""
    from datetime import date
    movs = [{"fecha": date(2026, 10, 1), "tipo": "Decreto", "decreto": "9/2026"},
            {"fecha": date(2026, 9, 28), "tipo": "Mesa De Giro", "decreto": None}]
    base = dias.agrupar(movs, "MAS")
    con = dias.con_edictos(base, [{"fecha": date(2026, 9, 30),
                                   "hasta": date(2026, 10, 13),
                                   "publicaciones": 10, "token": "tok"}])
    assert [d.fecha for d in con] == [date(2026, 10, 1), date(2026, 9, 30),
                                      date(2026, 9, 28)]


def test_sin_edictos_los_dias_no_cambian():
    from datetime import date
    movs = [{"fecha": date(2026, 10, 1), "tipo": "Decreto", "decreto": "9/2026"}]
    base = dias.agrupar(movs, "MAS")
    assert dias.con_edictos(base, []) is base


def test_en_que_paso_despues_un_edicto_posterior_al_aviso_cuenta():
    """B313 (5), decisión del responsable. El bloque de B300 existe para decir
    que el aviso quedó viejo, y un edicto que salió después es justo eso.

    **DESDE EL 06/10/2026 VA COMO UN RENGLÓN PROPIO** (B310, tercera vuelta) y
    no pegado con «y» al final de una oración sobre oficinas: un edicto no es un
    movimiento del expediente, y la conjunción los juntaba en una sola frase.
    """
    movs = [{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": None}]
    edicto = [{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
               "publicaciones": 10, "token": "tok", "huella": "abc"}]
    # 1. SIN EDICTO: la principal nombra la oficina y no hay ningún hecho.
    principal, hechos = dias.frase_despues(movs, date(2026, 9, 8), visto=" — hoy")
    assert "Mesa de giro" in principal and "hoy" in principal
    assert hechos == []

    # 2. CON UN EDICTO POSTERIOR: su propio renglón, con su enlace.
    principal, hechos = dias.frase_despues(movs, date(2026, 9, 8), edictos=edicto,
                                           visto=" — hoy")
    assert "Mesa de giro" in principal, "la principal no cambia por un edicto"
    assert len(hechos) == 1, hechos
    assert "30/09/2026" in hechos[0]["texto"] and "edicto" in hechos[0]["texto"]
    assert hechos[0]["token"] == "tok" and hechos[0]["ancla"] == "abc"

    # 3. UN EDICTO ANTERIOR AL AVISO NO CUENTA: ya estaba cuando avisamos.
    _, sin_hechos = dias.frase_despues(movs, date(2026, 10, 1), edictos=edicto)
    assert sin_hechos == []

    # 4. UNA RESOLUCIÓN POSTERIOR TAMBIÉN ES UN HECHO, y sale de los movimientos
    #    que ya tenemos y no de otra consulta.
    con_decreto = movs + [{"fecha": date(2026, 9, 20), "tipo": "Decreto",
                           "decreto": "5/2026"}]
    _, hechos = dias.frase_despues(con_decreto, date(2026, 9, 8))
    assert len(hechos) == 1 and "20/09/2026" in hechos[0]["texto"]



def test_un_edicto_que_ya_tiene_su_dia_arriba_no_se_repite_en_que_paso_despues():
    """07/10/2026, decisión del responsable sobre una captura del volcado.

    DESDE B313 (5) UN EDICTO ES UN DÍA DE LA HISTORIA, así que en la página del
    aviso salía **dos veces**: como día en la lista y como renglón de «Desde el
    aviso del …», con el mismo enlace y la misma fecha. El bloque existe para
    decir que el aviso quedó viejo, y para eso le alcanza con lo que la lista no
    muestra.

    LA CONDICIÓN ES «ESTÁ VISIBLE» Y NO «EXISTE», que es lo que hace que la
    paginación no esconda nada: con la lista cortada, el renglón vuelve a ser lo
    único que nombra ese edicto, así que sale. Las dos direcciones van acá.
    """
    movs = [{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": None}]
    edicto = [{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
               "publicaciones": 10, "token": "tok", "huella": "abc"}]

    # 1. CON SU DÍA ARRIBA: ningún renglón, y la principal no cambia.
    principal, hechos = dias.frase_despues(movs, date(2026, 9, 8), edictos=edicto,
                                           visto=" — hoy",
                                           mostrados={date(2026, 9, 30)})
    assert hechos == [], "el edicto ya está arriba como día: no se repite"
    assert "Mesa de giro" in principal, "la principal no depende de esto"

    # 2. CON LA LISTA CORTADA POR LA PAGINACIÓN: su renglón es lo único que lo
    #    nombra, así que sale.
    _, hechos = dias.frase_despues(movs, date(2026, 9, 8), edictos=edicto,
                                   mostrados={date(2026, 9, 8)})
    assert len(hechos) == 1 and "30/09/2026" in hechos[0]["texto"], hechos

    # 3. Y EL DECRETO POSTERIOR NO ENTRA EN LA REGLA, a propósito: su renglón
    #    lleva «Ver el decreto», que es otro destino que el día de la lista.
    con_decreto = movs + [{"fecha": date(2026, 9, 20), "tipo": "Decreto",
                           "decreto": "5/2026"}]
    _, hechos = dias.frase_despues(con_decreto, date(2026, 9, 8),
                                   mostrados={date(2026, 9, 20)})
    assert len(hechos) == 1 and "20/09/2026" in hechos[0]["texto"], hechos

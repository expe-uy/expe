"""
La página del resultado de edictos (R8, extensión): qué publicación se lee, qué
IUE sale de la entrada y los dos límites por enlace. Nombres e IUEs inventados
(R5). No sale nada a la red.
"""

from datetime import date, datetime, timedelta

import archivo_edictos as archivo
import consulta_edictos
import edictos
import politicas
import resultado_edictos as r
import topes
import ventanilla
from tests import dobles

FECHA = date(2099, 1, 5)
AHORA = datetime(2099, 1, 5, 10, 30, tzinfo=politicas.TZ)

ENTRADA_CON_CORTE = """EDICTO
INVENTADO EJEMPLO, ANA
Expediente IUE 999-99999/2099
Montevideo, 5 de enero de 2099.
Esc. Nadie Nada, Actuaria
Edicto Nro. 10 - Aviso Nro. 20
"""
ENTRADA_SIN_CORTE_Y_DOS_IUE = """EDICTO
INVENTADO EJEMPLO, ANA
Expedientes 999-99999/2099 y 02-88888/2088
Edicto Nro. 11 - Aviso Nro. 21
"""
OTRA = """EDICTO
OTRO DISTINTO, BETO
Expediente 02-88888/2088
Edicto Nro. 12 - Aviso Nro. 22
"""


SIN_IUE = """EDICTO
INVENTADO EJEMPLO, ANA
Emplazamiento a herederos
Edicto Nro. 13 - Aviso Nro. 23
"""


# B420 (19/10/2026): CON LA REGLA NUEVA DEL CUERPO `SIN_IUE` ES FUERTE —el apellido
# y el nombre están en un mismo grupo y a pocas palabras—, que es lo decidido. Para
# probar la ficha débil hace falta un caso que SIGA siéndolo con esa regla: las
# palabras cerca pero del otro lado de una barrera.
SIN_IUE_DEBIL = """EDICTO
INVENTADO EJEMPLO; Emplazamiento a herederos de ANA
Edicto Nro. 13 - Aviso Nro. 23
"""


class Cliente:
    def __init__(self, respuesta):
        self.respuesta, self.pedidas, self.pedidos = respuesta, [], 0

    def publicacion(self, fecha):
        self.pedidas.append(fecha)
        self.pedidos += 1
        return self.respuesta


def test_la_publicacion_se_lee_del_archivo_sin_pedir_nada(tmp_path):
    archivo.ruta(tmp_path, FECHA).write_bytes(b"%PDF-guardado")
    cliente = Cliente((archivo.LEIDA, 101, b"%PDF-vivo"))
    assert r.publicacion(tmp_path, 101, FECHA, cliente) == (b"%PDF-guardado", r.ARCHIVO)
    assert cliente.pedidas == []


def test_si_ya_roto_se_pide_en_vivo_esa_fecha(tmp_path):
    cliente = Cliente((archivo.LEIDA, 101, b"%PDF-vivo"))
    assert r.publicacion(tmp_path, 101, FECHA, cliente) == (b"%PDF-vivo", r.EN_VIVO)
    assert cliente.pedidas == [FECHA]


def test_en_vivo_con_otro_numero_es_otra_publicacion(tmp_path):
    """Número y fecha van uno a uno: si no coinciden, no es la de la coincidencia."""
    assert r.publicacion(tmp_path, 101, FECHA, Cliente((archivo.LEIDA, 102, b"%PDF"))) \
        == (None, r.NO_DISPONIBLE)


def test_si_no_se_puede_leer_ni_pedir_no_esta_disponible(tmp_path):
    for respuesta in ((archivo.NO_LEIDA, None, None), (archivo.SIN_PUBLICACION, None, None)):
        assert r.publicacion(tmp_path, 101, FECHA, Cliente(respuesta)) == (None, r.NO_DISPONIBLE)
    assert r.publicacion(tmp_path, 101, FECHA, None) == (None, r.NO_DISPONIBLE)


def test_la_ficha_trae_la_iue_si_hay_una_y_el_texto_sin_la_firma():
    fichas, total = r.fichas_de_texto(ENTRADA_CON_CORTE + ENTRADA_SIN_CORTE_Y_DOS_IUE + OTRA,
                                      FECHA, 101, edictos.PorNombre("Inventado Ejemplo", "Ana"))
    assert total == 2 and [f.edicto for f in fichas] == [10, 11]
    con, sin = fichas
    assert con.iue == "999-99999/2099"
    assert con.texto.endswith("Montevideo, 5 de enero de 2099.")
    assert "Actuaria" not in con.texto and "Nadie" not in con.texto
    assert sin.iue is None, "con dos IUE no se elige ninguna"
    assert sin.texto is None, "sin corte confiable no va texto"


def test_sin_una_sola_iue_no_se_consulta_y_cada_caso_tiene_su_texto():
    """El quinto caso (15/09/2026): no es ninguno de los cuatro estados, y con
    varias IUE o sin ninguna la persona tiene caminos distintos."""
    import textos
    fichas, _ = r.fichas_de_texto(ENTRADA_CON_CORTE + ENTRADA_SIN_CORTE_Y_DOS_IUE + SIN_IUE,
                                  FECHA, 101, edictos.PorNombre("Inventado Ejemplo", "Ana"))
    una, dos, ninguna = fichas
    assert [f.iues for f in fichas] == [1, 2, 0]
    assert r.sin_consulta(una) is None
    assert r.sin_consulta(dos) == r.VARIAS_IUE
    assert r.sin_consulta(ninguna) == r.SIN_IUE
    assert r.aviso_sin_consulta(una) is None
    varias, url_varias, etiqueta_varias = r.aviso_sin_consulta(dos)
    sin, url_sin, etiqueta_sin = r.aviso_sin_consulta(ninguna)
    assert varias != sin and url_varias != url_sin
    for texto in (varias, sin):
        assert "{enlace}" in texto, "el enlace va siempre"
        assert "no pudimos" not in texto, "no falló nada: no es el estado 3"
        assert texto != textos.EDICTOS_PAGINA_NO_DISPONIBLE
    assert "05/01/2099" in sin and "13" in sin, "sin IUE, el camino es la fecha y el número"
    assert url_varias.endswith("veredictos2") and etiqueta_varias == textos.EDICTOS_ENLACE_CONSULTA_IUE
    assert url_sin.endswith("verpublicaciones") and etiqueta_sin == textos.EDICTOS_ENLACE_PUBLICACIONES


def test_nunca_mas_fichas_que_el_maximo_pero_el_total_es_el_real(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_RESULTADOS_EDICTOS", 1)
    fichas, total = r.fichas_de_texto(ENTRADA_CON_CORTE + ENTRADA_SIN_CORTE_Y_DOS_IUE,
                                      FECHA, 101, edictos.PorNombre("Inventado Ejemplo", "Ana"))
    assert len(fichas) == 1 and total == 2


def test_un_pdf_que_no_se_extrae_no_rompe_la_pagina():
    # B596 (H16): None y no ([], 0): una lectura que falló no se ve igual que «la publicación no trae a nadie»; la web lo cuenta y sigue (la página no se rompe).
    assert r.fichas(b"no es un pdf", FECHA, 101, edictos.PorNombre("Inventado Ejemplo", "Ana")) is None


def test_sin_iue_no_se_consulta_la_ventanilla(monkeypatch):
    llamadas = []
    monkeypatch.setattr(r.ventanilla, "consultar", lambda *a, **k: llamadas.append(a))
    assert r.ubicacion(object(), None) is None and llamadas == []


def test_doce_preguntas_por_hora_fija_por_aviso():
    """B137 (25/09/2026): mirar y gastar se separaron, así que el que cuenta es
    `gastar_pregunta_edicto` y el que mira no toca la cuenta.

    Y DESDE B301 LA UNIDAD ES LA PREGUNTA (02/10/2026): cada botón apretado
    cuenta una, y son doce por hora en vez de seis aperturas que traían las dos
    respuestas juntas."""
    conn = dobles.ConexionFalsa()
    ahora = datetime(2099, 1, 5, 10, 59, tzinfo=politicas.TZ)
    maximo = politicas.MAX_PREGUNTAS_EDICTO_HORA
    for _ in range(maximo):
        assert topes.permitir_pregunta_edicto(conn, 7, ahora)
        topes.gastar_pregunta_edicto(conn, 7, ahora)
    assert not topes.permitir_pregunta_edicto(conn, 7, ahora)
    assert topes.permitir_pregunta_edicto(conn, 8, ahora), "otro aviso tiene su cuenta"
    assert topes.permitir_pregunta_edicto(conn, 7, ahora + timedelta(minutes=1)), \
        "por hora fija: a las 11 vuelve a poder"
    assert topes.proxima_hora(ahora) == datetime(2099, 1, 5, 11, 0, tzinfo=politicas.TZ)


def test_veinte_pdf_por_dia_calendario_por_aviso():
    conn = dobles.ConexionFalsa()
    manana = datetime(2099, 1, 5, 9, 0, tzinfo=politicas.TZ)
    maximo = politicas.MAX_PDF_EDICTO_DIA
    assert all(topes.permitir_pdf_edicto(conn, 7, manana) for _ in range(maximo))
    assert not topes.permitir_pdf_edicto(conn, 7, manana + timedelta(hours=8)), \
        "el mismo día, a otra hora, sigue en el límite"
    assert topes.permitir_pdf_edicto(conn, 7, manana + timedelta(days=1))


def _fichas(texto=ENTRADA_CON_CORTE, numero=101):
    fichas, _ = r.fichas_de_texto(texto, FECHA, numero, edictos.PorNombre("Inventado Ejemplo", "Ana"))
    return fichas


class ConsultaFalsa:
    """Imita a `consulta_edictos.consultar`: devuelve lo que se le dio y anota
    con qué número de edicto se la llamó."""

    def __init__(self, consulta):
        self.consulta, self.pedidos = consulta, []

    def __call__(self, session, iue, numero_edicto, **kw):
        self.pedidos.append((iue, numero_edicto))
        return self.consulta


OK = consulta_edictos.Consulta(consulta_edictos.OK, rubro="RUBRO INVENTADO")


def _grupos(texto=ENTRADA_CON_CORTE, numero=101):
    return r.agrupar(_fichas(texto, numero))


def test_un_edicto_publicado_varios_dias_es_un_solo_grupo():
    """LO QUE LA PRUEBA DEL FLOW MOSTRÓ (15/09/2026): un edicto sale en la
    publicación de cada día en que se publica, con el mismo número. Sin agrupar
    eran diez bloques iguales y diez consultas por la misma IUE."""
    from datetime import timedelta
    fichas = []
    for i in range(3):
        fichas += r.fichas_de_texto(ENTRADA_CON_CORTE, FECHA + timedelta(days=i),
                                    101 + i, edictos.PorNombre("Inventado Ejemplo", "Ana"))[0]
    grupos = r.agrupar(fichas)
    assert len(grupos) == 1, "es un edicto, no tres"
    g = grupos[0]
    assert g.edicto == 10 and len(g.fechas) == 3
    assert g.fechas[0][0] > g.fechas[-1][0], "de la más nueva a la más vieja"
    assert g.ficha.texto, "la representante es la que tiene texto"


def test_dos_edictos_distintos_son_dos_grupos():
    """La agrupación distingue lo que hay que distinguir: dos números, dos
    bloques; un número repetido, uno."""
    grupos = r.agrupar(_fichas(ENTRADA_CON_CORTE + OTRA.replace("OTRO DISTINTO, BETO",
                                                                "INVENTADO EJEMPLO, ANA")))
    assert sorted(g.edicto for g in grupos) == [10, 12]


def test_con_resultado_trae_la_consulta_y_la_sede():
    consultar = ConsultaFalsa(OK)
    detalles, pedidos = r.armar(dobles.ConexionFalsa(), 7, _grupos(), object(), AHORA,
                                consultar=consultar, ubicar=lambda s, iue: "la sede")
    assert [d.estado for d in detalles] == [r.CON_RESULTADO]
    assert detalles[0].consulta.rubro == "RUBRO INVENTADO" and detalles[0].sede == "la sede"
    assert consultar.pedidos == [("999-99999/2099", 10)], "se elige por el número del edicto"
    assert pedidos == r.PEDIDOS_POR_CONSULTA + r.PEDIDOS_POR_VENTANILLA


def test_el_quinto_caso_no_consulta_nada_ni_gasta_el_limite():
    """Sin una sola IUE no hay a quién preguntarle, así que no se pide ni se
    gasta la apertura: la persona que abre dos entradas sin IUE no se queda sin
    consultas para la tercera."""
    conn = dobles.ConexionFalsa()
    consultar = ConsultaFalsa(OK)
    detalles, pedidos = r.armar(conn, 7, _grupos(SIN_IUE), object(), AHORA,
                                consultar=consultar, ubicar=lambda *a: None)
    assert consultar.pedidos == [] and detalles[0].estado is None and pedidos == 0
    assert detalles[0].aviso is not None
    assert not [sql for sql, _ in conn.ejecutado if "topes_por_hora" in sql]


def test_pasado_el_limite_es_el_estado_4_y_dice_desde_cuando():
    conn = dobles.ConexionFalsa()
    consultar = ConsultaFalsa(OK)
    for _ in range(politicas.MAX_PREGUNTAS_EDICTO_HORA):
        topes.gastar_pregunta_edicto(conn, 7, AHORA)
    detalles, pedidos = r.armar(conn, 7, _grupos(), object(), AHORA,
                                consultar=consultar, ubicar=lambda *a: None)
    assert [d.estado for d in detalles] == [r.LIMITE]
    assert detalles[0].hora == topes.proxima_hora(AHORA)
    assert consultar.pedidos == [] and pedidos == 0, "pasado el límite no se pide nada"


def test_la_apertura_se_gasta_una_vez_aunque_haya_varios_edictos():
    """Lo que se acota son los pedidos al Poder Judicial por apertura, no por
    edicto: con el límite por edicto, tres coincidencias gastarían tres."""
    conn = dobles.ConexionFalsa()
    grupos = _grupos() + _grupos(OTRA.replace("OTRO DISTINTO, BETO",
                                              "INVENTADO EJEMPLO, ANA"))
    r.armar(conn, 7, grupos, object(), AHORA, consultar=ConsultaFalsa(OK),
            ubicar=lambda *a: None)
    # SOLO LAS QUE ESCRIBEN: desde B137 mirar es un `select` sobre la misma
    # tabla, y contarlo diría dos donde hay una.
    aperturas = [p for sql, p in conn.ejecutado
                 if "insert into topes_por_hora" in sql
                 and p[0].startswith(topes.EDICTO_PREGUNTAS)]
    assert len(aperturas) == 1


def test_el_pdf_tiene_su_limite_y_dice_por_que_no_llego():
    conn = dobles.ConexionFalsa()
    for _ in range(politicas.MAX_PDF_EDICTO_DIA):
        topes.permitir_pdf_edicto(conn, 7, AHORA)
    assert r.pdf(conn, 7, object(), "999-99999/2099", 10, AHORA) == (None, r.LIMITE, 0)


def test_el_pdf_no_llega_si_la_consulta_no_trae_ese_edicto(monkeypatch):
    monkeypatch.setattr(consulta_edictos, "consultar",
                        lambda *a, **k: consulta_edictos.Consulta(consulta_edictos.SIN_RESULTADO))
    assert r.pdf(dobles.ConexionFalsa(), 7, object(), "999-99999/2099", 10, AHORA) == \
        (None, r.SIN_RESULTADO, r.PEDIDOS_POR_CONSULTA)


def test_bajar_el_documento_cuenta_sus_pedidos(monkeypatch):
    """SON TRES PEDIDOS, y hasta el 15/09/2026 no entraban en la cuenta: se
    arregló la página y quedó el mismo agujero en la ruta de al lado."""
    monkeypatch.setattr(consulta_edictos, "consultar", lambda *a, **k: OK)
    monkeypatch.setattr(consulta_edictos, "bajar_pdf", lambda *a, **k: b"%PDF-1.4 inventado")
    datos, motivo, pedidos = r.pdf(dobles.ConexionFalsa(), 7, object(),
                                   "999-99999/2099", 10, AHORA)
    assert datos == b"%PDF-1.4 inventado" and motivo is None
    assert pedidos == r.PEDIDOS_POR_CONSULTA + r.PEDIDOS_POR_DOCUMENTO


def test_el_documento_respeta_el_tope_global_de_la_persona(monkeypatch):
    """El tope global vale para todo lo que pide una persona (R8, extensión), y
    esta ruta lo salteaba."""
    conn = dobles.ConexionFalsa()
    pedidos_al_pj = []
    monkeypatch.setattr(consulta_edictos, "consultar",
                        lambda *a, **k: pedidos_al_pj.append(1) or OK)
    for _ in range(politicas.MAX_CONSULTAS_PJ_HORA):
        topes.permitir_consulta(conn)
    datos, motivo, pedidos = r.pdf(conn, 7, object(), "999-99999/2099", 10, AHORA)
    assert (datos, motivo, pedidos) == (None, r.NO_CONSULTADO, 0)
    assert pedidos_al_pj == [], "con el tope global alcanzado no se le pide nada al PJ"


def test_los_limites_no_guardan_el_token_ni_la_iue():
    conn = dobles.ConexionFalsa()
    topes.gastar_pregunta_edicto(conn, 7)
    topes.permitir_pdf_edicto(conn, 7)
    claves = [p[0] for sql, p in conn.ejecutado if "topes_por_hora" in sql]
    assert claves == ["edicto:preguntas:7", "edicto:pdf:7"]


def test_la_ficha_trae_TODAS_las_iue_de_la_entrada_en_orden():
    """B216: con varias, la página ofrece seguir cada una. En el orden en que
    aparecen, porque la dirección del botón lleva la posición."""
    fichas, _ = r.fichas_de_texto(ENTRADA_CON_CORTE + ENTRADA_SIN_CORTE_Y_DOS_IUE + SIN_IUE,
                                  FECHA, 101, edictos.PorNombre("Inventado Ejemplo", "Ana"))
    una, dos, ninguna = fichas
    assert una.todas == ("999-99999/2099",)
    assert dos.todas == ("999-99999/2099", "02-88888/2088")
    assert ninguna.todas == ()


def test_el_grupo_toma_la_zona_mas_fuerte_de_sus_apariciones():
    """Si algún día el nombre estuvo en la carátula, está en la carátula del
    edicto (B237)."""
    import edictos
    f = lambda fecha, zona: r.Ficha(fecha, 1, 7, False, None, "x", 0, zona=zona)
    [grupo] = r.agrupar([f(FECHA, edictos.MENCIONADO),
                         f(FECHA.replace(day=FECHA.day - 1), edictos.CARATULA)])
    assert grupo.zona == edictos.CARATULA
    [solo] = r.agrupar([f(FECHA, None)])
    assert solo.zona is None


def test_armar_corta_cuando_se_le_acaba_el_presupuesto():
    """B252: lo que no entró en el presupuesto no se inventa —queda afuera— y
    quien llama sabe desde cuál seguir por cuántos volvieron."""
    grupos = r.agrupar(_fichas(ENTRADA_CON_CORTE + OTRA.replace(
        "OTRO DISTINTO, BETO", "INVENTADO EJEMPLO, ANA")))
    assert len(grupos) == 2
    reloj = iter([0, 100, 200, 300]).__next__
    detalles, _ = r.armar(dobles.ConexionFalsa(), 7, grupos, object(), AHORA,
                          consultar=ConsultaFalsa(OK), ubicar=lambda *a: None,
                          presupuesto=50, reloj=reloj)
    assert len(detalles) == 1, "cortó después del primero"

    todos, _ = r.armar(dobles.ConexionFalsa(), 7, grupos, object(), AHORA,
                       consultar=ConsultaFalsa(OK), ubicar=lambda *a: None)
    assert len(todos) == 2, "sin presupuesto, los dos"


def test_el_que_continua_una_apertura_no_gasta_otra():
    """R8, extensión: el límite se gasta una vez por PÁGINA. Con `gastar=False`
    —los pedidos que continúan— no se toca el tope de aperturas."""
    conn = dobles.ConexionFalsa()
    r.armar(conn, 7, _grupos(), object(), AHORA, consultar=ConsultaFalsa(OK),
            ubicar=lambda *a: None, gastar=False)
    assert not [sql for sql, _ in conn.ejecutado if "aperturas" in str(sql)]


# --- B137: la apertura se gasta solo si el Poder Judicial contestó -----------

def _aperturas_escritas(conn):
    """Las que EFECTIVAMENTE se gastaron. Mirar el tope es un `select` sobre la
    misma tabla desde B137, así que filtrar por el nombre de la tabla contaría
    las miradas como gastos."""
    return [p for sql, p in conn.ejecutado
            if "insert into topes_por_hora" in sql
            and p[0].startswith(topes.EDICTO_PREGUNTAS)]


def test_si_el_poder_judicial_no_contesta_la_apertura_no_se_gasta():
    """B137 (25/09/2026, decisión del responsable: «que se gaste solo cuando la
    persona vio el edicto»).

    EL CASO: con el Poder Judicial lento y dos edictos o más, la consulta pasa
    de los 60 s, gunicorn corta el pedido, la persona ve «no pudimos consultar»
    **y la apertura ya estaba gastada**: una de las seis de la hora, por una
    pantalla que no le mostró nada.
    """
    conn = dobles.ConexionFalsa()
    caido = consulta_edictos.Consulta(consulta_edictos.NO_DISPONIBLE)
    detalles, _ = r.armar(conn, 7, _grupos(), object(), AHORA,
                          consultar=ConsultaFalsa(caido), ubicar=lambda *a: None)
    assert [d.estado for d in detalles] == [r.NO_CONSULTADO]
    assert _aperturas_escritas(conn) == [], "no vio el edicto: no se le cobra"


def test_si_contesta_la_apertura_se_gasta_una_vez():
    """La dirección que falta. Y con el edicto y sin él: que la consulta diga
    que no tiene ese edicto ES una respuesta, y la persona la vio."""
    for consulta in (OK, consulta_edictos.Consulta(consulta_edictos.SIN_RESULTADO)):
        conn = dobles.ConexionFalsa()
        r.armar(conn, 7, _grupos(), object(), AHORA,
                consultar=ConsultaFalsa(consulta), ubicar=lambda *a: None)
        assert len(_aperturas_escritas(conn)) == 1, consulta.estado


def test_cada_pregunta_consulta_lo_suyo_y_gasta_una_sola(monkeypatch):
    """B301: con `preguntas` de a una, se hace UNA consulta —la de esa
    pregunta— y se gasta UNA del tope. Antes una apertura traía las dos
    respuestas y gastaba una, y eso es lo que hizo que el tope pase a doce.

    Las dos direcciones, porque son dos fuentes distintas: los medios salen de
    la consulta por IUE y el juzgado de la Ventanilla."""
    for pregunta, pide_consulta, pide_ventanilla in ((r.MEDIOS, True, False),
                                                     (r.JUZGADO, False, True)):
        conn = dobles.ConexionFalsa()
        consultar = ConsultaFalsa(OK)
        ubicadas = []

        def ubicar(session, iue, ubicadas=ubicadas):
            ubicadas.append(iue)
            return ventanilla.Ubicacion(ventanilla.OK, "Juzgado Inventado",
                                        "Calle Inventada 123", "Villa Inventada",
                                        "1907 Interno 7771")

        detalles, pedidos = r.armar(conn, 7, _grupos(), object(), AHORA,
                                    consultar=consultar, ubicar=ubicar,
                                    preguntas={pregunta})
        assert bool(consultar.pedidos) is pide_consulta, pregunta
        assert bool(ubicadas) is pide_ventanilla, pregunta
        assert len(_aperturas_escritas(conn)) == 1, pregunta
        assert len(detalles) == 1


def test_preguntar_por_el_juzgado_y_que_no_conteste_no_cuesta_ninguna():
    """La misma asimetría que B137 arregló para los medios: lo que se cobra es
    lo que la persona vio. Con la Ventanilla sin contestar, lo que ve es «no
    pudimos consultar», así que no le cuesta ninguna de las doce."""
    conn = dobles.ConexionFalsa()
    detalles, pedidos = r.armar(conn, 7, _grupos(), object(), AHORA,
                                consultar=ConsultaFalsa(OK),
                                ubicar=lambda *a: None, preguntas={r.JUZGADO})
    assert _aperturas_escritas(conn) == [] and pedidos == 0
    assert detalles[0].juzgado is None


def test_el_tope_alcanzado_se_sigue_respetando_sin_gastar_de_nuevo():
    """Mirar no gasta: pasado el límite, la página no consulta y tampoco suma
    una apertura más a la cuenta de la hora."""
    conn = dobles.ConexionFalsa()
    for _ in range(politicas.MAX_PREGUNTAS_EDICTO_HORA):
        topes.gastar_pregunta_edicto(conn, 7, AHORA)
    antes = len(_aperturas_escritas(conn))
    detalles, pedidos = r.armar(conn, 7, _grupos(), object(), AHORA,
                                consultar=ConsultaFalsa(OK), ubicar=lambda *a: None)
    assert [d.estado for d in detalles] == [r.LIMITE] and pedidos == 0
    assert len(_aperturas_escritas(conn)) == antes, "mirar no gasta"


# --- B307: la línea guardada, y la huella que la verifica --------------------

def _pre_de(tmp_path, fecha, texto):
    """Escribe el precomputado de una publicación y devuelve sus entradas."""
    entradas = list(edictos.entradas_de_paginas([(0, texto)]))
    archivo.ruta_precomputado(tmp_path, fecha).write_text(
        edictos.guardar_precomputado(entradas), encoding="utf-8")
    return entradas


def test_la_linea_guardada_arma_la_ficha_SIN_ABRIR_EL_PDF(tmp_path):
    """B307, Y ES EL EFECTO QUE SE EJERCE: no hay PDF en el archivo, así que si
    este camino lo abriera no podría devolver nada.

    Es el motivo entero: 6,71 s por página contra 0,018 medidos en el servidor
    con el aviso real de 50 coincidencias, y ni una entrada de un tercero leída.
    """
    entradas = _pre_de(tmp_path, FECHA, ENTRADA_CON_CORTE + OTRA)
    assert not archivo.ruta(tmp_path, FECHA).exists(), "el PDF no está, a propósito"
    lineas = [(0, edictos.huella_de(entradas[0]))]

    fichas, total = r.fichas_por_linea(tmp_path, FECHA, 101,
                                       edictos.PorIue("999-99999/2099"), lineas)
    assert total == 1 and len(fichas) == 1
    assert fichas[0].edicto == 10 and fichas[0].iue == "999-99999/2099"

    # Y EL TIPO DE EDICTO SALE IGUAL, que es lo que haría falta el PDF si no
    # estuviera en el `.pre`: lo lee de la huella de una imagen (B237), así que
    # valía verificarlo y no suponerlo.
    from dataclasses import replace
    con_tipo = [replace(entradas[0], tipo="SUCESIONES")]
    archivo.ruta_precomputado(tmp_path, FECHA).write_text(
        edictos.guardar_precomputado(con_tipo), encoding="utf-8")
    fichas, _ = r.fichas_por_linea(tmp_path, FECHA, 101, edictos.PorIue("999-99999/2099"),
                                   [(0, edictos.huella_de(con_tipo[0]))])
    assert fichas[0].tipo == "SUCESIONES"


def test_una_huella_que_no_coincide_NO_MUESTRA_LA_OTRA_ENTRADA(tmp_path):
    """LA ÚNICA FORMA EN QUE ESTO PUEDE FALLAR: el `.pre` se regeneró —B297 lo
    regeneró entero— y la línea guardada apunta a otra entrada. Devuelve None y
    quien llama cae a la lectura por página.

    **MOSTRAR EL EDICTO DE OTRA PERSONA ES LO QUE LA HUELLA EXISTE PARA
    IMPEDIR**, así que se ejerce con la línea apuntando a la entrada de OTRO.
    """
    entradas = _pre_de(tmp_path, FECHA, ENTRADA_CON_CORTE + OTRA)
    # La línea 1 es la de OTRA, y la huella es la de la primera: no coinciden.
    corrida = [(1, edictos.huella_de(entradas[0]))]
    assert r.fichas_por_linea(tmp_path, FECHA, 101,
                              edictos.PorIue("999-99999/2099"), corrida) is None
    # Y una línea que ya no llega, que es el archivo regenerado con menos.
    assert r.fichas_por_linea(tmp_path, FECHA, 101, edictos.PorIue("999-99999/2099"),
                              [(9, edictos.huella_de(entradas[0]))]) is None


def test_sin_precomputado_el_camino_por_linea_no_decide_nada(tmp_path):
    """La publicación rotó: no hay `.pre`, así que no hay nada que verificar y el
    camino es el de siempre, en vivo contra el Poder Judicial."""
    assert r.fichas_por_linea(tmp_path, FECHA, 101,
                              edictos.PorIue("999-99999/2099"), [(0, "abc")]) is None
    assert r.fichas_por_linea(tmp_path, FECHA, 101,
                              edictos.PorIue("999-99999/2099"), []) is None


# --- B408: el precomputado entero, cuando el aviso no trae líneas -------------

def test_el_precomputado_entero_arma_las_fichas_SIN_ABRIR_EL_PDF(tmp_path):
    """B408, Y SE EJERCE EL EFECTO: no hay PDF en el archivo, así que si este
    camino lo abriera no podría devolver nada. Sin líneas guardadas no se sabe qué
    entrada es, y se busca en todas: tiene que encontrar la que es y NO la otra.
    """
    _pre_de(tmp_path, FECHA, ENTRADA_CON_CORTE + OTRA)
    assert not archivo.ruta(tmp_path, FECHA).exists(), "el PDF no está, a propósito"
    fichas, total = r.fichas_por_precomputado(
        tmp_path, FECHA, 101, edictos.PorIue("999-99999/2099"))
    assert total == 1 and [f.edicto for f in fichas] == [10]
    assert fichas[0].iue == "999-99999/2099"
    # Y la misma pantalla por los dos caminos (14.4): lo mismo que da el texto.
    de_texto, _ = r.fichas_de_texto(ENTRADA_CON_CORTE + OTRA, FECHA, 101,
                                    edictos.PorIue("999-99999/2099"))
    assert [(f.edicto, f.iue, f.texto) for f in fichas] == [
        (f.edicto, f.iue, f.texto) for f in de_texto]


def test_sin_precomputado_o_con_uno_roto_da_NONE_y_no_una_lista_vacia(tmp_path):
    """«No pude leer» y «no hay coincidencias» no se pueden confundir (14.1): una
    lista vacía le diría a la persona que su edicto no está. None deja que quien
    llama caiga al PDF."""
    buscador = edictos.PorIue("999-99999/2099")
    assert r.fichas_por_precomputado(tmp_path, FECHA, 101, buscador) is None
    archivo.ruta_precomputado(tmp_path, FECHA).write_text(
        "una linea que no es un precomputado\n", encoding="utf-8")
    assert r.fichas_por_precomputado(tmp_path, FECHA, 101, buscador) is None


def test_el_precomputado_entero_no_deja_nada_escrito(tmp_path):
    """R2, R8: leer el `.pre` entero no guarda la ubicación de lo encontrado ni
    nada más: el directorio queda con los mismos archivos y los mismos bytes."""
    _pre_de(tmp_path, FECHA, ENTRADA_CON_CORTE + OTRA)
    antes = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    r.fichas_por_precomputado(tmp_path, FECHA, 101, edictos.PorIue("999-99999/2099"))
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == antes


# --- B418: lo que el aviso cuenta, la página lo dice --------------------------

def test_la_ficha_de_una_coincidencia_debil_trae_la_marca_y_se_pliega():
    """Con un nombre partido por una barrera —cerca pero no en un mismo
    grupo—, la coincidencia es débil: la ficha existe (el aviso de una
    búsqueda hacia atrás la contó) y dice que no es una persona."""
    fichas, total = r.fichas_de_texto(ENTRADA_CON_CORTE + SIN_IUE_DEBIL, FECHA, 101,
                                      edictos.PorNombre("Inventado Ejemplo", "Ana"))
    assert [f.fuerte for f in fichas] == [True, False] and total == 2
    fuertes, debiles = r.plegar_debiles(fichas)
    assert fuertes == fichas[:1]
    assert [d.edicto for d in debiles] == [fichas[1].edicto]
    assert r.solo_fuertes(fichas) == fichas[:1]


def test_un_edicto_con_una_aparicion_fuerte_no_es_debil_aunque_otro_dia_lo_sea():
    f = lambda fecha, fuerte: r.Ficha(fecha, 1, 7, False, None, "x", 0, fuerte=fuerte)
    fuertes, debiles = r.plegar_debiles([f(FECHA, False),
                                         f(FECHA + timedelta(days=1), True)])
    assert len(fuertes) == 1 and debiles == ()


def test_el_tope_de_resultados_cuenta_las_debiles_aparte():
    """Con más fuertes que el tope, las débiles no desaparecen del conteo."""
    import politicas
    tope = politicas.MAX_RESULTADOS_EDICTOS
    texto = "".join(
        f"\nEDICTO\nINVENTADO EJEMPLO, ANA.\nTexto.\nEdicto Nro. {n} - Aviso Nro. {n}\n"
        for n in range(1, tope + 3)) + SIN_IUE_DEBIL
    fichas, _ = r.fichas_de_texto(texto, FECHA, 101,
                                  edictos.PorNombre("Inventado Ejemplo", "Ana"))
    assert sum(f.fuerte for f in fichas) == tope
    assert sum(not f.fuerte for f in fichas) == 1

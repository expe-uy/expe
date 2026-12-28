"""Alta y ayuda del bot: «Ingresá», una sola pregunta del número, último movimiento en su párrafo, el nombre pide escribirlo y «?»
explica qué es expe. Textos enteros; números de ejemplo (R5).
"""
import marcado
import politicas
import textos
from bot import comandos, sesion
from test_bot import IUE_PRUEBA, RepoFalso, responder, ws


def _hallazgo():
    consultar = lambda iue: dict(ws()(iue), caratula="INVENTADA, ANA C/ OTRO, LUIS Y OTROS - SUCESIÓN Y DEMÁS DATOS")
    return responder(RepoFalso(), IUE_PRUEBA, consultar=consultar, enlace_pj=comandos.enlace_pj)


def test_la_bienvenida_pide_ingresar_el_numero_y_explica_el_edicto_si_lo_nombra():
    t = marcado.sin_marcas(textos.pedir_iue())
    assert "Pasanos" not in t and "pasanos" not in t
    assert "Ingresá el número de expediente (IUE)." in t
    # Con el seguimiento de edictos prendido la presentación nombra el edicto, y entonces va qué es; apagado, no lo nombra.
    if "edicto" in t.lower():
        assert "Un edicto es un aviso que publica el juzgado cuando no logra ubicar a una persona." in t
    assert ("edicto" in t.lower()) == politicas.EDICTOS_ACTIVO


def test_el_hallazgo_hace_una_sola_pregunta_y_esta_al_final():
    r = marcado.sin_marcas(_hallazgo())
    assert r.startswith("Encontramos este expediente:\n\n")
    assert "¿Es este tu expediente?" not in r
    assert r.count("?") == 1, r
    assert r.rstrip().endswith("¿Es el que estás buscando?")


def test_el_ultimo_movimiento_va_en_su_parrafo_y_no_pegado_a_la_caratula():
    parrafos = marcado.sin_marcas(_hallazgo()).split("\n\n")
    caratula = next(p for p in parrafos if p.startswith("Nombre del juicio (la carátula):"))
    assert "Último movimiento" not in caratula
    assert any(p.startswith("Último movimiento: ") and "\n" not in p for p in parrafos), parrafos


def test_la_web_deja_la_caratula_y_la_fecha_en_el_mismo_bloque():
    """El párrafo aparte es del chat: la web los arma con <br> dentro del mismo <p> (`alta_reconocer.html`)."""
    datos = {"sede": None, "caratula": "INVENTADA, ANA C/ OTRO, LUIS"}
    assert sesion.info_encontrado(datos, "03/09/2026") == (
        "Nombre del juicio (la carátula): «INVENTADA, ANA C/ OTRO, LUIS»\nÚltimo movimiento: 03/09/2026")
    assert sesion.info_encontrado(datos, "03/09/2026", parrafos=True) == (
        "Nombre del juicio (la carátula): «INVENTADA, ANA C/ OTRO, LUIS»\n\nÚltimo movimiento: 03/09/2026")


def test_no_estoy_seguro_no_sigue_y_no_manda_a_otro_sitio():
    r = marcado.sin_marcas(_hallazgo())
    assert "Si tocás" not in r and "en el sistema del Poder Judicial" not in r
    repo = RepoFalso(iue_pendiente=IUE_PRUEBA, eligiendo=sesion.RECONOCE)
    no = marcado.sin_marcas(responder(repo, "NO", explicito=True, enlace_pj=comandos.enlace_pj))
    assert not [h for h in repo.hecho if h[0] == "alta"]
    assert no == textos.BOT_NO_RECONOCE


def test_la_pregunta_del_nombre_dice_para_que_sirve_sin_asustar_y_pide_escribirlo():
    repo = RepoFalso(iue_pendiente=IUE_PRUEBA, eligiendo=sesion.RECONOCE)
    r = marcado.sin_marcas(responder(repo, "sí"))
    assert r.endswith("¿Con qué nombre querés verlo en los avisos? Elegí uno que no diga de qué es el juicio.\n\nSi no elegís, aparece como «expediente 1».")
    assert "bloqueado" not in r


def test_despues_del_nombre_dice_que_sigue():
    repo = RepoFalso(iue_pendiente=IUE_PRUEBA, eligiendo=sesion.RECONOCE)
    responder(repo, "sí")
    assert responder(repo, "mamá") == ("Ya está: en los avisos aparecerá como «mamá». Te escribimos por acá cuando "
                                       "haya novedades.\n\n¿Querés ver cómo está ahora?")  # B971
    # Quedarse con el automático, lo mismo.
    repo = RepoFalso(iue_pendiente=IUE_PRUEBA, eligiendo=sesion.RECONOCE)
    responder(repo, "sí")
    assert responder(repo, "NO", explicito=True) == ("Listo, lo dejamos como «expediente 1». Te escribimos por acá "
                                                     "cuando haya novedades.\n\n¿Querés ver cómo está ahora?")


def test_la_ayuda_dice_que_es_expe_antes_de_los_botones():
    # Debajo de la pregunta va la lista de comandos.
    assert marcado.sin_marcas(responder(RepoFalso(), "?")) == (
        f"Hola, somos expe. {textos.LINEA_EXPE}"
        f"\n\n¿Qué querés hacer?\n\n{textos.BOT_AYUDA_COMANDOS}")
    # Borrar todo sigue a mano: no está en el menú y la ayuda lo nombra.
    assert "/borrar_todo" not in textos.BOT_COMANDOS and "/borrar_todo" in textos.BOT_AYUDA_COMANDOS

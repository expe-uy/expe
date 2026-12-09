"""B907: los textos del documento de los 21 (el responsable, 24/11/2026; bandeja 25/11/2026 03:50, respuesta (A)).

Los textos van escritos acá enteros y no leídos de `textos` (14.3): comparar contra la constante que se verifica no
puede fallar. 7, 8, 10, 11 y 12 entraron con la respuesta a informes/PREGUNTA-B907.md (bandeja 25/11/2026 14:35); 6, 16, 17 y
18 quedan anotados en la fila.
"""
import dobles
import marcado
import politicas
import textos
from bot import comandos, sesion
import telegram.adaptador as ad
from test_bot import RepoFalso, responder, sus


def test_los_textos_literales_del_documento():
    assert textos.BOT_ALTA_SIN_NUMERO == ("Ingresá el número del expediente, por ejemplo: 1-12345/2025. Figura en las "
                                          "citaciones y resoluciones del juzgado; también lo tiene tu abogado.")
    # B932 (auditoría de Telegram, bandeja 26/11/2026 14:00) cambió tres de los 21: una sola pregunta en el alta, el
    # recibo del nombre dice que ya está, y la pregunta del nombre no asusta.
    assert textos.BOT_ENCONTRADO_TITULO == "Encontramos este expediente:"
    assert textos.BOT_ALIAS_PUESTO.format(alias="mamá") == "Ya está: en los avisos aparecerá como «mamá»."
    assert textos.BOT_ALTA_ALIAS_PREGUNTA.format(alias="expediente 1") == (
        "¿Con qué nombre querés verlo en los avisos? Elegí uno que no diga de qué es el juicio: así, si alguien ve "
        "tus notificaciones, no se entera de qué se trata.\n\nEscribí el nombre acá abajo. Si preferís no elegir, "
        "aparecerá como «expediente 1».")
    assert textos.BUSCAR_EDICTOS_PEDIDA == ("Estamos buscando. Tarda menos de un minuto, y te avisamos por acá aunque "
                                            "no aparezca nada.")
    assert "/vigilar" not in textos.BUSCAR_EDICTOS_PEDIDA
    assert textos.BOT_HOLA_DE_NUEVO == "Hola de nuevo. Elegí un expediente para ver cómo está."
    assert textos.BOT_TOPE.format(tope=3) == ("Ya seguís 3 expedientes, que es el máximo. Para agregar este, primero "
                                              "elegí cuál dejar de seguir:")
    assert textos.BORRAR_HECHO_TITULO + " " + textos.BORRAR_HECHO == (
        "Borramos todo: tus expedientes, tus búsquedas y tu contacto. Desde ahora no vas a recibir avisos de expe. "
        "Si volvés a escribirnos, empezás de cero.")


def test_la_confirmacion_de_buscar_dice_la_ventana_de_la_politica():
    """«del último año» sale de `MESES_NOMBRE_EDICTOS` (14.4), no escrito a mano."""
    r = marcado.sin_marcas(marcado.armar(textos.BUSCAR_EDICTOS_CONFIRMAR, nombre="Ana Inventada Uno"))
    assert r == (f"Vamos a buscar Ana Inventada Uno en los edictos "
                 f"{textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)}. ¿Está bien escrito?")
    assert textos.BOTON_BUSCAR_EDICTOS_SI == "Sí, buscar"


def test_la_marca_de_la_ficha_no_nombra_la_cadencia():
    """El 9: «Revisamos cada dos horas» no va, por la regla de la cadencia (la bandeja lo prevé)."""
    from datetime import datetime
    cuando = datetime(2099, 11, 3, 10, 5, tzinfo=politicas.TZ)
    assert textos.visto(cuando, ahora=cuando, ficha=True) == "La última revisión en el Poder Judicial fue hoy a las 10:05"
    assert "cada" not in textos.FICHA_CONSULTADO_HOY and "horas" not in textos.FICHA_CONSULTADO_HOY


# El 3 (la confirmación del alta, con el cupo solo cuando queda uno) lo aplicó B909 en sintético por B168, y lo
# miran `test_bot.py::test_el_alta_dice_el_tope_cuando_queda_un_lugar` y la forma entera del alta en `test_bot.py`.


def test_con_el_tope_cada_expediente_es_un_boton_que_pide_confirmar_la_baja(monkeypatch):
    """El 20: «primero elegí cuál dejar de seguir:» con un botón por expediente. El botón es `BAJA:<id>`, que pide la
    confirmación de siempre; no da de baja nada por sí solo."""
    activas = [sus(1, "a", iue="999-11111/2099"), sus(2, "b", iue="999-22222/2099"),
               sus(3, "c", iue="999-33333/2099")]
    repo = RepoFalso(activas=activas)
    r = responder(repo, "999-99999/2099")
    assert "primero elegí cuál dejar de seguir:" in r
    assert repo.estado(None, 1)["eligiendo"] == comandos.BAJA
    monkeypatch.setattr(ad, "bot_repo", repo)
    botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    assert [b["callback_data"] for fila in botones for b in fila] == ["BAJA:1", "BAJA:2", "BAJA:3"]
    assert [b["text"] for fila in botones for b in fila] == ["a", "b", "c"]
    assert not any(h[0] == "baja" for h in repo.hecho)
    # Y tocar uno pide confirmar, no da de baja.
    r = responder(repo, "BAJA", suscripcion_id=2)
    assert not any(h[0] == "baja" for h in repo.hecho), r
    assert sesion.confirmacion_vigente(None, repo, repo.estado(None, 1)) == "baja"


# --- B907 P1 a P4 (bandeja 25/11/2026 14:35): 7, 8, 10, 11 y 12 -------------------------------------------------------

def test_los_textos_de_los_avisos_con_la_primera_linea_sin_alias():
    from datetime import date, time
    assert textos.BOT_DONDE_ESTA.format(oficina="Mesa De Giro", fecha="08/09/2026", habiles="") == (
        "Desde el 08/09/2026 está en Mesa De Giro.")
    assert textos.CUERPO_MOVIMIENTO.startswith("Hay novedades en un expediente que seguís.\n\n"
                                               "En los avisos aparece como «{alias}».\n")
    assert textos.EDICTOS_AVISO_NUEVO_NOMBRE.format(alias="mamá") == (
        "Apareció un edicto con un nombre que seguís.\n\nEn los avisos aparece como «mamá». Puede ser de otra persona "
        "que se llama igual: con el botón de abajo ves de qué juicio es y qué juzgado lo publicó.")
    assert textos.EDICTOS_PREGUNTA_APELLIDOS == ("Ingresá los apellidos tal como figuran en la cédula (los dos, si son "
                                                 "dos). Por ejemplo: Rodríguez Silva")
    t = textos.audiencia_recordatorio("dia", "mi juicio", {"fecha": date(2099, 11, 3), "hora": time(10, 0),
                                                           "decreto_fecha": date(2099, 10, 1)})
    # B1068 (el responsable): el aviso de audiencia lleva el alias en la primera línea; el número, en la segunda (`test_b1068_aviso_audiencia`).
    assert t.split("\n")[0] == "Mañana tenés una audiencia por «mi juicio»"


def test_ninguna_primera_linea_de_aviso_lleva_el_alias_ni_el_numero():
    """El control fuerte que pide la bandeja (14:35): la primera línea es la que se ve con el celular bloqueado (R1)."""
    from datetime import date, time
    alias, iue = "ALIASRARO", "1-12345/2025"
    textos_armados = [textos.CUERPO_MOVIMIENTO.format(alias=alias, expediente=textos.expediente_del_aviso(iue, "Juzgado X"),
                                                      ubicacion="", lista="", cta="", link=""),
                      textos.EDICTOS_AVISO_NUEVO_NOMBRE.format(alias=alias)]
    for texto in textos_armados:
        primera, resto = str(texto).split("\n", 1)
        assert alias not in primera and iue not in primera and "«" not in primera, primera
        assert alias in resto
    # El aviso de audiencia (B1068, el responsable) lleva el alias arriba, pero nunca el número.
    for hora in (None, time(10, 0)):
        for antes in ("semana", "dia", "hora"):
            primera = textos.audiencia_recordatorio(
                antes, alias, {"fecha": date(2099, 11, 3), "hora": hora, "decreto_fecha": date(2099, 10, 1)}, iue).split("\n")[0]
            assert iue not in primera and f"«{alias}»" in primera


def test_la_linea_de_ubicacion_se_funde_con_su_dia_en_el_correo_html():
    """`html_correo._UBICACION` reconoce la línea por su forma: si `BOT_DONDE_ESTA` cambia y la regex no, la línea deja
    de fundirse con su día y nada falla (14.1). Ningún test la ejercía; las dos líneas salen de sus constantes."""
    from sender import html_correo
    ubicacion = textos.BOT_DONDE_ESTA.format(oficina="Mesa De Giro", fecha="08/09/2026", habiles="")
    dia = textos.LINEA_DIA.format(fecha="08/09/2026", titulo="El juez dictó una resolución")
    texto = f"Novedad en «x»\n\n{ubicacion}\n\n{dia}\n\nVer el detalle:\nhttps://ej.invalid/v/tok"
    html = html_correo.a_html(texto, textos.ASUNTOS[textos.MOVIMIENTO])
    assert "08/09/2026 · ahora está en Mesa De Giro" in html
    assert ubicacion not in html, "fundida, la línea no queda además como párrafo"

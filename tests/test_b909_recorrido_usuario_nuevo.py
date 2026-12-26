"""B909 (bandeja 24/11/2026 19:00): lo que encontró el recorrido como usuario nuevo. Donde el documento de los 21
textos (bandeja 25/11/2026 03:50, posterior) trae el texto literal del mismo mensaje, va ese.

Los textos están escritos acá enteros y no leídos de `textos` (14.3: comparar contra la constante que se verifica no
puede fallar)."""
from datetime import date, datetime

import marcado
import politicas
import textos
from bot import sesion
from sender import edictos
from tests.test_bot import RepoFalso, responder
from tests.test_sender_edictos import Anota, RepoFalso as RepoEdictosFalso, aviso


# --- Punto 2: «Consultado hoy 18:00» a las 19:04 parecía un error -------------------------------------------------

def test_la_ultima_revision_dice_que_es_del_poder_judicial_y_a_que_hora():
    ahora = datetime(2026, 11, 24, 19, 4, tzinfo=politicas.TZ)
    hoy = datetime(2026, 11, 24, 18, 0, tzinfo=politicas.TZ)
    ayer = datetime(2026, 11, 23, 18, 0, tzinfo=politicas.TZ)
    assert textos.visto(hoy, ahora=ahora, ficha=True) == "La última revisión en el Poder Judicial fue hoy a las 18:00"
    assert textos.visto(ayer, ahora=ahora, ficha=True) == ("La última revisión en el Poder Judicial fue el "
                                                           "23/11/2026 a las 18:00")


def test_la_revision_no_nombra_la_cadencia():
    """«Revisamos cada dos horas» solo si no choca con la regla de la cadencia (el documento, n.º 9): choca, así que
    va sin la segunda oración."""
    for t in (textos.FICHA_CONSULTADO_HOY, textos.FICHA_CONSULTADO):
        assert "cada" not in t and "horas" not in t


# --- Punto 3: la confirmación del alta metía seis cosas juntas -------------------------------------------------

def test_la_confirmacion_del_alta_dice_que_lo_seguimos_y_nada_de_lo_que_amontonaba(monkeypatch):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE,
                     movs=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": None}])
    r = marcado.sin_marcas(responder(repo, "sí"))
    assert r.startswith("Listo, ya estás siguiendo este expediente. Te escribiremos por acá cada vez que el juzgado "
                        "registre algo nuevo. También te escribiremos si aparece en un edicto.\n\n")
    assert "Está en Mesa de giro desde el 08/09/2026. La última revisión en el Poder Judicial" in r
    for amontonado in ("/ultimos", "/menos", "Seguís ", "Si es mucho"):
        assert amontonado not in r, amontonado
    # Y termina en la pregunta del nombre, que se queda.
    # (Con el texto del n.º 4 del documento de los 21, B907.)
    assert r.endswith("Si preferís no elegir, aparecerá como «expediente 1».")


# --- Punto 6: después de buscar un nombre, la invitación a buscar es un botón ------------------------------------

BOTON = [{"text": "Avisarme si aparece", "callback_data": "BUSCAR"}]


def test_el_resultado_de_una_busqueda_suelta_lleva_el_boton_de_vigilar_con_y_sin_edictos():
    for kw in ({}, {"publicaciones": []}):
        t = Anota()
        edictos.procesar(None, t, aviso(motivo="rastreo", seguimiento_id=12, **kw), "https://ej.uy/",
                         RepoEdictosFalso([], alias_nombre="nombre 1", solo_busqueda=True))
        botones = t.enviados[0][2]
        # Con un edicto encontrado, el botón dice lo mismo que el del correo.
        otro = BOTON if kw else [{"text": textos.EDICTOS_OTRO_BOTON, "callback_data": "BUSCAR"}]
        if not kw:
            # Con un edicto, abajo de todo va la salida, como en el correo.
            assert botones[-1][0]["text"] == textos.CORREO_ENLACE_BORRAR_NOMBRE, botones
            botones = botones[:-1]
        assert botones[-1] == otro, botones
        if not kw:
            # El de ver lo encontrado sigue primero.
            assert botones[0][0]["text"] == textos.EDICTOS_BOTON_VER


def test_ni_un_nombre_ya_vigilado_ni_un_expediente_llevan_el_boton():
    """La dirección contraria: quien ya busca el nombre no necesita que se lo ofrezcan, y un expediente seguido ya
    tiene los edictos."""
    casos = [aviso(motivo="rastreo", seguimiento_id=12),
             aviso(motivo="rastreo", seguimiento_id=12, publicaciones=[]),
             aviso(motivo="nuevo", seguimiento_id=12),
             aviso(motivo="rastreo", suscripcion_id=7)]
    # El fin sin coincidencias de un expediente ya no sale (1A): lo prueba
    # test_sender_edictos.py::test_B909_el_fin_sin_coincidencias_por_IUE_no_se_manda_y_la_fila_queda_cerrada_con_su_motivo.
    for a in casos:
        t = Anota()
        edictos.procesar(None, t, a, "https://ej.uy/", RepoEdictosFalso([], alias_nombre="nombre 1"))
        assert BOTON not in (t.enviados[0][2] or []), a


def test_la_busqueda_pedida_ya_no_manda_a_vigilar_por_comando():
    assert textos.BUSCAR_EDICTOS_PEDIDA == ("Estamos buscando. Tarda menos de un minuto, y te avisamos por acá "
                                            "aunque no aparezca nada.")


def test_el_boton_manda_lo_mismo_que_escribir_vigilar():
    """Sin marca de pregunta: el adaptador lo pasa entero a `sesion.responder`, como un /buscar escrito."""
    from bot import comandos
    assert comandos.parsear(BOTON[0]["callback_data"]).nombre == comandos.VIGILAR


# --- Punto 7: la página web dice qué número hace falta y dónde está ----------------------------------------------

def test_la_pagina_de_seguir_un_expediente_dice_lo_mismo_que_el_bot():
    assert textos.ALTA_AYUDA_IUE.startswith("Está en la citación o en el escrito, con este formato: 1-12345/2025.")
    assert "Está en la citación o en el" in textos.BOT_PEDIR_IUE


# --- Punto 8: «/alta» que llega sin el número -------------------------------------------------------------------

def test_alta_sin_numero_lo_pide_y_queda_esperandolo():
    """La barra la saca el adaptador. Un número suelto ya es un alta por sí solo (`comandos.parsear`), así que el del
    mensaje siguiente entra; PIDIENDO_IUE hace que lo que no es un número reciba qué esperamos. Lo que falta es verlo
    en un teléfono, que es lo que pide el punto."""
    repo = RepoFalso()
    assert responder(repo, "alta") == ("Ingresá el número del expediente, por ejemplo: 1-12345/2025. Figura en las "
                                        "citaciones y resoluciones del juzgado; también lo tiene tu abogado.")
    assert repo.estado(None, 1)["eligiendo"] == sesion.PIDIENDO_IUE
    from bot import comandos
    assert comandos.parsear("999-99999/2099").nombre == comandos.IUE


# --- N.º 16 (bandeja 25/11/2026 14:35, A): el fin sin coincidencias por nombre --------------------------------------

def _fin_sin_coincidencias(solo, destino_tipo="telegram"):
    repo, t = RepoEdictosFalso([], alias_nombre="mamá", solo_busqueda=solo), Anota()
    a = aviso(motivo="rastreo", publicaciones=[], seguimiento_id=12, destino_tipo=destino_tipo,
              chat_id="alguien@ejemplo.invalid" if destino_tipo == "email" else "123",
              fecha_desde=date(2099, 1, 5), fecha_hasta=date(2099, 2, 4))
    if destino_tipo == "email":
        assert edictos.procesar(None, None, a, "https://ej.uy/", repo, transporte_correo=t,
                                remitente="expe <hola@ejemplo.invalid>") == "enviado"
        return t.enviados[0].get_body(("plain",)).get_content(), None
    assert edictos.procesar(None, t, a, "https://ej.uy/", repo) == "enviado"
    _, cuerpo, botones = t.enviados[0]
    return cuerpo, botones


def test_16_la_primera_linea_dice_que_no_encontramos_en_el_ultimo_año_sin_el_nombre():
    for solo in (True, False):
        cuerpo, _ = _fin_sin_coincidencias(solo)
        plano = marcado.sin_marcas(marcado.a_html(cuerpo))
        primera = plano.split("\n")[0]
        assert primera == textos.EDICTOS_ASUNTO_NOMBRE_SIN, primera
        assert "mamá" not in primera and "no hay" not in plano.lower(), "B218 queda: nunca «no hay»"
        assert "escrito de otra forma" in " ".join(plano.split())


def test_16_la_pregunta_va_solo_en_la_busqueda_de_una_vez_y_pegada_al_boton():
    cuerpo, botones = _fin_sin_coincidencias(True)
    plano = marcado.sin_marcas(marcado.a_html(cuerpo)).strip()
    assert plano.endswith("¿Querés que te avisemos si aparece uno nuevo?"), plano
    assert botones[-1] == [{"text": "Avisarme si aparece", "callback_data": "BUSCAR"}]
    cuerpo, _ = _fin_sin_coincidencias(False)
    assert "¿Querés que te avisemos" not in cuerpo, "un nombre buscado ya se busca"


def test_16_por_correo_no_va_la_pregunta_porque_no_hay_boton():
    cuerpo, _ = _fin_sin_coincidencias(True, destino_tipo="email")
    assert "¿Querés que te avisemos" not in cuerpo
    assert "No encontramos edictos con ese nombre en el último año." in cuerpo


def test_6_la_linea_de_la_ficha_es_el_literal():
    assert textos.FICHA_SIN_EDICTOS == "No encontramos edictos publicados de este expediente."

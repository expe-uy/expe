"""B1198: lo de producto del correo del cambio de términos (puntos 1, 4, 9, 10 y 11 de `informes/b1193.md`)."""
import datetime

import direcciones
import politicas
import textos
from scripts import avisar_cierre

HOY = datetime.date(2026, 12, 7)


def _correo(hoy=HOY):
    m = avisar_cierre._mensaje("avisos@example.com", "una@example.com", textos.TERMINOS_CORREO_ASUNTO,
                               avisar_cierre.texto_del_cambio_por_correo(hoy))
    return m.get_body(("plain",)).get_content(), m.get_body(("html",)).get_content()


def _antes_de_la_firma(texto, frase):
    return texto.index(frase) < texto.index("Muchas gracias,")


def test_lo_primero_es_que_no_es_por_su_expediente():
    plano, html = _correo()
    # B1204: sin afirmar que no hubo movimiento ni edicto, que nadie lo comprueba.
    primera = "Este correo es sobre los términos de uso de expe, no sobre tu expediente."
    assert plano.splitlines()[0] == primera
    assert html.index("</h1>") < html.index(primera) < html.index("Vamos a cambiar")


def test_no_resume_el_cambio_y_dice_donde_esta():
    plano, html = _correo()
    frase = "Lo que cambia, con el texto de antes y el de ahora, está acá:"
    assert f"{frase}\nhttps://expe.com.uy/terminos/cambios\n" in plano
    assert frase in html
    for resumen in ("Antes:", "Después:", "Se saca."):
        assert resumen not in plano


def test_dice_que_nunca_pide_claves_ni_pagos():
    for parte in _correo():
        assert _antes_de_la_firma(parte, "Nunca te vamos a pedir contraseñas, tu cédula ni pagos.")


def test_da_la_direccion_para_dudas_solo_con_la_verificacion_al_dia():
    ultimo = direcciones.HOLA.verificada_el + datetime.timedelta(days=politicas.DIAS_VALIDEZ_VERIFICACION_DIRECCION)
    for parte in _correo(ultimo):
        assert _antes_de_la_firma(parte, "¿Dudas? Escribinos a hola@expe.com.uy")
    for parte in _correo(ultimo + datetime.timedelta(days=1)):
        assert "¿Dudas?" not in parte and "hola@" not in parte


def test_el_boton_dice_a_donde_va_y_la_direccion_sigue_escrita():
    _, html = _correo()
    assert ">Ver qué cambia en los términos</a>" in html and "Abrir el enlace" not in html
    respaldo = html[html.index("Si el botón no funciona"):]
    assert ">https://expe.com.uy/terminos/cambios</a>" in respaldo


def test_el_asunto():
    assert textos.TERMINOS_CORREO_ASUNTO == "Cambios en los términos de uso de expe"


def test_el_texto_legal_va_entero_despues_de_la_fecha():
    # B1200: el texto que aprobó el responsable (07/12/2026 22:18), escrito acá aparte para que un cambio de una palabra dé rojo.
    legal = ("No tenés que hacer nada: si seguís usando expe, seguís recibiendo los avisos como hasta ahora. El cambio no "
             "cuesta plata ni cambia qué datos guardamos. Si no estás de acuerdo, podés dejar de usar expe y pedir que "
             "borremos tus datos. expe no es el Poder Judicial: este cambio no toca tu expediente ni reemplaza las "
             "notificaciones del juzgado.")
    plano, html = _correo()
    assert f"Rige desde el 14 de diciembre de 2026.\n\n{legal}\n\nLo que cambia" in plano
    assert html.index("Rige desde el") < html.index(legal) < html.index("Lo que cambia")


def test_dice_como_dejar_de_recibir_justo_antes_de_la_firma():
    # B1202: el texto del chat, escrito acá aparte.
    renglon = ("Si no querés recibir más correos de expe, usá el enlace para dejar de recibirlos que viene al final de tus "
               "avisos, o escribinos desde expe.com.uy/contacto.")
    plano, html = _correo()
    assert f"¿Dudas? Escribinos a hola@expe.com.uy\n\n{renglon}\n\nMuchas gracias," in plano
    assert html.index("¿Dudas?") < html.index(renglon) < html.index("Muchas gracias,")

"""B1202: los correos a todas las cuentas dicen cómo dejar de recibirlos, antes de la firma y sin cabecera de baja."""
import textos
from scripts import avisar_cierre

# El texto que decidió el chat (08/12/2026 00:05), escrito acá aparte para que un cambio de una palabra dé rojo.
RENGLON = ("Si no querés recibir más correos de expe, usá el enlace para dejar de recibirlos que viene al final de tus "
           "avisos, o escribinos desde expe.com.uy/contacto.")


def test_el_aviso_general_lo_dice_antes_de_la_firma():
    m = avisar_cierre._mensaje("avisos@example.com", "una@example.com", "asunto de prueba", "texto de prueba")
    plano, html = m.get_body(("plain",)).get_content(), m.get_body(("html",)).get_content()
    assert f"texto de prueba\n\n{RENGLON}\n\nMuchas gracias," in plano
    assert html.index("texto de prueba</") < html.index(RENGLON) < html.index("Muchas gracias,")
    assert m["List-Unsubscribe"] is None and m["List-Unsubscribe-Post"] is None


def test_la_pagina_que_nombra_existe():
    from web.app import crear_app
    assert textos.CORREO_DEJAR_DE_RECIBIR.endswith("expe.com.uy/contacto.")
    respuesta = crear_app().test_client().get("/contacto")
    assert respuesta.status_code == 200

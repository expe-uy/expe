"""B597 (ensayo del lanzamiento, 30/10/2026): los textos que decían algo que el código no hacía."""
import textos


def _plano(t):
    return " ".join(t.split())


def test_H8_la_nota_de_la_puerta_de_edictos_es_la_de_responsable():
    # B653 (el responsable, 10/11/2026 23:03): en la puerta la web NO anticipa lo que el bot pregunta («lo de qué querés hacer con los edictos lo pregunta el bot»).
    # B906: «el bot» sale de lo que lee la persona; la nota sigue sin anticipar la pregunta.
    assert textos.EDICTOS_ALTA_AYUDA_MEDIOS == "Con Telegram, tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y te pedimos el nombre ahí. Con correo, lo completás acá."


def test_H11_audiencias_vacio_no_dice_que_ninguna_resolucion_la_cita():
    t = textos.AUDIENCIAS_VACIO
    # El texto vigente es el de B592 parte 1 (main): dice que las audiencias se buscan en las resoluciones que se abren y que puede haber una que no encontramos.
    assert "Todavía no encontramos" in t and "Si no abriste una resolución, puede haber una audiencia que no encontramos" in t and "\n" not in t

"""B597 (ensayo del lanzamiento, 30/10/2026): los textos que decían algo que el código no hacía."""
import textos


def _plano(t):
    return " ".join(t.split())


def test_H8_la_nota_de_la_puerta_de_edictos_es_la_de_responsable():
    # B653 (el responsable, 10/11/2026 23:03): en la puerta la web NO anticipa lo que el bot pregunta («lo de qué querés hacer con los edictos lo pregunta el bot»).
    assert textos.EDICTOS_ALTA_AYUDA_MEDIOS == "Con Telegram, el bot te pide el nombre. Con correo, lo completás acá."
    # B653 REHECHA (el responsable, 11/11/2026): una sola línea de ayuda debajo de los dos botones, también después de un resultado
    assert textos.EDICTOS_RP_AYUDA_MEDIOS == "Con Telegram, el bot te pide el nombre. Con correo, escribís tu dirección acá."


def test_H9_el_pedido_de_verificacion_dice_cuando_se_borra_lo_buscado_y_no_que_no_se_guarda():
    horas = textos.politicas.HORAS_ALTA_PENDIENTE
    assert horas == textos.politicas.HORAS_VERIFICACION_ALTA + textos.politicas.HORAS_GRACIA_ALTA
    for t in (textos.ALTA_PEDIDA_RP, textos.ALTA_PEDIDA_EDICTOS_RP):
        assert "y no guardamos lo que buscaste" not in _plano(t)
        assert f"y en {horas} horas borramos lo que buscaste y tu correo" in _plano(t)   # B642 (6): un solo párrafo con el plazo del enlace y el del borrado


def test_H11_audiencias_vacio_no_dice_que_ninguna_resolucion_la_cita():
    t = textos.AUDIENCIAS_VACIO
    # El texto vigente es el de B592 parte 1 (main): dice que las audiencias se buscan en las resoluciones que se abren y que puede haber una que no encontramos.
    assert "Todavía no encontramos" in t and "Si no abriste una resolución, puede haber una audiencia que no encontramos" in t and "\n" not in t

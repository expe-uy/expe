"""B642 (chat de decisiones y el responsable, 03/11/2026): lo que encontró la galería de correos y pantallas fuera de Telegram."""
import textos
from sender import edictos
from tests.test_b617_correos import RepoConBaja
from tests.test_sender_edictos import TransporteCorreo, _aviso_correo


def _correo(**kw):
    RepoConBaja.tokens, RepoConBaja.fallos = 0, []
    tr = TransporteCorreo()
    edictos.procesar(None, None, _aviso_correo(**kw), "https://expe.com.uy", repo=RepoConBaja, transporte_correo=tr, remitente="avisos@expe.com.uy")
    return tr.mandados[0]


def test_B642_el_correo_de_busqueda_sin_resultados_lleva_a_la_web_y_no_nombra_un_comando_del_bot():
    cuerpo = _correo(seguimiento_id=9, motivo="rastreo", publicaciones=[]).get_content()
    assert "/buscar_edictos" not in cuerpo
    assert "Probar con otro nombre:\nhttps://expe.com.uy/edictos/alta" in cuerpo


def test_B642_el_aviso_de_telegram_sigue_con_su_comando():
    assert "/buscar_edictos" in textos.EDICTOS_PROBAR_OTRO_NOMBRE


def test_B642_el_correo_de_reserva_dice_que_el_expediente_paso_a_ser_reservado():
    assert "Un expediente que seguís pasó a ser reservado: ya no se puede consultar en la web del Poder Judicial." in textos.CUERPO_RESERVA
    assert "pasó a tener reserva" not in textos.CUERPO_RESERVA


def test_B642_el_pie_fijo_es_el_corto_de_responsable():
    assert textos.PIE == "Este aviso es automático y no reemplaza las notificaciones del juzgado."
    # B1055 («quitar los dos»): el pie del correo ya no dice que expe no es el Poder Judicial.
    assert "Poder Judicial" not in textos.PIE


def test_B642_revisa_tu_correo_es_un_solo_parrafo_con_los_dos_plazos():
    for t in (textos.ALTA_PEDIDA_RP, textos.ALTA_PEDIDA_EDICTOS_RP):
        parrafos = [p for p in t.split("\n\n") if p.strip()]
        # B700 (2): dos frases, a qué dirección y que hay que tocar el enlace; los plazos salen de la pantalla.
        assert len(parrafos) == 2, "a qué dirección, y tocar el enlace"
        assert "Tocá el enlace del correo" in parrafos[1] and "horas" not in t
        assert "Hasta que entres al enlace" not in t


def test_B642_los_textos_de_los_botones_son_los_que_pidio_el_chat():
    """La lista del chat de decisiones (03/11/2026): lo que dice cada botón según la frase que lo precede en el texto."""
    from sender import html_correo
    esperado = {
        "Confirmá tu dirección acá:": "Confirmar dirección de correo",
        "Para ver cómo está hoy, entrá acá:": "Ver mi expediente",
        "Entrá acá:": "Ver mi expediente",
        "Para ver el detalle, entrá acá:": "Ver el detalle",
        "Para leer la resolución completa, entrá acá:": "Leer la resolución",
        "Para confirmarlo, entrá acá:": "Sí, borrar mis datos",
        "Para verlo, entrá acá:": "Ver el edicto",
        "Lo último que registramos:": "Ver lo último que registramos",
        "Si querés que lo sigamos, entrá acá:": "Seguir recibiendo avisos",
        "Ver la resolución": "Ver la resolución",
    }
    for frase, boton in esperado.items():
        assert html_correo._etiqueta_del_boton(frase) == boton, frase

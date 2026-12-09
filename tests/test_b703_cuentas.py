"""Una persona, dos canales, dos cuentas: los textos dicen la verdad sobre lo que borra cada una y sobre el tope."""
import textos
from tests.test_bot import RepoFalso, responder
import marcado


def test_borrar_todo_en_telegram_dice_que_el_correo_es_otra_cuenta():
    r = marcado.sin_marcas(responder(RepoFalso(activas=[]), "borrar todo"))
    assert "esta cuenta de Telegram" in r
    assert "otra cuenta" in r and "al final de cualquier correo" in r


def test_borrar_todo_por_correo_dice_que_telegram_es_otra_cuenta():
    assert textos.BORRAR_ESTA_CUENTA in textos.BORRAR_CUERPO
    assert "/borrar_todo" in textos.BORRAR_CUERPO
    assert "contacto de\nTelegram" not in textos.BORRAR_CUERPO
    assert "contacto de Telegram" not in textos.BORRAR_CUERPO


def test_el_tope_es_por_cuenta_y_lo_dice():
    for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS):
        plano = " ".join(dict(faq)[textos.PREGUNTA_TOPE].split())
        assert "por cuenta" in plano and "cuenta aparte" in plano


def test_canal_de_aviso_no_junta_los_dos():
    assert textos.canal_de_aviso({"telegram", "email"}) == textos.CANAL_TELEGRAM
    assert textos.canal_de_aviso({"email"}) == textos.CANAL_CORREO

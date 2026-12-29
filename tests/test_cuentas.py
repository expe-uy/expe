"""Una persona, dos canales, dos cuentas: los textos dicen la verdad sobre lo que borra cada una y sobre el tope."""
import textos
from tests.test_bot import RepoFalso, responder
import marcado


def test_borrar_todo_en_telegram_dice_que_el_correo_es_otra_cuenta():
    r = marcado.sin_marcas(responder(RepoFalso(activas=[]), "borrar todo"))
    assert "esta cuenta de Telegram" in r
    assert "otra cuenta" in r and "al final de cualquier correo" in r


def test_borrar_todo_por_correo_es_una_sola_frase():
    # «es para tontos»; la confirmación es el título, esta frase y los dos botones.
    assert textos.BORRAR_CUERPO == "Borramos los expedientes que seguís dentro de expe, tu correo y los nombres que buscás."

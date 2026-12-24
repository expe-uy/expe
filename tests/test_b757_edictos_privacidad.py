"""B757: /edictos y /privacidad dicen lo mismo sobre guardar los edictos.

/edictos decía «no guardamos los nombres que aparecen en los edictos», y
/privacidad (aprobada) dice que guardamos las publicaciones, que traen nombres.
La frase nueva es la de la bandeja del 25/11/2026 (01:35) y dice lo que hace R8.
"""

import politicas
import textos


def _limite():
    return dict(textos.PAGINA_EDICTOS_SECCIONES)["El límite que nos pusimos"]


def test_edictos_ya_no_dice_que_no_guarda_los_nombres():
    assert "guardamos los nombres que aparecen" not in _limite()


def test_edictos_dice_lo_que_hace_r8():
    texto = _limite()
    assert "No armamos ninguna lista de nombres." in texto
    assert ("Guardamos las publicaciones de edictos doce meses, como las publica el Poder "
            "Judicial, y solo buscamos en ellas el nombre que vos nos pedís.") in texto


def test_la_excepcion_de_la_busqueda_sigue():
    assert "guardamos cifrado lo que escribió" in _limite()

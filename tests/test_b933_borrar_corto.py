"""B933 (26/11/2026, auditoría de Telegram con una usuaria externa): borrar todo es largo y asusta.

Decidido por el chat de decisiones (bandeja 14:00): la confirmación queda en qué se borra (la lista, entera), «No se
puede deshacer», «Tu juicio sigue igual: solo dejás de recibir avisos» y una sola línea «Tus derechos sobre tus datos»
con el enlace a /privacidad, donde sigue el párrafo aprobado. «vigilar» sale del texto. Lo esperado va escrito a mano.
"""
import html
import re

import marcado
import textos
from tests.test_bot import RepoFalso, responder, sus
from tests.test_integracion import _borrar_hasta_el_correo, base  # noqa: F401  (fixture)

JUICIO = "No se puede deshacer. Tu juicio sigue igual: solo dejás de recibir avisos."
ENLACE = "https://ejemplo.uy/privacidad"


def _plano(texto):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(texto))).split())


def _telegram(activas, enlace=ENLACE):
    return responder(RepoFalso(activas=activas), "borrar todo", enlace_privacidad=enlace)


def test_telegram_dice_lo_que_se_borra_que_no_tiene_vuelta_y_que_el_juicio_sigue():
    r = _plano(_telegram([sus(1, "divorcio")]))
    assert r.startswith("Borraremos: ") and "divorcio" in r
    assert JUICIO in r


def test_telegram_no_trae_el_parrafo_legal_ni_lo_que_asustaba():
    r = _plano(_telegram([sus(1, "divorcio")])).lower()
    for palabra in ("18.331", "urcdp", "reclamar", "vigilar", "defensoría", "no se toca"):
        assert palabra not in r, palabra


def test_telegram_los_derechos_son_una_linea_con_el_enlace_al_final():
    crudo = str(_telegram([sus(1, "divorcio")]))
    assert crudo.rstrip().endswith(f'<a href="{ENLACE}">Tus derechos sobre tus datos</a>.')


def test_telegram_sin_url_base_dice_donde_estan_los_derechos():
    r = _plano(_telegram([sus(1, "divorcio")], enlace=None))
    assert r.endswith("Tus derechos sobre tus datos están en nuestra página web, en «Privacidad».")
    assert "<a " not in str(_telegram([sus(1, "divorcio")], enlace=None))


def test_telegram_sin_salidas_no_deja_hueco_antes_de_los_derechos():
    crudo = str(_telegram([]))
    assert "\n\n\n" not in crudo
    assert crudo.rstrip().endswith("Tus derechos sobre tus datos</a>.")


def test_telegram_repetida_ante_otro_texto_lleva_la_misma_linea_con_el_enlace():
    """La pregunta repetida (`_pregunta_de_nuevo`) arma la misma confirmación: el enlace no se pierde ahí."""
    from bot import sesion
    import dobles
    texto = sesion._pregunta_de_nuevo(dobles.ConexionFalsa(), RepoFalso(activas=[sus(1, "divorcio")]), 1, {},
                                      "borrar", None, ENLACE)
    assert f'<a href="{ENLACE}">Tus derechos sobre tus datos</a>.' in str(texto)


def test_telegram_es_mas_corto_que_antes():
    """Antes, con un expediente y sin audiencias: unas 200 palabras (el párrafo de la ley y el del juicio sumaban 128);
    ahora 89. El tope deja aire y frena si vuelve el párrafo."""
    palabras = len(_plano(marcado.sin_marcas(_telegram([sus(1, "divorcio")]))).split())
    assert palabras <= 100, palabras


def test_la_pagina_del_correo_tampoco_trae_el_parrafo_y_enlaza_privacidad(base, monkeypatch):
    cliente, _, _, enlace = _borrar_hasta_el_correo(base, monkeypatch)
    pagina = cliente.get(enlace).get_data(as_text=True)
    plano = _plano(pagina)
    assert JUICIO in plano
    for palabra in ("18.331", "URCDP", "reclamar", "Defensoría", "no se toca"):
        assert palabra not in plano, palabra
    assert '<a href="/privacidad">Tus derechos sobre tus datos</a>' in pagina
    assert plano.index("Tus derechos sobre tus datos") < plano.index(textos.BORRAR_BOTON)

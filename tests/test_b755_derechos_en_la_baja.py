"""Borrar todo nombra los derechos sobre los datos (la lista sin mirar, situación 10, y la decisión (B) del 24/11/2026).

Desde B933 (26/11/2026, revisa la 8 de B755) la confirmación no repite el párrafo de la Ley 18.331: lo nombra en una
línea con el enlace a /privacidad, donde sigue el texto aprobado. Lo esperado va escrito acá a mano, para que un
cambio del texto aprobado no pase sin que alguien lo mire.
"""
import html
import re

import textos
from tests.test_bot import RepoFalso, responder, sus
from tests.test_integracion import _borrar_hasta_el_correo, base  # noqa: F401  (fixture)

LEY = ("La Ley 18.331 de protección de datos personales te da derecho a saber qué datos tenemos tuyos, a corregirlos, a "
       "actualizarlos y a pedir que los borremos. No cobramos nada por ninguno de estos pedidos.")
URCDP = ("Si no te contestamos o no estás de acuerdo con la respuesta, podés reclamar ante la Unidad Reguladora y de "
         "Control de Datos Personales (URCDP), el organismo del Estado que controla esto.")


def _plano(texto):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", texto)).split())


def test_privacidad_sigue_diciendo_lo_aprobado():
    seccion = dict(textos.PAGINA_PRIVACIDAD_SECCIONES)["Tus derechos y cómo usarlos"]
    assert seccion[0] == LEY and seccion[-1] == URCDP


def test_telegram_nombra_los_derechos_en_una_linea_con_el_enlace():
    """Desde B933 (26/11/2026) el párrafo no se repite: una línea, después de las salidas, que lleva a /privacidad."""
    crudo = str(responder(RepoFalso(activas=[sus(1, "divorcio")]), "borrar todo",
                          enlace_privacidad="https://ejemplo.uy/privacidad"))
    assert '<a href="https://ejemplo.uy/privacidad">Tus derechos sobre tus datos</a>.' in crudo
    r = _plano(crudo)
    assert LEY not in r and URCDP not in r
    assert r.index("Si solo querés dejar de seguir un expediente") < r.index("Tus derechos sobre tus datos")


def test_la_pagina_del_correo_nombra_los_derechos_antes_del_boton(base, monkeypatch):
    cliente, _, _, enlace = _borrar_hasta_el_correo(base, monkeypatch)
    r = cliente.get(enlace)
    assert r.status_code == 200
    pagina = r.get_data(as_text=True)
    assert '<a href="/privacidad">Tus derechos sobre tus datos</a>' in pagina
    plano = _plano(pagina)
    assert LEY not in plano and URCDP not in plano
    assert plano.index("Tus derechos sobre tus datos") < plano.index(textos.BORRAR_BOTON)


def test_no_afirma_notificaciones_ni_plazos_del_juicio():
    bajo = textos.BORRAR_TUS_DERECHOS.lower()
    assert "notifica" not in bajo and "plazo" not in bajo and "juicio" not in bajo

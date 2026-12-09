"""B942 (B768 punto 1 A; el responsable, chat de decisiones, 26/11/2026 15:57): la búsqueda de edictos que no se puede hacer en el
momento sigue contando al «Sí», y el texto lo dice con la frase del responsable, tal cual.

Contra Postgres y por el adaptador entero, como `test_b930_buscar_edictos`: lo que se prueba es lo que la persona lee y
que lo que lee sea cierto (la búsqueda ya está en el cupo). La frase va escrita acá a mano, no leída de la constante
(14.3). Los nombres son inventados (R5)."""
from bot import repositorio as bot_repo
from telegram import adaptador
from tests.test_b712_botones_viejos import _boton, _sin_pj, _toque
from tests.test_b930_buscar_edictos import _hasta_confirmar, _uid, sin_disparo  # noqa: F401
from tests.test_integracion import base  # noqa: F401

import textos

FRASE = "Ya cuenta como una de tus búsquedas, pero no se pierde: la hacemos sola."


def test_la_busqueda_que_no_se_puede_hacer_dice_que_ya_cuenta_y_es_cierto(base, monkeypatch, sin_disparo):
    monkeypatch.setattr(bot_repo, "ventana_edictos_cubierta", lambda conn, hoy: False)
    api = _hasta_confirmar(base, monkeypatch, "Pérez Gómez", "Ana")
    uid = _uid(base)
    assert not bot_repo.busquedas_edictos(base, uid)
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_BUSCAR_EDICTOS_SI), 5), _sin_pj)
    leido = " ".join(api.enviados[-1][0].split())
    assert leido.startswith("Anotamos tu búsqueda, pero todavía no la pudimos hacer")
    assert leido.count(FRASE) == 1, leido
    # Lo que dice es lo que pasa: contó al «Sí», una sola vez.
    assert len(bot_repo.busquedas_edictos(base, uid)) == 1


def test_la_frase_sale_solo_en_la_busqueda_que_espera():
    """Con el archivo completo la búsqueda se hace en el acto: «no se pierde» no tiene de qué hablar."""
    for nombre in ("BUSCAR_EDICTOS_PEDIDA", "BUSCAR_EDICTOS_PEDIDA_DEMORADA"):
        assert "Ya cuenta" not in getattr(textos, nombre), nombre

"""B951 (reabre B705): los textos menores de la auditoría de coherencia del 17/11/2026.

La primera tanda de B705 (chat de decisiones, 17/11/2026 20:45, «sí, tal cual») no se había aplicado. Ahora sí, con la
mitad del correo solo con el alta por correo prendida (`politicas.ALTA_WEB_ACTIVA`), como en B950. Y la página de
vigilar un nombre dice también el camino de Telegram para dejar de vigilarlo. La lista entera, en informes/b951/.
"""
import importlib

import pytest

import politicas
import textos


def _plano(t):
    return " ".join(t.split())


@pytest.fixture
def textos_con(monkeypatch):
    """Recarga `textos` con las dos llaves puestas a mano, y lo deja como estaba al salir."""
    def recargar(correo, bot):
        monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", correo)
        monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
        return importlib.reload(textos)
    yield recargar
    monkeypatch.undo()
    importlib.reload(textos)


def test_el_enlace_nuevo_sale_por_el_mismo_canal_y_no_promete_un_correo():
    assert _plano(textos.RENOVACION_PEDIDA) == ("Te mandamos un enlace nuevo por el mismo canal donde recibís los "
                                               "avisos. Puede demorar unos minutos.")
    assert "por el mismo canal donde lo recibiste." in _plano(textos.LINK_VENCIDO)
    for t in (textos.RENOVACION_PEDIDA, textos.LINK_VENCIDO):
        assert "correo" not in t and "dirección" not in t


def test_el_tope_de_enlaces_dice_donde_buscar_en_cada_canal_sin_escribinos():
    t = _plano(textos.RENOVACION_TOPE)
    assert t.startswith("Buscá el último mensaje que te mandamos: en Telegram, en el chat con el bot; por correo, ")
    assert t.endswith("dejá de seguir el expediente y volvé a anotarlo, por el mismo camino que la primera vez.")
    assert "escribinos" not in t


@pytest.mark.parametrize("correo", [False, True])
def test_la_baja_y_el_vencido_nombran_el_correo_solo_con_el_alta_por_correo(textos_con, correo):
    t = textos_con(correo, True)
    baja, vencido = _plano(t.BAJA_HECHA), _plano(t.SEGUIR_VENCIDO)
    assert "mandale el número al bot" in baja and "mandándole el número al bot" in vencido
    assert vencido.startswith("Como ya pasó la fecha límite que te avisamos, dejamos de seguir este expediente.")
    for texto in (baja, vencido):
        assert "escribinos" not in texto
        assert ("por correo" in texto) is correo
        assert ("expe.com.uy" in texto) is correo


def test_la_baja_con_correo_es_la_aprobada_tal_cual(textos_con):
    t = textos_con(True, True)
    assert _plano(t.BAJA_HECHA).endswith("Si más adelante querés volver a seguirlo: en Telegram, mandale el número al "
                                         "bot; por correo, cargalo en expe.com.uy.")
    assert _plano(t.SEGUIR_VENCIDO).endswith(
        "Si querés volver a seguirlo, anotalo de nuevo por el mismo camino que la primera vez: en Telegram, mandándole "
        "el número al bot; por correo, desde expe.com.uy.")


@pytest.mark.parametrize("bot", [False, True])
def test_dejar_de_vigilar_nombra_vigilar_solo_con_el_bot_anunciado(textos_con, bot):
    t = textos_con(False, bot).EDICTOS_WEB_VIGILAR_PARA_DEJAR
    assert t.startswith("Para dejar de vigilarlo, volvé a esta página desde el enlace de tu expediente")
    assert ("/vigilar" in t) is bot
    if bot:
        assert "si los avisos te llegan por Telegram" in t


def test_las_paginas_usan_los_textos_nuevos():
    """Las rutas siguen leyendo las constantes: que nadie vuelva a escribir el texto viejo en `web/app.py`."""
    import pathlib
    app = pathlib.Path(__file__).resolve().parent.parent.joinpath("web", "app.py").read_text()
    for viejo in ("Te llegará un correo con el enlace", "escribinos el número como", "volvé a cargar el número en"):
        assert viejo not in app
    for nombre in ("RENOVACION_PEDIDA", "RENOVACION_TOPE", "BAJA_HECHA", "SEGUIR_VENCIDO", "LINK_VENCIDO"):
        assert f"textos.{nombre}" in app

"""Los textos menores de la auditoría de coherencia.

La primera tanda de B705 no se había aplicado. Ahora sí, con la
mitad del correo solo con el alta por correo prendida (`politicas.ALTA_WEB_ACTIVA`), como en B950. Y la página de
buscar un nombre dice también el camino de Telegram para dejar de buscarlo. La lista entera, en informes/b951/."""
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
    assert _plano(textos.RENOVACION_PEDIDA) == "Te enviamos un enlace nuevo. Puede demorar unos minutos."
    assert "por el mismo canal donde lo recibiste." in _plano(textos.LINK_VENCIDO)
    for t in (textos.RENOVACION_PEDIDA, textos.LINK_VENCIDO):
        assert "correo" not in t and "dirección" not in t


def test_el_tope_de_enlaces_dice_donde_buscar_en_cada_canal_sin_escribinos():
    t = _plano(textos.RENOVACION_TOPE)
    assert t.startswith("Buscá el último mensaje que te enviamos: en Telegram, en el chat con el bot; por correo, ")
    assert t.endswith("dejá de seguir el expediente y volvé a anotarlo, por el mismo camino que la primera vez.")
    assert "escribinos" not in t


@pytest.mark.parametrize("correo", [False, True])
def test_la_baja_y_el_vencido_nombran_el_correo_solo_con_el_alta_por_correo(textos_con, correo):
    t = textos_con(correo, True)
    baja = _plano(t.BAJA_HECHA)
    assert baja == "Ya no te llegarán avisos de este expediente."
    assert _plano(t.SEGUIR_VENCIDO) == "Como ya pasó la fecha límite que te avisamos, dejamos de seguir este expediente."




def test_las_paginas_usan_los_textos_nuevos():
    """Las rutas siguen leyendo las constantes: que nadie vuelva a escribir el texto viejo en `web/app.py`."""
    import pathlib
    app = pathlib.Path(__file__).resolve().parent.parent.joinpath("web", "app.py").read_text()
    for viejo in ("Te llegará un correo con el enlace", "escribinos el número como", "volvé a cargar el número en"):
        assert viejo not in app
    for nombre in ("RENOVACION_PEDIDA", "RENOVACION_TOPE", "BAJA_HECHA", "SEGUIR_VENCIDO", "LINK_VENCIDO"):
        assert f"textos.{nombre}" in app

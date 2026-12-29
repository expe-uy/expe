"""/edictos y /como-ver-un-expediente llevan un botón para hacer lo que explican. /edictos no dejaba buscar. «Terminé la página y no pude buscar nada.» El botón para buscar va debajo de la
definición y otra vez al final, con las mismas llaves que abren `/edictos/alta`."""
import re

import politicas
import textos
from tests.test_web import montar  # noqa: F401 (fixture)


def _html(montar, monkeypatch, *, edictos=True, bot=True, correo=False, ruta="/edictos"):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", edictos)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", correo)
    cliente, *_ = montar()
    r = cliente.get(ruta)
    assert r.status_code == 200
    return r.get_data(as_text=True)


def _bloques(html):
    return re.findall(r'<div class="buscar-edictos">(.*?)</div>', html, re.S)


def test_un_solo_boton_debajo_de_la_definicion_y_al_final(montar, monkeypatch):
    for correo, bot in ((False, True), (True, True), (True, False)):
        html = _html(montar, monkeypatch, bot=bot, correo=correo)
        bloques = _bloques(html)
        assert len(bloques) == 2
        for b in bloques:
            assert b.count("<a ") == 1 and 'href="/edictos/alta"' in b and textos.BOTON_BUSCAR_NOMBRE_EN_EDICTOS in b
            assert "t.me" not in b
    # El primero, enseguida de la definición; el segundo, después de la última sección y antes de las fuentes
    respuesta = html.index('class="respuesta"')
    primero = html.index('class="buscar-edictos"')
    assert respuesta < primero < html.index("<h2>")
    ultimo = html.rindex('class="buscar-edictos"')
    assert html.rindex("<h2>") < ultimo < html.index('class="fuentes-oficiales"')


def test_sin_edictos_o_sin_medios_no_hay_boton_que_lleve_a_una_pagina_que_redirige(montar, monkeypatch):
    assert not _bloques(_html(montar, monkeypatch, edictos=False, bot=True, correo=True))
    assert not _bloques(_html(montar, monkeypatch, edictos=True, bot=False, correo=False))


def test_como_ver_un_expediente_lleva_a_buscarlo(montar, monkeypatch):
    bloques = _bloques(_html(montar, monkeypatch, correo=True, ruta="/como-ver-un-expediente"))
    assert len(bloques) == 2
    for b in bloques:
        assert 'href="/alta"' in b and textos.BOTON_BUSCAR_EXPEDIENTE in b
    assert not _bloques(_html(montar, monkeypatch, bot=False, correo=False, ruta="/como-ver-un-expediente"))
    assert not _bloques(_html(montar, monkeypatch, correo=True, ruta="/sobre-expe"))


def test_el_formulario_de_correo_se_abre_cuando_se_llega_con_el_ancla():
    """El enlace «Por correo» lleva `#formulario-correo`; con los dos medios `/edictos/alta` lo tiene cerrado tras su botón."""
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[1] / "web/static/medios.js").read_text()
    assert 'window.location.hash === "#formulario-correo"' in js

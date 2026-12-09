"""B926 (auditoría con una usuaria externa, chat de decisiones 26/11/2026 12:00): /edictos no dejaba buscar. «Terminé la
página y no pude buscar nada.» El botón para buscar va debajo de la definición y otra vez al final, con las mismas llaves
que abren `/edictos/alta`."""
import re

import politicas
import textos
from tests.test_web import montar  # noqa: F401  (fixture)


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


def test_con_telegram_el_boton_va_debajo_de_la_definicion_y_al_final(montar, monkeypatch):
    html = _html(montar, monkeypatch)
    bloques = _bloques(html)
    assert len(bloques) == 2
    url = textos.bot_telegram_url("edictos")
    for b in bloques:
        assert f'href="{url}"' in b and textos.EDICTOS_ALTA_BOTON_TELEGRAM in b
        assert "/edictos/alta" not in b, "sin correo prendido no se ofrece el correo"
    # el primero, enseguida de la definición; el segundo, después de la última sección y antes de las fuentes
    respuesta = html.index('class="respuesta"')
    primero = html.index('class="buscar-edictos"')
    assert respuesta < primero < html.index("<h2>")
    ultimo = html.rindex('class="buscar-edictos"')
    assert html.rindex("<h2>") < ultimo < html.index('class="fuentes-oficiales"')


def test_con_los_dos_medios_va_tambien_el_correo_y_abre_el_formulario(montar, monkeypatch):
    for b in _bloques(_html(montar, monkeypatch, correo=True)):
        assert textos.EDICTOS_ALTA_BOTON_TELEGRAM in b
        assert 'href="/edictos/alta#formulario-correo"' in b and textos.ALTA_OPCION_CORREO in b


def test_solo_con_correo_el_boton_dice_que_busca(montar, monkeypatch):
    bloques = _bloques(_html(montar, monkeypatch, bot=False, correo=True))
    assert len(bloques) == 2
    for b in bloques:
        assert "t.me" not in b and textos.EDICTOS_ALTA_BOTON_TELEGRAM not in b
        assert 'href="/edictos/alta#formulario-correo"' in b and textos.PORTADA_PUERTA_EDICTOS in b


def test_sin_edictos_o_sin_medios_no_hay_boton_que_lleve_a_una_pagina_que_redirige(montar, monkeypatch):
    assert not _bloques(_html(montar, monkeypatch, edictos=False, bot=True, correo=True))
    assert not _bloques(_html(montar, monkeypatch, edictos=True, bot=False, correo=False))


def test_las_otras_paginas_publicas_no_llevan_el_boton(montar, monkeypatch):
    for ruta in ("/sobre-expe", "/como-ver-un-expediente"):
        assert 'class="buscar-edictos"' not in _html(montar, monkeypatch, correo=True, ruta=ruta), ruta


def test_el_formulario_de_correo_se_abre_cuando_se_llega_con_el_ancla():
    """El enlace «Por correo» lleva `#formulario-correo`; con los dos medios `/edictos/alta` lo tiene cerrado tras su botón."""
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[1] / "web/static/medios.js").read_text()
    assert 'window.location.hash === "#formulario-correo"' in js

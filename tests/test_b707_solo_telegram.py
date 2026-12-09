"""B707 (bandeja 17/11/2026 13:35): con el bot público prendido y el alta por web apagada (como estuvo producción hasta
B698, y como queda si se apaga el correo) la web ofrece Telegram y en ninguna puerta ofrece el correo para anotarse."""
import re

import pytest

import politicas
from tests import dobles
from web import app as mod_app


@pytest.fixture
def cliente(textos_apagados, monkeypatch):
    monkeypatch.setattr(politicas, "BOT_PUBLICO", politicas._bot_publico({}))
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: dobles.ConexionFalsa())
    app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(), transporte=None,
                            remitente="a@ej.uy", base_url="https://ej.uy")
    app.config["TESTING"] = True
    return app.test_client()


def _visible(html):
    return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style|head).*?</\1>", "", html)).split())


@pytest.mark.parametrize("ruta", ["/", "/alta", "/edictos/alta", "/faqs"])
def test_ninguna_puerta_ofrece_el_correo_y_las_de_alta_ofrecen_telegram(cliente, ruta):
    r = cliente.get(ruta)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert not re.search(r"<input[^>]*type=\"email\"", html), "ningún campo de correo"
    for frase in re.findall(r"[^.?]*\bcorreo\b[^.?]*", _visible(html)):
        assert "preparación" in frase, frase
    if ruta in ("/alta", "/edictos/alta"):
        # «Por Telegram» en /alta; «Empezar por Telegram» en /edictos/alta desde B906
        assert "por telegram" in _visible(html).lower()
    if ruta == "/":
        assert 'href="/alta"' in html

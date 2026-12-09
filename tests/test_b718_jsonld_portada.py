"""El JSON-LD de la portada: el sitio se llama «expe», y `sameAs` sale de las mismas constantes
que los botones, sin perfiles que no existan (bandeja 21/11/2026 11:26, informe de Bing)."""
import json

import politicas
import textos
from web import app as mod_app


def _grafo(monkeypatch, codigo, bot):
    monkeypatch.setattr(politicas, "CODIGO_URL", codigo)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    datos = json.loads(str(mod_app.sitio_jsonld("https://ejemplo.uy")))
    return {n["@type"]: n for n in datos["@graph"]}


def test_el_sitio_se_llama_expe_y_el_dominio_es_el_otro_nombre(monkeypatch):
    g = _grafo(monkeypatch, None, False)
    assert g["WebSite"]["name"] == "expe" == textos.NOMBRE
    assert g["WebSite"]["alternateName"] == "expe.com.uy"


def test_same_as_lleva_el_repositorio_y_el_bot_de_sus_constantes(monkeypatch):
    g = _grafo(monkeypatch, "https://github.com/expe-uy", True)
    assert g["Organization"]["sameAs"] == ["https://github.com/expe-uy", textos.BOT_TELEGRAM_URL]
    assert textos.BOT_TELEGRAM_URL.startswith("https://t.me/")


def test_sin_bot_anunciado_ni_codigo_publicado_no_hay_same_as(monkeypatch):
    assert "sameAs" not in _grafo(monkeypatch, None, False)["Organization"]
    assert _grafo(monkeypatch, None, True)["Organization"]["sameAs"] == [textos.BOT_TELEGRAM_URL]

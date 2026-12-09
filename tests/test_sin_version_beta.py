"""B653 (el responsable, 11/11/2026 19:10: «que de paso saque de todos lados.. el tema de versión beta»): NADA de lo que ve la persona dice «beta».

Se recorre el HTML que sirve la web (portada, barra, preguntas, sobre expe, contacto, privacidad, el alta, el manifiesto de la app instalable), todos los textos de
`textos.py` (de donde salen el bot y las páginas) y los 20 correos HTML y de texto. Los nombres internos, las variables, los tests y los documentos del taller no cuentan:
es solo lo que lee la persona."""
import json
import re
import sys
from pathlib import Path

import pytest

import politicas
import textos
from tests.test_alta import montar  # noqa: F401  (fixture)

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))
import galeria  # noqa: E402

BETA = re.compile(r"beta", re.I)


@pytest.mark.parametrize("bot_publico", [True, False])
def test_ninguna_pagina_publica_ni_el_manifiesto_dicen_beta(montar, monkeypatch, bot_publico):
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot_publico)
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    cliente, *_ = montar()
    vistas = 0
    for ruta in ("/", "/faqs", "/sobre-expe", "/contacto", "/privacidad", "/alta", "/manifest.json"):
        r = cliente.get(ruta)
        if r.status_code != 200:
            continue
        cuerpo = r.get_data(as_text=True)
        if ruta == "/manifest.json":
            cuerpo = json.dumps(json.loads(cuerpo), ensure_ascii=False)
        else:   # lo que se lee: sin comentarios ni etiquetas
            cuerpo = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", cuerpo, flags=re.S)
            cuerpo = re.sub(r"<[^>]+>", " ", cuerpo)
        vistas += 1
        assert not BETA.search(cuerpo), f"{ruta} dice «beta»"
    assert vistas >= 5, "el test tiene que mirar páginas"


def test_ningun_texto_de_textos_py_dice_beta():
    for nombre in dir(textos):
        valor = getattr(textos, nombre)
        cadenas = [valor] if isinstance(valor, str) else [x for t in (valor if isinstance(valor, (tuple, list)) else ()) for x in (t if isinstance(t, (tuple, list)) else (t,)) if isinstance(x, str)]
        for c in cadenas:
            assert not BETA.search(c), f"textos.{nombre} dice «beta»"


def test_ninguno_de_los_correos_dice_beta():
    vistos = 0
    for _, _, msg, _ in galeria.correos():
        if msg is None:
            continue
        vistos += 1
        assert not BETA.search(galeria._html_de(msg)), msg["Subject"]
        assert not BETA.search(msg.get_body(preferencelist=("plain",)).get_content()), msg["Subject"]
    assert vistos >= 20

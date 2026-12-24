"""B950 (reabre B704): las preguntas frecuentes son una sola página web (`/faqs`; el bot no las repite, enlaza ahí), y
las lee quien usa expe por Telegram. Una respuesta que dice «en el chat escribís MENOS» no le dice a quien la lee en la
web de qué chat se habla. Cada comando y cada palabra que se escribe en el bot va en una oración que nombra Telegram, y
con el bot sin anunciar no se publica ninguna (no hay dónde escribirlas).

Se mira sobre el HTML que llega al navegador y sobre las dos versiones de la constante, con y sin edictos."""
import re
from html.parser import HTMLParser

import pytest

import textos
from tests.test_web import fila, montar  # noqa: F401  (fixture)

# Lo que se escribe en el bot: un comando (sin confundirlo con el pedazo de una dirección web) o las palabras sueltas.
_SE_ESCRIBE_EN_EL_BOT = re.compile(r"(?<![\w./])/[a-z_]+\b|\bMENOS\b|\bMAS\b")


def _oraciones(texto):
    return re.split(r"(?<=[.:;])\s+", " ".join(texto.split()))


def _sin_canal(pares):
    """Las oraciones que dicen algo que se escribe en el bot, o hablan del chat, sin nombrar Telegram."""
    return [(p, o) for p, r in pares for o in _oraciones(r)
            if (_SE_ESCRIBE_EN_EL_BOT.search(o) or "chat" in o) and "Telegram" not in o]


def test_cada_comando_dice_que_es_en_telegram():
    for nombre, pares in (("con edictos", textos.FAQ_CON_EDICTOS), ("sin edictos", textos.FAQ_SIN_EDICTOS),
                          ("publicada", textos.FAQ)):
        assert not _sin_canal(pares), f"{nombre}: {_sin_canal(pares)}"


class _Texto(HTMLParser):
    """El texto que se ve de los `<details class="faq">`, todo junto."""

    def __init__(self):
        super().__init__()
        self.texto, self._hondo = [], 0

    def handle_starttag(self, tag, attrs):
        if tag == "details" and (self._hondo or "faq" in (dict(attrs).get("class") or "").split()):
            self._hondo += 1

    def handle_endtag(self, tag):
        if self._hondo and tag == "details":
            self._hondo -= 1
            self.texto.append("\n")

    def handle_data(self, data):
        if self._hondo:
            self.texto.append(data)

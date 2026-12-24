"""B948 (reabre B97): la pregunta «¿alguien se entera de que sigo un expediente?» está en las preguntas frecuentes,
con lo que hace expe hoy (no avisa a nadie, consulta el sistema y no la persona) y sin afirmar nada de lo que el
juzgado registra. Se mira sobre el HTML que llega al navegador en `/faqs` y en la de vuelta con token, y sobre la
constante que lee el bot."""
import re
from html.parser import HTMLParser

import textos
from tests.test_web import fila, montar  # noqa: F401  (fixture)

PREGUNTA = "¿La otra parte, los abogados o el juzgado se enteran de que estoy siguiendo el expediente?"


class _Details(HTMLParser):
    """El texto que se ve de cada `<details class="faq">`, por su `id`."""

    def __init__(self):
        super().__init__()
        self.por_id, self._id, self._hondo = {}, None, 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._id is not None:
            self._hondo += tag == "details"
        elif tag == "details" and "faq" in (attrs.get("class") or "").split():
            self._id, self._hondo = attrs.get("id"), 1
            self.por_id[self._id] = ""

    def handle_endtag(self, tag):
        if self._id is not None and tag == "details":
            self._hondo -= 1
            if not self._hondo:
                self._id = None

    def handle_data(self, data):
        if self._id is not None:
            self.por_id[self._id] += data


def _visible(html):
    p = _Details()
    p.feed(html)
    texto = p.por_id.get(textos.ancla_faq(PREGUNTA))
    assert texto is not None, "la pregunta no está en la página"
    return re.sub(r"\s+", " ", texto)

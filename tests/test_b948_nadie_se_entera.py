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


def test_la_pregunta_se_ve_en_las_preguntas_frecuentes_con_lo_que_hace_expe(montar):
    cliente, _ = montar(fila())
    for ruta in ("/faqs", "/v/tok/faqs"):
        r = cliente.get(ruta)
        assert r.status_code == 200, ruta
        t = _visible(r.get_data(as_text=True))
        assert PREGUNTA in t, ruta
        # Lo que hace expe: no le avisa a nadie, y la consulta la hace el sistema y no la persona.
        assert "No, nadie se entera." in t, ruta
        assert "reciben ningún aviso de que usás expe" in t, ruta
        assert "las consultas las hace nuestro sistema, no vos" in t, ruta


def test_la_respuesta_no_afirma_nada_de_lo_que_registra_el_juzgado():
    """Lo que el juzgado o el Poder Judicial guardan de cada consulta no lo sabemos: la respuesta habla de avisos de
    expe, no de registros del juzgado."""
    r = re.sub(r"\s+", " ", dict(textos.FAQ)[PREGUNTA]).lower()
    for afirmacion in ("registr", "no queda", "no guarda", "anónim", "anonim", "ley ", "derecho", "notific"):
        assert afirmacion not in r, afirmacion


def test_la_pregunta_esta_en_la_lista_que_leen_la_pagina_y_el_bot():
    """La página y el bot salen de `textos.FAQ`, con o sin edictos activos."""
    assert PREGUNTA in dict(textos.FAQ)
    assert PREGUNTA in dict(textos._CON_EDICTOS_PLANA)

"""B949 (reabre B221): la pregunta «¿cómo cuidan mis datos?» está en las preguntas frecuentes, en «Tus datos», con
lo que se guarda en pocas oraciones y el enlace a /privacidad. Desde B397 se titula «¿Hay personas leyendo mi
expediente o guardando mis datos?» (la vieja lleva ahí por `ANCLAS_ANTERIORES`). Se mira sobre el HTML que llega al
navegador en `/faqs` y en la de vuelta con token, y sobre la constante que lee el bot."""
import re
from html.parser import HTMLParser

import textos
from tests.test_web import fila, montar  # noqa: F401  (fixture)

PREGUNTA = "¿Hay personas leyendo mi expediente o guardando mis datos?"


class _Details(HTMLParser):
    """El texto que se ve y los enlaces de cada `<details class="faq">`, por su `id`."""

    def __init__(self):
        super().__init__()
        self.texto, self.enlaces, self._id, self._hondo = {}, {}, None, 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._id is not None:
            self._hondo += tag == "details"
            if tag == "a":
                self.enlaces[self._id].append(attrs.get("href") or "")
        elif tag == "details" and "faq" in (attrs.get("class") or "").split():
            self._id, self._hondo = attrs.get("id"), 1
            self.texto[self._id], self.enlaces[self._id] = "", []

    def handle_endtag(self, tag):
        if self._id is not None and tag == "details":
            self._hondo -= 1
            if not self._hondo:
                self._id = None

    def handle_data(self, data):
        if self._id is not None:
            self.texto[self._id] += data


def test_la_pregunta_se_ve_con_lo_que_se_guarda_y_el_enlace_a_privacidad(montar):
    cliente, _ = montar(fila())
    ancla = textos.ancla_faq(PREGUNTA)
    for ruta in ("/faqs", "/v/tok/faqs"):
        r = cliente.get(ruta)
        assert r.status_code == 200, ruta
        p = _Details()
        p.feed(r.get_data(as_text=True))
        assert ancla in p.texto, f"{ruta}: la pregunta no está en la página"
        t = re.sub(r"\s+", " ", p.texto[ancla])
        assert PREGUNTA in t, ruta
        assert "No hay nadie leyendo tu caso" in t, ruta
        assert "Guardamos lo mínimo para avisarte" in t, ruta
        assert "página de privacidad" in t, ruta
        assert any(re.search(r"/privacidad/?$", h) for h in p.enlaces[ancla]), \
            f"{ruta}: sin enlace a /privacidad: {p.enlaces[ancla]}"


def test_la_pregunta_esta_en_tus_datos_y_la_vieja_lleva_a_ella():
    """Está en el grupo «Tus datos» de la lista que leen la página y el bot, con o sin edictos, y el título viejo
    resuelve en ella."""
    assert ("Tus datos", PREGUNTA) in {(g, p) for g, p, _ in textos._FAQ}
    assert PREGUNTA in dict(textos.FAQ)
    assert PREGUNTA in dict(textos._CON_EDICTOS_PLANA)
    assert textos.titulo_de_hoy("¿Cómo cuidan mis datos?") == PREGUNTA

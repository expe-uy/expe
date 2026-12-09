"""B947 (reabre B195): un término del glosario dentro del texto de un decreto se ve como enlace o como palabra, nunca como
marcado. Con el decreto 9002/2099 del banco («Agréguese el escrito presentado y téngase presente.»), que tiene
términos del glosario, se arma la página de la resolución y la del expediente, y se mira lo que se ve: el texto de la resolución sin
etiquetas, sin URL, sin ancla y sin sintaxis de enlace; y cada término, un `<a>` nuestro a una definición que está en
la misma página."""
import datetime
import re
from html.parser import HTMLParser

import pytest

import escenarios_pj
import pj_inventado
from tests.test_web import DECRETOS, fila, montar, mov  # noqa: F401  (fixtures)

DECRETO_BANCO = pj_inventado.llenar(escenarios_pj.ESCENARIOS["movimiento_nuevo"]["decretos"]["9002/2099"],
                                    datetime.datetime(2099, 3, 3, 10, 0))
MARCADO = ("<", ">", "href", "http", "#def-", "](", "[", "&lt;", "&gt;", "&amp;", "&quot;")


class _Resoluciones(HTMLParser):
    """El texto que se ve y los enlaces de cada `<div class="resolucion">`."""

    def __init__(self):
        super().__init__()
        self.bloques, self._hondo = [], 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self._hondo:
            self._hondo += tag == "div"
            if tag == "a":
                self.bloques[-1]["enlaces"].append(attrs)
        elif tag == "div" and "resolucion" in (attrs.get("class") or "").split():
            self._hondo = 1
            self.bloques.append({"texto": "", "enlaces": []})

    def handle_endtag(self, tag):
        if self._hondo and tag == "div":
            self._hondo -= 1

    def handle_data(self, data):
        if self._hondo:
            self.bloques[-1]["texto"] += data


def _resoluciones(html):
    p = _Resoluciones()
    p.feed(html)
    return p.bloques


def test_el_decreto_del_banco_tiene_terminos_del_glosario():
    """Si el escenario deja de tener términos, el resto no prueba nada."""
    assert "Agréguese" in DECRETO_BANCO and "téngase presente" in DECRETO_BANCO


@pytest.mark.parametrize("ruta", ["/v/tok/decreto/3031/2026", "/v/tok"])
def test_el_termino_se_ve_como_enlace_y_nunca_como_marcado(montar, ruta):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=DECRETO_BANCO)
    html = cliente.get(ruta).get_data(as_text=True)
    bloques = _resoluciones(html)
    assert bloques, "la página no trae la resolución: el test no prueba nada"
    texto = " ".join(bloques[0]["texto"].split())
    # Lo que se ve es el decreto, palabra por palabra.
    assert texto == " ".join(DECRETO_BANCO.split()), texto
    for marca in MARCADO:
        assert marca not in texto, f"se ve marcado en el decreto: {marca!r} en {texto!r}"
    enlaces = bloques[0]["enlaces"]
    # «téngase presente» es enlace; «Agréguese», de una palabra y con mayúscula, queda como palabra (la regla que
    # protege los apellidos, `glosario.py`).
    assert len(enlaces) == 1, enlaces
    assert "Agréguese" in texto
    for a in enlaces:
        assert a.get("class") == "termino"
        assert re.fullmatch(r"#def-[a-z0-9-]+", a["href"]), a
        assert f'id="{a["href"][1:]}"' in html, f"el enlace {a['href']} no lleva a una definición de la página"

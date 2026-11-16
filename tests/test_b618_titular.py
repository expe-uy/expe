"""B618 (5): el titular y los títulos de la portada no desbordan al 200 % de texto a 320 px: parten palabras largas y el titular baja hasta 2rem."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent
HTML = (RAIZ / "web" / "plantillas" / "portada.html").read_text(encoding="utf-8")


def _regla(selector):
    return re.search(rf"^{re.escape(selector)} \{{[^}}]*\}}", HTML, re.M).group(0)


def test_el_titular_parte_palabras_largas_y_baja_hasta_2rem():
    r = _regla(".px-titular")
    assert "overflow-wrap: anywhere" in r and "clamp(2rem, 6vw, 4.25rem)" in r


def test_los_titulos_de_seccion_parten_palabras_largas():
    assert "overflow-wrap: anywhere" in _regla(".px-h2")

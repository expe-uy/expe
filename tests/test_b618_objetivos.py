"""B618 (5): los enlaces chicos y los renglones de checkbox miden al menos 44 px de alto (2.75rem), en el CSS que sirve la base."""
import _base_css
import pathlib
import re

CSS = _base_css.leer((pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas" / "base.html"))


def _regla(selector):
    reglas = re.findall(r"(?m)^" + re.escape(selector) + r" *\{([^}]*)\}", CSS)
    assert reglas, selector
    return " ".join(reglas)


def test_cada_enlace_chico_tiene_44_px():
    for selector in (".mapa-chico", ".volver-arriba a, .volver-abajo a", ".audiencia label"):
        assert "min-height: 2.75rem" in _regla(selector), selector

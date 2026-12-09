"""B618 (3): la audiencia que convoca el decreto es lo que no se puede pasar por alto: va con el estilo `.limite` (el amarillo), no con el de nota gris, y su encabezado es un `h3`."""
import _base_css
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_la_audiencia_usa_limite_y_no_aviso_y_su_encabezado_es_h3():
    h = (RAIZ / "web" / "plantillas" / "_audiencia.html").read_text(encoding="utf-8")
    assert '<div class="limite audiencia" id=' in h and 'class="aviso' not in h
    assert '<h3 class="audiencia__titulo">' in h and "<h2" not in h


def test_el_encabezado_de_la_audiencia_tiene_tamano_de_titulo_de_tarjeta():
    css = _base_css.leer((RAIZ / "web" / "plantillas" / "base.html"))
    assert ".limite .audiencia__titulo { font-size: var(--t-base);" in css

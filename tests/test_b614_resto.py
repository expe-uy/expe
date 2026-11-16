"""B614 (04/11/2026, el resto): los tres caminos del final de la página del expediente van en un bloque alineado a la izquierda, la nota del abogado alinea su TEXTO con el borde del contenido, y el
recuadro de la cita ocupa el ancho de su tarjeta guardando la medida de lectura con el relleno. Es estructura: lo que se ve lo miran los volcados de `informes/b614/` y axe."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
BASE = (RAIZ / "web/plantillas/base.html").read_text(encoding="utf-8")
DETALLE = (RAIZ / "web/plantillas/detalle.html").read_text(encoding="utf-8")


def _regla(selector, css=BASE, contiene=""):
    for m in re.finditer(re.escape(selector) + r"\s*\{([^}]*)\}", css):
        if contiene in m.group(1):
            return m.group(1)
    raise AssertionError(selector)


def test_los_tres_caminos_van_en_un_solo_bloque():
    bloque = DETALLE[DETALLE.index('<div class="caminos">'):]
    bloque = bloque[:bloque.index('<div class="nota-abogado">')]
    for pieza in ("VER_EXPEDIENTE_COMPLETO", "VIGILAR_NOMBRE_ENLACE", "_boton_pj.html"):
        assert pieza in bloque, pieza


def test_el_bloque_de_caminos_va_a_la_izquierda_y_en_columna():
    regla = _regla(".caminos")
    assert "justify-items: start" in regla and "display: grid" in regla
    assert "justify-content: start" in _regla(".caminos .acciones")


def test_la_nota_del_abogado_alinea_su_texto_con_el_borde():
    assert ".nota-abogado { padding-inline: var(--e-2); margin-inline: calc(-1 * var(--e-2)); }" in BASE
    assert ".nota-abogado { padding-inline: var(--e-4); margin-inline: calc(-1 * var(--e-4)); }" in BASE


def test_la_cita_ocupa_su_tarjeta_y_guarda_la_medida_con_el_relleno():
    regla = _regla(".resolucion", contiene="pre-wrap")
    assert "max-width: none" in regla
    assert "padding-right: max(var(--e-6), calc(100% - var(--medida)))" in regla

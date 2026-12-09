"""B614 (04/11/2026, el resto): los tres caminos del final de la página del expediente van en un bloque alineado a la izquierda, la nota del abogado alinea su TEXTO con el borde del contenido, y el
recuadro de la cita ocupa el ancho de su tarjeta guardando la medida de lectura con el relleno. Es estructura: lo que se ve lo miran los volcados de `informes/b614/` y axe."""
import _base_css
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
BASE = _base_css.leer(RAIZ / "web/plantillas/base.html")
DETALLE = (RAIZ / "web/plantillas/detalle.html").read_text(encoding="utf-8")


def _regla(selector, css=BASE, contiene=""):
    for m in re.finditer(re.escape(selector) + r"\s*\{([^}]*)\}", css):
        if contiene in m.group(1):
            return m.group(1)
    raise AssertionError(selector)


def test_abajo_va_el_boton_el_glosario_y_la_nota_con_el_poder_judicial_en_ese_orden():
    """B975 (B973, E5): el bloque de los «caminos» de B614 se deshizo. Abajo van, en este orden y
    nada más, «Ver el expediente completo» como único botón, el glosario plegado y la nota del abogado, que lleva al
    final el enlace al Poder Judicial."""
    orden = [DETALLE.index(p) for p in ("VER_EXPEDIENTE_COMPLETO", '{% include "_glosario.html" %}',
                                        '<div class="nota-abogado">', "_boton_pj.html")]
    assert orden == sorted(orden), orden
    assert 'class="caminos"' not in DETALLE and ".caminos" not in BASE


def test_la_pagina_del_expediente_no_ofrece_vigilar_un_nombre():
    """Vigilar un nombre no tiene que ver con el expediente que se mira: se ofrece en la portada y el menú (B700)."""
    assert "VIGILAR_NOMBRE_ENLACE" not in DETALLE and "/vigilar" not in DETALLE


def test_el_boton_va_a_la_izquierda():
    assert "justify-content: flex-start" in _regla("\n.acciones", contiene="flex-wrap")
    assert "class=\"acciones ver-completo\"" in DETALLE


def test_la_nota_del_abogado_alinea_su_texto_con_el_borde():
    """B614 le daba relleno y margen negativo para que el texto, adentro de su fondo, quedara alineado con el borde
    del contenido. Desde B975 la nota no tiene fondo: sin relleno ni margen a los lados, el texto queda alineado solo."""
    regla = _regla(".nota-abogado", contiene="border-top")
    assert "padding-inline" not in regla and "margin-inline" not in regla and "background" not in regla
    assert not re.search(r"\.nota-abogado\s*\{[^}]*(padding-inline|margin-inline)", BASE)


def test_la_cita_ocupa_su_tarjeta_y_guarda_la_medida_con_el_relleno():
    regla = _regla(".resolucion", contiene="pre-wrap")
    assert "max-width: none" in regla
    assert "padding-right: max(var(--e-6), calc(100% - var(--medida)))" in regla

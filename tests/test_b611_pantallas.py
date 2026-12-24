"""B611: las demás pantallas con el lenguaje de la portada nueva. Es aspecto: la barra con «Versión beta», el pie del responsable y los botones; los enlaces de
navegación NO van en las páginas que se abren desde un aviso del bot."""
import pathlib
import re

import pytest

import politicas
import textos
from tests.test_web import montar  # noqa: F401  (fixture)

PLANTILLAS = pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas"
DEL_BOT = ("detalle", "decretos", "un_decreto", "edicto")


def _css():
    return (PLANTILLAS.parent / "static" / "base.css").read_text(encoding="utf-8")


def _fuente(nombre):
    return (PLANTILLAS / f"{nombre}.html").read_text(encoding="utf-8")


def test_una_pagina_publica_lleva_la_barra_con_los_tres_enlaces_y_el_pie_sin_enlace(montar):
    """B620: la barra de la portada en todas las páginas, con «Preguntas frecuentes», «Sobre expe» y «Contacto»; «Versión beta» fuera del `<nav>`; el pie sin enlace a las preguntas."""
    cliente, *_ = montar()
    h = cliente.get("/faqs").get_data(as_text=True)
    barra = h[h.index('<header class="marca">'):h.index("</header>")]
    nav = barra[barra.index('<nav class="marca__nav"'):]
    assert re.findall(r'class="marca__enlace" href="([^"]+)"', nav) == ["/alta", "/faqs", "/sobre-expe", "/contacto"]   # B936: primero cómo empezar. B627: «Contacto» va al formulario. B1346: el orden que pidió el responsable
    assert "beta" not in barra.lower(), "B653 (el responsable, 11/11/2026): la barra ya no lleva «Versión beta»"
    assert "<footer" not in h, "el pie va solo en la portada"


def test_todas_las_paginas_llevan_la_barra_y_ninguna_la_vacia():
    """B620: las que se abren desde un aviso del bot llevan los mismos enlaces (esto reemplaza lo de B611 que las dejaba sin ellos)."""
    assert not [f.stem for f in PLANTILLAS.glob("*.html") if "barra_enlaces %}" in f.read_text(encoding="utf-8")], "ya no hay bloque que vacíe la barra"
    assert "_barra_enlaces.html" in _fuente("base") and "_barra_enlaces.html" in _fuente("portada")


def test_la_portada_lleva_su_pie_y_no_el_comun(montar):
    fuente = _fuente("portada")
    assert '{% block pie_sitio %}\n<footer class="px-pie">' in fuente and "{% block pie_generada %}" not in fuente
    cliente, *_ = montar()
    h = cliente.get("/").get_data(as_text=True)
    assert 'class="pie-sitio"' not in h and 'class="px-pie"' in h


def test_el_pie_comun_usa_la_direccion_de_faqs_de_la_pagina_y_no_queda_el_cierre_viejo():
    base = _fuente("base")
    assert "(faqs_href | trim) or '/faqs'" in base
    assert re.search(r'include "_faqs.html"', base) is None


def test_los_botones_son_de_8_px_y_no_pildora():
    """B653 REHECHA (el responsable, 11/11/2026): el botón único tiene esquinas de 8 px (maqueta aprobada); la píldora de B611 se fue."""
    base = _css()
    inicio = base.index("button, .boton {")
    assert "border-radius: var(--radio-chico)" in base[inicio:inicio + 700] and "--radio-chico: 0.5rem" in base
    assert "border-radius: var(--radio-pastilla)" not in base[inicio:inicio + 700]


def test_el_enlace_de_accion_no_desborda_con_el_texto_al_doble():
    """«Buscar un nombre en los edictos» tenía `white-space: nowrap` y a 320 px con el texto al 200 % sacaba la página del ancho (1.4.10)."""
    base = _css()
    regla = re.search(r"^\.accion \{([^}]*)\}", base, re.M).group(1)
    assert "nowrap" not in regla and "display: inline-block" in regla and "max-width: 100%" in regla


def test_la_linea_de_pagina_generada_va_dentro_del_pie_y_no_suelta_entre_el_cuerpo_y_el_pie():
    base = _fuente("base")
    pie = base[base.index('{% block pie_sitio %}'):]
    assert "{% block pie_generada %}{% endblock %}" in pie[:pie.index("</footer>")]
    assert "{% block pie_generada %}{% endblock %}" not in base[:base.index('{% block pie_sitio %}')]


def test_las_tarjetas_y_la_hoja_toman_la_forma_de_la_portada_en_escritorio():
    """B611 (01/11/2026, el responsable: «hacé lo visual»): tarjetas más redondeadas (`--radio` 1rem) y con más aire en escritorio. El `h1` NO crece:
    decisión escrita de B115 (en estas páginas es el alias que puso la persona y lo importante es la resolución)."""
    base = _fuente("base") + _css()
    assert re.search(r"--radio: 1rem;", base)
    assert ".ficha:not(.ficha--compacta), .dia { padding: var(--e-6); }" in base
    assert "no crece en escritorio" in base.lower()


@pytest.mark.parametrize("ruta", ["/", "/faqs"])
@pytest.mark.parametrize("edictos", [True, False])
def test_B1342_buscar_un_edicto_va_segundo_en_las_dos_barras_y_solo_con_su_puerta_abierta(montar, monkeypatch, ruta, edictos):
    """B1342. La común (`/faqs`) y la de la portada (`/`), con la misma llave que la puerta de la portada."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", edictos)
    cliente, *_ = montar()
    h = cliente.get(ruta).get_data(as_text=True)
    barra = h[h.index("<header"):h.index("</header>")]
    enlaces = re.findall(r'class="(?:marca|px-nav)__enlace" href="([^"]+)"', barra)
    assert enlaces == ["/alta"] + ["/edictos/alta"] * edictos + ["/faqs", "/sobre-expe", "/contacto"]
    if edictos:
        assert f'href="/edictos/alta">{textos.PORTADA_PUERTA_EDICTOS}</a>' in barra

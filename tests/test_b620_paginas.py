"""B619 y B620 (01/11/2026, el responsable): las preguntas frecuentes y las páginas públicas con el lenguaje de la portada. Los textos del responsable se escriben ACÁ, literales (14.3)."""
import _base_css
import pathlib
import re

from tests.test_web import montar  # noqa: F401  (fixture)

import textos

PLANTILLAS = pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas"
BASE = _base_css.leer((PLANTILLAS / "base.html"))


def _pagina(montar, ruta):
    cliente, *_ = montar()
    r = cliente.get(ruta)
    assert r.status_code == 200, ruta
    return r.get_data(as_text=True)


def test_abrir_todas_va_arriba_justo_despues_del_titulo_y_antes_de_la_primera_pregunta(montar):
    h = _pagina(montar, "/faqs")
    assert h.index('<p class="faq-todas">') > h.index("<h1>") and h.index('<p class="faq-todas">') < h.index('<details class="faq"')
    assert h.count('class="faq-todas"') == 1 and textos.FAQ_ABRIR_TODAS in h


def test_ninguna_pregunta_es_un_enlace_y_todas_son_desplegables(montar):
    h = _pagina(montar, "/faqs")
    resumenes = re.findall(r"<summary>(.*?)</summary>", h, re.S)
    assert len(resumenes) > 10 and not [r for r in resumenes if "<a " in r]
    assert h.count('<details class="faq"') == len(resumenes)


def test_ya_no_queda_mas_en_expe_en_ningun_lado(montar):
    for ruta in ("/faqs", "/como-ver-un-expediente", "/edictos", "/sobre-expe"):
        h = _pagina(montar, ruta)
        assert "Más en expe" not in h and "Estas páginas también te pueden servir" not in h, ruta


def test_las_paginas_publicas_estan_dentro_de_las_preguntas_donde_corresponden(montar):
    h = _pagina(montar, "/faqs")
    m = re.search(r'<details class="faq" id="[^"]*dondeencuentro[^"]*"|<details class="faq" id="(donde-encuentro-el-numero-de-expediente-iue)"', h)
    ancla = textos.ancla_faq("¿Dónde encuentro el número de expediente (IUE)?")
    bloque = h[h.index(f'<details class="faq" id="{ancla}"'):]
    bloque = bloque[:bloque.index("</details>")]
    assert f'{textos.FAQ_MAS_DETALLE_ROTULO} <a href="/como-ver-un-expediente">' in bloque
    assert h.count(textos.FAQ_MAS_DETALLE_ROTULO) >= 1 and "Más detalle en: <a" in h


def test_los_titulos_de_las_secciones_con_forma_de_pregunta_llevan_los_dos_signos(montar):
    esperados = {
        "/como-ver-un-expediente": ["¿Cómo saber el número de expediente?","¿Cómo lo consulto?", "¿Qué agrega expe?", "Lo que la consulta no hace"],
        "/edictos": ["¿Por qué importa?", "¿Dónde se publican?", "¿Cómo busca expe?", "El límite que nos pusimos"],
        "/sobre-expe": ["¿Por qué existe?", "¿De dónde salen los datos?", "¿Qué información guardamos?", "El código"],
    }
    for ruta, titulos in esperados.items():
        h = _pagina(montar, ruta)
        h2 = re.findall(r"<h2[^>]*>(.*?)</h2>", h)
        for t in titulos:
            assert t in h2, (ruta, t, h2)
        assert re.search(r"<h1>[^¿?]*</h1>", h), "el h1 no lleva signos (es el título para los buscadores)"


def test_fuentes_oficiales_tiene_su_aire_y_sus_enlaces_en_peso_regular(montar):
    h = _pagina(montar, "/edictos")
    assert '<h2 class="fuentes-oficiales">' in h and "enlaces-publicos--fuentes" in h
    assert "h2.fuentes-oficiales { margin-top: var(--e-12); }" in BASE
    assert ".enlaces-publicos--fuentes a { font-weight: var(--peso-cuerpo); }" in BASE


def test_contacto_cae_en_la_pregunta_de_contacto_de_las_faqs(montar):
    assert textos.ANCLA_CONTACTO == textos.ancla_faq(textos.PREGUNTA_CONTACTO)
    h = _pagina(montar, "/faqs")
    assert f'id="{textos.ANCLA_CONTACTO}"' in h and 'href="/contacto"' in h   # B627: la barra va al formulario; la pregunta sigue existiendo


def test_el_boton_solo_de_la_paginacion_queda_centrado_y_con_la_forma_de_los_de_la_portada():
    assert ".paginacion .acciones { margin-top: var(--e-2); justify-content: center; margin-inline: auto; }" in BASE
    # B653 REHECHA: la forma es la del botón único de toda la web (42 px desde B765, 16 px de relleno, 8 px de esquinas), que ya no necesita reglas propias de `.boton-accion`
    assert ".boton-accion { padding: 0 1.15rem; }" not in BASE and "min-height: 3.25rem" not in BASE


def test_la_pagina_del_edicto_servida_no_tiene_enlace_a_las_faqs_en_el_pie(montar, monkeypatch):
    """B620 suma (punto 12 del informe de calidad): con `or '/faqs'` TODAS las páginas llevaban el enlace al pie, también `edicto.html`, que no define `faqs_href`. Test sobre el HTML renderizado."""
    from tests.test_web import IUE_EDICTO, _con_iues
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=[])
    h = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    pie = h[h.find("<footer"):] if "<footer" in h else ""
    assert "faqs" not in pie and "Preguntas frecuentes" not in pie
    barra = h[h.index('<header class="marca">'):h.index("</header>")]
    assert 'href="/faqs"' in barra, "el enlace sigue en la barra"
    assert "Sin dirección no sale nada" not in BASE and "sigue al final de cada página" not in BASE, "los comentarios de base.html dicen lo que hace el código"


def test_las_demas_paginas_servidas_tampoco_llevan_el_enlace_al_pie(montar):
    for ruta in ("/faqs", "/sobre-expe", "/", "/edictos", "/como-ver-un-expediente"):
        h = _pagina(montar, ruta)
        assert "faqs" not in (h[h.rindex("<footer"):] if "<footer" in h else ""), ruta

"""B595 parte 1 (31/10/2026, auditoría estética del 30/10): lo que estaba ROTO, sin cambiar ningún texto existente. Datos inventados (R5)."""
import pathlib
import re

import pytest

import textos
from web import app as mod_app

BASE = (pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas" / "base.html").read_text(encoding="utf-8")


@pytest.fixture
def app():
    a = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(), transporte=None, remitente="avisos@ej.uy", base_url="https://ej.uy")
    a.config["TESTING"] = True
    return a


def test_el_404_y_el_405_son_paginas_de_expe_y_no_las_de_flask(app):
    c = app.test_client()
    for r in (c.get("/esta-ruta-no-existe"), c.get("/edictos/alta/buscar")):
        h = r.get_data(as_text=True)
        assert r.status_code in (404, 405)
        assert 'lang="es"' in h and "Not Found" not in h and "Method Not Allowed" not in h, "ni en inglés ni la de la librería"
        assert textos.LINK_INVALIDO_TITULO in h and "Volver al inicio" in h and 'class="marca"' in h, "con la marca, el título de siempre y una salida"
        assert "esta-ruta-no-existe" not in h, "la dirección que falló no se repite"


def test_el_500_es_una_pagina_de_expe_con_su_titulo(app):
    app.config["TESTING"] = False
    app.config["PROPAGATE_EXCEPTIONS"] = False

    @app.get("/__rompe")
    def rompe():
        raise RuntimeError("detalle interno que no debe verse")

    r = app.test_client().get("/__rompe")
    h = r.get_data(as_text=True)
    assert r.status_code == 500 and textos.ERROR_500_TITULO in h and textos.ERROR_500 in h and "Volver al inicio" in h
    assert "detalle interno" not in h and "Internal Server Error" not in h


def _fin_del_css():
    return BASE[:BASE.index("</style>")]


def test_el_borde_de_error_se_aplica_porque_su_regla_viene_despues_de_las_generales():
    css = _fin_del_css()
    regla = 'input[type][aria-invalid="true"], input[type][aria-invalid="true"]:focus { border: 2px solid var(--realce-barra); }'
    assert regla in css
    campos = [m.start() for m in re.finditer(r"\binput(?:\[type[^\]]*\])?\s*[,{:]|\binput,", css)]
    assert css.index(regla) > max(campos), "tiene que ir DESPUÉS de las reglas generales de los campos, que hoy le ganaban por orden"


def test_el_texto_del_error_sale_en_el_color_del_cuerpo_y_no_en_gris_ni_negrita():
    css = _fin_del_css()
    assert ".error-campo.destacado p { color: var(--texto); font-size: var(--t-sm); font-weight: var(--peso-cuerpo); }" in css
    assert css.index(".error-campo.destacado p {") > css.index(".destacado p:last-child")


def test_el_boton_de_la_espera_se_ve_apagado_aun_con_aria_disabled():
    assert 'button:disabled, button[aria-disabled="true"] { opacity: .55; cursor: progress; }' in _fin_del_css()


def test_los_botones_de_acciones_llenan_su_celda_y_el_boton_solo_en_su_parrafo_se_centra_en_la_hoja():
    css = _fin_del_css()
    # B653 REHECHA: los botones de un grupo van uno al lado del otro (fila que corta línea), a la izquierda, y NUNCA llenan la celda ni van uno por línea a todo el ancho
    grupo = re.search(r"\n\.acciones \{([^}]*)\}", css).group(1)
    assert "display: flex" in grupo and "flex-wrap: wrap" in grupo and "align-items: center" in grupo and "flex-direction: column" not in grupo
    assert "justify-self: stretch" not in css and "min-width: 100%" not in css
    assert "main p:has(> .boton-accion:only-child) { max-width: none; }" in css


def test_B614_las_preguntas_frecuentes_se_leen_en_el_color_del_cuerpo_y_no_en_gris():
    """B595 parte 2, G2: `--texto-2` es para metadatos; lo que la persona viene a leer, las preguntas y las respuestas de /faqs, va en
    `--texto`. La regla general de `details p` las dejaba en gris, y tiene que venir DESPUÉS de ella para ganar."""
    css = _fin_del_css()
    assert "details.faq > summary { color: var(--texto); }" in css
    assert "details.faq p, details.faq li { color: var(--texto); font-size: var(--t-base); }" in css
    assert css.index("details.faq p, details.faq li {") > css.index("details p { font-size: var(--t-sm); color: var(--texto-2); }")


def test_B614_los_controles_de_la_audiencia_llevan_la_base_del_sitio_y_no_la_del_navegador():
    """B595 parte 2, G3: sin marco `groove` en el `fieldset`, casilla de 20 px en el acento, rótulo en el color del cuerpo, y UN solo botón
    lleno en la audiencia («Agregar a mi calendario»; «Recordármela» es secundario, regla de B517)."""
    css = _fin_del_css()
    assert "fieldset { border: 0; padding: 0; margin: 0; min-inline-size: 0; }" in css
    assert 'input[type="checkbox"] { width: 1.25rem; height: 1.25rem; margin: 0; flex: none; accent-color: var(--acento); }' in css
    assert ".audiencia form > button { margin-top: var(--e-3); }" in css
    audiencia = (pathlib.Path(__file__).resolve().parents[1] / "web/plantillas/_audiencia.html").read_text(encoding="utf-8")
    assert 'class="boton-accion secundario"' in audiencia and 'type="submit" class="boton-accion">' not in audiencia


def test_B614_las_tarjetas_del_alta_son_parejas_y_no_dejan_relleno_de_mas():
    """B595 parte 2: la tarjeta del número toma el ancho de la de arriba y su mismo relleno lateral, el título de adentro no lleva el margen de
    más arriba, hay aire entre el h1 y la primera tarjeta, y el último elemento de cada tarjeta no deja su margen abajo."""
    css = _fin_del_css()
    for regla in ("main p.ficha { max-width: none; }", ".ficha--compacta { padding: var(--e-3) var(--aire); }",
                  "h1 + .ficha { margin-top: var(--e-4); }", ".medios .ficha > h2:first-child { margin-top: 0; }",
                  ".ficha > :last-child, .estado > :last-child, .dia > :last-child { margin-bottom: 0; }"):
        assert regla in css, regla
    assert css.index(".ficha > :last-child") > css.index(".ficha__juzgado {"), "tiene que ir después del margen que anula"


def test_B614_el_resultado_de_edictos_lleva_la_respuesta_en_su_tarjeta_y_el_paso_siguiente_un_escalon_mas_abajo():
    """B595 parte 2: «Buscamos» y la RESPUESTA (el `h2` que recibe el foco) dentro de una `.ficha`, y el `h2` del paso siguiente, que ya no es del
    mismo tamaño que la respuesta, justo después de ella. Antes eran dos `h2` iguales seguidos."""
    plantilla = (pathlib.Path(__file__).resolve().parents[1] / "web/plantillas/alta_edictos_resultado.html").read_text(encoding="utf-8")
    # B653 (el responsable, 10/11/2026 23:04): el resultado ya NO va en una tarjeta ni en un recuadro: es texto de cuerpo, y el paso siguiente (el subtítulo de 22 px) va después de él.
    assert '<section class="resultado-busqueda">' in plantilla and '<section class="ficha resultado-busqueda">' not in plantilla
    assert plantilla.index('<section class="resultado-busqueda">') < plantilla.index("data-foco") < plantilla.index("</section>")
    assert plantilla.index("</section>") < plantilla.index("EDICTOS_RP_AVISAME_TITULO_CON"), "el paso siguiente va FUERA del resultado"


def test_B614_la_fecha_de_la_publicacion_del_edicto_va_en_peso_medio():
    """B595 parte 2: la fecha es el dato de la línea «Lo encontramos en una publicación…», y no se distinguía de las otras frases de la tarjeta."""
    macro = (pathlib.Path(__file__).resolve().parents[1] / "web/plantillas/_edicto_fechas.html").read_text(encoding="utf-8")
    assert macro.count('"<strong>" ~ (dias[0] | fecha_corta) ~ "</strong>"') == 2, "la fecha de la publicación única y la primera del rango"
    assert '"<strong>" ~ (dias[-1] | fecha_corta) ~ "</strong>"' in macro
    assert ".fecha-dia strong { font-weight: var(--peso-medio); }" in _fin_del_css()


def test_B596_las_reglas_de_estetica_de_gravedad_baja_estan_y_el_hover_solo_va_con_puntero():
    """B596: interlineado de las preguntas, el dorado que no queda pegado en el teléfono, la espera alineada, la flecha de «Correo» abierta y la hoja de escritorio con aire arriba."""
    css = _fin_del_css()
    assert "--alto-pregunta: 1.35;" in css and re.search(r"\.faq h3 \{[^}]*line-height: var\(--alto-pregunta\);", css, re.S)
    assert "@media (hover: hover) { details.faq > summary:hover h3 { color: var(--acento); } }" in css
    assert not re.search(r"^details\.faq > summary:hover h3", css, re.M), "el :hover solo adentro de (hover: hover): en un teléfono persiste y la pregunta parece un enlace"
    assert ".cargando:not([hidden]) { display: flex; align-items: baseline; }" in css and ".cargando .puntos { flex: none; }" in css
    # B653: la flecha de «Correo» se fue (la tarjeta elige, no despliega), y con ella su regla
    assert ".medio-correo[open]" not in css
    hoja = css[css.index("@media (min-width: 72rem) {"):][:700]
    assert "margin-block: var(--e-8)" in hoja and "body:not(.portada)" in hoja

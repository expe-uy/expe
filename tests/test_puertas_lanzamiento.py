"""LAS PUERTAS DEL LANZAMIENTO, UNA DECISIÓN POR PANTALLA (B481, bandeja `2e48f15`, aprobada por el responsable el 24/10/2026).

Qué se afirma, con las dos llaves del lanzamiento (`ALTA_WEB_ACTIVA` = correo, `BOT_PUBLICO` = Telegram):
  - la portada ofrece las dos puertas, sin el botón del bot ni la línea de instalar;
  - `/alta` y `/edictos/alta` preguntan por dónde recibir el aviso solo si hay DOS medios; con uno, no preguntan;
  - el bot arranca según la puerta (`start=expediente` pide el número, `start=edictos` hace lo de `/edictos`);
  - la confirmación de un alta por correo lleva la línea de instalar.
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""

import _base_css
import re

import pytest

import politicas
import textos
from tests.test_alta import montar, pendiente, pendiente_edictos, RepoFalso  # noqa: F401  (fixture)

PREGUNTA = "¿Por dónde querés recibir los avisos?"


def _llaves(monkeypatch, correo, telegram, edictos=True):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", correo)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", telegram)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", edictos)


# B490 (bandeja 25/10/2026 05:46) Y B653 (el responsable, 10/11/2026 23:02): TEXTOS LITERALES DEL RESPONSABLE. Se escriben ACÁ y no se leen de `textos` (14.3).
# B906: la página de edictos se reescribe, y «el bot» y «la app» salen de lo que lee la persona.
PAGINAS = {
    "/alta": dict(start="expediente", titulo="Seguir un expediente",
                  linea="Te avisamos cada vez que se mueva el expediente en el Juzgado. ¿Por dónde querés que te avisemos?",
                  ayuda="Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y seguimos ahí.",   # B1121: sale al elegir
                  ayuda_telegram="Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y seguimos ahí.", boton_telegram="Por Telegram"),
    "/edictos/alta": dict(start="edictos", titulo="¿Hay un edicto con tu nombre?",
                          linea="Buscamos en los edictos del último año y te avisamos si tu nombre aparece en uno nuevo. ¿Por dónde querés que te avisemos?",
                          linea_sola="Buscamos en los edictos del último año y te avisamos si tu nombre aparece en uno nuevo.",
                          ayuda=("Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y te pedimos "
                                 "tu nombre como figura en la cédula."),   # B1125: sale al elegir, como en /alta
                          ayuda_telegram=("Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y te pedimos "
                                          "tu nombre como figura en la cédula."),
                          boton_telegram="Empezar por Telegram"),
}
QUE_ES_UN_EDICTO = ("Un edicto es un aviso que publica el juzgado cuando no puede encontrar a una persona para notificarla. "
                    "Si sale a tu nombre, te pueden dar por notificado aunque nunca lo hayas leído.")
SIN_TELEGRAM = "¿No tenés Telegram? Elegí correo."   # B653: se fue de las pantallas; el test lo sostiene
SE_FUERON = (PREGUNTA, "expe te avisa cuando hay novedades", "Lo seguís una vez",
             "Si no tenés Telegram, instalalo", "Cuando a una persona no la encuentran", "Enterate cuando se mueva",
             "Buscá un nombre en los edictos")


def _cuerpo(html):
    return html[html.index("<main"):html.index("</main>")]


@pytest.mark.parametrize("ruta", list(PAGINAS))
def test_con_los_dos_medios_la_pagina_dice_los_textos_exactos_y_los_que_se_fueron_ya_no_estan(montar, monkeypatch, ruta):
    d = PAGINAS[ruta]
    _llaves(monkeypatch, True, True)
    cliente, *_ = montar()
    html = cliente.get(ruta).get_data(as_text=True)
    cuerpo = _cuerpo(html)
    assert f"<h1>{d['titulo']}</h1>" in cuerpo and f"<title>{d['titulo']}" in html.replace("\n", "")
    assert f'<p class="entrada">{d["linea"]}</p>' in cuerpo
    assert f'href="https://t.me/ExpeUYbot?start={d["start"]}"' in cuerpo, "el start es el nombre de la puerta"
    # B653 REHECHA: las dos opciones son DOS BOTONES (maqueta aprobada): «Por Telegram» (enlace, principal, con el avión) y «Por correo» (botón secundario, con el sobre que abre el formulario debajo)
    # B1121 y B1125: en las dos puertas es una elección entre dos, sin nada elegido
    for clase, panel, rotulo in (("medio-telegram medio-telegram-boton", "paso-telegram", "Por Telegram"),
                                 ("medio-correo-boton", "formulario-correo", "Por correo")):
        assert re.search(rf'<button type="button" class="boton secundario boton-accion {clase}" aria-controls="{panel}" aria-pressed="false">'
                         rf'<span class="elegido-marca" aria-hidden="true">✓</span><svg [^>]*aria-hidden="true"[^>]*>.*?</svg>{rotulo}</button>', cuerpo, re.S)
    assert f'<p class="ayuda">{d["ayuda"]}</p>' in cuerpo, "UNA sola línea de ayuda debajo de los dos botones"
    assert "tarjeta" not in cuerpo, "las tarjetas de elección se fueron"
    assert SIN_TELEGRAM not in cuerpo, "«¿No tenés Telegram? Elegí correo.» se fue (B653)"
    for fuera in SE_FUERON:
        assert fuera not in cuerpo, f"{fuera!r} se fue de la página"
    # el formulario vive en su contenedor, escondido hasta que se elige «Correo» (y a la vista sin JavaScript: `<noscript>`)
    detalle = re.search(r'<div id="formulario-correo" class="formulario-correo" hidden>(.*?)</div>\s*<script', cuerpo, re.S)
    assert detalle and "<form" in detalle.group(1)
    assert ".pantalla-paso .medios:not(.con-medios-js) .formulario-correo[hidden] { display: block; }" in _BASE, "sin JavaScript el formulario queda a la vista"
    assert "canal" not in cuerpo.lower(), "«canal» es vocabulario nuestro"


@pytest.mark.parametrize("ruta", list(PAGINAS))
def test_la_ayuda_va_en_una_linea_debajo_de_los_dos_botones(montar, monkeypatch, ruta):
    d = PAGINAS[ruta]
    _llaves(monkeypatch, True, True)
    cliente, *_ = montar()
    cuerpo = _cuerpo(cliente.get(ruta).get_data(as_text=True))
    assert cuerpo.index(d["linea"]) < cuerpo.index("boton-accion medio-telegram") < cuerpo.index("medio-correo-boton")
    assert cuerpo.index("medio-correo-boton") < cuerpo.index(f'<p class="ayuda">{d["ayuda"]}</p>') < cuerpo.index('id="formulario-correo"')
    assert cuerpo.count('<p class="ayuda">') >= 1 and cuerpo.count(d["ayuda"]) == 1


@pytest.mark.parametrize("ruta", list(PAGINAS))
def test_con_un_solo_medio_la_pagina_no_pregunta_y_va_directo_con_el_mismo_titulo_y_la_misma_linea(montar, monkeypatch, ruta):
    d = PAGINAS[ruta]
    cliente, *_ = montar()
    _llaves(monkeypatch, True, False)               # solo correo: el formulario, como siempre
    cuerpo = _cuerpo(cliente.get(ruta).get_data(as_text=True))
    assert f"<h1>{d['titulo']}</h1>" in cuerpo and d["linea"] in cuerpo
    assert "<form" in cuerpo and "medio-telegram" not in cuerpo.split("<form")[0] and SIN_TELEGRAM not in cuerpo
    _llaves(monkeypatch, False, True)               # solo Telegram: el bot, sin formulario
    cuerpo = _cuerpo(cliente.get(ruta).get_data(as_text=True))
    assert f"<h1>{d['titulo']}</h1>" in cuerpo and d["linea"] in cuerpo
    assert "<form" not in cuerpo and "medio-correo-boton" not in cuerpo and SIN_TELEGRAM not in cuerpo
    assert f'href="https://t.me/ExpeUYbot?start={d["start"]}"' in cuerpo and f'<p class="ayuda">{d["ayuda_telegram"]}</p>' in cuerpo
    assert re.search(rf'</svg>{d["boton_telegram"]}</a>', cuerpo), "el único botón dice lo que la página le pasa"
    assert "Por ahora, expe funciona por Telegram." not in cuerpo
    assert "el bot" not in cuerpo.lower() and "la app" not in cuerpo.lower(), "B906: palabras nuestras"


def test_B906_la_pagina_de_edictos_dice_que_es_un_edicto_antes_de_la_linea_y_el_titulo_pregunta(montar, monkeypatch):
    """B906 (sobre la captura de la página con solo Telegram): el título decía buscar y la
    bajada avisar, y no decía qué es un edicto ni por qué importa. El orden es el del texto aprobado."""
    d = PAGINAS["/edictos/alta"]
    _llaves(monkeypatch, False, True)
    cliente, *_ = montar()
    cuerpo = _cuerpo(cliente.get("/edictos/alta").get_data(as_text=True))
    orden = [f"<h1>{d['titulo']}</h1>", f'<p class="entrada">{QUE_ES_UN_EDICTO}</p>', d["linea"],
             f"{d['boton_telegram']}</a>", d["ayuda_telegram"]]
    posiciones = [cuerpo.index(x) for x in orden]
    assert posiciones == sorted(posiciones)
    # Con «resultado primero» y un solo medio, la línea no pregunta por dónde.
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)
    cuerpo = _cuerpo(cliente.get("/edictos/alta").get_data(as_text=True))
    assert f'<p class="entrada">{d["linea_sola"]}</p>' in cuerpo and QUE_ES_UN_EDICTO in cuerpo


def test_B906_doce_meses_se_dicen_el_ultimo_anio():
    """B906 («dijimos un año no?»): la ventana de doce meses se lee «del último año»; la de un
    mes (la prueba del flow) y las demás, como antes."""
    assert textos.de_la_ventana(12) == "del último año"
    assert textos.de_la_ventana(1) == "del último mes"
    assert textos.de_la_ventana(3) == "de los últimos tres meses"
    assert politicas.MESES_NOMBRE_PRODUCCION == 12


def test_un_formulario_que_vuelve_con_error_viene_abierto(montar, monkeypatch):
    _llaves(monkeypatch, True, True)
    cliente, *_ = montar()
    r = cliente.post("/alta", data={"email": "sin-arroba", "iue": "1-12345/2025"})
    assert r.status_code == 400
    html = r.get_data(as_text=True)
    assert 'aria-pressed="true"' in html and not re.search(r'<div id="formulario-correo" class="formulario-correo" hidden>', html), \
        "con un error, la persona tiene que ver el formulario y el motivo"


def test_las_llaves_apagadas_siguen_redirigiendo_a_la_portada(montar, monkeypatch):
    _llaves(monkeypatch, False, False)
    cliente, *_ = montar()
    assert cliente.get("/alta").status_code == 303 and cliente.get("/edictos/alta").status_code == 303


def test_el_correo_de_edictos_necesita_su_llave_aunque_el_bot_este_prendido(montar, monkeypatch):
    """La página de edictos se ofrece con cualquiera de los dos medios, pero el POST (el correo) sigue pidiendo
    `ALTA_WEB_ACTIVA`: sin ella no hay formulario que mande nada."""
    _llaves(monkeypatch, False, True)
    cliente, *_ = montar()
    assert cliente.post("/edictos/alta", data={"email": "a@b.uy"}).status_code == 404


@pytest.mark.parametrize("correo,telegram,por_ahora", [
    (True, True, "Te avisamos por Telegram o por correo electrónico."),
    (False, True, "Por ahora, expe funciona por Telegram."),
    (True, False, None),
])
def test_la_portada_ofrece_las_dos_puertas_sin_bot_ni_instalar(montar, monkeypatch, correo, telegram, por_ahora):
    _llaves(monkeypatch, correo, telegram)
    cliente, *_ = montar()
    html = cliente.get("/").get_data(as_text=True)
    cuerpo = html[html.index("<body"):]
    assert 'href="/alta"' in cuerpo and 'href="/edictos/alta"' in cuerpo
    assert "Seguir un expediente" in cuerpo and "Buscar un edicto" in cuerpo
    assert "Próximamente" not in cuerpo
    assert "t.me" not in cuerpo and "Abrir expe bot" not in cuerpo and "Si no tenés Telegram" not in cuerpo
    assert "Instalá expe en tu celular" not in cuerpo and "abrir=instalar" not in cuerpo
    # B603: la línea de «por ahora» va dentro de la bajada, y los botones arriba de «¿Por qué expe?»
    assert (por_ahora in cuerpo) if por_ahora else ("Por ahora, expe funciona" not in cuerpo)
    assert cuerpo.index("px-botones") < cuerpo.index('id="porque"'), "los botones arriba de la lista"


def test_la_confirmacion_de_un_alta_por_correo_lleva_la_linea_de_instalar(montar, monkeypatch):
    _llaves(monkeypatch, True, True)
    repo = RepoFalso(pendiente=pendiente_edictos())
    cliente, *_ = montar(repo=repo)
    r = cliente.post("/edictos/alta/verificar/tok", data={"confirmar": "1"})
    cuerpo = r.get_data(as_text=True)
    assert r.status_code == 200, r.status_code
    assert "Si querés tenerlo a mano, instalá expe en tu celular:" in cuerpo
    assert 'href="/faqs?abrir=instalar#android">Android</a>' in cuerpo
    assert 'href="/faqs?abrir=instalar#iphone">iPhone</a>' in cuerpo
    assert '<span aria-hidden="true">|</span>' in cuerpo


def test_la_plantilla_de_mensaje_con_instalar_lleva_la_linea_y_sin_instalar_no(montar):
    from flask import render_template
    cliente, *_ = montar()
    app = cliente.application
    with app.test_request_context("/"):
        con = render_template("mensaje.html", titulo="t", cuerpo="c", textos=textos, token=None, instalar=True)
        sin = render_template("mensaje.html", titulo="t", cuerpo="c", textos=textos, token=None, instalar=False)
    assert "Si querés tenerlo a mano, instalá expe en tu celular:" in con
    assert 'href="/faqs?abrir=instalar#android">Android</a>' in con and 'href="/faqs?abrir=instalar#iphone">iPhone</a>' in con
    assert '<span aria-hidden="true">|</span>' in con
    assert "instalá expe" not in sin


# B486 (bandeja 25/10/2026 04:00): lo que el chat decidió tras el recorrido de las puertas. Sin cambiar textos.
import pathlib  # noqa: E402

_BASE = _base_css.leer(pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas" / "base.html")


def test_los_dos_botones_van_al_lado_a_la_izquierda_con_12_px_y_una_sola_linea_de_ayuda():
    """B653 REHECHA: uno al lado del otro (y debajo uno del otro solo si no entran), a la izquierda y separados 12 px (0,75 rem); la ayuda, debajo."""
    grupo = re.search(r"\.pantalla-paso \.acciones-medios \{([^}]*)\}", _BASE).group(1)
    assert "display: flex" in grupo and "flex-wrap: wrap" in grupo and "gap: 0.75rem" in grupo and "justify-content: center" not in grupo
    assert ".pantalla-paso .medios .ayuda {" in _BASE and ".tarjeta" not in _BASE, "las tarjetas de elección se fueron y con ellas su CSS"


@pytest.mark.parametrize("ruta", ["/alta", "/edictos/alta"])
def test_la_pagina_baja_al_formulario_con_un_script_propio_y_sin_el_sigue_andando(montar, monkeypatch, ruta):
    _llaves(monkeypatch, True, True)
    cliente, *_ = montar()
    r = cliente.get(ruta)
    html = r.get_data(as_text=True)
    assert re.search(r'<script src="/static/medios\.js\?v=[0-9a-f]{10}" defer></script>', html)
    # sin el script, la tarjeta de Correo no se muestra y el formulario queda a la vista
    assert ".pantalla-paso .medios:not(.con-medios-js) .medio-correo-boton { display: none; }" in _BASE
    assert r.headers["Content-Security-Policy"].endswith("; script-src 'self'"), "propio, sin `connect-src`"
    js = (pathlib.Path(__file__).resolve().parent.parent / "web" / "static" / "medios.js").read_text(encoding="utf8")
    assert """querySelector("main .destacado[role='alert']")""" in js and "error.scrollIntoView(" in js and "formulario.scrollIntoView(" in js and "prefers-reduced-motion" in js
    assert 'boton.setAttribute("aria-expanded", abierto ? "true" : "false");' in js and "formulario.hidden" in js, "la tarjeta avisa si el formulario está abierto"
    assert not re.search(r"https?:|fetch\(|XMLHttpRequest", js), "no pide nada ni nombra direcciones"


def test_con_un_solo_medio_no_hay_script_de_medios(montar, monkeypatch):
    _llaves(monkeypatch, True, False)
    cliente, *_ = montar()
    assert "medios.js" not in cliente.get("/alta").get_data(as_text=True)


def test_el_boton_unico_mide_44_px_con_esquinas_de_8_y_no_es_pildora():
    """B653 REHECHA (maqueta aprobada por el responsable, 11/11/2026): UN SOLO botón en toda la web: 42 px de alto (B765), 16 px de relleno a los costados, esquinas de 8 px, letra de 16 px en seminegrita, ancho
    según su texto; el principal ámbar con texto oscuro y el secundario con borde de 1,5 px. Un ícono de 18 px a la izquierda del texto."""
    boton = re.search(r"\nbutton, \.boton \{([^}]*)\}", _BASE).group(1)
    assert "min-height: var(--btn-alto)" in boton and "padding: 0 var(--e-4)" in boton and "border-radius: var(--radio-chico)" in boton
    assert "font-size: var(--btn-letra)" in boton and "font-weight: var(--peso-medio)" in boton and "gap: var(--e-2)" in boton
    assert "border: 1.5px solid var(--btn-lleno)" in boton and "background: var(--btn-lleno)" in boton and "color: var(--btn-sobre)" in boton
    assert "--btn-lleno: #e8c46a" in _BASE and "--btn-sobre: #1a1606" in _BASE and "--btn-borde: #5a5240" in _BASE
    assert "--btn-alto: 2.75rem" in _BASE and "--btn-letra: 1rem" in _BASE and "--radio-chico: 0.5rem" in _BASE
    assert "999" not in boton and "pastilla" not in boton
    assert "button svg, .boton svg { width: 1.125rem; height: 1.125rem; flex: none; }" in _BASE, "el ícono, de 18 px"
    sec = re.search(r"\nbutton\.secundario, \.boton\.secundario \{([^}]*)\}", _BASE).group(1)
    assert "background: transparent" in sec and "border-color: var(--btn-borde)" in sec
    assert "enviar-alta" not in _BASE

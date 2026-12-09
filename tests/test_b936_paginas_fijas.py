"""B936 (26/11/2026, auditoría de la web con una usuaria externa, bandeja 14:50): textos sueltos de las páginas fijas.

Qué se afirma, contra la página que sale cuando se puede:
  - el menú de arriba tiene cómo empezar («Seguir un expediente»), con la misma llave que `/alta`;
  - en las preguntas frecuentes ningún comando aparece como si se escribiera en la web: cada oración que lo nombra
    dice «Telegram», y donde hay camino web (con el correo prendido) se da; «Volver a plegarlas» pasa a «Cerrar todas»;
  - «Sobre expe» no lleva la nota interna «para que haya un texto y no dos»;
  - privacidad dice de quién son la identidad y el domicilio («no los tuyos») y no nombra a nadie (el responsable, 18:03, «Sin
    nombre»);
  - la ayuda gratuita lo dice como instrucción, sin «Nadie de expe los comprobó todavía»;
  - el celular del contacto dice para qué es, leído con el campo, y los recuadros de los campos tienen más contraste.
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import importlib
import re

import pytest

import politicas
import textos
from tests.test_contraste import _tokens, ratio
from tests.test_web import fila, montar  # noqa: F401  (fixture)

COMANDOS = ("/buscar_edictos", "/vigilar", "/borrar_todo", "/borrar_nombre")
P_BAJA = "¿Cómo me doy de baja y borro todos mis datos?"
P_IUE = "¿Dónde encuentro el número de expediente (IUE)?"


def _plano(html):
    sin_en_linea = re.sub(r"</?(?:span|a|strong|em)\b[^>]*>", "", html)
    return " ".join(re.sub(r"<[^>]+>", " ", sin_en_linea).split())


def _recargado(monkeypatch, correo):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", correo)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    importlib.reload(textos)
    return textos


@pytest.fixture
def con_correo(monkeypatch):
    try:
        yield _recargado(monkeypatch, True)
    finally:
        monkeypatch.undo()
        importlib.reload(textos)


@pytest.fixture
def sin_correo(monkeypatch):
    try:
        yield _recargado(monkeypatch, False)
    finally:
        monkeypatch.undo()
        importlib.reload(textos)


# --- el menú -------------------------------------------------------------------

@pytest.mark.parametrize("ruta", ["/sobre-expe", "/faqs", "/privacidad", "/contacto", "/"])
def test_el_menu_tiene_como_empezar(montar, monkeypatch, ruta):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    cliente, _ = montar(fila())
    html = cliente.get(ruta).get_data(as_text=True)
    nav = re.search(r'<div class="menu-enlaces" id="menu-enlaces">(.*?)</div>', html, re.S)
    assert nav, ruta
    enlaces = re.findall(r'<a [^>]*href="([^"]+)"[^>]*>([^<]+)</a>', nav.group(1))
    assert ("/alta", "Seguir un expediente") in enlaces, enlaces
    destinos = [h for h, _ in enlaces]
    assert destinos.index("/alta") < destinos.index("/sobre-expe"), "va primero"


def test_sin_ninguna_forma_de_anotarse_el_menu_no_ofrece_empezar(montar, monkeypatch):
    """`/alta` redirige a la portada sin el correo ni el bot público: el menú no puede ofrecerla."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", False)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    cliente, _ = montar(fila())
    assert 'href="/alta"' not in cliente.get("/sobre-expe").get_data(as_text=True)
    assert cliente.get("/alta").status_code == 303


# --- las preguntas frecuentes --------------------------------------------------

def _oraciones_con_comando(pares):
    """Cada oración (o línea de lista) que nombra un comando, con los espacios normalizados."""
    for _, respuesta in pares:
        for bloque in respuesta.split("\n\n"):
            plano = " ".join(bloque.split())
            for oracion in re.split(r"(?<=[.])\s+", plano):
                if any(c in oracion for c in COMANDOS):
                    yield oracion


@pytest.mark.parametrize("version", ["con_correo", "sin_correo"])
def test_ningun_comando_parece_de_la_web(request, version):
    t = request.getfixturevalue(version)
    oraciones = list(_oraciones_con_comando((*t._CON_EDICTOS_PLANA, *t.FAQ_SIN_EDICTOS)))
    assert len(oraciones) >= 6, oraciones
    sueltas = [o for o in oraciones if "Telegram" not in o]
    assert not sueltas, sueltas


def test_con_correo_se_da_el_camino_web(con_correo):
    t = con_correo
    r = dict(t._CON_EDICTOS_PLANA)
    assert ("probá buscando el nombre en los edictos en la [página de edictos](https://expe.com.uy/edictos/alta) o, "
            "en Telegram, escribiendo /buscar_edictos: si salió uno, ahí figura el número del expediente.") in " ".join(
        r[P_IUE].split())
    for respuesta in (r[P_BAJA], dict(t.FAQ_SIN_EDICTOS)[P_BAJA]):
        assert ("Si te anotaste por correo, el enlace de baja de cualquier aviso abre una página que abajo dice "
                "«Quiero borrar todo»: te mandamos un correo para confirmarlo.") in " ".join(respuesta.split())


def test_sin_correo_no_se_ofrece_el_camino_web(sin_correo):
    r = dict(sin_correo._CON_EDICTOS_PLANA)
    assert "expe.com.uy/edictos/alta" not in r[P_IUE]
    assert "(en Telegram, escribí /buscar_edictos)" in " ".join(r[P_IUE].split())
    assert "Si te anotaste por correo" not in r[P_BAJA]


def test_el_boton_que_nombra_la_pregunta_es_el_de_la_pagina_de_baja():
    """La pregunta nombra el botón de `/b/<token>` con la misma constante: si el botón cambia, la pregunta no puede
    quedar diciendo otro. La página se arma con la base (lo prueba `test_b759`); acá se fija que use esa constante."""
    from pathlib import Path
    fuente = (Path(__file__).resolve().parent.parent / "web" / "app.py").read_text(encoding="utf-8")
    baja = fuente.split("def baja_confirmar(token):", 1)[1].split("\n    @app.", 1)[0]
    assert '"boton": textos.BORRAR_OFERTA_BOTON' in baja
    assert textos.BORRAR_OFERTA_BOTON == "Quiero borrar todo"


def test_abiertas_dice_cerrar_todas(montar):
    cliente, _ = montar(fila())
    html = cliente.get("/faqs?todas=1").get_data(as_text=True)
    assert ">Cerrar todas</a>" in html
    assert "plegarlas" not in html


# --- Sobre expe, privacidad, ayuda gratuita -----------------------------------

def test_sobre_expe_sin_la_nota_interna(montar):
    cliente, _ = montar(fila())
    plano = _plano(cliente.get("/sobre-expe").get_data(as_text=True))
    assert "Lo que guardamos y lo que no está explicado en la página de privacidad." in plano
    assert "un texto y no dos" not in plano


def test_privacidad_dice_de_quien_son_la_identidad_y_el_domicilio(montar):
    cliente, _ = montar(fila())
    plano = _plano(cliente.get("/privacidad").get_data(as_text=True))
    assert ("expe es un proyecto independiente y sin fines de lucro, de una persona física. La identidad y el domicilio "
            "de esa persona (no los tuyos) se entregan si la justicia los pide.") in plano
    assert "Su identidad y su domicilio" not in plano


def test_la_ayuda_gratuita_lo_dice_como_instruccion(montar):
    cliente, _ = montar(fila())
    plano = _plano(cliente.get("/ayuda-gratuita").get_data(as_text=True))
    assert "Nadie de expe los comprobó" not in plano
    assert re.search(r"Estos datos los copiamos (el \d+ de \w+ de \d{4} )?de la página que figura como fuente en cada "
                     r"uno, y pueden haber cambiado: antes de ir, llamá para confirmar\.", plano)


# --- contacto ------------------------------------------------------------------

def test_el_celular_dice_para_que_es_y_se_lee_con_el_campo(montar):
    cliente, _ = montar(fila())
    html = cliente.get("/contacto").get_data(as_text=True)
    assert '<span class="tenue" id="celular-para">Si preferís que te llamemos.</span>' in html
    campo = re.search(r'<input type="tel" id="celular"[^>]*>', html).group(0)
    assert 'aria-describedby="celular-para"' in campo
    assert "aria-invalid" not in campo


def test_los_recuadros_de_los_campos_tienen_mas_contraste():
    """La norma pide 3:1 (lo mide `test_contraste`); la usuaria no veía dónde empezaba el campo, así que B936 pide
    4,5:1 en los dos temas, contra la superficie y contra el fondo."""
    tokens = _tokens()
    for tema in ("claro", "oscuro"):
        for fondo in ("--superficie", "--fondo"):
            assert ratio(tokens[tema]["--borde-campo"], tokens[tema][fondo]) >= 4.5, (tema, fondo)

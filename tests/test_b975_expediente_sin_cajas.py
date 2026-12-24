"""B975 (el responsable, 29/11/2026 10:14, «todo con tus sugerencias»; bandeja f2152ba3): la página del expediente y la de una
resolución según la propuesta de B973, y la carátula debajo del nombre.

Dos partes. La primera mira el HTML con los dobles de `tests/test_web.py`. La segunda abre las páginas en un navegador
de verdad, con el armado de `scripts/captura_b975.py` (datos inventados enteros, R5): cuenta las cajas como las contó
B973 y prueba que tocar una palabra abre el glosario plegado. Es herramienta de taller (Playwright y Chromium, solo en
la Mac): sin ellos se SALTA con su motivo.
"""
import re
import sys
import threading
from pathlib import Path

import pytest

import dias
import textos
from tests.test_web import DECRETOS, fila, mov, montar  # noqa: F401
from web import app as mod_app
from worker import chequeo

RAIZ = Path(__file__).resolve().parents[1]
CARATULA = "INVENTADO EJEMPLO, ANA MARÍA C/ FICTICIO GÓMEZ, BETO - DAÑOS Y PERJUICIOS - PROCESO ORDINARIO"
# Desde B1319 «C/» sale subrayado como término del glosario.
CARATULA_HTML = CARATULA.replace(" C/ ", ' <a class="termino" href="#def-c">C/</a> ')


@pytest.fixture
def con_caratula(monkeypatch):
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda session, url, iue, timeout=None: {"estado": "OK", "caratula": CARATULA,
                                                                 "movimientos": [], "pedidos": 1})
    monkeypatch.setattr(mod_app.topes, "permitir_consulta", lambda conn: None)


def _armar(montar):
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026"), mov("Notificaciones"), mov("Despacho")],
                        decretos=DECRETOS)
    return cliente


def _ficha(html):
    i = html.index('<div class="ficha')
    return html[i:html.index("\n</div>", i)]


@pytest.mark.parametrize("ruta", ["/v/tok", "/v/tok/actual", "/v/tok/decreto/3031/2026"])
def test_la_caratula_va_debajo_del_nombre_que_puso_la_persona(montar, con_caratula, ruta):
    """El agregado del responsable, textual: «les falta eso si el nombre de la caratula». Ya salía desde B728; en las capturas
    de B973 faltaba porque el Poder Judicial de juguete no la traía. Va en la ficha de las tres páginas, debajo del
    nombre y del número y antes del juzgado; en la del expediente, «Último movimiento» va después: desde B1334, en el
    rectángulo de «Lo nuevo», fuera de la ficha."""
    html = _armar(montar).get(ruta).get_data(as_text=True)
    ficha = _ficha(html)
    orden = [ficha.index(p) for p in ("<h1>divorcio</h1>", 'class="iue"', f'<p class="ficha__caratula">{CARATULA_HTML}</p>',
                                      "ficha__juzgado")]
    assert orden == sorted(orden), orden
    assert 'class="ficha__estado"' not in ficha
    estado = 'class="ficha__estado"' in html
    assert estado is (ruta != "/v/tok/decreto/3031/2026"), "«Último movimiento», solo en las del expediente"
    if estado:
        assert html.index('class="ficha__caratula"') < html.index('class="ficha__nuevo"') < html.index('class="ficha__estado"')


def test_la_pagina_del_expediente_no_tiene_las_cajas_de_antes(montar, con_caratula):
    """B973: la tarjeta de «Último movimiento» con su desplegable y su caja amarilla, las cajitas del recorrido, el
    glosario en MAYÚSCULAS, el bloque de caminos y la nota con fondo. Ninguna queda."""
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026"), mov("Notificaciones"), mov("Despacho")],
                        ultimos=[mov("Decreto", "3031/2026"), mov("Notificaciones"), mov("Despacho"), mov("Archivo")],
                        decretos=DECRETOS)   # hay más que el aviso: el botón se ofrece
    html = cliente.get("/v/tok").get_data(as_text=True)
    for clase in ('class="estado', 'class="recorrido__pasos', 'class="paso', '<h2 class="glosario',
                  'class="caminos', 'details class="oficina"'):
        assert clase not in html, clase
    assert textos.OFICINA_SIN_EXPLICACION not in html
    # Un solo botón lleno abajo, «Ver el expediente completo»; el Poder Judicial es una de las preguntas (B1333).
    llenos = re.findall(r'class="boton boton-accion"[^>]*>([^<]+)<', html)
    assert llenos == [textos.VER_EXPEDIENTE_COMPLETO], llenos
    nota = html[html.index('<div class="preguntas-finales">'):]
    assert textos.PREGUNTA_VER_EN_PJ in nota


def test_cada_enlace_del_recorrido_tiene_su_definicion_y_cada_definicion_su_enlace(montar, con_caratula):
    """Respuesta 2 = B: cada oficina del recorrido con explicación es un enlace a ella en el glosario. Las dos
    direcciones: ningún enlace sin destino (un `#` que no lleva a nada no falla, 14.1) y ninguna oficina en el
    glosario que no esté en la página."""
    html = _armar(montar).get("/v/tok").get_data(as_text=True)
    enlaces = set(re.findall(r'<a href="#(oficina-[a-z0-9-]+)">', html))
    definiciones = set(re.findall(r'<dt id="(oficina-[a-z0-9-]+)">', html))
    assert enlaces and enlaces == definiciones, (enlaces, definiciones)
    assert dias.ancla_oficina("Notificaciones") in enlaces


def test_el_ancla_de_una_oficina_no_depende_de_mayusculas_ni_tildes():
    assert dias.ancla_oficina("Despacho Del Juez") == dias.ancla_oficina("DESPACHO DEL JUEZ") == \
        "oficina-despacho-del-juez"
    assert dias.ancla_oficina("Oficina Actuaría") == "oficina-oficina-actuaria"
    assert dias.ancla_oficina("") == "oficina-sin-nombre"
    assert not dias.ancla_oficina("Fs.").startswith("def-"), "no choca con los términos del glosario"


def test_las_oficinas_del_glosario_van_una_vez_y_solo_las_que_tienen_explicacion():
    vistas = dias.oficinas_explicadas([["Notificaciones", "Casillero Inventado"], ["NOTIFICACIONES", "Despacho"]])
    anclas = [a for a, _, _ in vistas]
    assert anclas.count(dias.ancla_oficina("Notificaciones")) == 1
    assert dias.ancla_oficina("Casillero Inventado") not in anclas
    assert all(explicacion for _, _, explicacion in vistas)


# --- en el navegador -------------------------------------------------------------------------------------------------

def _sin_chromium():
    if not (RAIZ / "scripts" / "captura_b973.py").exists():
        return "B975: el armado de las capturas no se publica"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "B975: playwright solo está en la Mac (requirements-dev.txt)"
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except Exception as e:  # noqa: BLE001 - el motivo va en el skip
        return f"B975: no hay Chromium instalado: {type(e).__name__}"
    return None


_MOTIVO = _sin_chromium()
en_el_navegador = pytest.mark.skipif(_MOTIVO is not None, reason=_MOTIVO or "")


@pytest.fixture
def servidor():
    sys.path.insert(0, str(RAIZ / "scripts"))
    import captura_b973 as cb
    import captura_b975 as c
    mp, srv = cb._servir(c._con_token_y_caratula)
    yield f"http://127.0.0.1:{srv.server_port}", cb
    srv.shutdown()
    mp.undo()


@en_el_navegador
@pytest.mark.parametrize("ruta, tope", [("/v/tok", 11), ("/v/tok/actual", 11), ("/v/tok/decreto/3031/2026", 6)])
def test_las_cajas_quedan_como_en_la_propuesta(servidor, ruta, tope):
    """Medido como lo midió B973 (`MEDIR`: todo elemento con borde o fondo propio): el expediente pasa de 19 cajas a
    10 y la resolución de 9 a 6, a 360 px. B1333: el expediente suma una, la raya entre las dos
    preguntas del final."""
    from playwright.sync_api import sync_playwright
    base, cb = servidor
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        p = nav.new_page(viewport={"width": 360, "height": 900})
        assert p.goto(base + ruta).status == 200
        medida = p.evaluate(cb.MEDIR)
        nav.close()
    assert medida["cajas"] <= tope, medida["formas"]
    assert len(medida["formas"]) <= 4, medida["formas"]
    assert not [k for k in medida["letras"] if k.startswith("15px")], "lo secundario pasó a 16 px"


@en_el_navegador
def test_el_guion_abre_el_glosario_aunque_el_navegador_no_lo_haga(servidor):
    """Los navegadores de hoy abren solos un `details` cuando se va a un ancla de adentro (medido el 29/11/2026:
    Chromium y WebKit 27, con y sin `glosario.js`). El guion está para los que no lo hacen, que son los de un teléfono
    viejo. Esto lo prueba solo: `replaceState` cambia el ancla sin navegar, así que lo único que puede abrir el glosario
    al llegar el `hashchange` es el guion."""
    from playwright.sync_api import sync_playwright
    base, _ = servidor
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        try:
            p = nav.new_page()
            p.goto(base + "/v/tok")
            p.wait_for_load_state("load")
            abierto = p.evaluate("""ancla => {
                history.replaceState(null, '', '#' + ancla);
                window.dispatchEvent(new HashChangeEvent('hashchange'));
                return document.getElementById('glosario').open;
            }""", dias.ancla_oficina("Notificaciones"))
        finally:
            nav.close()
    assert abierto is True


@en_el_navegador
@pytest.mark.parametrize("motor", ["chromium", "webkit"])
def test_tocar_una_palabra_abre_el_glosario_plegado(servidor, motor):
    """Desde B1223 tocar una oficina o una palabra subrayada abre la definición ahí mismo y el glosario de abajo sigue
    plegado; llegar con el ancla en la dirección lo abre. En Chromium y en WebKit (el motor de Safari; si no está
    instalado, ese caso se salta con su motivo)."""
    from playwright.sync_api import sync_playwright
    base, _ = servidor
    with sync_playwright() as pw:
        try:
            nav = getattr(pw, motor).launch()
        except Exception as e:  # noqa: BLE001 - el motivo va en el skip
            pytest.skip(f"B975: no hay {motor} instalado: {type(e).__name__}")
        try:
            p = nav.new_page(viewport={"width": 390, "height": 800})
            p.goto(base + "/v/tok")
            abierto = "() => document.getElementById('glosario').open"
            assert not p.evaluate(abierto), "arranca plegado"
            for selector in (".recorrido a >> nth=0", "a.termino >> nth=0"):
                p.click(selector)
                assert p.locator("#definicion-abierta").is_visible(), selector
                assert not p.evaluate(abierto) and not p.evaluate("location.hash"), selector
            p2 = nav.new_page()
            p2.goto(base + "/v/tok#" + dias.ancla_oficina("Notificaciones"))
            p2.wait_for_timeout(200)
            assert p2.evaluate(abierto), "llegar con el ancla en la dirección lo abre"
        finally:
            nav.close()

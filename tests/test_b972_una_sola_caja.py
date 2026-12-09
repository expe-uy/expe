"""B972 (el responsable 29/11/2026 08:31, «VA»; 08:32): con la llave del resumen prendida, cada resolución tiene una sola caja de
explicación, «En lenguaje llano», con el botón, la espera y el resumen adentro; la caja de frases de B927 y su aviso no
salen; si no hay resumen, la caja dice solo «Por el momento, no podemos explicar el texto.»; la espera es una animación
con texto para el lector de pantalla, quieta con «reducir movimiento», y «Tarda unos segundos.» se va. Con la llave
apagada, todo como antes. Los textos son inventados enteros (R5)."""
import _base_css
import re
from pathlib import Path

import pytest

import llano_ia
import textos
from tests.test_b959_llano_ia import CORTA, RESUMEN, Modelo, con_modelo  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, montar, mov  # noqa: F401  (fixture)

# Con una fórmula de la caja de frases («Cumplido archívese»): sin ella esa caja no sale nunca y su ausencia no prueba nada.
CON_FORMULA = CORTA + " Cumplido archívese."
RAIZ = Path(__file__).resolve().parent.parent / "web"


def _plano(html):
    return " ".join(html.split())


def _secciones(html):
    return re.findall(r'<section class="llano llano--ia[^"]*".*?</section>', html, re.S)


@pytest.fixture
def apagada(monkeypatch):
    monkeypatch.delenv("EXPE_LLANO_IA", raising=False)
    monkeypatch.setattr(llano_ia, "habilitado", lambda entorno=None: False)


# --- la página de la resolución -------------------------------------------------------------------------------------

def test_prendida_una_sola_caja_con_el_boton_adentro_y_sin_la_de_frases(montar, con_modelo):
    m = con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CON_FORMULA)
    html = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert m.pedidos == []
    assert textos.FORMULAS_LLANO_ENCABEZADO not in html and textos.FORMULAS_LLANO_NOTA not in html
    assert 'class="llano"' not in html
    cajas = _secciones(html)
    assert len(cajas) == 1
    caja = cajas[0]
    # B989: el título «En lenguaje llano» sale con la respuesta, no arriba del botón.
    assert textos.EXPLICACION_BOTON_IA in caja and textos.LLANO_IA_TITULO not in caja
    assert 'name="numero" value="3031/2026"' in caja
    assert html.index('class="resolucion"') < html.index(caja)
    # La espera (B1223): la dice el propio botón, y la región `status` está vacía al cargar con su texto en el formulario.
    assert '<p class="solo-lector" role="status"></p>' in caja
    assert f'data-llano="{textos.LLANO_IA_ESPERANDO}"' in caja
    assert textos.LLANO_IA_ESPERANDO == "Preparando la explicación…"
    assert re.search(r'<script src="/static/llano\.js\?v=[0-9a-f]{10}" defer></script>', html)
    assert "Tarda unos segundos" not in html and 'id="explicacion-aviso"' not in html


def test_prendida_con_resumen_la_caja_lo_trae_y_ya_no_ofrece_el_boton(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CON_FORMULA)
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    cajas = _secciones(html)
    assert len(cajas) == 1 and RESUMEN in cajas[0]
    assert 'id="en-llano"' in cajas[0]       # el ancla del formulario (`#en-llano`) cae acá
    assert textos.EXPLICACION_BOTON_IA not in html and textos.FORMULAS_LLANO_ENCABEZADO not in html


@pytest.mark.parametrize("respuesta", ["El juzgado le da 10 días a la otra parte.", llano_ia.NO_SE_ENTIENDE])
def test_prendida_sin_resumen_la_caja_dice_solo_la_frase(montar, con_modelo, respuesta):
    con_modelo(Modelo(respuesta))
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CON_FORMULA)
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    cajas = _secciones(html)
    assert len(cajas) == 1
    cuerpo = re.sub(r"<h3.*?</h3>", "", cajas[0])
    assert re.findall(r"<p>(.*?)</p>", cuerpo) == [textos.LLANO_IA_SIN_RESUMEN]
    assert textos.FORMULAS_LLANO_ENCABEZADO not in html and textos.FORMULAS_LLANO_NOTA not in html


def test_apagada_todo_como_antes(montar, apagada):
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CON_FORMULA)
    html = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert textos.FORMULAS_LLANO_ENCABEZADO in html and textos.FORMULAS_LLANO_NOTA in html
    assert textos.EXPLICACION_BOTON in html and textos.EXPLICACION_AVISO in html
    assert _secciones(html) == [] and textos.LLANO_IA_TITULO not in html
    assert "llano.js" not in html


def test_el_glosario_queda_igual_con_la_llave_prendida_o_apagada(montar, monkeypatch):
    def resolucion(prendida):
        monkeypatch.setattr(llano_ia, "habilitado", lambda entorno=None: prendida)
        monkeypatch.setattr(llano_ia, "cliente_del_entorno", lambda: Modelo())
        cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CON_FORMULA)
        html = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
        return re.search(r'<div class="resolucion"[^>]*>.*?</div>', html, re.S).group(0), html
    prendida, html_p = resolucion(True)
    apagada_, html_a = resolucion(False)
    assert prendida == apagada_
    assert "<dfn" in prendida or "<a " in prendida, "precondición: la resolución tiene un término subrayado"
    assert textos.GLOSARIO_TITULO in html_p and textos.GLOSARIO_TITULO in html_a


# --- la página del expediente: una caja por resolución ----------------------------------------------------------------

def test_prendida_cada_resolucion_del_expediente_tiene_su_caja_con_boton(montar, con_modelo):
    m = con_modelo(Modelo())
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "5/2026"), mov("Decreto", "6/2026")],
                        decreto_texto=CON_FORMULA)
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert m.pedidos == []
    cajas = _secciones(html)
    assert len(cajas) == html.count('class="resolucion"') >= 1
    ids = [re.search(r'id="([^"]+)"', c).group(1) for c in cajas]
    assert len(set(ids)) == len(ids), ids      # un id por caja: con dos iguales, el lector de pantalla se pierde
    for c in cajas:
        # B989: el ancla es la de cada caja, y la respuesta vuelve a esta página.
        caja_id = re.search(r'id="([^"]+)"', c).group(1)
        assert textos.EXPLICACION_BOTON_IA in c and f'action="/v/tok/explicacion#{caja_id}"' in c
        assert re.search(r'name="numero" value="[56]/2026"', c)
    assert textos.FORMULAS_LLANO_ENCABEZADO not in html
    assert re.search(r'<script src="/static/llano\.js\?v=[0-9a-f]{10}" defer></script>', html)


def test_apagada_el_expediente_sigue_con_la_caja_de_frases(montar, apagada):
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "5/2026")], decreto_texto=CON_FORMULA)
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert html.count('class="llano"') == 1 and _secciones(html) == []
    assert "llano.js" not in html


# --- la espera ------------------------------------------------------------------------------------------------------

def test_la_espera_es_quieta_con_menos_movimiento_y_no_saca_el_foco():
    base = _base_css.leer((RAIZ / "plantillas" / "base.html"))
    assert re.search(r"@media \(prefers-reduced-motion: reduce\) \{\s*\.puntos > i \{ animation: none;", base)
    js = (RAIZ / "static" / "llano.js").read_text(encoding="utf-8")
    assert 'setAttribute("aria-disabled", "true")' in js and ".disabled" not in js
    assert 'setAttribute("aria-busy", "true")' in js and 'getAttribute("data-llano")' in js

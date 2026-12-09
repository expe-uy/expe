"""B989 (el responsable 29/11/2026 13:27): (1) antes de pedir la explicación, la caja es solo el botón; el título «En lenguaje
llano» sale con la respuesta (o con «Por el momento, no podemos explicar el texto.»). (2) Explicar desde la página del
expediente deja a la persona en esa página, en la misma resolución y con «Ver movimientos anteriores»; antes la
respuesta era la página de la resolución sola. Los textos son inventados enteros (R5)."""
import re
from datetime import date

import politicas
import textos
from tests.test_b959_llano_ia import CORTA, RESUMEN, Modelo, con_modelo  # noqa: F401  (fixture)
from tests.test_web import fila, montar, mov  # noqa: F401  (fixture)

# Un día con resolución más que los que entran en una página: así hay «Ver movimientos anteriores».
N_DIAS = politicas.DIAS_POR_PAGINA + 2
NUMEROS = [f"{i}/2026" for i in range(1, N_DIAS + 1)]
MOVS = [mov("Decreto", n, fecha=date(2026, 9, i)) for i, n in enumerate(NUMEROS, start=1)]
DECRETOS = [{"fecha": m["fecha"], "decreto": m["decreto"]} for m in MOVS]
RECIENTE = NUMEROS[-1]          # en la primera página
VIEJO = NUMEROS[0]              # no entra en la primera página


def _plano(html):
    return " ".join(html.split())


def _caja(html, numero):
    caja_id = "en-llano-" + numero.replace("/", "-")
    m = re.search(rf'<section class="llano llano--ia[^"]*" id="{caja_id}".*?</section>', html, re.S)
    assert m, f"no está la caja {caja_id}"
    return m.group(0)


def _montar(montar, **cambios):
    return montar(fila(lote=None, **cambios), movimientos=MOVS, decretos=DECRETOS, decreto_texto=CORTA)


# --- (1) la caja sin respuesta es solo el botón -----------------------------------------------------------------------

def test_la_caja_sin_respuesta_no_tiene_el_titulo(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.get("/v/tok").get_data(as_text=True)
    caja = _caja(html, RECIENTE)
    assert textos.EXPLICACION_BOTON_IA in caja
    assert textos.LLANO_IA_TITULO not in caja and "<h3" not in caja
    # Sin título no hay a qué apuntar: un aria-labelledby a un id que no existe deja la sección con nombre vacío.
    assert "aria-labelledby" not in caja
    # Solo el botón: sin la barra ni el fondo de la caja, que llegan con la respuesta.
    assert 'llano--pedir"' in caja.split(">")[0]
    # La espera sigue adentro de la caja, igual que en B972.
    assert 'data-llano="' in caja and 'role="status"' in caja


def test_la_caja_de_la_pagina_de_la_resolucion_tampoco_tiene_el_titulo_antes(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.get(f"/v/tok/decreto/{RECIENTE}").get_data(as_text=True)
    caja = re.search(r'<section class="llano llano--ia[^"]*".*?</section>', html, re.S).group(0)
    assert textos.EXPLICACION_BOTON_IA in caja and textos.LLANO_IA_TITULO not in caja


def test_con_la_respuesta_el_titulo_aparece_y_nombra_la_caja(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.post("/v/tok/explicacion", data={"numero": RECIENTE, "pagina": "aviso", "desde": "0"}).get_data(
        as_text=True)
    caja = _caja(html, RECIENTE)
    caja_id = "en-llano-" + RECIENTE.replace("/", "-")
    assert f'aria-labelledby="{caja_id}-titulo"' in caja and f'id="{caja_id}-titulo"' in caja
    assert textos.LLANO_IA_TITULO in caja and RESUMEN in _plano(caja)
    assert "llano--pedir" not in caja.split(">")[0]


def test_sin_resumen_el_titulo_aparece_con_la_frase(montar, con_modelo):
    con_modelo(Modelo("El juzgado le da 10 días a la otra parte."))
    cliente, _ = _montar(montar)
    html = cliente.post("/v/tok/explicacion", data={"numero": RECIENTE, "pagina": "aviso", "desde": "0"}).get_data(
        as_text=True)
    caja = _caja(html, RECIENTE)
    assert textos.LLANO_IA_TITULO in caja and textos.LLANO_IA_SIN_RESUMEN in caja


# --- (2) explicar desde el expediente deja a la persona en el expediente ----------------------------------------------

def test_el_formulario_del_expediente_dice_de_que_pagina_viene_y_apunta_a_su_caja(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    caja = _caja(cliente.get("/v/tok").get_data(as_text=True), RECIENTE)
    assert f'action="/v/tok/explicacion#en-llano-{RECIENTE.replace("/", "-")}"' in caja
    assert 'name="pagina" value="aviso"' in caja and 'name="desde" value="0"' in caja
    caja = _caja(cliente.get("/v/tok/actual").get_data(as_text=True), RECIENTE)
    assert 'name="pagina" value="actual"' in caja


def test_despues_de_explicar_sigue_el_expediente_con_ver_movimientos_anteriores(montar, con_modelo):
    m = con_modelo(Modelo())
    cliente, _ = _montar(montar)
    antes = cliente.get("/v/tok").get_data(as_text=True)
    assert textos.VER_MAS_DIAS in antes, "precondición: hay más días que los de una página"
    r = cliente.post("/v/tok/explicacion", data={"numero": RECIENTE, "pagina": "aviso", "desde": "0"})
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert len(m.pedidos) == 1
    assert textos.MAS_DIAS.format(n=N_DIAS - politicas.DIAS_POR_PAGINA) in html
    assert textos.VER_MAS_DIAS in html
    # El enlace va a la página del expediente y no a `/v/tok/explicacion?desde=…`, que solo acepta POST.
    assert f'href="/v/tok?desde={politicas.DIAS_POR_PAGINA}"' in html
    assert 'href="?desde=' not in html
    # La misma página: todas las resoluciones de la primera página siguen, cada una con su caja.
    assert html.count('class="resolucion"') == politicas.DIAS_POR_PAGINA
    assert RESUMEN in _plano(_caja(html, RECIENTE))
    # Las otras siguen ofreciendo el botón.
    assert textos.EXPLICACION_BOTON_IA in _caja(html, NUMEROS[-2])
    assert textos.TITULO_DETALLE in html.split("</title>")[0]


def test_el_enlace_que_sigue_funciona_despues_de_explicar(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.post("/v/tok/explicacion", data={"numero": RECIENTE, "pagina": "aviso", "desde": "0"}).get_data(
        as_text=True)
    href = re.search(r'href="(/v/tok\?desde=\d+)"[^>]*>' + re.escape(textos.VER_MAS_DIAS), html).group(1)
    siguiente = cliente.get(href)
    assert siguiente.status_code == 200
    assert textos.EXPLICACION_BOTON_IA in _caja(siguiente.get_data(as_text=True), VIEJO)


def test_desde_todo_el_expediente_vuelve_a_todo_el_expediente(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.post("/v/tok/explicacion", data={"numero": RECIENTE, "pagina": "actual", "desde": "0"}).get_data(
        as_text=True)
    assert textos.TITULO_TODO_EL_EXPEDIENTE in html
    assert f'href="/v/tok/actual?desde={politicas.DIAS_POR_PAGINA}"' in html
    assert RESUMEN in _plano(_caja(html, RECIENTE))


def test_desde_la_segunda_pagina_vuelve_a_la_segunda_pagina(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    desde = politicas.DIAS_POR_PAGINA
    html = cliente.post("/v/tok/explicacion", data={"numero": VIEJO, "pagina": "aviso", "desde": str(desde)}).get_data(
        as_text=True)
    assert RESUMEN in _plano(_caja(html, VIEJO))
    assert textos.VER_DIAS_POSTERIORES in html and 'href="/v/tok?desde=0"' in html


def test_si_la_resolucion_no_esta_en_la_pagina_va_la_de_la_resolucion(montar, con_modelo):
    """Un formulario viejo (la lista cambió entre que se cargó y se apretó): la persona igual recibe su explicación."""
    m = con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.post("/v/tok/explicacion", data={"numero": VIEJO, "pagina": "aviso", "desde": "0"}).get_data(
        as_text=True)
    assert len(m.pedidos) == 1
    assert 'id="en-llano"' in html and RESUMEN in _plano(html)


def test_sin_pagina_sigue_siendo_la_de_la_resolucion(montar, con_modelo):
    """El botón de la página de una resolución no manda `pagina`: la respuesta es esa misma página, como en B972."""
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.post("/v/tok/explicacion", data={"numero": RECIENTE}).get_data(as_text=True)
    assert 'id="en-llano"' in html and RESUMEN in _plano(html)
    assert textos.VER_MAS_DIAS not in html


def test_una_pagina_inventada_no_abre_otra_ruta(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = _montar(montar)
    html = cliente.post("/v/tok/explicacion",
                        data={"numero": RECIENTE, "pagina": "../../admin", "desde": "-5"}).get_data(as_text=True)
    assert 'id="en-llano"' in html and RESUMEN in _plano(html)


def test_un_numero_de_otro_expediente_sigue_rechazado_desde_el_expediente(montar, con_modelo):
    m = con_modelo(Modelo())
    cliente, _ = _montar(montar)
    r = cliente.post("/v/tok/explicacion", data={"numero": "99/2099", "pagina": "aviso", "desde": "0"})
    assert r.status_code == 404 and m.pedidos == []

"""B747 (B902, situaciones 1, 2 y 7): la caja de la audiencia y la de un expediente que dejó de aparecer dicen a dónde ir
y a quién llamar. La ficha del juzgado existía detrás de «+ Info», pero ningún recorrido la vio: la sede inventada no
estaba en la tabla de sedes. Acá la tabla trae una sede inventada entera (R5), con dirección, teléfono y correo.

El recordatorio abre la página de la resolución («Ver la resolución»), así que lo que la caja muestra es también lo que
le llega a quien abre el recordatorio."""
import re
from datetime import date, datetime

import pytest

import juzgados
import politicas
import textos
from tests.test_audiencias_web import CON_HORA, SIN_AUDIENCIA, SIN_HORA, falsas  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)
from worker import reglas

SEDE = {"nombre": "Jdo.Ldo. Ejemplo 2ºT", "direccion": "Calle Inventada 123", "localidad": "Villa Inventada",
        "telefono": "1907 Int. 9901", "mail": "jinventado@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado Letrado de Familia", "suprimida": False}
# B1134: a la vista va el rótulo del juzgado; dónde confirmar va plegado y termina en punto.
DONDE = textos.AUDIENCIA_DONDE.rstrip(":")


@pytest.fixture
def con_sede(monkeypatch):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: dict(SEDE))


@pytest.fixture
def sin_sede(monkeypatch):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: None)


def _plano(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _caja(html, clase):
    """El bloque de la caja, hasta su cierre: lo que está adentro y no en el «+ Info» de la ficha."""
    i = html.index(f'class="limite {clase}"')
    return html[i:html.index("</div>", i)]


def _resolucion(montar, texto):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS, decreto_texto=texto)
    return cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)


@pytest.mark.parametrize("texto", [CON_HORA, SIN_HORA])
def test_la_caja_de_la_audiencia_trae_la_direccion_el_mapa_y_el_telefono(montar, falsas, con_sede, texto):
    caja = _caja(_resolucion(montar, texto), "audiencia")
    plano = _plano(caja)
    assert textos.AUDIENCIA_JUZGADO_ROTULO in plano and f"{DONDE}." in plano
    assert juzgados.nombre_legible(SEDE["nombre"]) in plano
    assert "Calle Inventada 123, Villa Inventada" in plano
    assert f'href="{juzgados.enlace_mapa("Calle Inventada 123, Villa Inventada")}"' in caja.replace("&amp;", "&")
    assert 'href="tel:1907"' in caja and "9901" in plano
    assert "jinventado@poderjudicial.gub.uy" in plano
    # A dónde ir va antes que el calendario y el recordatorio: es lo que la persona necesita para decidir.
    if texto is CON_HORA:
        assert caja.index("Calle Inventada 123") < caja.index(textos.AUDIENCIA_CALENDARIO)


def test_sin_datos_de_la_sede_la_caja_nombra_el_juzgado_y_no_anuncia_que_falta(montar, falsas, sin_sede):
    plano = _plano(_caja(_resolucion(montar, CON_HORA), "audiencia"))
    assert f"{DONDE}." in plano and juzgados.nombre_legible(SEDE["nombre"]) in plano
    assert "Tel:" not in plano and "mapa" not in plano.lower()
    assert "No tenemos" not in plano


def test_sin_sede_la_caja_no_dice_a_donde_ir(montar, falsas, con_sede):
    cliente, _ = montar(fila(nivel="MAS", sede=None), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=CON_HORA)
    plano = _plano(_caja(cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True), "audiencia"))
    assert DONDE not in plano and textos.AUDIENCIA_JUZGADO_ROTULO not in plano
    assert "convoca a una audiencia" in plano, "la caja sale igual"


def test_una_resolucion_sin_audiencia_no_cambia(montar, falsas, con_sede):
    html = _resolucion(montar, SIN_AUDIENCIA)
    assert DONDE not in _plano(html)
    assert "juzgado-a-la-vista" not in html


def test_la_caja_de_la_audiencia_en_la_pagina_del_expediente_tambien(montar, falsas, con_sede):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS, decreto_texto=CON_HORA)
    html = cliente.get("/v/tok").get_data(as_text=True)
    if 'class="limite audiencia"' not in html:
        pytest.fail("la página del expediente no trae la caja de la audiencia: el test no prueba nada")
    plano = _plano(_caja(html, "audiencia"))
    assert f"{DONDE}." in plano and "Calle Inventada 123, Villa Inventada" in plano


def _desaparecido(montar):
    f = fila(estado=reglas.ESTADO_NO_ESTA, estado_avisado_at=datetime(2099, 11, 20, 9, 30, tzinfo=politicas.TZ),
             ultimo_chequeo_at=datetime.now(politicas.TZ))
    cliente, _ = montar(f, movimientos=[], ultimos=[mov("Mesa De Giro", fecha=date(2099, 10, 1))])
    return cliente.get("/v/tok").get_data(as_text=True)


def test_la_caja_de_desaparecido_trae_el_ultimo_juzgado_con_sus_datos(montar, con_sede):
    caja = _caja(_desaparecido(montar), "desaparecido")
    plano = _plano(caja)
    assert textos.DESAPARECIDO_JUZGADO in plano
    assert juzgados.nombre_legible(SEDE["nombre"]) in plano
    assert "Calle Inventada 123, Villa Inventada" in plano and 'href="tel:1907"' in caja
    assert plano.index(textos.DESAPARECIDO_QUE_HACER) < plano.index("Calle Inventada 123")


def test_un_expediente_que_aparece_no_trae_la_caja(montar, con_sede):
    cliente, _ = montar(fila(), movimientos=[mov("Mesa De Giro")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert textos.DESAPARECIDO_JUZGADO not in _plano(html) and "juzgado-a-la-vista" not in html

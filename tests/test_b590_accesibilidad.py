"""Lo que encontraron VoiceOver y axe, atado al HTML. LAS PÁGINAS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).

Cada punto del backlog con su test: el error del alta se anuncia (foco) y se asocia al campo; los campos obligatorios no se anuncian «datos no válidos» antes de mandar; la espera del alta
por expediente se anuncia; la dirección del Poder Judicial en el error es un enlace; el resultado de edictos se anuncia y su título cambia; el botón no se deshabilita con el foco puesto; los
errores sin campo llevan el foco; la audiencia tiene encabezado; el foco sigue a la respuesta en la página del edicto; la portada no se desborda a 320 px."""
import pathlib
import re

import politicas
import textos
from tests.test_alta import montar, IUE  # noqa: F401 (fixture)
from tests.test_alta_edictos_resultado_primero import _buscar, archivo_con, puerta, ENTRADA  # noqa: E402,F401
from tests.test_alta_resultado_primero import _con_base_compartida  # noqa: E402

RAIZ = pathlib.Path(__file__).resolve().parent.parent
ESTATICOS = RAIZ / "web" / "static"
PLANTILLAS = RAIZ / "web" / "plantillas"


def _abrir(monkeypatch, resultado_primero=True):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", resultado_primero)


def test_el_error_del_alta_lleva_el_foco_y_el_campo_apunta_a_el_y_a_su_ayuda(montar, monkeypatch):
    _abrir(monkeypatch)
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta/buscar", data={"iue": "esto no es un número", "desde": "0"}).get_data(as_text=True)
    campo = re.search(r'<input[^>]*name="iue"[^>]*>', cuerpo).group(0)
    assert 'aria-describedby="error-alta ayuda-iue"' in campo and 'aria-invalid="true"' in campo and "data-foco" in campo
    assert 'id="ayuda-iue"' in cuerpo, "la ayuda del formato tiene su id y el campo la nombra"
    assert re.search(r'<script src="/static/foco\.js\?v=[0-9a-f]{10}" defer></script>', cuerpo)


def test_sin_error_el_campo_igual_nombra_su_ayuda_y_no_pide_el_foco(montar, monkeypatch):
    _abrir(monkeypatch)
    cliente, *_ = montar()
    campo = re.search(r'<input[^>]*name="iue"[^>]*>', cliente.get("/alta").get_data(as_text=True)).group(0)
    assert 'aria-describedby="ayuda-iue"' in campo and "data-foco" not in campo and "autofocus" not in campo


def test_un_error_sin_campo_lleva_el_foco_en_el_propio_aviso(montar, monkeypatch):
    _abrir(monkeypatch)
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0", "sitio": "soy un programa"}).get_data(as_text=True)
    assert re.search(r'<div class="destacado error-campo" id="error-alta" role="alert" tabindex="-1" data-foco>', cuerpo)
    cuerpo = cliente.post("/edictos/alta/buscar", data={"apellidos": "Inventado Ejemplo", "nombres": "Ana", "desde": "0", "sitio": "soy un programa"}).get_data(as_text=True)
    assert re.search(r'id="error-alta" role="alert" tabindex="-1" data-foco', cuerpo), "los errores de edictos que no son de un campo llevan el foco"


def test_un_campo_obligatorio_vacio_no_se_anuncia_datos_no_validos_antes_de_mandar(montar, monkeypatch):
    """Safari marca `:invalid` a un `required` vacío y VoiceOver dice «datos no válidos» sin que la persona haya escrito nada. `aria-required` dice lo mismo sin marcar nada; el servidor valida igual."""
    _abrir(monkeypatch)
    cliente, *_ = montar()
    for ruta in ("/alta", "/edictos/alta"):
        cuerpo = cliente.get(ruta).get_data(as_text=True)
        assert " required" not in cuerpo, ruta
        assert 'aria-required="true"' in cuerpo and "novalidate" in cuerpo, ruta


def test_la_busqueda_de_expedientes_anuncia_su_espera_y_no_deshabilita_el_boton(montar, monkeypatch):
    _abrir(monkeypatch)
    cliente, *_ = montar()
    cuerpo = cliente.get("/alta").get_data(as_text=True)
    assert f'data-espera="{textos.ALTA_RP_BUSCANDO}"' in cuerpo and 'id="estado-espera" role="status"' in cuerpo
    assert re.search(r'<script src="/static/espera\.js\?v=[0-9a-f]{10}" defer></script>', cuerpo)
    js = (ESTATICOS / "espera.js").read_text(encoding="utf-8")
    assert 'setAttribute("aria-disabled", "true")' in js and ".disabled" not in js and "preventDefault" in js, "se frena el doble envío por código"


def test_la_prueba_de_trabajo_no_deshabilita_el_boton_con_el_foco_puesto():
    js = (ESTATICOS / "prueba_de_trabajo.js").read_text(encoding="utf-8")
    assert "disabled = true" not in js and 'setAttribute("aria-disabled", "true")' in js


def test_el_error_de_no_encontrado_trae_la_direccion_del_poder_judicial_como_enlace():
    assert "[sistema del Poder Judicial](https://expedientes.poderjudicial.gub.uy)" in textos.WEB_NO_ENCONTRADO
    assert "https://expedientes.poderjudicial.gub.uy" in textos.BOT_NO_ENCONTRADO_SIN_LINK, "el bot sigue con la dirección a la vista"


def test_el_resultado_de_edictos_tiene_un_titulo_distinto_y_lleva_el_foco_a_la_respuesta(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    hay = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    assert "<title>Encontramos ese nombre en un edicto · expe</title>" in hay
    assert re.search(r"<h1 tabindex=\"-1\" data-foco>Encontramos ese nombre en un edicto", hay) and "/static/foco.js" in hay
    archivo_con("EDICTO\nOTRO DISTINTO, BETO\nExpediente 02-88888/2088\nEdicto Nro. 12 - Aviso Nro. 22\n")
    nada = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    assert "<title>No encontramos ese nombre en los edictos · expe</title>" in nada
    # El resultado sin coincidencia es texto de cuerpo (sin título ni caja) y sigue recibiendo el foco, sin contorno visible
    assert re.search(r"<p class=\"resultado-texto\" tabindex=\"-1\" data-foco>Buscamos «[^»]+» en los edictos del último año", nada)


def test_el_titulo_de_la_pestana_dice_que_hay_que_corregir_cuando_hay_un_error(montar, monkeypatch):
    _abrir(monkeypatch)
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta/buscar", data={"iue": "esto no es un número", "desde": "0"}).get_data(as_text=True)
    assert "<title>Hay que corregir algo: Seguir un expediente · expe</title>" in cuerpo
    assert "<title>Seguir un expediente · expe</title>" in cliente.get("/alta").get_data(as_text=True)


def test_la_audiencia_de_la_pagina_de_la_resolucion_tiene_su_encabezado():
    h = (PLANTILLAS / "_audiencia.html").read_text(encoding="utf-8")
    assert '<h3 class="audiencia__titulo">{{ textos.AUDIENCIA_ENCABEZADO }}</h3>' in h
    assert textos.AUDIENCIA_ENCABEZADO == "Importante"  # 9


def test_en_la_pagina_del_edicto_el_foco_va_a_la_primera_respuesta():
    js = (ESTATICOS / "edicto.js").read_text(encoding="utf-8")
    cuerpo = js[js.index("function completar("):].split("\n  }\n")[0]
    assert 'setAttribute("tabindex", "-1")' in cuerpo and ".focus()" in cuerpo


def test_la_portada_no_se_desborda_a_320_px_con_el_texto_al_200_por_ciento():
    """Los botones de la portada nueva pasan en renglón (`flex-wrap`) y, en angosto, parten su texto en vez de desbordar."""
    html = (ESTATICOS / "portada.css").read_text(encoding="utf-8")
    botones = html[html.index(".px-botones {"):].split("}")[0]
    angosto = html[html.index("@media (max-width: 52rem)"):]
    assert "flex-wrap: wrap" in botones and "flex-wrap: wrap" in html[html.index(".px-barra__fila {"):].split("}")[0]
    assert "white-space: normal" in angosto and "overflow-wrap: anywhere" in angosto and "max-width: 100%" in angosto


def test_la_busqueda_de_expedientes_que_no_encuentra_nada_ofrece_la_direccion_del_poder_judicial_como_enlace(montar, monkeypatch):
    """En el error del alta la dirección era texto suelto. Este es el camino de `/alta/buscar` con el expediente que el Poder Judicial no tiene."""
    _abrir(monkeypatch)
    cliente, *_ = montar(estado="NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")
    r = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"})
    assert r.status_code == 404
    assert '<a href="https://expedientes.poderjudicial.gub.uy" rel="noreferrer">sistema del Poder Judicial</a>' in r.get_data(as_text=True)


def test_el_boton_enviar_del_alta_apunta_al_parrafo_que_dice_lo_que_pasa_despues():
    h = (ESTATICOS.parent / "plantillas" / "alta.html").read_text(encoding="utf-8")
    assert 'aria-describedby="despues-del-boton">{{ textos.ALTA_BOTON_PEDIR }}' in h
    assert '<p class="tenue" id="despues-del-boton">{{ textos.ALTA_DESPUES_DEL_BOTON }}</p>' in h
    assert h.index('id="despues-del-boton"') < h.index('aria-describedby="despues-del-boton"'), "la explicación va arriba del botón"

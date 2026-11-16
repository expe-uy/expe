"""B516 (26/10/2026, revisión de diseño; el responsable aprobó las mejoras 3, 7 y 8): edictos más claros y corregibles.

(1) La confirmación del nombre lo pone en su propia línea y tiene una segunda salida que NO ACTIVA NADA, borra el pedido pendiente y vuelve a pedir el nombre.
(2) El resultado de edictos sin cuenta pone la respuesta como título, el nombre en texto común y el número interno al final (en `test_alta_edictos_resultado_primero.py`).
(3) La página del edicto encontrado lleva la frase que más importa en el bloque amarillo, el título sin tarjeta y las dos preguntas como botones secundarios; con una
    sola publicación dice «Esa publicación figura como la última».
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import re

import pytest

import politicas
import textos
from tests.test_alta import montar as montar_alta, pendiente_edictos, RepoFalso as RepoAlta  # noqa: F401  (fixture)
from tests.test_web import _montar_edicto, _token_edicto, IUE_EDICTO
from tests.test_web import montar  # noqa: F401  (fixture de la página del edicto)


def _plano(t):
    return " ".join(t.split())


@pytest.fixture
def puerta(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)


# --- (1) la confirmación del nombre ------------------------------------------

def test_la_confirmacion_pone_el_nombre_en_su_linea_y_ofrece_corregirlo(montar_alta, puerta):
    cliente, *_ = montar_alta(repo=RepoAlta(pendiente_edictos()))
    html = cliente.get("/edictos/alta/verificar/tok").get_data(as_text=True)
    assert "Vigilaremos este nombre:" in html
    assert re.search(r'<h2 class="nombre-a-vigilar">Ana Inventado Ejemplo</h2>', html), "el nombre, en su propia línea"
    assert "El nombre está mal escrito: buscar de nuevo" in html
    assert 'action="/edictos/alta/verificar/tok/corregir"' in html and 'method="post"' in html


def test_corregir_borra_el_pedido_no_activa_nada_y_vuelve_a_pedir_el_nombre(montar_alta, puerta):
    cliente, repo, bot_repo, transp = montar_alta(repo=RepoAlta(pendiente_edictos()))
    r = cliente.post("/edictos/alta/verificar/tok/corregir")
    assert r.status_code == 303 and r.headers["Location"] == "/edictos/alta"
    assert ("borrar_pendiente", "tok") in repo.escrito, "el pedido pendiente no queda bloqueando la dirección"
    assert bot_repo.altas == [] and not any(e[0] == "usuario" for e in repo.escrito if isinstance(e, tuple)), "no se activó nada"
    assert transp.enviados == []


def test_corregir_con_un_pedido_que_ya_no_existe_igual_vuelve_al_formulario(montar_alta, puerta):
    cliente, repo, *_ = montar_alta(repo=RepoAlta(pendiente=None))
    r = cliente.post("/edictos/alta/verificar/no-existe/corregir")
    assert r.status_code == 303 and r.headers["Location"] == "/edictos/alta"
    assert not any(e == ("borrar_pendiente", "no-existe") for e in repo.escrito)


def test_corregir_no_borra_el_pedido_de_un_alta_de_expediente(montar_alta, puerta):
    """Un token de alta de EXPEDIENTE abierto en esta ruta no es de edictos: no se borra."""
    from tests.test_alta import pendiente
    cliente, repo, *_ = montar_alta(repo=RepoAlta(pendiente=pendiente()))
    cliente.post("/edictos/alta/verificar/tok/corregir")
    assert ("borrar_pendiente", "tok") not in repo.escrito


def test_corregir_sin_las_llaves_no_existe(montar_alta, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", False)
    cliente, *_ = montar_alta(repo=RepoAlta(pendiente_edictos()))
    assert cliente.post("/edictos/alta/verificar/tok/corregir").status_code == 404


def test_el_texto_de_la_otra_pantalla_sigue_igual_que_siempre():
    """`EDICTOS_WEB_CONFIRMAR` se arma de las dos partes (14.4) y la pantalla de la cuenta sigue leyéndolo entero."""
    assert textos.EDICTOS_WEB_CONFIRMAR.startswith("Vigilaremos este nombre: {nombre}.\n\n{homonimos}\n\nSi lo vigilamos")


# --- (3) la página del edicto encontrado -------------------------------------

def test_la_pagina_del_edicto_pone_la_frase_que_importa_en_el_amarillo_y_el_titulo_sin_tarjeta(montar, monkeypatch):
    cliente, _ = _montar_edicto(montar, monkeypatch, _token_edicto())
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    limite = re.search(r'<div class="limite">(.*?)</div>', html, re.S)
    assert limite and "consultá cuanto antes" in _plano(limite.group(1)).lower()
    assert "puede valer como notificación oficial" in _plano(limite.group(1))
    # el título ya no va solo en una tarjeta
    assert not re.search(r'<div class="ficha ficha--compacta">\s*<h1>', html)
    assert f"<h1>{textos.EDICTOS_PAGINA_TITULO}</h1>" in html
    # y lo que va antes de esa frase queda en texto común, fuera del amarillo
    assert "otra persona que se llama igual" in _plano(html) and "otra persona que se llama igual" not in _plano(limite.group(1))


def test_por_iue_la_frase_tambien_va_en_el_amarillo(montar, monkeypatch):
    cliente, _ = _montar_edicto(montar, monkeypatch, _token_edicto(suscripcion_id=1, iue=IUE_EDICTO, motivo="nuevo"))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    limite = re.search(r'<div class="limite">(.*?)</div>', html, re.S)
    assert limite and "Consultá cuanto antes" in _plano(limite.group(1))


def test_con_una_sola_publicacion_dice_esa_publicacion_figura_como_la_ultima():
    assert textos.EDICTOS_PAGINA_ULTIMA_PUBLICACION_UNA.startswith("Esa publicación figura como la última.")
    assert textos.EDICTOS_PAGINA_ULTIMA_PUBLICACION.startswith("Una de esas publicaciones figura como la última.")
    plantilla = (__import__("pathlib").Path(__file__).parent.parent / "web/plantillas/_edicto_cuerpo.html").read_text(encoding="utf-8")
    assert "ULTIMA_PUBLICACION_UNA if d.grupo.fechas | length == 1" in plantilla


def test_las_dos_preguntas_son_botones_secundarios():
    plantilla = (__import__("pathlib").Path(__file__).parent.parent / "web/plantillas/_edicto_cuerpo.html").read_text(encoding="utf-8")
    assert 'class="boton secundario boton-accion" data-pj-que' in plantilla
    assert 'class="boton boton-accion" data-pj-que' not in plantilla

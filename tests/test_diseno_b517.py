"""B517 (26/10/2026, revisión de diseño; el responsable aprobó las mejoras 4, 5, 6 y 9): el formulario, los botones, la cuenta y la baja.

(1) El error del servidor va DENTRO de la tarjeta, justo arriba del campo que falló; el campo se marca y recibe el foco (`autofocus`); sigue el `role="alert"` y el `aria-describedby` de B507.
(2) El botón lleno, un escalón más (15 px, peso medio); los demás siguen en 13 (lo mide `tests/test_botones_todo_el_sitio.py` con Chromium; acá, que la regla esté).
(3) El chip del número de expediente, en `--t-sm`.
(4) La cuenta, con sede y último movimiento (en `tests/test_cuenta.py`). (5) La baja nombra el expediente, y el bloque de borrar se separa.
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import _base_css
import pathlib
import re

import pytest

import politicas
from tests.test_alta import montar, pendiente, RepoFalso, IUE  # noqa: F401  (fixture)
from tests.test_web import montar as montar_web, _montar_edicto  # noqa: F401  (fixture)

BASE = _base_css.leer((pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas" / "base.html"))


@pytest.fixture
def abierta(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)


def _posiciones(html, *claves):
    return [html.index(c) for c in claves]


def test_el_error_de_un_campo_va_dentro_del_formulario_justo_arriba_de_ese_campo(montar, abierta):
    cliente, *_ = montar()
    html = cliente.post("/alta", data={"email": "sin-arroba", "iue": IUE, "desde": "0"}).get_data(as_text=True)
    form, error, campo_iue, campo_email = _posiciones(html, '<form method="post" action="/alta"', 'id="error-alta"', 'id="iue"', 'id="email"')
    assert form < error < campo_email, "el error de la dirección va dentro del formulario y arriba de la dirección"
    assert campo_iue < error, "y NO arriba del número, que no falló"
    assert html.count('id="error-alta"') == 1, "un solo bloque de error"
    # el campo que falló recibe el foco y el otro no
    assert re.search(r'<input[^>]*id="email"[^>]*autofocus', html, re.S) and not re.search(r'<input[^>]*id="iue"[^>]*autofocus', html, re.S)


def test_el_error_del_numero_va_arriba_del_numero(montar, abierta):
    cliente, *_ = montar()
    html = cliente.post("/alta", data={"email": "a@ej.uy", "iue": "esto no es un número", "desde": "0"}).get_data(as_text=True)
    form, error, campo_iue = _posiciones(html, '<form method="post" action="/alta"', 'class="destacado error-campo"', 'id="iue"')
    assert form < error < campo_iue


def test_un_error_que_no_es_de_un_campo_sale_arriba_del_primero_y_no_marca_ni_enfoca_ninguno(montar, abierta):
    cliente, *_ = montar()
    html = cliente.post("/alta", data={"email": "a@ej.uy", "iue": IUE, "desde": "0", "sitio": "x"}).get_data(as_text=True)
    form, error, campo_iue = _posiciones(html, '<form method="post" action="/alta"', 'class="destacado error-campo"', 'id="iue"')
    assert form < error < campo_iue
    assert not re.search(r'<input[^>]*aria-invalid="true"', html) and not re.search(r"<input[^>]*autofocus", html)


def test_el_error_de_edictos_tambien_va_dentro_de_la_tarjeta(montar, abierta):
    cliente, *_ = montar()
    html = cliente.post("/edictos/alta", data={"email": "sin-arroba", "apellidos": "Inventado Ejemplo", "nombres": "Ana", "desde": "0"}).get_data(as_text=True)
    form, error, campo = _posiciones(html, '<form method="post" action="/edictos/alta"', 'class="destacado error-campo"', 'id="email"')
    assert form < error < campo


def test_el_campo_con_error_lleva_borde_y_los_botones_y_el_chip_siguen_la_regla_nueva():
    assert 'input[aria-invalid="true"] { border: 2px solid var(--realce-barra); }' in BASE
    # B653 REHECHA: la letra del botón es UNA (16 px en seminegrita, `--btn-letra`) y vive en `button, .boton`
    assert re.search(r"\nbutton, \.boton \{[^}]*font-size: var\(--btn-letra\);\s*font-weight: var\(--peso-medio\);", BASE)
    assert "body.portada button, body.portada .boton" not in BASE, "B603: la portada nueva tiene sus botones propios (`.px-boton`)"
    assert re.search(r"\.iue \{.*?font: var\(--peso-medio\) var\(--t-sm\)/1\.4", BASE, re.S), "el chip del número en --t-sm"


# --- (5) la baja ----------------------------------------------------------------

def _app_con_baja(montar_web, monkeypatch, alias="el de mamá"):
    from tests.test_web import fila
    cliente, repo = montar_web(fila(tipo="baja", alias=alias, iue="1-12345/2025"))
    return cliente, repo


def test_la_baja_nombra_el_expediente_con_su_alias_y_su_numero_y_separa_el_bloque_de_borrar(montar_web, monkeypatch):
    cliente, _ = _app_con_baja(montar_web, monkeypatch)
    html = " ".join(cliente.get("/b/tok").get_data(as_text=True).split())
    assert "Es el que seguís como «el de mamá» (1-12345/2025)." in html
    assert "Dejaremos de seguir este expediente" in html
    assert '<section class="otra-puerta">' in html and html.index("Sí, dejá de seguirlo") < html.index('<section class="otra-puerta">')


def test_la_baja_hecha_dice_donde_volver_a_cargarlo_y_no_a_quien_escribir():
    import textos
    # B951: la vuelta por canal (B705, primera tanda); B698: con el correo prendido, las dos.
    assert "en Telegram, mandale el número al bot; por correo, cargalo en expe.com.uy." in " ".join(textos.BAJA_HECHA.split())
    assert "escribinos" not in textos.BAJA_HECHA

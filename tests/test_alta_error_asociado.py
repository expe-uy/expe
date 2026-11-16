"""B507 (26/10/2026, hallado en B503): el error que devuelve el servidor en el alta, asociado al campo que falló.

El bloque de error salía como un `div` sin rol y el campo no sabía que tenía un error: un lector de pantalla no lo anunciaba y quien
lo usa no sabía a qué campo corregir. Ahora el bloque es `role="alert"` con un `id`, y el campo que falló lleva `aria-invalid` y
`aria-describedby` apuntando a ese `id`. Los otros campos NO se marcan, y un error que no es de un campo (el filtro contra
programas) no marca ninguno. Los textos de los errores no cambian. LA PÁGINA SE ESCRIBE ACÁ y no se lee de `textos` (14.3).
"""
import re

import pytest

import politicas
from tests.test_alta import montar, IUE  # noqa: F401  (fixture)

IUE_MAL = "esto no es un número"


def _campo(cuerpo, nombre):
    """La etiqueta `<input>` del campo, o None."""
    m = re.search(r'<input[^>]*\bname="%s"[^>]*>' % nombre, cuerpo)
    return m.group(0) if m else None


def _marcado(cuerpo, nombre):
    tag = _campo(cuerpo, nombre)
    return bool(tag) and 'aria-invalid="true"' in tag and re.search(r'aria-describedby="error-alta[ "]', tag) is not None


@pytest.fixture
def abierta(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)


def test_el_bloque_de_error_es_una_alerta_con_su_id(montar, abierta):
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta", data={"email": "sin-arroba", "iue": IUE, "desde": "0"}).get_data(as_text=True)
    assert 'id="error-alta"' in cuerpo and 'role="alert"' in cuerpo


@pytest.mark.parametrize("datos, campo, otros", [
    ({"email": "sin-arroba", "iue": IUE, "desde": "0"}, "email", ["iue"]),
    ({"email": "a@ej.uy", "iue": IUE_MAL, "desde": "0"}, "iue", ["email"]),
])
def test_el_alta_de_expedientes_marca_el_campo_que_fallo_y_no_los_otros(montar, abierta, datos, campo, otros):
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta", data=datos).get_data(as_text=True)
    assert _marcado(cuerpo, campo)
    assert not any(_marcado(cuerpo, o) for o in otros)


@pytest.mark.parametrize("datos, campo", [
    ({"email": "sin-arroba", "apellidos": "Inventado Ejemplo", "nombres": "Ana", "desde": "0"}, "email"),
    ({"email": "a@ej.uy", "apellidos": "", "nombres": "", "desde": "0"}, "apellidos"),
])
def test_el_alta_de_edictos_marca_el_campo_que_fallo(montar, abierta, datos, campo):
    cliente, *_ = montar()
    cuerpo = cliente.post("/edictos/alta", data=datos).get_data(as_text=True)
    assert 'role="alert"' in cuerpo and _marcado(cuerpo, campo)


def test_con_resultado_primero_el_error_de_la_busqueda_marca_su_campo(montar, abierta, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE_MAL, "desde": "0"}).get_data(as_text=True)
    assert 'role="alert"' in cuerpo and _marcado(cuerpo, "iue")
    cuerpo = cliente.post("/edictos/alta/buscar", data={"apellidos": "", "nombres": "", "desde": "0"}).get_data(as_text=True)
    assert 'role="alert"' in cuerpo and _marcado(cuerpo, "apellidos")


def test_un_error_que_no_es_de_un_campo_no_marca_ninguno(montar, abierta):
    """El filtro contra programas (campo trampa) no es un error de un campo: se anuncia, pero no se marca nada como inválido."""
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta", data={"email": "a@ej.uy", "iue": IUE, "desde": "0", "sitio": "x"}).get_data(as_text=True)
    assert 'role="alert"' in cuerpo
    assert not re.search(r'<input[^>]*aria-invalid="true"', cuerpo)


def test_sin_error_no_hay_alerta_ni_campos_marcados(montar, abierta):
    cliente, *_ = montar()
    cuerpo = cliente.get("/alta").get_data(as_text=True)
    assert 'role="alert"' not in cuerpo and not re.search(r'<input[^>]*aria-invalid="true"', cuerpo)

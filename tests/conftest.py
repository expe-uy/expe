"""Ninguna prueba lee el Llavero real de quien la corre (B449): con la clave guardada, una prueba de
«sin clave» pasaría o fallaría según la Mac. `EXPE_LLAVERO_CMD=false` = el Llavero siempre vacío."""
import pytest


@pytest.fixture(autouse=True)
def _llavero_vacio(monkeypatch):
    monkeypatch.setenv("EXPE_LLAVERO_CMD", "false")


@pytest.fixture(autouse=True)
def _resultado_primero_apagado_por_defecto(monkeypatch):
    """B576 (29/10/2026): `ALTA_RESULTADO_PRIMERO` vale True en producción, y casi todos los tests del alta son del flujo de siempre (el correo primero).
    Acá nace APAGADA para la suite; el test que la necesita la prende a mano, y el valor de producción lo prueba `tests/test_b576_resultado_primero.py`
    llamando a `politicas._alta_resultado_primero({})`, no leyendo este atributo."""
    import politicas
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)

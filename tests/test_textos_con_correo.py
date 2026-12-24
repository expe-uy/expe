"""B447 (T4, 21/10/2026): tres textos cambian el día que se prende el alta por correo, atados al MISMO
interruptor (`politicas.ALTA_WEB_ACTIVA`). Apagado se ven los de hoy; prendido, los nuevos."""
import importlib

import pytest

import politicas
import textos

P_TELEGRAM = "¿Por qué usan Telegram en vez de WhatsApp?"
P_EDICTOS = "¿Cómo funcionan la búsqueda y la búsqueda de edictos?"


@pytest.fixture
def con_correo(monkeypatch):
    """`textos` recargado con el interruptor prendido, y vuelto a su estado al terminar."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    importlib.reload(textos)
    try:
        yield textos
    finally:
        monkeypatch.undo()
        importlib.reload(textos)


def _respuesta(mod, pregunta):
    return dict(mod._CON_EDICTOS_PLANA)[pregunta]


from tests.test_web import fila, montar  # noqa: E402,F401  (fixtures)


@pytest.mark.usefixtures("llaves_apagadas")
def test_la_portada_elige_el_texto_segun_el_interruptor(montar, monkeypatch):
    cliente, _ = montar(fila())
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    apagado = cliente.get("/").get_data(as_text=True)
    assert textos.PORTADA_POR_AHORA in apagado and textos.PORTADA_POR_AHORA_CON_CORREO not in apagado
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    prendido = cliente.get("/").get_data(as_text=True)
    assert textos.PORTADA_POR_AHORA_CON_CORREO in prendido and textos.PORTADA_POR_AHORA not in prendido


def _norm(s):
    return " ".join(s.split())

"""B447 (T4, 21/10/2026): tres textos cambian el día que se prende el alta por correo, atados al MISMO
interruptor (`politicas.ALTA_WEB_ACTIVA`). Apagado se ven los de hoy; prendido, los nuevos."""
import importlib

import pytest

import politicas
import textos

P_TELEGRAM = "¿Por qué usan Telegram en vez de WhatsApp?"
P_EDICTOS = "¿Cómo funcionan la búsqueda y la vigilancia de edictos?"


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


@pytest.mark.usefixtures("textos_apagados")
def test_apagado_se_ven_los_textos_de_hoy():
    assert textos._CON_CORREO is False
    assert "el aviso por correo está en preparación" in " ".join(_respuesta(textos, P_TELEGRAM).split())
    assert "Búsqueda (/buscar_edictos)" in _respuesta(textos, P_EDICTOS)
    assert "en preparación" in textos.PORTADA_POR_AHORA


def test_prendido_se_ven_los_nuevos_y_ninguno_dice_en_preparacion(con_correo):
    t = con_correo
    assert t._CON_CORREO is True
    tg = " ".join(_respuesta(t, P_TELEGRAM).split())
    assert tg.endswith("Si preferís no usar Telegram, también te avisamos por correo.")
    assert "en preparación" not in tg
    ed = _respuesta(t, P_EDICTOS)
    assert "Búsqueda (/" not in ed and "Vigilancia (/" not in ed, "los comandos salen de los títulos"
    assert "En el bot son /buscar_edictos y /vigilar; en la web, desde la" in " ".join(ed.split())
    assert "(https://expe.com.uy/edictos/alta)" in ed
    assert t.PORTADA_POR_AHORA_CON_CORREO == "Te avisamos por Telegram o por correo, como prefieras."
    assert "en preparación" not in t.PORTADA_POR_AHORA_CON_CORREO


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

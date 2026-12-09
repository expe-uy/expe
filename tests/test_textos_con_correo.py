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
    # B936: el comando ya no va en el título de la búsqueda, y con el bot sin anunciar no se nombra Telegram.
    assert "Búsqueda: revisa en el momento" in " ".join(_respuesta(textos, P_EDICTOS).split())
    assert "/buscar_edictos" not in _respuesta(textos, P_EDICTOS)
    assert "en preparación" in textos.PORTADA_POR_AHORA


def test_prendido_se_ven_los_nuevos_y_ninguno_dice_en_preparacion(con_correo):
    t = con_correo
    assert t._CON_CORREO is True
    tg = " ".join(_respuesta(t, P_TELEGRAM).split())
    assert tg.endswith("sin costo, varias veces al día.")  # B1062: la oferta del correo la hace su propia pregunta
    assert "correo" not in tg and "en preparación" not in tg
    ed = _respuesta(t, P_EDICTOS)
    assert "Búsqueda (/" not in ed and "Vigilancia (/" not in ed, "los comandos salen de los títulos"
    assert "En la web, las dos se piden desde la" in " ".join(ed.split())  # B936
    assert "En Telegram, escribí /buscar_edictos para buscar y /vigilar para vigilar." in " ".join(ed.split())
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


def test_b1061_las_cinco_respuestas_traen_las_dos_mitades_con_el_correo_prendido(con_correo):
    """B1061: con el correo prendido, las preguntas 1 a 5 de la FAQ dicen también lo del correo."""
    t = con_correo
    r = lambda p: " ".join(_respuesta(t, p).split())  # noqa: E731
    p1 = r("¿Tengo que crear una cuenta o registrarme con contraseña?")
    assert "por correo, con escribir tu dirección" in p1 and "por correo, lo pedís desde el enlace" in p1
    assert "por correo, lo elegís en «Tus expedientes»" in r("¿Me van a avisar de cada movimiento que tenga el expediente?")
    assert "Telegram y el correo son cuentas separadas: borrar una no borra la otra." in r(
        "¿Cómo me doy de baja y borro todos mis datos?")
    assert "Por correo, queda activo cuando tocás el enlace" in r("¿Cómo sé si el seguimiento ya quedó activo?")
    assert "por correo, en «Tus expedientes»" in r(t.PREGUNTA_AUDIENCIAS)


@pytest.mark.usefixtures("textos_apagados")
def test_b1062_la_pregunta_del_correo_no_sale_con_el_correo_apagado():
    assert textos._CON_CORREO is False
    assert textos.PREGUNTA_CORREO not in dict(textos._CON_EDICTOS_PLANA)
    assert all(textos.PREGUNTA_CORREO != p for p, _ in textos.FAQ)


def test_b1062_la_pregunta_del_correo_sale_despues_de_la_1_y_en_la_lista_agrupada(con_correo):
    t = con_correo
    preguntas = [p for p, _ in t._CON_EDICTOS_PLANA]
    # «Después de la 1» de PREGUNTA-B704 es la de la cuenta; pegada a «¿Qué es expe?» corría la de Expe+ (B720).
    assert preguntas[preguntas.index(t.PREGUNTA_CORREO) - 1] == "¿Tengo que crear una cuenta o registrarme con contraseña?"
    assert "Tus expedientes" in dict(t._CON_EDICTOS_PLANA)[t.PREGUNTA_CORREO]
    assert any(t.PREGUNTA_CORREO in [p for p, _ in pares] for _, pares in t.FAQ_CON_EDICTOS_AGRUPADA)
    assert (t.PREGUNTA_CORREO, ) == tuple(p for p, _ in t.FAQ_CON_EDICTOS if p == t.PREGUNTA_CORREO)


def _norm(s):
    return " ".join(s.split())


@pytest.mark.usefixtures("textos_apagados")
def test_b1079_la_faq_de_audiencias_no_niega_el_recordatorio_sin_correo():
    r = _norm(_respuesta(textos, textos.PREGUNTA_AUDIENCIAS))
    assert "El aviso que te mandamos no la trae" not in r
    assert ("El aviso de un movimiento no la trae: está en la resolución. Si pediste que te la recordemos, "
            "el recordatorio sí trae el día, la hora y el juzgado.") in r


def test_b1079_la_faq_de_audiencias_no_niega_el_recordatorio_con_correo(con_correo):
    r = _norm(_respuesta(con_correo, con_correo.PREGUNTA_AUDIENCIAS))
    assert "El aviso que te mandamos no la trae" not in r
    assert "el recordatorio sí trae el día, la hora y el juzgado." in r

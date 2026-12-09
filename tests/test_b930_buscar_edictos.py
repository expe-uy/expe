"""B930 (bandeja 26/11/2026 14:00, auditoría de Telegram con la usuaria externa): la búsqueda de edictos del bot.

Contra Postgres y por el adaptador entero, como `test_b712_botones_viejos`: lo que se prueba es lo que la persona toca.
Los nombres son inventados (R5)."""
import pytest

import politicas
import textos
from bot import repositorio as bot_repo
from bot import sesion
from telegram import adaptador
from tests.test_b712_botones_viejos import API, _boton, _mensaje, _sin_pj, _toque
from tests.test_integracion import base  # noqa: F401


@pytest.fixture
def sin_disparo(monkeypatch):
    # La búsqueda se dispara en otro proceso; en el test no se lanza nada.
    monkeypatch.setattr(sesion, "_disparar_busqueda", lambda: None)


def _hasta_confirmar(conn, monkeypatch, apellidos, nombres):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    api = API()
    adaptador.procesar(conn, api, _mensaje("/start edictos", 1), _sin_pj)
    adaptador.procesar(conn, api, _toque(_boton(api, textos.BOTON_EDICTOS_CUAL_BUSCAR), 2), _sin_pj)
    assert textos.EDICTOS_PREGUNTA_APELLIDOS in api.enviados[-1][0]
    adaptador.procesar(conn, api, _mensaje(apellidos, 3), _sin_pj)
    adaptador.procesar(conn, api, _mensaje(nombres, 4), _sin_pj)
    assert "¿Está bien escrito?" in api.enviados[-1][0]
    return api


def _uid(conn):
    return conn.execute("select usuario_id from destinos where tipo = 'telegram'").fetchone()[0]


def test_corregir_el_nombre_vuelve_a_pedirlo_sin_gastar_nada(base, monkeypatch, sin_disparo):
    api = _hasta_confirmar(base, monkeypatch, "Pérezz Gómez", "Ana")
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_EDICTOS_CORREGIR), 5), _sin_pj)
    assert textos.EDICTOS_PREGUNTA_APELLIDOS in api.enviados[-1][0]
    uid = _uid(base)
    assert sesion.eleccion_vigente(bot_repo.estado(base, uid)) == sesion.EDICTOS_APELLIDOS
    assert sesion.edictos_modo(bot_repo.estado(base, uid)) == "buscar"
    assert not bot_repo.busquedas_edictos(base, uid), "corregir no cuenta como búsqueda"
    assert not bot_repo.nombres_vigilados(base, uid), "corregir no guarda el nombre"
    # Y se sigue hasta el final con el nombre bien escrito: el «Sí» sí la pide.
    adaptador.procesar(base, api, _mensaje("Pérez Gómez", 6), _sin_pj)
    adaptador.procesar(base, api, _mensaje("Ana", 7), _sin_pj)
    assert "Ana Pérez Gómez" in api.enviados[-1][0]
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_BUSCAR_EDICTOS_SI), 8), _sin_pj)
    assert len(bot_repo.busquedas_edictos(base, uid)) == 1


def test_corregir_de_una_confirmacion_vieja_no_reabre_nada(base, monkeypatch, sin_disparo):
    """El botón lleva la marca de la pregunta: cancelada, tocarlo no vuelve a arrancar la búsqueda."""
    api = _hasta_confirmar(base, monkeypatch, "Pérez Gómez", "Ana")
    corregir = _boton(api, textos.BOTON_EDICTOS_CORREGIR)
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_EDICTOS_NO), 5), _sin_pj)
    assert api.enviados[-1][0] == textos.BUSCAR_EDICTOS_NO_PEDIDA
    adaptador.procesar(base, api, _toque(corregir, 6), _sin_pj)
    assert textos.EDICTOS_PREGUNTA_APELLIDOS not in api.enviados[-1][0]
    assert sesion.eleccion_vigente(bot_repo.estado(base, _uid(base))) is None


def test_sin_archivo_dice_que_no_se_hizo_que_se_hace_sola_y_que_llega_el_resultado():
    t = " ".join(textos.BUSCAR_EDICTOS_PEDIDA_SIN_ARCHIVO.split())
    assert "todavía no la pudimos hacer" in t
    assert "la hacemos sola" in t
    assert "aparezca tu nombre o no" in t
    assert "Todavía no tenemos esas publicaciones" not in t


def test_la_eleccion_dice_que_se_puede_seguir_mirando_sin_un_tope_que_no_es():
    """«Es una sola vez» junto a «te pueden dar por notificado» asustaba, y además el cupo real es de varias por mes
    (`politicas.TRAMOS_BUSQUEDAS_EDICTOS`): el texto dice cómo mira la búsqueda y no un tope."""
    assert "Es una sola vez" not in textos.EDICTOS_CUAL
    assert "Miramos una vez; si querés que sigamos mirando, tocá «Avisarme si aparece»." in textos.EDICTOS_CUAL
    assert f"«{textos.BOTON_EDICTOS_CUAL_SEGUIR}»" in textos.EDICTOS_CUAL

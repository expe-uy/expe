"""B1125 (el responsable, 04/12/2026 03:12): lo que se vio mal al recorrer la web y el correo enteros. Datos inventados (R5)."""
import pathlib

import pytest

import politicas
import textos
from sender import html_correo
from tests import test_web
from tests.test_alta import montar  # noqa: F401  (fixture)
from tests.test_alta_edictos_resultado_primero import puerta  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
# La fixture de `test_web` se llama igual que la del alta: entra con otro nombre.
montar_web = pytest.fixture(name="montar_web")(test_web.montar.__wrapped__)


def test_la_puerta_de_edictos_es_una_eleccion_sin_nada_elegido(montar, puerta, monkeypatch):
    for llave in ("BOT_PUBLICO", "ALTA_WEB_ACTIVA", "ALTA_RESULTADO_PRIMERO"):
        monkeypatch.setattr(politicas, llave, True)
    cliente, *_ = montar()
    html = cliente.get("/edictos/alta").get_data(as_text=True)
    assert html.count('aria-pressed="false"') == 2 and 'aria-pressed="true"' not in html
    assert '<div id="paso-telegram" class="paso-telegram" hidden>' in html
    assert '<div id="formulario-correo" class="formulario-correo" hidden>' in html
    assert "Con correo," not in html


def test_el_correo_para_recibir_el_edicto_tiene_un_boton_que_dice_que_hace():
    link = "https://ejemplo.invalid/edictos/alta/verificar/tok/detalle"
    boton = html_correo._boton(link, None)
    assert ">Confirmar dirección de correo</a>" in boton and textos.CORREO_BOTON_POR_DEFECTO not in boton


@pytest.mark.parametrize("canales,texto", [({"email"}, "BAJA_HECHA_CORREO"), ({"telegram"}, "BAJA_HECHA")])
def test_la_baja_hecha_nombra_solo_los_caminos_de_la_cuenta(montar_web, monkeypatch, canales, texto):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    cliente, repo = montar_web(test_web.fila(tipo="baja", vence_at=None, usuario_id=1))
    monkeypatch.setattr(repo, "tipos_de_destino", lambda conn, usuario_id: canales, raising=False)
    html = cliente.post("/b/tok").get_data(as_text=True)
    assert " ".join(getattr(textos, texto).split("\n\n")[1].split()) in " ".join(html.split())


def test_la_baja_de_una_cuenta_de_correo_no_habla_de_telegram():
    assert "Telegram" not in textos.BAJA_HECHA_CORREO and "bot" not in textos.BAJA_HECHA_CORREO
    assert textos.BAJA_HECHA_CORREO.endswith("Si más adelante querés volver a seguirlo, cargalo en expe.com.uy.")
    assert textos.BAJA_HECHA_CORREO.split("\n\n")[0] == textos.BAJA_HECHA.split("\n\n")[0]


def test_la_pregunta_de_otros_edictos_no_queda_pegada_al_titulo_siguiente():
    assert 'class="ofrecer-avisos"' in (RAIZ / "web/plantillas/edicto.html").read_text(encoding="utf8")
    assert ".ofrecer-avisos {" in (RAIZ / "web/static/base.css").read_text(encoding="utf8")

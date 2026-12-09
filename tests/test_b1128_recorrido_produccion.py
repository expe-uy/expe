"""B1128 a B1130 (bandeja, 04/12/2026 06:30): lo que se vio al recorrer producción. Datos inventados (R5)."""
import pytest

import politicas
from sender import transporte
from tests import test_alta, test_alta_edictos_resultado_primero as rp, test_edictos_apagar_web as apagar
from tests.test_alta import montar  # noqa: F401  (fixture)
from tests.test_alta_edictos_resultado_primero import archivo_con, puerta  # noqa: F401  (fixtures)

cliente_apagar = pytest.fixture(name="cliente_apagar")(apagar.cliente.__wrapped__)
LINK = "https://expe.com.uy/e/tok/apagar"


def _mensajes():
    return (transporte.armar_mensaje("a@expe.invalid", "b@ej.uy", "Asunto", f"Hola\n{LINK}", LINK),
            transporte.armar_mensaje_simple("a@expe.invalid", "b@ej.uy", "Asunto", f"Hola\n{LINK}"))


def test_b1129_todos_los_correos_declaran_el_idioma():
    for m in _mensajes():
        assert m["Content-Language"] == "es"
        assert '<html lang="es">' in m.get_body(("html",)).get_content()


def test_b1128_el_sender_no_pide_un_conjunto_de_configuracion():
    """El seguimiento de clics envuelve el enlace, y el token es una credencial: el sender no elige conjunto (el apagado es de la cuenta de SES)."""
    pedidos = []

    class Cliente:
        def send_raw_email(self, **kwargs):
            pedidos.append(kwargs)
            return {"MessageId": "m"}

    for m in _mensajes():
        assert transporte.TransporteSES(cliente=Cliente()).enviar(m).ok
        assert m["X-SES-CONFIGURATION-SET"] is None
    assert [list(p) for p in pedidos] == [["RawMessage"], ["RawMessage"]]


def _listo(montar, monkeypatch, cubierta):
    for llave in ("ALTA_WEB_ACTIVA", "ALTA_RESULTADO_PRIMERO", "EDICTOS_ACTIVO"):
        monkeypatch.setattr(politicas, llave, True)
    bot = test_alta.BotRepoFalso()
    bot.ventana_edictos_cubierta = lambda conn, hoy: cubierta
    cliente, *_ = montar(repo=test_alta.RepoFalso(test_alta.pendiente_edictos()), bot_repo=bot)
    return " ".join(cliente.post("/edictos/alta/verificar/tok").get_data(as_text=True).split())


def test_b1130a_sin_resultados_no_promete_el_detalle_de_lo_encontrado(montar, monkeypatch):
    html = _listo(montar, monkeypatch, True)
    assert "Hasta hoy no apareció. Te escribimos si aparece uno." in html
    assert "detalle de lo que encontramos" not in html


def test_b1130a_sin_las_publicaciones_enteras_no_dice_que_no_aparecio(montar, monkeypatch):
    html = _listo(montar, monkeypatch, False)
    assert "no apareció" not in html and "Todavía no tenemos las publicaciones" in html


def test_b1130b_el_resultado_llega_con_el_correo_ya_elegido(montar, puerta, archivo_con, monkeypatch):
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    cliente, *_ = montar()
    assert '<input type="hidden" name="medio" value="correo">' in cliente.get("/edictos/alta").get_data(as_text=True)
    html = cliente.post("/edictos/alta/buscar", data={**rp._buscar(), "medio": "correo"}).get_data(as_text=True)
    assert html.count('aria-pressed="true"') == 1 and '<div id="formulario-correo" class="formulario-correo">' in html
    sin_elegir = cliente.post("/edictos/alta/buscar", data=rp._buscar()).get_data(as_text=True)
    assert 'aria-pressed="true"' not in sin_elegir and '<div id="formulario-correo" class="formulario-correo" hidden>' in sin_elegir


@pytest.mark.parametrize("solo,no", [(None, "No, seguir vigilándolo"), (True, "No, no borrarlo")])
def test_b1130c_la_baja_se_entiende_y_tiene_como_volver(cliente_apagar, solo, no):
    c, repo = cliente_apagar()
    repo.rastreo_edictos_hecho = lambda conn, seg_id: True
    repo.busqueda_sin_vigilar = lambda conn, aviso_id: solo
    html = c.get("/e/tok/apagar").get_data(as_text=True)
    assert f'href="/">{no}</a>' in html
    assert "Si después querés volver a buscar este nombre, cuenta como una búsqueda nueva." in html
    assert "no te devuelve la búsqueda" not in html and repo.apagados == []


def test_b1130d_la_baja_hecha_no_repite_el_titulo(cliente_apagar):
    c, _ = cliente_apagar()
    html = c.post("/e/tok/apagar").get_data(as_text=True)
    assert "<p>Borramos el nombre.</p>" in html
    assert html.split("<main", 1)[1].count("dejamos de vigilarlo") == 1, "solo el título"

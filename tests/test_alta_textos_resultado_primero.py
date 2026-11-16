"""B514 (26/10/2026, revisión de diseño, hallazgos 11, 12, 17 y 21): los textos del alta cuando la persona YA VIO el resultado.

Con `ALTA_RESULTADO_PRIMERO` prendido ninguna pantalla ni correo del alta dice «todavía no buscamos», «buscaremos» ni «buscar el expediente» en el flujo de
edictos; con la llave apagada, los textos de hoy sin cambio. LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import pytest

import politicas
from tests.test_alta import montar, pendiente, pendiente_edictos, RepoFalso, IUE  # noqa: F401  (fixture)

PROHIBIDAS = ("todavía no buscamos", "todavía no empezamos a buscar", "buscaremos", "buscar el expediente", "buscar mi expediente")


def _plano(t):
    return " ".join(t.split()).lower()


def _cuerpo(msg):
    try:
        return msg.get_body(preferencelist=("plain",)).get_content()
    except Exception:
        return str(msg)


@pytest.fixture
def prendida(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)


@pytest.fixture
def apagada(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)


def _sin_lo_prohibido(texto, donde):
    for p in PROHIBIDAS:
        assert p not in _plano(texto), f"{donde} dice «{p}»"


# --- con la llave prendida --------------------------------------------------

def test_expediente_el_correo_pedido_la_verificacion_y_el_reconocer_ya_no_dicen_que_no_buscamos(montar, prendida):
    cliente, repo, _, transp = montar(repo=RepoFalso(pendiente=pendiente()))
    pedida = cliente.post("/alta", data={"iue": IUE, "email": "a@ej.uy", "desde": "0"}).get_data(as_text=True)
    # B597 (H9): ya no dice «no guardamos lo que buscaste», que era falso: se guarda hasta que se verifica o vence, y dice cuándo se borra.
    assert "no guardamos lo que buscaste" not in _plano(pedida)
    assert "borramos lo que buscaste y tu correo" in _plano(pedida)
    _sin_lo_prohibido(pedida, "ALTA_PEDIDA")
    correo = _cuerpo(transp.enviados[0])
    assert "hola, somos expe." in _plano(correo) and "si vos no iniciaste la solicitud, ignorá este mensaje." in _plano(correo)   # B651: el texto del responsable
    _sin_lo_prohibido(correo, "el correo de verificación")
    enlace = cliente.get("/alta/verificar/tok").get_data(as_text=True)
    assert "Confirmá que es tu expediente" in enlace and "Ver mi expediente" in enlace
    assert "volvemos a consultar el expediente" in _plano(enlace) and "para que confirmes que es el tuyo" in _plano(enlace)
    _sin_lo_prohibido(enlace, "la página del enlace")
    reconocer = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert "<h1>¿Es tu expediente?</h1>" in reconocer
    assert "¿Es el que estás buscando?" not in reconocer


def test_edictos_el_pedido_el_correo_y_el_listo_dicen_lo_que_pasa(montar, prendida):
    cliente, repo, bot_repo, transp = montar(repo=RepoFalso(pendiente_edictos()))
    pedida = cliente.post("/edictos/alta", data={"apellidos": "Inventado Ejemplo", "nombres": "Ana", "email": "a@ej.uy", "desde": "0"}).get_data(as_text=True)
    assert "si no entrás, no vigilamos ningún nombre y en 72 horas borramos lo que buscaste y tu correo" in _plano(pedida)
    assert "no guardamos lo que buscaste" not in _plano(pedida)
    _sin_lo_prohibido(pedida, "el pedido de edictos")
    correo = _cuerpo(transp.enviados[0])
    assert "te ayudamos a buscar nombres en los edictos que publica el poder judicial" in _plano(correo)   # B651: el texto del responsable
    assert "Inventado" not in correo and "Ana" not in correo, "R8: el correo no lleva el nombre buscado"
    _sin_lo_prohibido(correo, "el correo de edictos")
    listo = cliente.post("/edictos/alta/verificar/tok").get_data(as_text=True)
    assert "Listo, lo vigilamos" in listo and "con el detalle de lo que encontramos" in _plano(listo)
    assert "Listo, lo buscamos" not in listo


def test_el_resultado_usa_el_mismo_titulo_que_el_reconocer_y_avisa_del_correo(montar, prendida):
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"}).get_data(as_text=True)
    assert "<h1>Encontramos el expediente</h1>" in cuerpo, "B653: sin el punto de Telegram"
    plano = _plano(cuerpo)
    assert plano.index("te mandamos un correo para confirmar la dirección.") < plano.index("si no dejás tu correo, no guardamos lo que buscaste")


# --- con la llave apagada: los de hoy, sin cambio ---------------------------

def test_con_la_llave_apagada_los_textos_son_los_de_hoy(montar, apagada):
    cliente, repo, _, transp = montar(repo=RepoFalso(pendiente=pendiente()))
    pedida = cliente.post("/alta", data={"iue": IUE, "email": "a@ej.uy", "desde": "0"}).get_data(as_text=True)
    assert "todavía no empezamos a buscar el expediente" in _plano(pedida)
    assert "si vos no iniciaste la solicitud, ignorá este mensaje." in _plano(_cuerpo(transp.enviados[0]))   # B651: el mismo correo con la llave apagada
    enlace = cliente.get("/alta/verificar/tok").get_data(as_text=True)
    assert "Buscaremos tu expediente" in enlace and "Buscar mi expediente" in enlace
    reconocer = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert "<h1>Encontramos un expediente</h1>" in reconocer and "¿Es el que estás buscando?" in reconocer


def test_con_la_llave_apagada_el_listo_de_edictos_es_el_de_hoy(montar, apagada):
    cliente, *_ = montar(repo=RepoFalso(pendiente_edictos()))
    listo = cliente.post("/edictos/alta/verificar/tok").get_data(as_text=True)
    assert "Listo, lo vigilamos" in listo and "Cuando terminemos la búsqueda" in listo

"""B514 (26/10/2026, revisión de diseño, hallazgos 11, 12, 17 y 21): los textos del alta cuando la persona YA VIO el resultado.

Con `ALTA_RESULTADO_PRIMERO` prendido ninguna pantalla ni correo del alta dice «todavía no buscamos», «buscaremos» ni «buscar el expediente» en el flujo de
edictos; con la llave apagada, los textos de hoy sin cambio. LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import pytest

import politicas
import textos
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

def test_edictos_el_pedido_el_correo_y_el_listo_dicen_lo_que_pasa(montar, prendida):
    cliente, repo, bot_repo, transp = montar(repo=RepoFalso(pendiente_edictos()))
    pedida = cliente.post("/edictos/alta", data={"apellidos": "Inventado Ejemplo", "nombres": "Ana", "email": "a@ej.uy", "desde": "0"}).get_data(as_text=True)
    # B700: dos frases, a dónde se mandó y qué hacer; los plazos y el spam no van en la pantalla.
    assert all(_plano(p) in _plano(pedida) for p in textos.ALTA_PEDIDA.split("\n\n"))
    assert "horas" not in _plano(pedida)
    assert "no guardamos lo que buscaste" not in _plano(pedida)
    _sin_lo_prohibido(pedida, "el pedido de edictos")
    correo = _cuerpo(transp.enviados[0])
    # B651: el texto del responsable, con «tu nombre (o el que escribiste)» desde B939 (bandeja 26/11/2026 15:10)
    assert "te ayudamos a buscar tu nombre (o el que escribiste) en los edictos que publica el poder judicial" in _plano(correo)
    assert "Inventado" not in correo and "Ana" not in correo, "R8: el correo no lleva el nombre buscado"
    _sin_lo_prohibido(correo, "el correo de edictos")
    listo = cliente.post("/edictos/alta/verificar/tok").get_data(as_text=True)
    assert "Listo, lo buscamos" in listo and "con el detalle de lo que encontramos" not in _plano(listo)


def test_el_resultado_usa_el_mismo_titulo_que_el_reconocer_y_avisa_del_correo(montar, prendida):
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"}).get_data(as_text=True)
    assert "<h1>Encontramos el expediente</h1>" in cuerpo, "B653: sin el punto de Telegram"
    # B1344: el formulario ya no anuncia el correo ni la dirección IP; lo dicen la pantalla siguiente y /privacidad.
    assert "te mandamos un correo para confirmar" not in _plano(cuerpo) and "la dirección ip" not in _plano(cuerpo)


# --- con la llave apagada: los de hoy, sin cambio ---------------------------

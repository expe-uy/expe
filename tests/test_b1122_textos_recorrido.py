"""Los seis textos del recorrido web y correo."""
import pathlib
import re

import textos
from tests.test_alta import montar  # noqa: F401 (fixture)
from tests.test_alta_edictos_resultado_primero import ENTRADA, _buscar, _plano, archivo_con, puerta  # noqa: F401 (fixtures)
from tests.test_alta_resultado_primero import _con_base_compartida


def test_b_la_ventana_se_dice_con_en():
    assert textos.en_la_ventana(12) == "en el último año"
    assert textos.en_la_ventana(1) == "en el último mes"
    assert textos.en_la_ventana(3).startswith("en los últimos ")
    assert textos.EDICTOS_RP_CON_EL_NOMBRE.format(nombre="Ana Inventada", de_la_ventana=textos.de_la_ventana(12)) == (
        "Buscamos «Ana Inventada» en los edictos del último año.")


def test_a_con_un_solo_apellido_sale_la_misma_nota_y_sin_recuadro(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    plano = _plano(cliente.post("/edictos/alta/buscar", data={**_buscar(), "apellidos": "Inventado", "nombres": "Ana"}).get_data(as_text=True).split("</head>", 1)[1])
    assert plano.count("podría ser de otra persona con un nombre similar.") == 1
    assert "no por cédula" not in plano and "con un solo apellido" not in plano


def test_f_se_pide_el_correo_con_la_misma_frase_en_expedientes_y_en_edictos():
    assert textos.rp_paso("edicto", "ambos") == "¿Por dónde querés ver el detalle?"
    assert textos.rp_paso("expediente", "ambos") == "¿Por dónde querés ver el detalle y recibir los avisos?"
    assert textos.rp_paso("sin-edicto", "ambos") == "¿Por dónde querés que te avisemos si aparece?"
    # Con un solo medio no hay nada que elegir, y no se pide un correo que no se puede dejar.
    assert textos.rp_paso("edicto", "correo") == "Para ver el detalle, dejá tu correo."
    assert textos.rp_paso("edicto", "telegram") == "Para ver el detalle, seguí por Telegram."

"""B1122 (chat de decisiones, 04/12/2026 03:10): los seis textos del recorrido web y correo."""
import pathlib
import re

import textos
from tests.test_alta import montar  # noqa: F401  (fixture)
from tests.test_alta_edictos_resultado_primero import ENTRADA, _buscar, _plano, archivo_con, puerta  # noqa: F401  (fixtures)
from tests.test_alta_resultado_primero import _con_base_compartida


def test_b_la_ventana_se_dice_con_en():
    assert textos.en_la_ventana(12) == "en el último año"
    assert textos.en_la_ventana(1) == "en el último mes"
    assert textos.en_la_ventana(3).startswith("en los últimos ")
    assert textos.EDICTOS_RP_HAY.format(en_la_ventana=textos.en_la_ventana(12)) == (
        "Encontramos al menos un edicto con este nombre en el último año.")


def test_c_la_pregunta_va_en_el_titulo_y_no_se_repite():
    assert textos.EDICTOS_WEB_CONFIRMAR_TITULO == "¿Vigilamos este nombre?"
    assert not hasattr(textos, "EDICTOS_WEB_CONFIRMAR_NOMBRE")
    assert textos.EDICTOS_WEB_CONFIRMAR.startswith("{nombre}\n\n")


def test_d_y_e_el_futuro_en_rioplatense_y_el_nombre_entre_comillas():
    for texto in (textos.EDICTOS_WEB_LISTO, textos.EDICTOS_WEB_LISTO_RP, textos.EDICTOS_WEB_CONFIRMAR_RESTO,
                  textos.EDICTOS_WEB_CONFIRMAR_CUENTA_RESTO, textos.ALTA_CONFIRMAR_DESTINO, textos.CUERPO_BIENVENIDA):
        assert not re.search(r"avisaremos|vigilaremos|escribiremos", texto, re.I), texto
        assert "vamos a " in texto or "Vigilamos «{nombre}»." in texto, texto
    for texto in (textos.EDICTOS_WEB_LISTO, textos.EDICTOS_WEB_LISTO_RP):
        assert texto.startswith("Vigilamos «{nombre}».")


def test_f_el_nombre_del_juicio_se_promete_dentro_del_correo():
    plantilla = (pathlib.Path(__file__).resolve().parents[1] / "web" / "plantillas" / "alta_resultado.html").read_text(encoding="utf8")
    assert plantilla.count("ALTA_RP_RECONOCER_DESPUES") == 1
    assert plantilla.index("{% set formulario %}") < plantilla.index("ALTA_RP_RECONOCER_DESPUES") < plantilla.index("{% endset %}")


def test_a_con_un_solo_apellido_el_recuadro_no_repite_que_buscamos_por_nombre(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    plano = _plano(cliente.post("/edictos/alta/buscar", data={**_buscar(), "apellidos": "Inventado", "nombres": "Ana"}).get_data(as_text=True).split("</head>", 1)[1])
    assert plano.count("buscamos por nombre, no por cédula") == 1
    assert "con un solo apellido pueden aparecer muchas." in plano

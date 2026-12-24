"""B592, parte 2 (31/10/2026): los textos de la búsqueda por nombre y de la pregunta de la dirección IP dicen lo que hace el registro de B587.

Revisión `revision-20261030.md`, gravedad alta y media. Cada test ata una afirmación corregida al código o al texto vecino; no repite la comparación con el CSV (`test_faqs.py`)."""
import pathlib
import re

import politicas
import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent
H = politicas.HORAS_REGISTRO_BUSQUEDAS


def _plano(t):
    return " ".join(t.split())


def test_ningun_texto_de_la_busqueda_dice_que_no_se_guardo_nada():
    # El registro corto guarda la dirección IP de toda búsqueda (B587): «no se guardó nada» ya es falso.
    for nombre in ("ALTA_RP_TOPE", "ALTA_RP_TOPE_EXPEDIENTE", "EDICTOS_PT_SIN_JS", "EDICTOS_PT_SIN_JS_PREVIO"):
        assert not re.search(r"no se guard[óo] nada|no guardamos nada", _plano(getattr(textos, nombre)), re.I), nombre


def test_el_tope_no_dice_en_un_rato_y_avisa_que_se_guarda_lo_escrito():
    t = _plano(textos.ALTA_RP_TOPE)
    assert "en un rato" not in t and "Probá más tarde, o mañana" in t
    assert "guardamos tu dirección IP y lo que escribiste" in t


def test_el_tope_de_la_busqueda_de_expediente_no_dice_que_se_guarda_el_numero():
    t = _plano(textos.ALTA_RP_TOPE_EXPEDIENTE)
    assert f"Guardamos tu dirección IP durante {H} horas, pero no el número que escribiste" in t and "en un rato" not in t
    codigo = (RAIZ / "web" / "alta.py").read_text(encoding="utf-8")
    bloque = codigo[codigo.index("topes.mirar_consulta_sin_cuenta(conn, huella, topes.EXPEDIENTE"):][:700]
    assert "textos.ALTA_RP_TOPE_EXPEDIENTE" in bloque, "el tope del expediente usa su propio texto"


def test_B1307_el_tope_de_expedientes_es_diez_por_hora_por_ip_y_dice_en_una_hora():
    """B1307: tres por hora y por IP era poco para una familia, una oficina o una red de celular. Diez, con el
    tope global intacto. Los dos topes que cortan la búsqueda son por hora, así que el texto dice «en una hora» y no
    «más tarde, o mañana»."""
    assert politicas.MAX_CONSULTAS_SIN_CUENTA_IP_HORA == 10
    assert politicas.MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA == 200
    t = _plano(textos.ALTA_RP_TOPE_EXPEDIENTE)
    assert "Probá en una hora." in t and "mañana" not in t


def test_sin_javascript_el_aviso_previo_no_manda_a_reenviar_y_el_del_servidor_avisa_de_la_marca():
    assert "volvé a enviar" not in _plano(textos.EDICTOS_PT_SIN_JS_PREVIO).lower()
    t = _plano(textos.EDICTOS_PT_SIN_JS)
    assert "Después volvé a enviar la búsqueda" in t
    assert "Si lo intentás muchas veces seguidas sin permitirlo, guardamos tu dirección IP y lo que escribiste" in t
    html = (RAIZ / "web" / "plantillas" / "alta_edictos.html").read_text(encoding="utf-8")
    assert "<noscript" not in html, "no se avisa por adelantado; se dice recién si no salió"

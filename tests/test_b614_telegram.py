"""B614 (04/11/2026, bajos B1, B2, B3, B11 y B16 de la revisión previa de Telegram, B624): la voz en plural, un solo vocabulario para dejar de seguir, el sujeto de la ausencia, el botón que dice qué pasa
y una pregunta de apellidos que no supone que el nombre es propio."""
import textos


def test_b1_la_voz_es_siempre_la_de_somos_expe():
    for t in (textos.BOT_BAJA_CONFIRMAR, textos.BOT_BAJA_CANCELADA, textos.BOT_BAJA_HECHA):
        assert " dejamos " in f" {t} " or "Dejamos" in t, t
        assert "dejo " not in t.lower().replace("dejamos", ""), t
    assert "«{alias}»" in textos.BOT_BAJA_CONFIRMAR and "«{alias}»" in textos.BOT_BAJA_HECHA


def test_b2_para_dejar_de_seguir_se_dice_dejar_de_seguir():
    # Desde B907 (documento de los 21) el tope ofrece un botón por expediente en vez de /baja.
    assert "dejar de seguir" in textos.BOT_TOPE
    assert not any(isinstance(v, str) and "dale de baja" in v for v in vars(textos).values())


def test_b3_la_ausencia_tiene_sujeto_y_el_alias_va_entre_comillas():
    assert textos.BOT_DECRETOS_VACIO.startswith("Todavía no registramos ninguna resolución en «{alias}».")


def test_b11_el_boton_no_dice_que_cancela():
    assert textos.BOTON_EDICTOS_NO == "No, cancelar"


def test_b16_la_pregunta_de_apellidos_no_supone_que_el_nombre_es_propio():
    # B907 P3 (bandeja 25/11/2026 14:35): el tono nuevo sin el «tus» ni el «si tenés dos» del documento de los 21.
    assert "tenés" not in textos.EDICTOS_PREGUNTA_APELLIDOS and "tus apellidos" not in textos.EDICTOS_PREGUNTA_APELLIDOS
    assert "(los dos, si son dos)" in textos.EDICTOS_PREGUNTA_APELLIDOS

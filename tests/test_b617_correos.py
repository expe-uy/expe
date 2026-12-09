"""B617 (1), (2): el aviso de edictos de un EXPEDIENTE seguido cuelga de una suscripción: su salida es la baja de esa suscripción. Su asunto sin «edicto» lo revirtió B938."""
from tests.taller_marca import solo_en_el_taller
import textos
from sender import edictos
from tests.test_sender_edictos import RepoCorreo, TransporteCorreo, _aviso_correo


class RepoConBaja(RepoCorreo):
    @staticmethod
    def token_de_baja(conn, suscripcion_id):
        return "bajatok%s" % suscripcion_id

    @staticmethod
    def alias_de(conn, suscripcion_id):
        return "mi juicio"

    @staticmethod
    def expediente_de(conn, suscripcion_id):  # B901 (23:00), con la firma del real
        return textos.expediente_del_aviso("1-12345/2025", "Juzgado Letrado de Rocha de 2.º Turno")

    @staticmethod
    def alias_del_nombre(conn, seguimiento_id):
        return "mi nombre"

    @staticmethod
    def nombre_es_solo_busqueda(conn, seguimiento_id):
        return False


def _mandar(**kw):
    RepoConBaja.tokens, RepoConBaja.fallos = 0, []
    tr = TransporteCorreo()
    edictos.procesar(None, None, _aviso_correo(**kw), "https://expe.com.uy", repo=RepoConBaja, transporte_correo=tr, remitente="avisos@expe.com.uy")
    return tr.mandados[0]


def test_un_expediente_seguido_da_de_baja_la_suscripcion_y_no_apaga_el_seguimiento_por_nombre():
    msg = _mandar(suscripcion_id=5)
    cuerpo = msg.get_content()
    assert "https://expe.com.uy/b/bajatok5" in cuerpo and "Para dejar de seguir este expediente:" in cuerpo
    assert "/apagar" not in cuerpo and textos.EDICTOS_CORREO_APAGAR not in cuerpo
    assert "bajatok5" in msg["List-Unsubscribe"] and "/apagar" not in msg["List-Unsubscribe"]


def test_el_aviso_por_nombre_sigue_saliendo_por_apagar():
    msg = _mandar(seguimiento_id=9)
    cuerpo = msg.get_content()
    assert "/apagar" in cuerpo and textos.EDICTOS_CORREO_APAGAR in cuerpo and "/b/" not in cuerpo
    assert "/apagar" in msg["List-Unsubscribe"]


def test_B938_el_asunto_de_un_expediente_seguido_dice_que_salio_un_edicto_y_no_lo_identifica():
    """B938 revierte a sabiendas B617 (2): el asunto dice «edicto». Sigue sin número (R1).
    Sin ("rastreo", []): el fin sin coincidencias de un expediente seguido ya no se manda (B909)."""
    for motivo, publicaciones in (("nuevo", [1]), ("rastreo", [1133])):
        asunto = _mandar(suscripcion_id=5, motivo=motivo, publicaciones=publicaciones)["Subject"]
        assert asunto == textos.EDICTOS_ASUNTO_EXPEDIENTE == "Salió un edicto en un expediente que seguís", asunto
        assert not any(c.isdigit() for c in asunto)


def test_B901_el_correo_de_un_expediente_seguido_lleva_el_numero_en_el_cuerpo_y_el_de_un_nombre_no():
    """B901 (bandeja 23:00, A): por IUE, el número y el juzgado en el cuerpo, debajo del primer párrafo; el asunto, el
    de siempre. Por nombre, nada del expediente (R8)."""
    # Sin ("rastreo", []): el fin sin coincidencias de un expediente seguido ya no se manda (bandeja 25/11/2026
    # 08:40, 1A; test_sender_edictos.py::test_B909_el_fin_sin_coincidencias_por_IUE_no_se_manda_y_la_fila_queda_cerrada_con_su_motivo).
    for motivo, publicaciones in (("nuevo", [1]), ("rastreo", [1133])):
        m = _mandar(suscripcion_id=5, motivo=motivo, publicaciones=publicaciones)
        cuerpo = m.get_content()
        assert cuerpo.count("1-12345/2025") == 1, cuerpo
        assert "1-12345/2025" not in cuerpo.strip().splitlines()[0]
        assert "1-12345/2025" not in m["Subject"]
    for kw in (dict(seguimiento_id=9), dict(seguimiento_id=9, motivo="rastreo", publicaciones=[])):
        assert "Número de expediente" not in _mandar(**kw).get_content()


def test_el_asunto_por_nombre_dice_si_salio_un_edicto():
    # B938 (opción B de informes/PREGUNTA-B938.md).
    assert _mandar(seguimiento_id=9)["Subject"] == textos.EDICTOS_ASUNTO_NOMBRE
    assert _mandar(seguimiento_id=9, motivo="rastreo", publicaciones=[])["Subject"] == textos.EDICTOS_ASUNTO_NOMBRE_SIN


def test_en_el_correo_no_hay_boton_y_el_alias_va_entre_comillas_angulares():
    """B617 (4): la frase de Telegram «Lo ves con el botón de abajo.» no está en el correo (que dice «Para verlo, entrá acá:»); en Telegram sigue."""
    for kw in (dict(suscripcion_id=5), dict(seguimiento_id=9)):
        cuerpo = _mandar(**kw).get_content()
        assert "botón" not in cuerpo and "Ver el edicto:" in cuerpo, cuerpo
    assert "con el botón de abajo" in textos.EDICTOS_AVISO_NUEVO_NOMBRE, "en Telegram la frase sigue: hay un botón"
    assert textos.EDICTOS_AVISO_NUEVO_IUE.startswith("Es el que llamaste «{alias}».")


# --- (6) el correo de borrar todo y el de «edictos ya estabas» --------------------------------------------------------------------------

def _correo(monkeypatch, motivo):
    from tests import test_envio
    repo, transp, resultado = test_envio.correr(monkeypatch, datos={"motivo": motivo})
    assert resultado == "enviado", resultado
    return transp.enviados[0] if hasattr(transp, "enviados") else transp.mandados[0]


def _texto_del(mensaje):
    return mensaje.get_body(preferencelist=("plain",)).get_content() if hasattr(mensaje, "get_body") else str(mensaje)


def test_el_correo_de_borrar_todo_sale_sin_cabeceras_de_baja_y_sin_la_baja_de_este_expediente(monkeypatch):
    msg = _correo(monkeypatch, textos.BORRAR)
    assert "List-Unsubscribe" not in msg
    cuerpo = _texto_del(msg)
    assert "Para dejar de seguir este expediente" not in cuerpo and "Para confirmarlo:" in cuerpo


def test_el_correo_de_edictos_ya_estabas_lleva_la_linea_de_la_cuenta_y_no_la_baja_de_este_expediente(monkeypatch):
    msg = _correo(monkeypatch, textos.EDICTOS_YA_ESTABAS)
    cuerpo = _texto_del(msg)
    assert "Para dejar de seguir este expediente" not in cuerpo and "Tus expedientes" in cuerpo   # B702: todo correo lleva la entrada a la cuenta
    assert msg["List-Unsubscribe"], "la cabecera de baja sí queda"


def test_la_bienvenida_sigue_llevando_la_baja_visible_y_la_cabecera(monkeypatch):
    msg = _correo(monkeypatch, textos.BIENVENIDA)
    assert "Para dejar de seguir este expediente:" in _texto_del(msg) and msg["List-Unsubscribe"]


def test_el_correo_de_edictos_conserva_la_lupa():
    """B651 (chat de decisiones, 11/11/2026 21:10): NINGÚN CORREO LLEVA EMOJI; la lupa se queda en Telegram (el responsable, 01/11/2026: «deja la lupa»)."""
    # B689: también los que salen con el texto del bot (sin forma propia de correo), que es donde está la lupa.
    for kw in (dict(seguimiento_id=9, motivo="rastreo", publicaciones=[1133]), dict(seguimiento_id=9, motivo="rastreo", publicaciones=[]),
               # El de un expediente seguido sin coincidencias ya no sale (1A, bandeja 25/11/2026 08:40).
               dict(seguimiento_id=9, motivo="rastreo", publicaciones=[1133], dias_sin_leer=["2099-09-02"])):
        cuerpo = _mandar(**kw).get_content()
        assert "🔎" not in cuerpo, cuerpo[:60]


@solo_en_el_taller
def test_el_pie_fijo_dice_lo_de_responsable_y_el_texto_viejo_no_esta_en_ningun_texto_de_usuario():
    """B617 (3): «Las notificaciones oficiales las hace el juzgado; este aviso no las reemplaza.» desde UNA fuente (`textos.PIE`)."""
    # B642 (el responsable, 03/11/2026, «Ok»): el pie se acortó; ya no dice «las notificaciones oficiales las hace el juzgado».
    assert textos.PIE == "Este aviso es automático y no reemplaza las notificaciones del juzgado."
    # B1055 («quitar los dos»): el pie del correo ya no dice que expe no es el Poder Judicial.
    assert "Poder Judicial" not in textos.PIE
    viejo = "medios que defina el juzgado"
    con_el_viejo = [n for n, v in vars(textos).items() if isinstance(v, str) and viejo in v]
    assert not con_el_viejo, con_el_viejo
    import pathlib
    doc = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "7" / "pie-fijo-de-los-mails.md").read_text(encoding="utf-8")
    assert "textos.PIE" in doc and "> Este es un aviso" not in doc, "el documento cita la constante, no la copia"

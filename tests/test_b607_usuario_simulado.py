"""B607 (usuario simulado, 31/10/2026): lo que encontró el carril C. Datos inventados (R5)."""
from datetime import datetime, timedelta

import politicas
from tests.test_integracion import base  # noqa: F401
from web import repositorio as wrepo


def test_6_el_mismo_correo_con_otras_mayusculas_es_la_misma_cuenta(base):
    uid = wrepo.crear_usuario_con_email(base, "Ana@Ejemplo.INVALID")
    assert wrepo.usuario_de_email(base, "ana@ejemplo.invalid") == uid
    assert wrepo.usuario_de_email(base, "  ANA@ejemplo.invalid ") == uid
    assert base.execute("select valor from destinos where usuario_id = %s", (uid,)).fetchone()[0] == "ana@ejemplo.invalid"


def test_6_una_cuenta_vieja_guardada_con_mayusculas_tambien_se_encuentra(base):
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'email', 'Vieja@Ejemplo.invalid', now())", (uid,))
    assert wrepo.usuario_de_email(base, "vieja@ejemplo.invalid") == uid


def test_6_un_pedido_pendiente_se_reconoce_sin_importar_las_mayusculas(base):
    ahora = datetime.now(politicas.TZ)
    wrepo.crear_alta_pendiente(base, "t" * 20, "Ana@Ejemplo.invalid", "999-99999/2099", ahora + timedelta(hours=1))
    assert wrepo.hay_pendiente_vigente(base, "ANA@ejemplo.invalid", ahora) is True
    assert base.execute("select email from altas_pendientes").fetchone()[0] == "ana@ejemplo.invalid"


def test_6_el_formulario_normaliza_el_correo_antes_de_validarlo():
    import pathlib
    fuente = (pathlib.Path(__file__).resolve().parents[1] / "web" / "alta.py").read_text(encoding="utf-8")
    assert fuente.count('email = (request.form.get("email") or "").strip().lower()') == 2


# --- (3) el texto de cuando no se entiende ---------------------------------------------------------------------

def test_3_el_texto_de_dejar_de_preguntar_no_acusa_y_nombra_los_caminos():
    import textos
    from bot import sesion
    t = sesion._pregunta_cancelada("seguir un expediente", "alta")
    assert "no son correctos" not in t.lower() and t.startswith("No entendimos eso")
    assert "/alta de nuevo" in t and "/ayuda" in t and "/preguntas" in t, "el número, dónde se encuentra y /ayuda"
    otra = sesion._pregunta_cancelada("dejar de seguir un expediente", "baja")
    assert "/baja de nuevo" in otra and "/ayuda" in otra and "/preguntas" not in otra
    assert textos.BOT_PREGUNTA_CANCELADA_ALTA.startswith(textos.BOT_PREGUNTA_CANCELADA)


# --- (2) el enlace ya usado no dice que el alta no salió ---------------------------------------------------------

def test_2_los_enlaces_usados_dicen_que_si_ya_confirmaste_quedo_hecho():
    import textos
    for t in (textos.ALTA_LINK_INVALIDO, textos.VERIFICAR_VENCIDO_SIN_DATOS):
        plano = " ".join(t.split())
        assert "ya se usó" in plano and "quedó hecho" in plano, plano
    assert "venció hace tiempo" not in textos.VERIFICAR_VENCIDO_SIN_DATOS
    assert "Puede estar incompleto" not in textos.ALTA_LINK_INVALIDO


# --- (5) el apellido de casada ----------------------------------------------------------------------------------

def test_5_el_no_encontramos_de_un_nombre_sugiere_buscar_con_otro_apellido():
    import textos
    web = " ".join(textos.EDICTOS_RP_NINGUNO_AYUDA.split())   # B653: el texto del responsable
    aviso = " ".join(textos.EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS.split())
    for t in (web, aviso):
        assert "otro apellido" in t and "casada" in t and "también" in t
        assert "garantiz" not in t and "seguro" not in t, "sin prometer más"

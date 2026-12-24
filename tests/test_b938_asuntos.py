"""B938 (el responsable, chat de decisiones, 26/11/2026 22:01, «va con las recomendadas» de informes/PREGUNTA-B938.md): el asunto del
correo dice qué pasó, sin decir qué expediente es (R1). La segunda parte (el responsable, 27/11/2026 07:46): los asuntos por nombre
dicen «edicto» (opción B) y los de inactividad nombran la baja «dejar de seguir».
"""
import re
import sys
from datetime import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import galeria            # noqa: E402
import textos             # noqa: E402
from tests.test_b617_correos import _mandar  # noqa: E402
from sender.transporte import con_marca


@pytest.fixture(scope="module")
def los_correos():
    return [(galeria._html_de(msg), msg) for _, _, msg, _ in galeria.correos() if msg is not None]


def test_los_asuntos_son_los_decididos():
    assert textos.asunto_movimiento(True) == "El juzgado escribió algo en un expediente que seguís"
    assert textos.asunto_movimiento(False) == "Se movió un expediente que seguís"
    assert (textos.ASUNTOS[textos.INACTIVIDAD] == textos.ASUNTOS[textos.INACTIVIDAD_ARCHIVO]
            == "Si no nos decís nada, dejás de seguir un expediente")
    assert textos.INACTIVIDAD_ASUNTO_SEGUNDO == "Último aviso: el {fecha} dejás de seguir este expediente"
    assert textos.EDICTOS_ASUNTO_NOMBRE == "Salió un edicto con el nombre que nos diste"
    assert textos.EDICTOS_ASUNTO_NOMBRE_SIN == "No salieron edictos con el nombre que nos diste"
    assert textos.ASUNTOS[textos.RENOVACION] == "Tu nuevo enlace para ver el expediente"
    assert textos.CUERPO_RENOVACION_CORREO.startswith("El enlace anterior venció. Tu seguimiento sigue igual.\n\n")


@pytest.mark.parametrize("antes, hora, asunto", [
    ("semana", time(10, 0), "Audiencia en una semana"),
    ("dia", time(10, 0), "Audiencia mañana a las 10:00"),
    ("hora", time(9, 30), "Audiencia hoy a las 09:30"),
    ("semana", None, "Audiencia en una semana"),
    ("dia", None, "Audiencia mañana"),
    ("hora", None, "Audiencia hoy"),
])
def test_el_recordatorio_dice_cuando_y_sin_hora_no_dice_a_las(antes, hora, asunto):
    assert textos.audiencia_recordatorio_asunto(antes, hora) == asunto


def test_ningun_asunto_nuevo_lleva_numero_ni_juzgado():
    nuevos = [*textos.ASUNTOS_DEL_MOVIMIENTO, textos.EDICTOS_ASUNTO_EXPEDIENTE,
              textos.EDICTOS_ASUNTO_EXPEDIENTE_SIN, *textos.AUDIENCIA_RECORDATORIO_ASUNTO.values(),
              textos.ASUNTOS[textos.INACTIVIDAD], textos.INACTIVIDAD_ASUNTO_SEGUNDO, textos.EDICTOS_ASUNTO_NOMBRE,
              textos.EDICTOS_ASUNTO_NOMBRE_SIN]
    for asunto in nuevos:
        assert not any(c.isdigit() for c in asunto) and "Juzgado" not in asunto and "Turno" not in asunto and "«" not in asunto, asunto


def test_el_aviso_sin_resolucion_sale_con_su_asunto_y_los_mismos_botones_que_el_de_con_resolucion(los_correos):
    """`html_correo` elige «Ver movimientos» y «Dejar de seguir» por el asunto: con dos asuntos, los dos tienen que darlos.
    Si mirara uno solo, el aviso sin resolución saldría sin el botón y nada fallaría."""
    for asunto in textos.ASUNTOS_DEL_MOVIMIENTO:
        hallados = [h for h, msg in los_correos if msg["Subject"] == con_marca(asunto)]
        assert hallados, f"la galería no dibuja un aviso con el asunto {asunto!r}"
        for html in hallados:
            caja, legal = html.split('class="x-legal-fila"')
            assert ">Ver movimientos</a>" in caja
            assert re.search(r'/b/[^"]*"[^>]*>Dejar de seguir</a>', legal)
            assert "<h1" in caja and "Novedad en «" in caja, "el título del aviso sigue siendo el apodo"


def test_el_edicto_de_un_expediente_seguido_dice_si_salio_y_el_tope_y_la_demora_no_lo_afirman():
    assert _mandar(suscripcion_id=5, motivo="nuevo", publicaciones=[1])["Subject"] == con_marca(textos.EDICTOS_ASUNTO_EXPEDIENTE)
    for motivo in ("tope", "demora"):
        asunto = _mandar(suscripcion_id=5, motivo=motivo, publicaciones=[])["Subject"]
        assert asunto == con_marca(textos.EDICTOS_ASUNTO_EXPEDIENTE_SIN_EDICTO) and "edicto" not in asunto, (motivo, asunto)


def test_el_aviso_por_nombre_dice_si_salio_y_el_tope_y_la_demora_no_lo_afirman():
    """Opción B (el responsable, 27/11/2026): con publicaciones «Salió un edicto», el fin sin ninguna «No salieron», y el tope y la
    demora, que no traen ninguno, sin «edicto»."""
    for motivo, publicaciones, esperado in (("nuevo", [1], textos.EDICTOS_ASUNTO_NOMBRE),
                                            ("rastreo", [1133], textos.EDICTOS_ASUNTO_NOMBRE),
                                            ("rastreo", [], textos.EDICTOS_ASUNTO_NOMBRE_SIN)):
        assert _mandar(seguimiento_id=9, motivo=motivo, publicaciones=publicaciones)["Subject"] == con_marca(esperado), motivo
    for motivo in ("tope", "demora"):
        asunto = _mandar(seguimiento_id=9, motivo=motivo, publicaciones=[])["Subject"]
        assert asunto == con_marca(textos.EDICTOS_ASUNTO_NOMBRE_SIN_EDICTO) and "edicto" not in asunto.lower(), (motivo, asunto)


def test_el_segundo_aviso_de_inactividad_dice_ultimo_aviso_y_la_fecha_del_cuerpo():
    """El primero y el segundo ya no comparten asunto; la fecha del asunto es la del cuerpo."""
    hallados = {}
    for nombre, estado, msg, _ in galeria.correos():
        if msg is not None and estado in ("primer aviso", "segundo aviso"):
            hallados.setdefault(estado, []).append(msg)
    assert set(hallados) == {"primer aviso", "segundo aviso"}, hallados
    for msg in hallados["primer aviso"]:
        assert msg["Subject"] == con_marca(textos.ASUNTOS[textos.INACTIVIDAD])
    for msg in hallados["segundo aviso"]:
        m = re.fullmatch(r"expe: Último aviso: el (\d{2}/\d{2}/\d{4}) dejás de seguir este expediente", msg["Subject"])
        assert m, msg["Subject"]
        assert f"el {m.group(1)} dejamos de seguirlo" in msg.get_body(preferencelist=("plain",)).get_content()

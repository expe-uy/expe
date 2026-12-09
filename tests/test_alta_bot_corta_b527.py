"""B527 (bandeja 26/10/2026 11:25, mejora 9 del informe de diseño, aprobada por el responsable): el alta por Telegram
con un paso menos. «¿Es el que estás buscando?» es la única confirmación —su botón dice lo que hace y es el
opt-in que se guarda— y el alta termina preguntando el nombre, con el estado ALIAS abierto: lo que escriba
es el nombre, un comando lo descarta y queda el automático, y la pregunta vence como toda pregunta que se
escribe (sección 8: toda pregunta pendiente vence; las confirmaciones, por la inferencia y la proximidad)."""
import re
from datetime import datetime, timedelta

import politicas
import textos
from bot import comandos, sesion
from test_bot import RepoFalso, responder, ws
import dobles


def _repo_en_reconoce(**kw):
    return RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE, **kw)


def test_el_alta_tiene_un_paso_menos_y_termina_preguntando_el_nombre():
    repo = _repo_en_reconoce()
    r = responder(repo, "sí")
    assert "¿Lo seguimos?" not in r and "Con /alias" not in r
    assert r.endswith(textos.BOT_ALTA_ALIAS_PREGUNTA.format(alias="expediente 1"))
    # el estado quedó esperando el nombre de ESA suscripción
    estado = repo.estado(None, 1)
    assert estado["eligiendo"] == comandos.ALIAS and estado["eligiendo_id"] == 1


def test_lo_que_escribe_despues_del_alta_es_el_nombre_y_un_comando_lo_descarta():
    repo = _repo_en_reconoce()
    responder(repo, "sí")
    # B932: detrás del recibo, qué sigue; B971: y si quiere ver el expediente.
    assert responder(repo, "divorcio") == ("Ya está: en los avisos aparecerá como «divorcio». Te escribimos por acá "
                                           "cuando haya novedades.\n\n¿Querés ver cómo está ahora?")
    assert ("alias", 1, "divorcio") in repo.hecho
    # un comando (con barra o desde un botón) no es un nombre: el alias queda automático
    repo = _repo_en_reconoce()
    responder(repo, "sí")
    sesion.responder(dobles.ConexionFalsa(), repo, 1, "/ultimos", ws(), explicito=True)
    assert not [h for h in repo.hecho if h[0] == "alias"]


def test_la_pregunta_del_nombre_vence_a_los_diez_minutos_y_no_a_las_veinticuatro_horas():
    """No es una confirmación de alta (B345): es una pregunta en la que se escribe, y una palabra suelta
    tomada horas después como el nombre es justo lo que la sección 8 no permite."""
    armada = {"eligiendo": comandos.ALIAS, "eligiendo_id": 1, "iue_pendiente": None,
              "actualizado_at": datetime.now(politicas.TZ)}
    assert sesion.pregunta_vigente(armada)
    vieja = dict(armada, actualizado_at=armada["actualizado_at"] - timedelta(minutes=politicas.MINUTOS_CONFIRMACION + 1))
    assert not sesion.pregunta_vigente(vieja)


def test_el_boton_del_si_es_el_optin_y_lo_escrito_tambien():
    repo = _repo_en_reconoce()
    sesion.responder(dobles.ConexionFalsa(), repo, 1, "SI", ws(), explicito=True)
    assert next(h for h in repo.hecho if h[0] == "alta")[2] == f"{textos.BOT_RECONOCES}\n> {textos.BOTON_RECONOZCO}"
    repo = _repo_en_reconoce()
    responder(repo, "  sí  ")
    assert next(h for h in repo.hecho if h[0] == "alta")[2] == f"{textos.BOT_RECONOCES}\n> sí"


def test_el_no_sigue_mandando_al_poder_judicial_sin_dar_de_alta():
    repo = _repo_en_reconoce()
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "no", ws(), enlace_pj=lambda iue: "https://pj.ej/buscar")
    assert "https://pj.ej/buscar" in r
    assert not [h for h in repo.hecho if h[0] == "alta"]


def test_un_estado_de_antes_del_cambio_con_solo_el_numero_pendiente_se_atiende_igual():
    """Quien estaba en el tercer paso al desplegar («¿Lo seguimos?») contesta «sí» y queda seguido, no
    «nada pendiente»; y «no» lo manda al Poder Judicial, como el reconocimiento."""
    repo = RepoFalso(iue_pendiente="999-99999/2099")
    responder(repo, "sí")
    assert [h for h in repo.hecho if h[0] == "alta"]
    repo = RepoFalso(iue_pendiente="999-99999/2099")
    assert "poderjudicial.gub.uy" in responder(repo, "no")


def test_el_boton_del_bot_respeta_b313_y_el_de_la_web_sigue_siendo_el_suyo():
    """El informe proponía el botón de la web («Sí, avisame de este expediente»); en el bot «avisar» no va
    como verbo de un botón (B313 (3)), así que dice el verbo del expediente. Queda anotado en la fila."""
    assert textos.BOTON_RECONOZCO == "Sí, seguí este expediente"
    assert not re.search(r"\bavis", textos.BOTON_RECONOZCO, re.I)
    assert textos.ALTA_CONFIRMAR_BOTON == "Sí, avisame de este expediente"
    assert "Con /alias" not in textos.BOT_ALTA_HECHA
    # B624 M3: sin «divorcio» (el alias se ve con el celular bloqueado). Desde B907, el texto del documento de los 21
    # (24/11/2026); desde B932 (auditoría de Telegram, bandeja 26/11/2026 14:00), sin «celular bloqueado».
    assert textos.BOT_ALTA_ALIAS_PREGUNTA == (
        "¿Con qué nombre querés verlo en los avisos? Elegí uno que no diga de qué es el juicio: así, si alguien ve "
        "tus notificaciones, no se entera de qué se trata.\n\nEscribí el nombre acá abajo. Si preferís no elegir, "
        "aparecerá como «{alias}».")

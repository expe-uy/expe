"""B971 (el responsable, 29/11/2026 08:12): tras el alta en Telegram, el nombre con botón y después la web.

«cuando introducis por primera vez el nro de expediente para seguirlo, una vez validado, creo que lo ideal es que
salga un menu de poner un nombre o dejarlo como expediente-x y luego que pregunte si queres ver los movimientos... y
te mande la web». (1) La pregunta del nombre lleva el botón «Dejarlo como «expediente 1»» (ya estaba desde B527) y
escribir sigue funcionando; (2) con el nombre puesto, escrito o con el botón, «¿Querés ver cómo está ahora?» con el
botón «Ver el expediente»; (3) el botón manda el /v/<token> de los avisos con «Ahí ves todos los movimientos.», y la
oración del botón de explicar solo con `EXPE_LLANO_IA` prendida. Lo de /alias (renombrar) no lo ofrece."""
from datetime import datetime

import dobles
import politicas
import textos
from bot import comandos, sesion
import telegram.adaptador as ad
from test_bot import RepoFalso, responder

ENLACE = "https://ej.uy/v/tok"


def _enlace(sus_id, seccion="decretos"):
    return ENLACE + (f"/{seccion}" if seccion else "")


def _tras_el_alta():
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    responder(repo, "sí")
    return repo


def _botones(monkeypatch, repo):
    monkeypatch.setattr(ad, "bot_repo", repo)
    return ad.botones_pendientes(dobles.ConexionFalsa(), 1)


def test_la_pregunta_del_nombre_lleva_el_boton_de_dejarlo(monkeypatch):
    repo = _tras_el_alta()
    b = _botones(monkeypatch, repo)
    assert [f[0]["text"] for f in b] == ["Dejarlo como «expediente 1»"]
    assert b[0][0]["callback_data"].startswith("NO@")


def test_escribir_el_nombre_pregunta_si_quiere_ver_el_expediente(monkeypatch):
    repo = _tras_el_alta()
    r = responder(repo, "divorcio")
    assert r == ("Ya está: en los avisos aparecerá como «divorcio». Te escribimos por acá cuando haya novedades."
                 "\n\n¿Querés ver cómo está ahora?")
    assert ("alias", 1, "divorcio") in repo.hecho
    estado = repo.estado(None, 1)
    assert estado["eligiendo"] == sesion.VER_AHORA and estado["eligiendo_id"] == 1
    b = _botones(monkeypatch, repo)
    assert [f[0]["text"] for f in b] == ["Ver el expediente"]
    assert b[0][0]["callback_data"] == f"SI@{sesion.marca_pregunta(estado)}"


def test_el_boton_de_dejarlo_tambien_pregunta_si_quiere_ver():
    repo = _tras_el_alta()
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "NO", lambda iue: {}, explicito=True)
    assert r == ("Listo, lo dejamos como «expediente 1». Te escribimos por acá cuando haya novedades."
                 "\n\n¿Querés ver cómo está ahora?")
    assert repo.estado(None, 1)["eligiendo"] == sesion.VER_AHORA


def test_ver_el_expediente_manda_el_enlace_sin_la_oracion_de_explicar_con_la_llave_apagada(monkeypatch):
    monkeypatch.setattr(politicas, "LLANO_IA_ACTIVO", False)
    repo = _tras_el_alta()
    responder(repo, "divorcio")
    r = responder(repo, "SI", explicito=True, enlace_vista=_enlace)
    assert r == f"{ENLACE}\n\nAhí ves todos los movimientos."
    assert "999-99999/2099" not in r  # R1: el número no va
    assert not repo.estado(None, 1)["eligiendo"]  # la pregunta se cerró


def test_ver_el_expediente_con_la_llave_prendida_nombra_el_boton_de_explicar(monkeypatch):
    monkeypatch.setattr(politicas, "LLANO_IA_ACTIVO", True)
    repo = _tras_el_alta()
    responder(repo, "divorcio")
    r = responder(repo, "SI", explicito=True, enlace_vista=_enlace)
    assert r == (f"{ENLACE}\n\nAhí ves todos los movimientos. En cada resolución podés tocar "
                 "«Explicar esta resolución».")
    # el nombre del botón es el de la página, no una copia
    assert f"«{textos.EXPLICACION_BOTON_IA}»" in r


def test_otra_cosa_descarta_la_pregunta_y_no_dice_que_no_entendimos():
    repo = _tras_el_alta()
    responder(repo, "divorcio")
    r = responder(repo, "/expedientes", explicito=True)
    assert "Ahí ves" not in r and repo.estado(None, 1)["eligiendo"] != sesion.VER_AHORA
    repo = _tras_el_alta()
    responder(repo, "divorcio")
    assert responder(repo, "no") == "Cuando quieras, con /ultimos ves los últimos movimientos."


def test_renombrar_con_alias_no_ofrece_ver_el_expediente():
    """La pregunta del nombre de /alias es la misma, pero no viene del alta: ver el expediente no viene a cuento."""
    # el estado que deja «/alias» con un solo expediente (`_atender_alias`): sin la marca del alta
    repo = RepoFalso(activas=[{"id": 1, "alias": "expediente 1", "nivel": politicas.NIVEL_INICIAL,
                               "iue": "999-99999/2099", "expediente_id": 7}],
                     eligiendo=comandos.ALIAS, eligiendo_id=1)
    r = responder(repo, "divorcio")
    assert r == "Ya está: en los avisos aparecerá como «divorcio». Te escribimos por acá cuando haya novedades."
    assert repo.estado(None, 1)["eligiendo"] != sesion.VER_AHORA


def test_si_lo_dio_de_baja_antes_de_tocar_el_boton_no_manda_el_enlace():
    repo = _tras_el_alta()
    responder(repo, "divorcio")
    repo._activas = []
    r = responder(repo, "SI", explicito=True, enlace_vista=_enlace)
    assert ENLACE not in r


def test_la_pregunta_de_ver_vence_como_las_demas():
    armada = {"eligiendo": sesion.VER_AHORA, "eligiendo_id": 1, "iue_pendiente": None,
              "actualizado_at": datetime.now(politicas.TZ)}
    assert sesion._minutos_de_vigencia(armada) == politicas.MINUTOS_CONFIRMACION

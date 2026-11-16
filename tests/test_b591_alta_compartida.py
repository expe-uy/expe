"""B591 (31/10/2026): el alta de una segunda persona no se traga el aviso de la primera. Especificación: `docs/specs/B591-alta-de-la-segunda-persona.md`.

A sigue el expediente E; el Poder Judicial publica M después de la última corrida del worker; B se da de alta en E, y el alta ve M. Antes M quedaba guardado como histórico y A nunca recibía su aviso.
Contra Postgres real. Todo número de expediente es inventado (R5)."""
import pathlib
import re
import threading

import psycopg
import pytest
from psycopg.rows import dict_row

import metricas
from bot import repositorio as bot_repo
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from tests.test_integracion import DSN, HISTORIAL, HOY, IUE, NUEVO, _lineas_de_movimiento, _respuesta, base  # noqa: F401
from worker import chequeo, reglas

CON_M = reglas.filas_de(HISTORIAL + [NUEVO])
RAIZ = pathlib.Path(__file__).resolve().parent.parent


def _persona(conn, correo):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'email', %s, now())", (uid, correo))
    return uid


def _a_con_historial(conn):
    a = _persona(conn, "a@ejemplo.uy")
    bot_repo.alta(conn, a, IUE, IUE, None, "si", movimientos=reglas.filas_de(HISTORIAL))
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    return a


def _exp(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "select id, iue, iue_original, estado, fallos, estado_avisado_at, ultimo_chequeo_at, historial_cargado_at from expedientes where iue = %s",
            (IUE,)).fetchone()


def _avisos(conn, usuario):
    return conn.execute("select count(*) from envios e join suscripciones s on s.id = e.suscripcion_id where s.usuario_id = %s and e.motivo = 'movimiento'", (usuario,)).fetchone()[0]


def _procesar(conn, monkeypatch):
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, iue, timeout=None: _respuesta(HISTORIAL + [NUEVO]))
    return chequeo.procesar(conn, None, _exp(conn), HOY)


def _m(conn):
    return conn.execute("select historico from movimientos where decreto = '88/2026'").fetchall()


def test_b591_el_alta_de_la_segunda_persona_no_se_traga_el_aviso_de_la_primera(base, monkeypatch):
    a = _a_con_historial(base)
    b = _persona(base, "b@ejemplo.uy")
    assert bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=CON_M) is not None
    r = _procesar(base, monkeypatch)
    assert r["movimientos_nuevos"] == 0 and r["encolados"] == 0, "el worker no duplica lo que el alta ya guardó"
    assert _avisos(base, a) == 1 and _avisos(base, b) == 0
    assert _m(base) == [(False,)]
    transp = transporte.TransporteFalso()
    envio = sender_repo.reclamar(base)[0]
    assert sender_envio.procesar(base, {"email": transp}, envio, "https://ej.uy", "avisos@ej.uy") == "enviado"
    lineas = _lineas_de_movimiento(transp.enviados[0].get_content())
    assert len(lineas) == 1 and f"{HOY:%d/%m/%Y}" in lineas[0]
    assert metricas.del_dia(base, HOY)[metricas.ALTA_MOVIMIENTOS_NUEVOS] == 1


def test_b591_el_alta_no_corre_la_consulta_del_worker(base):
    _a_con_historial(base)
    antes = _exp(base)["ultimo_chequeo_at"]
    b = _persona(base, "b@ejemplo.uy")
    bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=CON_M)
    assert _exp(base)["ultimo_chequeo_at"] == antes


def test_b591_un_expediente_que_nadie_sigue_es_primera_carga(base):
    a = _a_con_historial(base)
    base.execute("update suscripciones set activa = false where usuario_id = %s", (a,))
    antes = _exp(base)["ultimo_chequeo_at"]
    b = _persona(base, "b@ejemplo.uy")
    bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=CON_M)
    assert _m(base) == [(True,)], "lo que nadie seguía es historial, no una novedad"
    assert base.execute("select count(*) from envios where motivo = 'movimiento'").fetchone()[0] == 0
    assert _exp(base)["ultimo_chequeo_at"] > antes, "como hoy, esa alta sí sella la consulta"


def test_b591_quien_ya_lo_seguia_recibe_lo_nuevo_como_suscriptora(base):
    a = _a_con_historial(base)
    b = _persona(base, "b@ejemplo.uy")
    assert bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=reglas.filas_de(HISTORIAL)) is not None
    assert bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=CON_M) is None, "ya lo seguía"
    assert _avisos(base, a) == 1 and _avisos(base, b) == 1


def test_b591_la_suscripcion_revivida_no_recibe_lo_que_vio(base):
    a = _a_con_historial(base)
    b = _persona(base, "b@ejemplo.uy")
    sus = bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=reglas.filas_de(HISTORIAL))
    bot_repo.baja(base, sus["id"])
    revivida = bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=CON_M)
    assert revivida["revivida"] is True
    assert _avisos(base, a) == 1 and _avisos(base, b) == 0


def test_b591_si_el_camino_nuevo_falla_el_alta_se_hace_y_queda_contado(base, monkeypatch):
    a = _a_con_historial(base)
    b = _persona(base, "b@ejemplo.uy")
    antes = _exp(base)
    antes_mov = base.execute("select ultimo_mov_at from expedientes where iue = %s", (IUE,)).fetchone()[0]

    def roto(*args, **kw):
        raise RuntimeError("prueba")
    monkeypatch.setattr(bot_repo.chequeo, "incorporar", roto)
    assert bot_repo.alta(base, b, IUE, IUE, None, "si", ultimo_mov_at=HOY, movimientos=CON_M) is not None
    assert _m(base) == []
    assert _exp(base)["ultimo_chequeo_at"] == antes["ultimo_chequeo_at"]
    assert base.execute("select ultimo_mov_at from expedientes where iue = %s", (IUE,)).fetchone()[0] == antes_mov
    assert metricas.del_dia(base, HOY)[metricas.ALTA_NOVEDADES_FALLIDAS] == 1
    assert base.execute("select count(*) from envios").fetchone()[0] == 0
    monkeypatch.undo()
    r = _procesar(base, monkeypatch)
    assert r["movimientos_nuevos"] == 1 and _avisos(base, a) == 1, "el modo degradado no pierde el aviso de A"


def test_b591_el_tope_revierte_el_alta_entera_y_el_worker_avisa(base, monkeypatch):
    a = _a_con_historial(base)
    b = _persona(base, "b@ejemplo.uy")
    for n in (1, 2, 3):
        bot_repo.alta(base, b, f"999-9999{n}/2099", f"999-9999{n}/2099", None, "si")
    with pytest.raises(psycopg.errors.CheckViolation):
        bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=CON_M)
    assert _m(base) == [] and base.execute("select count(*) from envios").fetchone()[0] == 0
    r = _procesar(base, monkeypatch)
    assert r["movimientos_nuevos"] == 1 and _avisos(base, a) == 1


def _dos_conexiones():
    return psycopg.connect(DSN, autocommit=True), psycopg.connect(DSN, autocommit=True)


def _en_hilo(funcion, resultado):
    def correr():
        try:
            resultado.append(funcion())
        except Exception as e:                    # pragma: no cover - lo mira el test
            resultado.append(e)
    hilo = threading.Thread(target=correr, daemon=True)
    hilo.start()
    return hilo


def test_b591_dos_altas_cruzadas_avisan_una_vez_a_la_primera_y_a_nadie_mas(base):
    a = _a_con_historial(base)
    b, c = _persona(base, "b@ejemplo.uy"), _persona(base, "c@ejemplo.uy")
    cc, cb = _dos_conexiones()
    cb.execute("set lock_timeout = '10s'")
    resultado = []
    try:
        with cc.transaction():
            bot_repo.alta(cc, c, IUE, IUE, None, "si", movimientos=CON_M)
            hilo = _en_hilo(lambda: bot_repo.alta(cb, b, IUE, IUE, None, "si", movimientos=CON_M), resultado)
            hilo.join(1)
            assert hilo.is_alive(), "B quedó esperando el lock: se cruzaron de verdad"
        hilo.join(15)
        assert not hilo.is_alive() and not any(isinstance(r, Exception) for r in resultado), resultado
    finally:
        cb.close()
        cc.close()
    assert _avisos(base, a) == 1 and _avisos(base, b) == 0 and _avisos(base, c) == 0
    assert len(_m(base)) == 1


def test_b591_el_worker_primero_y_el_alta_despues(base, monkeypatch):
    a = _a_con_historial(base)
    b = _persona(base, "b@ejemplo.uy")
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, iue, timeout=None: _respuesta(HISTORIAL + [NUEVO]))
    cw, cb = _dos_conexiones()
    cb.execute("set lock_timeout = '10s'")
    resultado = []
    try:
        with cw.transaction():
            chequeo.procesar(cw, None, _exp(base), HOY)
            hilo = _en_hilo(lambda: bot_repo.alta(cb, b, IUE, IUE, None, "si", movimientos=CON_M), resultado)
            hilo.join(1)
            assert hilo.is_alive()
        hilo.join(15)
        assert not hilo.is_alive() and not any(isinstance(r, Exception) for r in resultado), resultado
    finally:
        cb.close()
        cw.close()
    assert _avisos(base, a) == 1 and _avisos(base, b) == 0 and _m(base) == [(False,)]


def test_b591_el_alta_primero_y_el_worker_despues(base, monkeypatch):
    a = _a_con_historial(base)
    b = _persona(base, "b@ejemplo.uy")
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, iue, timeout=None: _respuesta(HISTORIAL + [NUEVO]))
    cw, cb = _dos_conexiones()
    cw.execute("set lock_timeout = '10s'")
    resultado = []
    exp = _exp(base)
    try:
        with cb.transaction():
            bot_repo.alta(cb, b, IUE, IUE, None, "si", movimientos=CON_M)
            hilo = _en_hilo(lambda: chequeo.procesar(cw, None, exp, HOY), resultado)
            hilo.join(1)
            assert hilo.is_alive()
        hilo.join(15)
        assert not hilo.is_alive() and not isinstance(resultado[0], Exception), resultado
    finally:
        cb.close()
        cw.close()
    assert resultado[0]["movimientos_nuevos"] == 0
    assert _avisos(base, a) == 1 and _avisos(base, b) == 0


def test_b591_el_alta_guarda_los_movimientos_antes_que_el_expediente(base, monkeypatch):
    orden = []
    original_exp, original_inc = bot_repo._guardar_expediente, bot_repo.chequeo.incorporar
    monkeypatch.setattr(bot_repo, "_guardar_expediente", lambda *a, **k: (orden.append("expediente"), original_exp(*a, **k))[1])
    monkeypatch.setattr(bot_repo.chequeo, "incorporar", lambda *a, **k: (orden.append("incorporar"), original_inc(*a, **k))[1])
    _a_con_historial(base)
    orden.clear()
    b = _persona(base, "b@ejemplo.uy")
    bot_repo.alta(base, b, IUE, IUE, None, "si", movimientos=CON_M)
    assert orden == ["incorporar", "expediente"]
    orden.clear()
    c = _persona(base, "c@ejemplo.uy")
    bot_repo.alta(base, c, "999-99994/2099", "999-99994/2099", None, "si", movimientos=CON_M)
    assert orden == ["expediente"], "un expediente nuevo sigue como siempre: se crea y se sella"


def test_b591_un_solo_lugar_inserta_movimientos():
    patron = re.compile(r"insert\s+into\s+movimientos\b", re.I)
    excluidos = ("tests", ".venv", "venv", "node_modules", ".git")
    salvo = {"scripts/repeticiones_pasadas.py",     # script de una vez (B138), a propósito
             "scripts/mutaciones.py"}               # el catálogo nombra el literal para mutarlo
    hallados = set()
    for p in RAIZ.rglob("*.py"):
        rel = p.relative_to(RAIZ).as_posix()
        if p.relative_to(RAIZ).parts[0] in excluidos or rel in salvo:
            continue
        if patron.search(p.read_text(encoding="utf-8")):
            hallados.add(rel)
    assert hallados == {"worker/repositorio.py"}, hallados

"""Las fallas que perdían, trababan o adelantaban un aviso, contra Postgres. Todo inventado (R5)."""

import psycopg
import pytest

import cuadre_avisos
import politicas
from bot import repositorio as bot_repo
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from tests.test_integracion import (HISTORIAL, HOY, IUE, NUEVO, _alta, _corrida, _respuesta,  # noqa: F401
                                    base)
from worker import chequeo, reglas

OTRO = dict(NUEVO, decreto="89/2026")


def _pasan_horas(conn, horas=3):
    conn.execute("update expedientes set ultimo_chequeo_at = ultimo_chequeo_at - make_interval(hours => %s),"
                 " ultimo_fallo_at = ultimo_fallo_at - make_interval(hours => %s)", (horas, horas))


def _pj(monkeypatch, estado=reglas.ESTADO_OK, movs=()):
    def consultar(s, u, iue, timeout=None):
        return dict(_respuesta(list(movs)), estado=estado, iue_consultada=iue)
    monkeypatch.setattr(chequeo.pj, "consultar_iue", consultar)


def _envios(conn):
    return conn.execute("select motivo, estado, fecha_lote - %s from envios order by id", (HOY,)).fetchall()


def _con_novedad(conn, monkeypatch):
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)
    _pasan_horas(conn)
    _corrida(conn, monkeypatch, HISTORIAL + [NUEVO])


def _mandar(conn, transp=None):
    transp = transp or transporte.TransporteFalso()
    return transp, sender_envio.correr(conn, {"email": transp}, "https://ej.uy", "avisos@ej.uy", 50)


def _otra_persona(conn, n):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'email', %s, now())",
                 (uid, f"p{n}@ejemplo.uy"))
    iue = f"{n}-99999/2099"
    bot_repo.alta(conn, uid, iue, iue, None, "si")


# 1
def test_un_expediente_que_revienta_no_frena_a_los_demas(base, monkeypatch, caplog):  # noqa: F811
    for n in (1, 2, 3):
        _otra_persona(base, n)
    _pj(monkeypatch, movs=HISTORIAL)
    chequeo.correr(base, None, 400, 0)
    _pasan_horas(base)
    _pj(monkeypatch, movs=HISTORIAL + [NUEVO])
    real = chequeo.incorporar

    def rompe(conn, expediente_id, iue, *a):
        if iue.startswith("1-"):
            raise ValueError("CARATULA INVENTADA")
        return real(conn, expediente_id, iue, *a)
    monkeypatch.setattr(chequeo, "incorporar", rompe)
    total = chequeo.correr(base, None, 400, 0)
    assert total["reventados"] == 1 and total["ok"] == 2 and len(_envios(base)) == 2
    assert "CARATULA" not in caplog.text and "ValueError" in caplog.text
    assert base.execute("select fallos from expedientes where iue like '1-%'").fetchone()[0] == 1, "espera su turno"


def test_con_un_reventado_el_worker_termina_en_error_para_que_salte_la_alerta(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://falso")
    monkeypatch.setattr("sys.argv", ["chequeo"])
    monkeypatch.setattr(chequeo.maquina, "exigir_instancia", lambda: 0)

    class Conexion:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(chequeo.psycopg, "connect", lambda *a, **k: Conexion())
    for total, codigo in (({"ok": 2, "reventados": 1}, 1), ({"ok": 3}, 0)):
        monkeypatch.setattr(chequeo, "correr", lambda *a, t=total: t)
        assert chequeo.main() == codigo


# 2
def test_un_error_interno_al_armar_se_reintenta_y_el_aviso_sale(base, monkeypatch):  # noqa: F811
    _con_novedad(base, monkeypatch)
    real, veces = sender_envio.armar, []

    def armar(*a, **k):
        veces.append(1)
        if len(veces) == 1:
            raise psycopg.OperationalError("corte")
        return real(*a, **k)
    monkeypatch.setattr(sender_envio, "armar", armar)
    assert _mandar(base)[1] == {"reintentar": 1}
    base.execute("update envios set proximo_intento_at = now()")
    transp, total = _mandar(base)
    assert total == {"enviado": 1} and len(transp.enviados) == 1


def test_un_error_interno_que_no_se_va_termina_fallido(base, monkeypatch):  # noqa: F811
    _con_novedad(base, monkeypatch)

    def armar(*a, **k):
        raise KeyError("x")
    monkeypatch.setattr(sender_envio, "armar", armar)
    for _ in range(politicas.MAX_INTENTOS + 2):
        _mandar(base)
        base.execute("update envios set proximo_intento_at = now()")
    assert base.execute("select estado, intentos from envios").fetchone() == ("fallido", politicas.MAX_INTENTOS)


# 3
def test_si_el_aviso_del_dia_fallo_otra_novedad_lo_revive_con_todo(base, monkeypatch):  # noqa: F811
    _con_novedad(base, monkeypatch)
    base.execute("update envios set estado = 'fallido', intentos = 4")
    _pasan_horas(base)
    _corrida(base, monkeypatch, HISTORIAL + [NUEVO, OTRO])
    assert _envios(base) == [("movimiento", "pendiente", 0)]
    transp, _ = _mandar(base)
    assert len(transp.enviados) == 1


# 4 y 5
@pytest.mark.parametrize("sale_antes", [False, True])
def test_la_novedad_despues_de_dejo_de_aparecer_sale_al_dia_siguiente(base, monkeypatch, sale_antes):  # noqa: F811
    _alta(base)
    _corrida(base, monkeypatch, HISTORIAL)
    _pj(monkeypatch, estado=reglas.ESTADO_NO_ESTA)
    for _ in range(2):
        _pasan_horas(base)
        chequeo.correr(base, None, 400, 0)
    assert _envios(base) == [("desaparicion", "pendiente", 0)]
    if sale_antes:
        _mandar(base)
    _pasan_horas(base)
    _corrida(base, monkeypatch, HISTORIAL + [NUEVO])
    assert _envios(base)[1:] == [("movimiento", "pendiente", 1)]
    _mandar(base)
    # Un día después, el aviso corrido trae la novedad aunque «dejó de aparecer» haya salido más tarde que ella.
    for (envio,) in base.execute("select id from envios order by fecha_lote").fetchall():
        base.execute("update envios set fecha_lote = fecha_lote - 1, creado_at = creado_at - interval '1 day',"
                     " enviado_at = enviado_at - interval '1 day' + interval '1 hour' where id = %s", (envio,))
    base.execute("update movimientos set visto_at = visto_at - interval '1 day' where not historico")
    base.execute("update suscripciones set optin_at = optin_at - interval '2 days'")
    monkeypatch.setattr(sender_repo, "_LISTOS", "estado = 'pendiente'")   # Sin la espera de las 8
    transp, total = _mandar(base)
    assert total == {"enviado": 1} and "Resolución" in transp.enviados[0].get_content()


def _respuestas(monkeypatch, *estados):
    """Una respuesta por consulta; una excepción se levanta."""
    cola = list(estados)

    def consultar(s, u, iue, timeout=None):
        e = cola.pop(0)
        if isinstance(e, Exception):
            raise e
        return dict(_respuesta(HISTORIAL + [NUEVO] if e == reglas.ESTADO_OK else []), estado=e, iue_consultada=iue)
    monkeypatch.setattr(chequeo.pj, "consultar_iue", consultar)
    return cola


def _una_corrida(base, monkeypatch, *estados):
    _pasan_horas(base)
    cola = _respuestas(monkeypatch, *estados)
    chequeo.correr(base, None, 400, 0)
    assert cola == []


def test_que_no_se_encuentra_se_avisa_recien_en_la_corrida_siguiente(base, monkeypatch):  # noqa: F811
    _alta(base)
    _corrida(base, monkeypatch, HISTORIAL)
    _una_corrida(base, monkeypatch, reglas.ESTADO_NO_ESTA)
    assert _envios(base) == []
    _una_corrida(base, monkeypatch, reglas.ESTADO_NO_ESTA)
    assert _envios(base) == [("desaparicion", "pendiente", 0)]


def test_si_en_la_corrida_siguiente_aparece_no_avisa_que_falta_y_no_pierde_la_novedad(base, monkeypatch):  # noqa: F811
    _alta(base)
    _corrida(base, monkeypatch, HISTORIAL)
    _una_corrida(base, monkeypatch, reglas.ESTADO_NO_ESTA)
    _una_corrida(base, monkeypatch, reglas.ESTADO_OK)
    assert _envios(base) == [("movimiento", "pendiente", 0)]


def test_si_la_segunda_consulta_de_una_reserva_lo_trae_no_avisa_la_reserva(base, monkeypatch):  # noqa: F811
    _alta(base)
    _corrida(base, monkeypatch, HISTORIAL)
    _una_corrida(base, monkeypatch, reglas.ESTADO_RESERVA, reglas.ESTADO_OK)
    assert _envios(base) == [("movimiento", "pendiente", 0)]


@pytest.mark.parametrize("segunda", [TimeoutError(), reglas.ESTADO_NO_ESTA])
def test_reserva_sin_confirmar_no_avisa_y_la_corrida_siguiente_lo_confirma(base, monkeypatch, segunda):  # noqa: F811
    _alta(base)
    _corrida(base, monkeypatch, HISTORIAL)
    _una_corrida(base, monkeypatch, reglas.ESTADO_RESERVA, segunda)
    assert _envios(base) == []
    _pasan_horas(base)
    _respuestas(monkeypatch, reglas.ESTADO_RESERVA, reglas.ESTADO_RESERVA)
    chequeo.correr(base, None, 400, 0)
    assert _envios(base) == [("reserva", "pendiente", 0)]


def test_una_lectura_no_avisa_y_no_pregunta_dos_veces(base, monkeypatch):  # noqa: F811
    from worker import repositorio as worker_repo
    _alta(base)
    _corrida(base, monkeypatch, HISTORIAL)
    _pasan_horas(base)
    _respuestas(monkeypatch, reglas.ESTADO_NO_ESTA)
    chequeo.procesar(base, None, worker_repo.expedientes_a_chequear(base)[0], HOY, penalizar=False)
    assert _envios(base) == []


def test_el_cuadre_ve_la_novedad_tapada_por_otro_aviso(base, monkeypatch):  # noqa: F811
    from datetime import datetime
    _con_novedad(base, monkeypatch)
    base.execute("update suscripciones set optin_at = now() - interval '1 day'")
    base.execute("update destinos set verificado_at = now() - interval '1 day'")
    ahora = datetime.now(politicas.TZ) + 2 * cuadre_avisos.GRACIA
    base.execute("update movimientos set visto_at = now() where not historico")
    assert not cuadre_avisos.cuadre(base, ahora)["sin_encolar"]
    base.execute("update envios set motivo = 'desaparicion'")
    assert len(cuadre_avisos.cuadre(base, ahora)["sin_encolar"]) == 1
    base.execute("update envios set motivo = 'movimiento', fecha_lote = fecha_lote + 1")
    assert not cuadre_avisos.cuadre(base, ahora)["sin_encolar"]


# 6
def test_un_envio_trabado_vuelve_a_la_cola_y_no_antes(base, monkeypatch):  # noqa: F811
    _con_novedad(base, monkeypatch)
    assert len(sender_repo.reclamar(base)) == 1
    assert sender_repo.reclamar(base) == [], "otro proceso puede estar mandándolo"
    base.execute("update envios set proximo_intento_at = now()")
    transp, total = _mandar(base)
    assert total == {"enviado": 1} and len(transp.enviados) == 1
    assert _mandar(base)[1] == {}


def test_un_envio_que_mata_al_proceso_no_se_retoma_para_siempre(base, monkeypatch):  # noqa: F811
    _con_novedad(base, monkeypatch)
    veces = 0
    while sender_repo.reclamar(base) and veces < 20:
        veces += 1
        base.execute("update envios set proximo_intento_at = now()")
    assert veces == politicas.MAX_INTENTOS


def test_un_envio_trabado_de_antes_de_este_cambio_no_sale_de_golpe(base, monkeypatch):  # noqa: F811
    _con_novedad(base, monkeypatch)
    base.execute("update envios set estado = 'enviando', proximo_intento_at = null")
    assert sender_repo.reclamar(base) == []


def test_un_aviso_de_edictos_trabado_tambien_vuelve(base):  # noqa: F811
    from sender import edictos
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    did = base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'telegram', '1', now())"
                       " returning id", (uid,)).fetchone()[0]
    base.execute("insert into edictos_avisos (usuario_id, destino_id, motivo, publicaciones) values (%s, %s, 'demora', '{}')", (uid, did))
    assert len(edictos.reclamar(base)) == 1 and edictos.reclamar(base) == []
    base.execute("update edictos_avisos set proximo_intento_at = now()")
    assert edictos.reclamar(base)[0]["intentos"] == 1


def test_un_aviso_de_edictos_que_revienta_se_reintenta(monkeypatch):
    from sender import edictos
    from tests.test_sender_edictos import RepoFalso, aviso

    def rompe(*a, **k):
        raise psycopg.OperationalError("corte")
    monkeypatch.setattr(edictos, "procesar", rompe)
    for intentos, marca in ((0, "reintent"), (politicas.MAX_INTENTOS - 1, "fallido")):
        repo = RepoFalso([dict(aviso(id=1), intentos=intentos)])
        assert edictos.correr(None, None, "https://ej.uy", repo=repo) == {"error": 1}
        assert repo.hecho[-1][0].startswith(marca)

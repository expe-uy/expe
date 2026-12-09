"""B746: el aviso de una resolución que cita a una audiencia lo dice en el aviso.

Sobre Postgres y con los escenarios del Poder Judicial inventado (`escenarios_pj.py`, R5): el worker trae los movimientos y el
texto de la resolución del inventado, guarda la audiencia (solo fecha y hora, R2) y el sender arma el aviso por correo y por
Telegram. Lo que importa primero es el punto de no frenar: el aviso ya está en la cola cuando empieza la lectura, y si leer
falla el aviso sale igual, sin la línea. Y un aviso sin audiencia sale igual que antes de B746.

LO QUE NO CUBRE: el Poder Judicial de verdad (el texto real puede escribir la fecha de otra forma: eso lo cubre
`tests/test_audiencia_decreto.py`) ni la captura del aviso en un Telegram de verdad.
"""
import logging
from datetime import datetime, timedelta

import pytest

import audiencias_db
import fechas
import pj_inventado
import politicas
import textos
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from tests.test_integracion import DSN, base  # noqa: F401  (la fixture)
from bot import repositorio as bot_repo
from web import decreto as mod_decreto
from worker import chequeo
from worker import repositorio as worker_repo

HOY = datetime.now(politicas.TZ).date()
BASE_URL = "http://127.0.0.1:5003"


@pytest.fixture
def inventado(base, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EXPE_PJ_INVENTADO_ESTADO", str(tmp_path / "estado.json"))
    monkeypatch.setenv(pj_inventado.VARIABLE, "1")
    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setenv("BASE_URL", BASE_URL)
    return base


def _seguir(conn, nombre):
    """El alta del escenario y la primera corrida (que registra sin avisar). Devuelve la IUE."""
    iue = pj_inventado.escenarios()[nombre]["iue"]
    usuario_id = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'email', 'prueba@ejemplo.uy', now())", (usuario_id,))
    bot_repo.alta(conn, usuario_id, iue, iue, None, "si")
    assert _corrida(conn)["encolados"] == 0
    return iue


def _corrida(conn):
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    exp = worker_repo.expedientes_a_chequear(conn)[0]
    return chequeo.procesar(conn, None, exp, HOY)


def _avanzar(conn, nombre, ahora=None):
    pj_inventado.avanzar(nombre, ahora=ahora)
    r = _corrida(conn)
    assert r["movimientos_nuevos"] == 1
    return r


def _cuerpos(conn):
    """El aviso encolado, armado por correo y por Telegram (el texto que lee la persona)."""
    envio = conn.execute("select id from envios where motivo = 'movimiento'").fetchone()[0]
    d = sender_repo.datos(conn, envio)
    correo = sender_envio.armar(conn, d, BASE_URL, canal="email").cuerpo
    telegram = sender_envio.armar(conn, d, BASE_URL, canal="telegram").cuerpo
    return correo, str(telegram)


def _linea(fecha, hora=None):
    if hora is None:
        return textos.AVISO_AUDIENCIA_SIN_HORA.format(fecha=fechas.larga(fecha))
    return textos.AVISO_AUDIENCIA_CON_HORA.format(fecha=fechas.larga(fecha), hora=hora)


def _la_audiencia(conn):
    return audiencias_db.de_las_resoluciones(conn, conn.execute("select id from expedientes").fetchone()[0], [HOY], HOY)


def test_una_resolucion_que_cita_a_audiencia_lo_dice_en_el_aviso_por_correo_y_por_telegram(inventado):
    conn = inventado
    _seguir(conn, "audiencia")
    _avanzar(conn, "audiencia")
    aud, = _la_audiencia(conn)
    assert aud["hora"] is not None and aud["hora"].strftime("%H:%M") == "10:30"
    correo, telegram = _cuerpos(conn)
    linea = _linea(aud["fecha"], "10:30")
    assert "Esta resolución cita a una audiencia el" in linea and "a las 10:30" in linea
    assert linea in correo
    assert linea in telegram
    # Y sale UNA vez, después de la resolución del día.
    assert correo.count(linea) == 1 and correo.index(textos.DIA_RESOLVIO) < correo.index(linea)


def test_sin_hora_dice_la_version_sin_hora(inventado):
    conn = inventado
    _seguir(conn, "sin_hora")
    _avanzar(conn, "sin_hora")
    aud, = _la_audiencia(conn)
    assert aud["hora"] is None
    correo, telegram = _cuerpos(conn)
    assert _linea(aud["fecha"]) in correo and _linea(aud["fecha"]) in telegram
    assert " a las " not in _linea(aud["fecha"])


@pytest.mark.parametrize("nombre", ["dos_fechas", "movimiento_nuevo"])
def test_dos_fechas_o_ninguna_no_dicen_nada(inventado, nombre):
    conn = inventado
    _seguir(conn, nombre)
    _avanzar(conn, nombre)
    assert _la_audiencia(conn) == []
    correo, telegram = _cuerpos(conn)
    assert "cita a una audiencia" not in correo and "cita a una audiencia" not in telegram


def test_un_aviso_sin_audiencia_sale_igual_que_antes(inventado, monkeypatch):
    """El cuerpo con la lectura de B746 y sin ella es el mismo, letra por letra, por los dos canales."""
    conn = inventado
    _seguir(conn, "movimiento_nuevo")
    _avanzar(conn, "movimiento_nuevo")
    con_b746 = _cuerpos(conn)
    monkeypatch.setattr(sender_envio, "_lineas_de_audiencia", lambda *a: [])
    sin_b746 = _cuerpos(conn)
    # El enlace lleva un token nuevo en cada armado: se compara sin él.
    limpiar = lambda c: "\n".join(l for l in c.splitlines() if BASE_URL not in l)  # noqa: E731
    assert [limpiar(c) for c in con_b746] == [limpiar(c) for c in sin_b746]


def test_la_prorroga_dice_la_fecha_nueva_y_no_la_vieja(inventado):
    """La prórroga es de un día posterior (la de un mismo día no reemplaza: `audiencias_db.guardar`, regla 2)."""
    conn = inventado
    _seguir(conn, "audiencia_prorrogada")
    _avanzar(conn, "audiencia_prorrogada")
    vieja, = _la_audiencia(conn)
    _avanzar(conn, "audiencia_prorrogada", ahora=datetime.now(politicas.TZ).replace(tzinfo=None) + timedelta(days=1))
    exp = conn.execute("select id from expedientes").fetchone()[0]
    nueva, = audiencias_db.de_las_resoluciones(conn, exp, [HOY, HOY + timedelta(days=1)], HOY)
    assert nueva["fecha_anterior"] == vieja["fecha"] and nueva["fecha"] > vieja["fecha"]
    correo, telegram = _cuerpos(conn)
    assert _linea(nueva["fecha"], "11:00") in correo and _linea(nueva["fecha"], "11:00") in telegram
    assert _linea(vieja["fecha"], "10:30") not in correo


# --- el punto de no frenar ------------------------------------------------------------------------------------------------

def test_la_lectura_empieza_con_el_aviso_ya_en_la_cola_y_con_tope_de_espera(inventado, monkeypatch):
    conn = inventado
    _seguir(conn, "audiencia")
    vistos = []
    traer = mod_decreto.traer

    def mirando(session, iue, nro, timeout=None):
        # Desde OTRA conexión: si el envío no estuviera confirmado, no se vería.
        import psycopg
        with psycopg.connect(DSN, autocommit=True) as otra:
            vistos.append((otra.execute("select count(*) from envios where motivo = 'movimiento'").fetchone()[0], timeout))
        return traer(session, iue, nro, timeout=timeout)

    monkeypatch.setattr(mod_decreto, "traer", mirando)
    _avanzar(conn, "audiencia")
    assert vistos == [(1, politicas.SEGUNDOS_DECRETO_DEL_AVISO)]


@pytest.mark.parametrize("falla", ["traer", "extraer", "guardar"])
def test_si_leer_falla_el_aviso_sale_igual_sin_la_linea(inventado, monkeypatch, falla):
    conn = inventado
    _seguir(conn, "audiencia")

    def revienta(*a, **k):
        raise RuntimeError("Señálase audiencia preliminar")   # un mensaje con texto de la resolución: no puede ir al log

    import audiencia_decreto
    objetivo = {"traer": (mod_decreto, "traer"), "extraer": (audiencia_decreto, "extraer"),
                "guardar": (audiencias_db, "guardar")}[falla]
    monkeypatch.setattr(*objetivo, revienta)
    r = _avanzar(conn, "audiencia")
    assert r["encolados"] == 1 and r["ok"] == 1
    assert conn.execute("select count(*) from audiencias").fetchone()[0] == 0
    transp = transporte.TransporteFalso()
    envio = sender_repo.reclamar(conn)[0]
    assert sender_envio.procesar(conn, {"email": transp}, envio, BASE_URL, "avisos@ej.uy") == "enviado"
    cuerpo = transp.enviados[0].get_content()
    assert textos.DIA_RESOLVIO in cuerpo and "cita a una audiencia" not in cuerpo


def test_si_el_sender_no_puede_leer_la_audiencia_el_aviso_sale_sin_la_linea(inventado, monkeypatch, caplog):
    conn = inventado
    _seguir(conn, "audiencia")
    _avanzar(conn, "audiencia")
    monkeypatch.setattr(audiencias_db, "de_las_resoluciones",
                        lambda *a: (_ for _ in ()).throw(RuntimeError("valor de la base")))
    with caplog.at_level(logging.WARNING):
        correo, telegram = _cuerpos(conn)
    assert textos.DIA_RESOLVIO in correo and "cita a una audiencia" not in correo + telegram
    assert "valor de la base" not in caplog.text and "RuntimeError" in caplog.text


def test_el_texto_de_la_resolucion_no_se_guarda_ni_va_al_log(inventado, caplog):
    """R2: de la resolución entra la fecha y la hora; ni la columna `decreto` ni el log llevan una letra del texto."""
    conn = inventado
    _seguir(conn, "audiencia")
    with caplog.at_level(logging.DEBUG):
        _avanzar(conn, "audiencia")
    assert conn.execute("select count(*) from audiencias where decreto is not null").fetchone()[0] == 0
    assert "comparecer" not in caplog.text and "Señálase" not in caplog.text


def test_entre_dos_consultas_de_resolucion_va_la_pausa_y_pasado_el_tope_no_se_lee_mas(base, monkeypatch):  # noqa: F811
    """Las resoluciones del aviso se piden al Poder Judicial con la misma pausa que los expedientes, y como mucho
    `MAX_DECRETOS_DEL_AVISO` por expediente."""
    conn = base
    exp_id = conn.execute("insert into expedientes (iue, iue_original) values ('999-99999/2099', '999-99999/2099')"
                          " returning id").fetchone()[0]
    pedidos, pausas = [], []

    def traer(session, iue, nro, timeout=None):
        pedidos.append(nro)
        return mod_decreto.Resolucion(mod_decreto.NO_DISPONIBLE)

    monkeypatch.setattr(mod_decreto, "traer", traer)
    nuevos = [{"fecha": HOY, "tipo": "Decreto", "decreto": f"{n}/2099"} for n in range(1, 6)]
    exp = {"id": exp_id, "iue": "999-99999/2099", "iue_original": "999-99999/2099"}
    assert chequeo.leer_audiencias(conn, None, exp, nuevos, HOY, pausa=1.5, dormir=pausas.append) == 0
    assert len(pedidos) == politicas.MAX_DECRETOS_DEL_AVISO
    assert pausas == [1.5] * (politicas.MAX_DECRETOS_DEL_AVISO - 1)

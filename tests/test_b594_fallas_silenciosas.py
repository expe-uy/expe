"""B594 (31/10/2026): las fallas silenciosas que importan para el lanzamiento (un informe interno, no publicado: H2, H4, H5, H8, H14, H17). Datos inventados (R5)."""
import re
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

import audiencia_decreto as ad
import audiencias_db as adb
import errores
import metricas
import politicas
import registro_busquedas as rb
import tanda_edictos
from bot import comandos, sesion
from bot import repositorio as bot_repo
from resumen import job
from sender import transporte
from tests.test_integracion import IUE, base  # noqa: F401
from tests.test_resumen import SANOS, VACIO, _capacidad, datos

AHORA = datetime(2099, 11, 3, 12, 0, tzinfo=politicas.TZ)


@pytest.fixture(autouse=True)
def _sin_avisos_reales(monkeypatch):
    monkeypatch.setattr(rb, "_avisar", lambda m: None)


def _metrica(base, clave):
    return int(base.execute("select coalesce(sum(valor), 0) from metricas_diarias where clave = %s", (clave,)).fetchone()[0])


# --- H2: el camino de edictos por expediente que falla se cuenta y se alerta -------------------------------------------------------

def test_si_el_camino_de_edictos_por_expediente_levanta_la_tanda_lo_cuenta(base, monkeypatch):
    def roto(*a, **k):
        raise RuntimeError("se cayó")
    monkeypatch.setattr(tanda_edictos, "correr_iues", roto)
    monkeypatch.setattr(tanda_edictos, "seguimientos", lambda conn: [])
    leer = lambda *a, **k: []      # noqa: E731
    leer.carpeta = "/tmp/no-importa"
    try:
        tanda_edictos.correr(base, AHORA.date(), leer, ahora=AHORA)
    except Exception:
        pass                       # lo que haga el resto de la tanda con un lector falso no es lo que se prueba
    assert _metrica(base, metricas.EDICTOS_IUES_FALLIDOS) == 1


def test_el_resumen_alerta_si_el_camino_de_edictos_por_expediente_fallo():
    texto = job.cuerpo(datos(conteos={metricas.EDICTOS_TANDAS_CORRIDAS: 1, metricas.EDICTOS_IUES_FALLIDOS: 2}))
    plano = " ".join(texto.split())
    assert "ALERTA: el camino de edictos por expediente falló 2 veces" in plano
    assert "ALERTA: el camino de edictos por expediente" not in " ".join(job.cuerpo(datos(conteos={metricas.EDICTOS_TANDAS_CORRIDAS: 1})).split())


# --- H4: el registro corto que no se pudo grabar se cuenta -----------------------------------------------------------------------

def test_si_la_fila_del_registro_corto_no_se_puede_grabar_se_cuenta(base):
    base.execute("alter table registro_busquedas rename to registro_busquedas_x")
    assert rb.registrar(base, AHORA, "203.0.113.9", "edictos", 200, "ua", {}, True) is False
    assert _metrica(base, metricas.REGISTRO_NO_GRABADO) == 1


def test_si_la_alerta_del_registro_no_se_puede_grabar_se_cuenta(base):
    base.execute("alter table registro_alertas rename to registro_alertas_x")
    assert rb.alertar(base, AHORA, rb.ALERTA_UMBRAL_DIA) is False
    assert _metrica(base, metricas.REGISTRO_ALERTA_NO_GRABADA) == 1


def test_el_resumen_alerta_de_los_huecos_del_registro_corto():
    s = _capacidad(conteos={**SANOS["conteos"], metricas.REGISTRO_NO_GRABADO: 3, metricas.REGISTRO_ALERTA_NO_GRABADA: 1})
    assert "ALERTA: 3 búsquedas NO dejaron su fila en el registro corto de IP" in s
    assert "ALERTA: 1 alertas del registro no se pudieron grabar" in s
    assert "NO dejaron su fila" not in _capacidad()


# --- H5: lo que se guarda en una columna no lleva el mensaje de una excepción ---------------------------------------------------

def test_el_motivo_de_un_fallo_de_base_no_lleva_el_detail_con_los_valores(base):
    import psycopg
    base.execute("insert into usuarios default values")
    uid = base.execute("select max(id) from usuarios").fetchone()[0]
    base.execute("insert into destinos (usuario_id, tipo, valor) values (%s, 'telegram', 'VALOR-SECRETO-777')", (uid,))
    with pytest.raises(psycopg.errors.UniqueViolation) as caido:
        with base.transaction():
            base.execute("insert into destinos (usuario_id, tipo, valor) values (%s, 'telegram', 'VALOR-SECRETO-777')", (uid,))
    assert "VALOR-SECRETO-777" in str(caido.value), "el DETAIL de la base sí trae el valor: por eso no se guarda el mensaje"
    motivo = errores.motivo(caido.value)
    assert "VALOR-SECRETO-777" not in motivo and motivo.startswith("UniqueViolation") and "restriccion=" in motivo


def test_el_motivo_de_cualquier_otro_fallo_es_solo_la_clase():
    assert errores.motivo(RuntimeError("token secreto https://api/botABC123")) == "RuntimeError"


def test_el_envio_que_falla_guarda_el_motivo_y_no_el_mensaje():
    import inspect
    from sender import envio
    fuente = inspect.getsource(envio._despachar)
    assert "errores.motivo(e)" in fuente and "{type(e).__name__}: {e}" not in fuente


def test_ses_devuelve_el_codigo_y_nunca_el_mensaje_con_la_direccion():
    class ClienteRoto:
        def send_raw_email(self, **_):
            raise type("MessageRejected", (Exception,), {})("Email address is not verified: persona.inventada@ej.uy")

    r = transporte.TransporteSES(cliente=ClienteRoto()).enviar(transporte.armar_mensaje_simple("a@ej.uy", "b@ej.uy", "x", "y"))
    assert r.error == "MessageRejected" and "persona.inventada" not in r.error and r.permanente


# --- H8: el comando /audiencias --------------------------------------------------------------------------------------------------------

def _sus(conn, activa=True):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    sus = bot_repo.alta(conn, uid, IUE, IUE, None, "si")
    conn.execute("update suscripciones set alias = 'mi juicio', activa = %s where id = %s", (activa, sus["id"]))
    exp = conn.execute("select expediente_id from suscripciones where id = %s", (sus["id"],)).fetchone()[0]
    return uid, sus["id"], exp


def test_el_comando_audiencias_se_reconoce_y_responde_con_el_alias_la_fecha_y_la_hora(base, monkeypatch):
    assert comandos.parsear("audiencias").nombre == comandos.AUDIENCIAS
    uid, _, exp = _sus(base)
    adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), time(10, 30), False), "12", date(2099, 10, 1), date(2099, 10, 15))
    monkeypatch.setattr(sesion, "_hoy", lambda: date(2099, 10, 15))
    texto = sesion._atender_audiencias(SimpleNamespace(conn=base, usuario_id=uid))
    assert "mi juicio" in texto and "3 de noviembre" in texto and "10:30" in texto
    assert f"mi juicio ({IUE}): " in texto, "B901: el número, para preguntar en el juzgado"


# --- H14: una suscripción dada de baja no lista sus audiencias ------------------------------------------------------------

def test_audiencias_no_lista_las_de_un_expediente_dado_de_baja(base):
    uid, _, exp = _sus(base, activa=False)
    adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), time(10, 30), False), "12", date(2099, 10, 1), date(2099, 10, 15))
    assert adb.del_usuario(base, uid, date(2099, 10, 15)) == []


# --- H17: las alertas de B580 y B587 salen juntas, con la sangría de las demás ------------------------------------------

def test_las_alertas_de_audiencias_y_del_registro_van_a_la_lista_de_alertas():
    s = "\n".join(l for l in job.cuerpo(datos(**{**SANOS, "conteos": {**SANOS["conteos"], metricas.RECORDATORIOS_AUDIENCIA_VENCIDOS: 2,
                                                    metricas.ATAQUE_SIN_CLAVE: 1, metricas.ATAQUE_NO_GRABADO: 1}})).splitlines() if "ALERTA:" in l)
    lineas = s.splitlines()
    assert len(lineas) >= 3 and all(l.startswith("  ") for l in lineas), "todas con la sangría de la lista de alertas"

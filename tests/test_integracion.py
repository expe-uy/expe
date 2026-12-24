"""
El ciclo completo contra Postgres real.

Los dobles no agarran esta familia y no la van a agarrar nunca. Los tres bugs
que aparecieron corriendo el ciclo estaban en el SQL o en la interacción entre
dos decisiones correctas por separado:

- `pg_advisory_xact_lock(1, bigint)` parsea y no existe.
- `ON CONFLICT` contra un índice parcial necesita repetir el `WHERE`.
- Sellar `visto_at` con `now()` en la primera corrida, más definir el lote por
  `visto_at`, hacen que el primer aviso real del mismo día arrastre todo el
  historial.

Este test corre alta, primera corrida, segunda corrida y aviso, y verifica
**cuántos movimientos lista el mail**, que es donde se ve el tercero.

Se salta si no hay Postgres.
"""

from worker import reglas
import logging
import os
import pathlib
from datetime import date, datetime, timedelta

import edictos
import errores
import politicas
import pytest
import textos

from bot import repositorio as bot_repo
from bot import sesion as bot_sesion
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from bases import dsn_de_prueba  # noqa: E402
from worker import chequeo
from worker import repositorio as worker_repo

DSN = dsn_de_prueba(pathlib.Path(__file__).resolve().parents[1])

# La fecha del día, no una fija. El lote se selecciona por `visto_at`, que se
# escribe con el reloj real: un HOY hardcodeado hace que el test pase el día
# que se escribió y falle al siguiente, que es la peor clase de test.

# Este test hace `drop schema public cascade`. La base de desarrollo de este
# proyecto tiene expedientes REALES (R6), así que se niega a correr contra
# cualquier base cuyo nombre no la declare de prueba. No alcanza con el valor
# por defecto: alguien puede exportar DATABASE_URL_TEST apuntando a la de
# desarrollo, y entonces el test le borra el expediente de una persona.
# El criterio vive en `bases.py`, compartido con la ventana reducida de edictos.
from bases import SUFIJOS_DE_PRUEBA, es_base_de_prueba, nombre_de_base  # noqa: E402,F401

CONFIRMACION = "PERMITIR_BORRAR_BASE"
HOY = datetime.now(politicas.TZ).date()
IUE = "999-99999/2099"          # inventada entera (R5)

HISTORIAL = [
    {"fecha": "01/02/2026", "tipo": "Mesa De Giro", "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"},
    {"fecha": "05/02/2026", "tipo": "Decreto", "decreto": "11/2026", "sede": "Jdo.Ldo. Ejemplo 2ºT"},
    {"fecha": "09/02/2026", "tipo": "Notificaciones", "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"},
    {"fecha": "12/02/2026", "tipo": "Oficina Actuaria", "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"},
]
NUEVO = {"fecha": f"{HOY:%d/%m/%Y}", "tipo": "Decreto", "decreto": "88/2026",
         "sede": "Jdo.Ldo. Ejemplo 2ºT"}


def _respuesta(movs):
    return {"estado": reglas.ESTADO_OK, "iue_consultada": IUE, "caratula": "",
            "movimientos": movs}


@pytest.fixture
def base():
    psycopg = pytest.importorskip("psycopg")
    nombre = nombre_de_base(DSN)

    if not es_base_de_prueba(DSN) and os.environ.get(CONFIRMACION) != "si":
        pytest.fail(
            f"Este test borra el esquema de «{nombre}», y ese nombre no la "
            f"declara base de prueba. La base de desarrollo tiene expedientes "
            f"reales (R6). Usá una que termine en {' o '.join(SUFIJOS_DE_PRUEBA)}, "
            f"o exportá {CONFIRMACION}=si si estás seguro.",
            pytrace=False)
    try:
        from psycopg.conninfo import make_conninfo
        with psycopg.connect(make_conninfo(DSN, dbname="postgres"),
                             autocommit=True, connect_timeout=3) as admin:
            if not admin.execute("select 1 from pg_database where datname = %s",
                                 (nombre,)).fetchone():
                admin.execute(f'create database "{nombre}"')
    except Exception as e:                       # pragma: no cover
        pytest.skip(f"sin Postgres disponible: {type(e).__name__}")

    conn = psycopg.connect(DSN, autocommit=True)
    conn.execute("drop schema public cascade; create schema public;")
    conn.execute(pathlib.Path("db/schema.sql").read_text())
    yield conn
    conn.close()


def _alta(conn):
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    conn.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at)"
        " values (%s, 'email', 'prueba@ejemplo.uy', now())", (usuario_id,))
    return bot_repo.alta(conn, usuario_id, IUE, IUE, None, "si")


def _corrida(conn, monkeypatch, movs):
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda s, u, iue, timeout=None: _respuesta(movs))
    exp = worker_repo.expedientes_a_chequear(conn)[0]
    return chequeo.procesar(conn, None, exp, HOY)


def _lineas_de_movimiento(cuerpo):
    return [l for l in cuerpo.splitlines() if l.startswith("  ") and "·" in l]


def test_el_primer_aviso_real_no_arrastra_el_historial(base, monkeypatch):
    conn = base
    sus = _alta(conn)
    assert sus["alias"] == "Expediente 1"

    # --- primera corrida: registra y no avisa -------------------------------
    r1 = _corrida(conn, monkeypatch, HISTORIAL)
    assert r1["movimientos_nuevos"] == len(HISTORIAL)
    assert r1["encolados"] == 0
    assert conn.execute("select count(*) from envios").fetchone()[0] == 0
    assert conn.execute(
        "select bool_and(historico) from movimientos").fetchone()[0] is True

    # --- segunda corrida, EL MISMO DÍA, con un movimiento nuevo -------------
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    r2 = _corrida(conn, monkeypatch, HISTORIAL + [NUEVO])
    assert r2["movimientos_nuevos"] == 1
    assert r2["encolados"] == 1

    # --- el aviso lista SOLO el movimiento nuevo ---------------------------
    transp = transporte.TransporteFalso()
    envio = sender_repo.reclamar(conn)[0]
    assert sender_envio.procesar(conn, {"email": transp}, envio,
                                 "https://ej.uy", "avisos@ej.uy") == "enviado"

    cuerpo = transp.enviados[0].get_content()
    lineas = _lineas_de_movimiento(cuerpo)
    assert len(lineas) == 1, f"el aviso listó {len(lineas)} movimientos:\n{cuerpo}"
    import textos
    assert textos.DIA_RESOLVIO in lineas[0]
    assert f"{HOY:%d/%m/%Y}" in lineas[0]

    # B901: el número y el juzgado van en el cuerpo, en su renglón; ni en el asunto ni en la primera línea
    asunto = transp.enviados[0]["Subject"]
    assert f"\nNúmero de expediente: {IUE}\nJuzgado: " in cuerpo
    assert IUE not in asunto and "Ejemplo" not in asunto
    assert IUE not in cuerpo.split("\n", 1)[0] and "Ejemplo" not in cuerpo.split("\n", 1)[0]


def test_lo_publicado_entre_el_alta_y_la_primera_corrida_se_avisa(base, monkeypatch):
    """DESTACADO EN LA SECCIÓN 14.5. El alta guarda lo que consultó, y la
    primera corrida se decidía con `ultimo_chequeo_at` nulo, que el alta no
    sellaba a propósito: lo publicado entre el alta y esa corrida quedaba
    histórico y no se avisaba nunca. Un alta un viernes de noche perdía el
    decreto del lunes temprano, que es la primera novedad real de esa persona."""
    from worker import reglas
    conn = base
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    conn.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at)"
        " values (%s, 'email', 'prueba@ejemplo.uy', now())", (usuario_id,))
    filas = reglas.filas_de(HISTORIAL)
    bot_repo.alta(conn, usuario_id, IUE, IUE, None, "si", movimientos=filas)

    chequeo_at, cargado_at = conn.execute(
        "select ultimo_chequeo_at, historial_cargado_at from expedientes").fetchone()
    assert chequeo_at is not None, "el alta consultó: la marca tiene que decirlo"
    assert cargado_at is not None

    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    r = _corrida(conn, monkeypatch, HISTORIAL + [NUEVO])
    assert r["movimientos_nuevos"] == 1
    assert r["encolados"] == 1, "lo publicado después del alta se tiene que avisar"
    assert conn.execute("select historico from movimientos where decreto = '88/2026'"
                        ).fetchone()[0] is False


def test_un_alta_sin_lo_consultado_no_sella_nada(base):
    """Con `movimientos=None` no se sabe qué se consultó: la primera corrida
    hace lo de siempre (el alta web, hasta que le pase lo consultado)."""
    _alta(base)
    assert base.execute("select ultimo_chequeo_at, historial_cargado_at"
                        " from expedientes").fetchone() == (None, None)


def test_la_migracion_de_bienvenida_es_idempotente_y_la_deja_fuera_del_tope(base):
    """B33: el motivo nuevo, y sobre todo QUE NO CUENTE PARA EL UNO POR DÍA.

    Si contara, darse de alta un día con movimiento se comería el aviso de ese
    día: el índice parcial lo rechazaría y el worker no volvería a intentarlo,
    porque para él ya hay un envío de esa suscripción para esa fecha.
    """
    import importlib.util
    from datetime import date
    spec = importlib.util.spec_from_file_location(
        "m007", "db/migraciones/007_bienvenida.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for _ in range(2):          # idempotente
        for sentencia in m.SENTENCIAS:
            base.execute(sentencia)

    _alta(base)
    sus = base.execute("select id from suscripciones").fetchone()[0]
    destino = base.execute("select id from destinos").fetchone()[0]
    hoy = date(2099, 1, 5)
    base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
                 " values (%s, %s, %s, 'bienvenida')", (sus, destino, hoy))
    # El aviso del mismo día entra igual: son dos filas, no una rechazada.
    base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
                 " values (%s, %s, %s, 'movimiento')", (sus, destino, hoy))
    assert base.execute("select count(*) from envios where fecha_lote = %s",
                        (hoy,)).fetchone()[0] == 2
    # Y el tope de uno por día sigue valiendo para lo que sí es un aviso.
    with pytest.raises(Exception):
        with base.transaction():
            base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
                         " values (%s, %s, %s, 'movimiento')", (sus, destino, hoy))


def test_la_migracion_del_historial_rellena_es_idempotente_y_es_la_columna_del_esquema(base):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "m005", "db/migraciones/005_historial_cargado.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    base.execute(m.DDL)
    base.execute(m.DDL)
    consultado = base.execute(
        "insert into expedientes (iue, iue_original, ultimo_chequeo_at) values"
        " ('999-99999/2099', '999-99999/2099', now() - interval '2 days') returning id").fetchone()[0]
    nunca = base.execute(
        "insert into expedientes (iue, iue_original) values"
        " ('02-88888/2088', '02-88888/2088') returning id").fetchone()[0]
    base.execute(m.RELLENO)
    base.execute(m.RELLENO)
    fila = dict(base.execute("select id, historial_cargado_at = ultimo_chequeo_at from expedientes"
                             " where historial_cargado_at is not null").fetchall())
    assert fila == {consultado: True}
    assert nunca not in fila
    esquema = " ".join(pathlib.Path("db/schema.sql").read_text().split())
    assert "historial_cargado_at timestamptz" in esquema
    assert "historial_cargado_at timestamptz" in " ".join(m.DDL.split())


def test_el_tope_de_tres_lo_impone_la_base(base):
    """El trigger con advisory lock: la forma de dos argumentos no existía
    para bigint y hacía fallar TODO insert de suscripción."""
    import psycopg

    conn = base
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    for n in range(1, 4):
        exp = conn.execute(
            "insert into expedientes (iue, iue_original) values (%s, %s)"
            " returning id", (f"999-9999{n}/2099", f"999-9999{n}/2099")).fetchone()[0]
        conn.execute(
            "insert into suscripciones (usuario_id, expediente_id, alias, optin_texto)"
            " values (%s, %s, %s, 'si')", (usuario_id, exp, f"expediente {n}"))

    cuarto = conn.execute(
        "insert into expedientes (iue, iue_original) values ('02-88888/2088',"
        " '02-88888/2088') returning id").fetchone()[0]
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "insert into suscripciones (usuario_id, expediente_id, alias, optin_texto)"
            " values (%s, %s, 'expediente 4', 'si')", (usuario_id, cuarto))


def test_un_solo_aviso_por_dia_pero_la_renovacion_queda_exenta(base):
    """El ON CONFLICT contra el índice parcial: sin repetir el WHERE, el
    worker fallaba en todo expediente con movimientos nuevos."""
    conn = base
    sus = _alta(conn)
    destino = conn.execute("select id from destinos").fetchone()[0]

    assert sender_repo is not None
    from worker import repositorio as wrepo
    assert wrepo.encolar_envio(conn, sus["id"], destino, HOY) is True
    assert wrepo.encolar_envio(conn, sus["id"], destino, HOY) is False

    conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
        " values (%s, %s, %s, 'renovacion')", (sus["id"], destino, HOY))
    assert conn.execute(
        "select count(*) from envios").fetchone()[0] == 2


def test_el_aviso_de_inactividad_encola_contra_el_indice_parcial(base):
    """El `on conflict` de la inactividad tiene que implicar el `where` del
    índice parcial: con un motivo exento de menos, Postgres no encuentra el
    árbitro y el encolado falla."""
    from inactividad import repositorio as irepo
    conn = base
    sus = _alta(conn)
    destino = conn.execute("select id from destinos").fetchone()[0]
    assert irepo.encolar_aviso(conn, sus["id"], destino, HOY) is True
    assert irepo.encolar_aviso(conn, sus["id"], destino, HOY) is False


# --- el aviso de desaparición -----------------------------------------------

def test_el_expediente_que_desaparece_encola_una_sola_vez(base, monkeypatch):
    """La funcionalidad no existía: había texto, motivo y constante, y nadie
    insertaba la fila. Acá se ejerce contra el índice parcial de verdad, que
    es donde vivía el otro bug de esta misma familia."""
    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)          # primera: no avisa

    def desaparecido(s, u, iue, timeout=None):
        return {"estado": reglas.ESTADO_NO_ESTA, "movimientos": []}

    monkeypatch.setattr(chequeo.pj, "consultar_iue", desaparecido)
    for _ in range(3):
        # El worker vuelve cada 8 horas; acá se simulan tres corridas
        # seguidas para que el candado tenga a qué frenar.
        conn.execute("update expedientes set ultimo_chequeo_at = now()"
                     " - interval '1 day'")
        chequeo.procesar(conn, None,
                         worker_repo.expedientes_a_chequear(conn)[0], HOY)

    filas = conn.execute(
        "select count(*) from envios where motivo = 'desaparicion'").fetchone()[0]
    assert filas == 1, "el candado estado_avisado_at no frenó la repetición"
    assert conn.execute(
        "select estado_avisado_at is not null from expedientes").fetchone()[0]


def test_cuando_vuelve_a_aparecer_se_limpia_el_candado(base, monkeypatch):
    """"Avisar una vez" es una vez por episodio. El `case when` del update es
    SQL, así que los dobles no lo ven."""
    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda s, u, i, timeout=None: {"estado": reglas.ESTADO_NO_ESTA,
                                         "movimientos": []})
    chequeo.procesar(conn, None, worker_repo.expedientes_a_chequear(conn)[0], HOY)
    assert conn.execute(
        "select estado_avisado_at is not null from expedientes").fetchone()[0]

    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    _corrida(conn, monkeypatch, HISTORIAL + [NUEVO])

    assert conn.execute(
        "select estado_avisado_at is null from expedientes").fetchone()[0]


# --- una sola confirmación pendiente por vez --------------------------------

def test_armar_una_confirmacion_borra_la_otra(base):
    """El comentario del esquema lo afirmaba y nadie lo ejercía. Es cierto
    porque `guardar_estado` PISA el estado en vez de mezclarlo: quien lo pase
    a un update parcial rompe la garantía sin que ningún test se entere, y lo
    que queda es un SI contestando una pregunta que no es la última."""
    conn = base
    sus = _alta(conn)
    uid = conn.execute("select id from usuarios").fetchone()[0]

    bot_repo.guardar_estado(conn, uid, confirmacion="borrar")
    bot_repo.guardar_estado(conn, uid, confirmacion="baja",
                            confirmacion_id=sus["id"])

    e = bot_repo.estado(conn, uid)
    assert e["confirmacion"] == "baja"
    assert e["confirmacion_id"] == sus["id"]

    # Y al revés: armar un pendiente de IUE limpia la confirmación.
    bot_repo.guardar_estado(conn, uid, iue_pendiente=IUE)
    e = bot_repo.estado(conn, uid)
    assert e["confirmacion"] is None and e["confirmacion_id"] is None
    assert e["confirmacion_at"] is None


def test_un_comando_cualquiera_limpia_todo(base):
    conn = base
    _alta(conn)
    uid = conn.execute("select id from usuarios").fetchone()[0]
    bot_repo.guardar_estado(conn, uid, confirmacion="borrar")

    bot_repo.guardar_estado(conn, uid)

    e = bot_repo.estado(conn, uid)
    assert e["iue_pendiente"] is None and e["confirmacion"] is None


# --- el backoff SALTEA, no solo cuenta --------------------------------------

def test_el_backoff_saltea_el_expediente_que_viene_fallando(base):
    """`fallos` se contaba y el `power(2, ...)` del select nunca se ejercía.
    Contar un fallo y no saltear es un contador decorativo: el worker seguiría
    golpeando al WS del PJ a la cadencia normal para siempre.

    ESCRITO CONTRA LA CONSTANTE, no contra las horas. La versión anterior
    decía "con un fallo la espera es 8h * 2^1 = 16h" y se rompió cuando la
    cadencia pasó a ser horaria: el test estaba afirmando la cadencia vieja,
    no el backoff. Lo que hay que sostener es que un fallo DUPLICA la espera,
    valga lo que valga la espera.
    """
    base_horas = politicas.HORAS_ENTRE_CHEQUEOS
    conn = base
    _alta(conn)
    exp_id = conn.execute("select id from expedientes").fetchone()[0]

    # Recién dado de alta, sin chequear nunca: entra.
    assert len(worker_repo.expedientes_a_chequear(conn)) == 1

    worker_repo.registrar_fallo(conn, exp_id)      # ultimo_fallo_at = now()
    assert worker_repo.expedientes_a_chequear(conn) == []
    # EL FALLO NO ES UNA CONSULTA (B47): la marca que ve la persona no se mueve.
    assert conn.execute("select ultimo_chequeo_at from expedientes").fetchone()[0] is None

    # Justo pasada la espera NORMAL: sin backoff ya tocaría, con backoff no.
    conn.execute(
        "update expedientes set ultimo_fallo_at ="
        " now() - (interval '1 hour' * %s) - interval '1 minute'",
        (base_horas,))
    assert worker_repo.expedientes_a_chequear(conn) == [], (
        "un fallo tiene que duplicar la espera")

    conn.execute("update expedientes set fallos = 0")
    assert len(worker_repo.expedientes_a_chequear(conn)) == 1, (
        "sin fallos, pasada la espera normal tiene que entrar")


def test_una_corrida_buena_limpia_el_backoff(base):
    conn = base
    _alta(conn)
    exp_id = conn.execute("select id from expedientes").fetchone()[0]
    for _ in range(3):
        worker_repo.registrar_fallo(conn, exp_id)

    worker_repo.actualizar_expediente(conn, exp_id, reglas.ESTADO_OK, "s", None)

    assert conn.execute("select fallos from expedientes").fetchone()[0] == 0


# --- el contador de alias no reutiliza números ------------------------------

def test_el_alias_automatico_no_reutiliza_numeros(base):
    """El recorrido completo, que es el que importa: tres altas, una baja, y
    la cuarta tiene que ser "expediente 4" y no "expediente 1".

    Reusar el número hace que dos avisos separados en el tiempo se llamen
    igual y la persona no distinga de cuál le hablan. Lo sostienen
    `usuarios.alias_seq`, que solo sube, y el unique (usuario_id, alias).
    """
    conn = base
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]

    alias = []
    for n in range(1, 4):
        iue = f"999-9999{n}/2099"
        alias.append(bot_repo.alta(conn, usuario_id, iue, iue, None, "si")["alias"])
    assert alias == ["Expediente 1", "Expediente 2", "Expediente 3"]

    primera = conn.execute(
        "select id from suscripciones order by id limit 1").fetchone()[0]
    bot_repo.baja(conn, primera)

    cuarta = bot_repo.alta(conn, usuario_id, "02-88888/2088",
                           "02-88888/2088", None, "si")
    assert cuarta["alias"] == "Expediente 4"


# --- la reserva -------------------------------------------------------------

def _estado_fijo(monkeypatch, estado):
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda s, u, i, timeout=None: {"estado": estado, "movimientos": []})


def test_la_reserva_avisa_con_su_motivo_y_no_da_de_baja(base, monkeypatch):
    conn = base
    sus = _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)

    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    _estado_fijo(monkeypatch, reglas.ESTADO_RESERVA)
    chequeo.procesar(conn, None, worker_repo.expedientes_a_chequear(conn)[0], HOY)

    assert conn.execute(
        "select motivo from envios").fetchall() == [("reserva",)]
    assert conn.execute(
        "select activa from suscripciones where id = %s", (sus["id"],)).fetchone()[0]


def test_retomamos_los_avisos_es_cierto(base, monkeypatch):
    """El texto promete que si el expediente vuelve a estar disponible se
    retoman los avisos. Esto lo verifica en vez de suponerlo.

    Se sostiene por dos cosas que no son obvias: `expedientes_a_chequear` no
    filtra por estado, así que se lo sigue consultando durante la reserva; y
    `primera` ya es falso, así que los movimientos que ocurrieron MIENTRAS
    estaba reservado entran como nuevos y se avisan. La persona se entera de
    lo que se perdió, no solo de lo que pase después.
    """
    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)

    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    _estado_fijo(monkeypatch, reglas.ESTADO_RESERVA)
    chequeo.procesar(conn, None, worker_repo.expedientes_a_chequear(conn)[0], HOY)
    conn.execute("delete from envios")               # el aviso de reserva, ya visto

    # Vuelve a estar disponible, y trajo un movimiento de mientras tanto.
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    r = _corrida(conn, monkeypatch, HISTORIAL + [NUEVO])

    assert r["movimientos_nuevos"] == 1
    assert r["encolados"] == 1
    assert conn.execute(
        "select estado_avisado_at is null from expedientes").fetchone()[0]


def test_una_reserva_seguida_de_desaparicion_no_encadena_dos_avisos(base, monkeypatch):
    """El candado es por episodio de invisibilidad, no por estado. Pasar de
    reserva a "no se encuentra" sin haber vuelto a ser visible en el medio no
    es una novedad para la persona: sigue sin ver su expediente."""
    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)

    for estado in (reglas.ESTADO_RESERVA, reglas.ESTADO_NO_ESTA):
        conn.execute("update expedientes set ultimo_chequeo_at = now()"
                     " - interval '1 day'")
        _estado_fijo(monkeypatch, estado)
        chequeo.procesar(conn, None,
                         worker_repo.expedientes_a_chequear(conn)[0], HOY)

    assert conn.execute("select count(*) from envios").fetchone()[0] == 1


def test_el_aviso_de_reserva_no_promete_un_link(base, monkeypatch):
    """Durante la reserva no hay nada nuevo que mostrar: una página con lo
    último que registramos se leería como el estado de hoy."""
    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    _estado_fijo(monkeypatch, reglas.ESTADO_RESERVA)
    chequeo.procesar(conn, None, worker_repo.expedientes_a_chequear(conn)[0], HOY)

    transp = transporte.TransporteFalso()
    envio = sender_repo.reclamar(conn)[0]
    assert sender_envio.procesar(conn, {"email": transp}, envio,
                                 "https://ej.uy", "avisos@ej.uy") == "enviado"

    cuerpo = transp.enviados[0].get_content()
    assert "https://ej.uy/v/" not in cuerpo
    assert "https://ej.uy/b/" in cuerpo               # la baja sí va siempre
    assert f"Número de expediente: {IUE}" in cuerpo and IUE not in cuerpo.split("\n", 1)[0]   # B901
    assert conn.execute(
        "select count(*) from tokens where tipo = 'vista'").fetchone()[0] == 0


# --- una baja no es definitiva ----------------------------------------------

def test_volver_a_dar_de_alta_lo_que_se_dio_de_baja(base):
    """`baja` deja la fila con `activa = false`, así que un insert pelado
    chocaba con el unique (usuario_id, expediente_id) y la persona NO PODÍA
    volver a seguir su propio expediente nunca más.

    Apareció en la prueba real del bot: dio de baja, volvió a mandar la IUE, y
    el bot le contestó que ya lo estaba siguiendo mientras MIS EXPEDIENTES le
    decía que no seguía ninguno. Dos pantallas contradiciéndose.
    """
    conn = base
    sus = _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    bot_repo.poner_alias(conn, sus["id"], "cautelar")
    bot_repo.cambiar_nivel(conn, sus["id"], "MAS")
    bot_repo.baja(conn, sus["id"])
    assert bot_repo.suscripciones(conn, usuario_id) == []

    vuelta = bot_repo.alta(conn, usuario_id, IUE, IUE, None, "si de nuevo")

    assert vuelta is not None, "el alta no revivió la suscripción"
    assert vuelta["id"] == sus["id"], "creó una fila nueva en vez de revivir"
    activas = bot_repo.suscripciones(conn, usuario_id)
    assert len(activas) == 1
    # Es el mismo expediente y la persona ya lo bautizó: conserva nombre y
    # nivel, y no vuelve a arrancar en CLAVE.
    assert activas[0]["alias"] == "cautelar"
    assert activas[0]["nivel"] == "MAS"


def test_volver_a_darlo_de_alta_renueva_el_optin(base):
    """Volver a darlo de alta es un consentimiento nuevo, y la fecha lo tiene
    que decir: es el registro que la ley pide (sección 9)."""
    conn = base
    sus = _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    antes = conn.execute("select optin_at from suscripciones").fetchone()[0]
    bot_repo.baja(conn, sus["id"])

    bot_repo.alta(conn, usuario_id, IUE, IUE, None, "el texto nuevo")

    optin_at, optin_texto = conn.execute(
        "select optin_at, optin_texto from suscripciones").fetchone()
    assert optin_at > antes
    assert optin_texto == "el texto nuevo"


def test_dar_de_alta_una_que_ya_esta_activa_no_devuelve_fila(base):
    """Así quien llama distingue los dos casos sin adivinar. Antes se
    distinguían por una UniqueViolation, que tapaba los dos con la misma
    excepción."""
    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]

    assert bot_repo.alta(conn, usuario_id, IUE, IUE, None, "si") is None
    assert len(bot_repo.suscripciones(conn, usuario_id)) == 1


def test_revivir_una_suscripcion_respeta_el_tope_de_tres(base):
    """El trigger corre en `update of activa`, no solo en insert: revivir una
    cuarta tiene que fallar igual que crearla. Sin eso, el camino de revivir
    sería la forma de saltarse el tope."""
    import psycopg

    conn = base
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]

    tres = [bot_repo.alta(conn, usuario_id, f"999-9999{n}/2099",
                          f"999-9999{n}/2099", None, "si") for n in (1, 2, 3)]
    bot_repo.baja(conn, tres[0]["id"])
    # Con el slot libre entra una cuarta, y vuelven a ser tres activas.
    bot_repo.alta(conn, usuario_id, "02-88888/2088", "02-88888/2088", None, "si")
    assert len(bot_repo.suscripciones(conn, usuario_id)) == 3

    with pytest.raises(psycopg.errors.CheckViolation):
        bot_repo.alta(conn, usuario_id, "0024-000012/2014", "0024-000012/2014",
                      None, "si")


# --- BORRAR TODO borra de verdad -------------------------------------------

def test_borrar_todo_borra_de_verdad(base):
    """No tenía test contra Postgres: el doble solo anotaba la llamada, así
    que el `delete` nunca se ejecutaba en ninguna prueba.

    Fallaba con ForeignKeyViolation porque `envios.destino_id` no tenía
    cascade, y del lado de la persona eso se veía como que pedía borrar todo y
    sus expedientes seguían ahí.
    """
    conn = base
    sus = _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    # Con envío y token colgando, que es lo que rompía.
    worker_repo.encolar_envio(conn, sus["id"], destino, HOY)
    envio_id = conn.execute("select id from envios").fetchone()[0]
    sender_repo.crear_token(conn, sus["id"], "vista", None, envio_id=envio_id)
    bot_repo.guardar_estado(conn, usuario_id, confirmacion="borrar")
    # Y los avisos de edictos con su token, que van en tablas propias
    # (14/09/2026) y tienen que caer por la misma cascada.
    aviso = conn.execute(
        "insert into edictos_avisos (usuario_id, destino_id, motivo,"
        " publicacion_desde, publicacion_hasta, publicaciones, fechas, fecha_desde, fecha_hasta)"
        " values (%s, %s, 'rastreo', 1, 30, '{5}', '{2099-01-05}', '2099-01-01', '2099-01-30')"
        " returning id", (usuario_id, destino)).fetchone()[0]
    conn.execute("insert into edictos_tokens (token, usuario_id, aviso_id, vence_at)"
                 " values ('tok-edicto', %s, %s, now() + interval '30 days')",
                 (usuario_id, aviso))
    conn.execute("insert into edictos_seguimientos (usuario_id, apellidos, nombres, alias)"
                 " values (%s, 'Inventado Ejemplo', 'Nombre', 'mamá')", (usuario_id,))
    conn.execute("insert into edictos_cambios_nombre (usuario_id) values (%s)", (usuario_id,))
    # LA CASA NUEVA DEL CUPO (16/10/2026): acá decía `edictos_rastreos_usados`,
    # que la migración 026 descartó. La fila que arma el caso sale de
    # `edictos_busquedas`, que es la que cuenta desde el 27/09/2026 (B284), y
    # **cuelga del usuario igual**, que es lo que este test mide.
    conn.execute("insert into edictos_busquedas (usuario_id) values (%s)", (usuario_id,))

    bot_repo.borrar_todo(conn, usuario_id)

    # LA LISTA SALE DE POSTGRES, NO ESCRITA A MANO (15/09/2026, BACKLOG B82).
    # Una lista escrita no tiene verificación: el docstring de `borrar_todo`
    # enumeraba lo que cuelga y quedó sin las cinco tablas de edictos, que se
    # agregaron después. Así, una tabla nueva que cuelgue del usuario entra sola
    # a este test, y si no cae por la cascada, se pone rojo.
    cuelgan = [f[0] for f in conn.execute("""
        select distinct tc.table_name
          from information_schema.table_constraints tc
          join information_schema.constraint_column_usage ccu
            on ccu.constraint_name = tc.constraint_name
         where tc.constraint_type = 'FOREIGN KEY' and ccu.table_name = 'usuarios'
        """).fetchall()]
    assert "edictos_seguimientos" in cuelgan, "la consulta encontró algo"
    for tabla in ["usuarios", "envios", "tokens"] + cuelgan:
        n = conn.execute(f"select count(*) from {tabla}").fetchone()[0]
        assert n == 0, f"quedaron {n} filas en {tabla}"


def test_borrar_todo_no_borra_el_expediente_ni_sus_movimientos(base, monkeypatch):
    """Son compartidos entre usuarios y no son de nadie: si alguien más sigue
    el mismo expediente, borrarlo le rompería el seguimiento."""
    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]

    bot_repo.borrar_todo(conn, usuario_id)

    assert conn.execute("select count(*) from expedientes").fetchone()[0] == 1
    assert conn.execute(
        "select count(*) from movimientos").fetchone()[0] == len(HISTORIAL)


def test_dos_cuentas_con_el_mismo_expediente_cada_una_recibe_su_aviso_una_vez(base, monkeypatch):
    """B954 (reabre B295): una persona se da de alta por correo y por Telegram, y son
    dos cuentas sobre una fila de `expedientes`. Cada una recibe el movimiento UNA
    vez, por su canal y con su alias; otra corrida el mismo día no duplica; y borrar
    una cuenta no le saca nada a la otra, que sigue recibiendo el siguiente."""
    conn = base
    por_canal = {}
    for canal, valor, alias in (("email", "prueba@ejemplo.uy", None),
                                ("telegram", "999", "Cautelar")):
        uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                     " values (%s, %s, %s, now())", (uid, canal, valor))
        sus = bot_repo.alta(conn, uid, IUE, IUE, None, "si", alias=alias)
        por_canal[canal] = (uid, sus["id"])
    assert conn.execute("select count(*) from expedientes").fetchone()[0] == 1
    assert conn.execute("select count(*) from suscripciones").fetchone()[0] == 2

    def corrida(movs):
        conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
        return _corrida(conn, monkeypatch, movs)

    def despachar():
        transp = {"email": transporte.TransporteFalso(), "telegram": transporte.TransporteFalso()}
        for envio in sender_repo.reclamar(conn):
            assert sender_envio.procesar(conn, transp, envio, "https://ej.uy",
                                         "avisos@ej.uy") == "enviado"
        return transp

    corrida(HISTORIAL)
    assert corrida(HISTORIAL + [NUEVO])["encolados"] == 2
    assert corrida(HISTORIAL + [NUEVO])["encolados"] == 0, "la misma novedad no se encola dos veces"
    filas = conn.execute("select suscripcion_id, count(*) from envios group by 1 order by 1").fetchall()
    assert filas == sorted([(por_canal["email"][1], 1), (por_canal["telegram"][1], 1)])

    transp = despachar()
    assert len(transp["email"].enviados) == 1 and len(transp["telegram"].enviados) == 1
    correo = transp["email"].enviados[0].get_content()
    chat, cuerpo_tg, _botones = transp["telegram"].enviados[0]
    assert chat == "999"
    assert "Expediente 1" in correo and "Cautelar" not in correo
    assert "Cautelar" in cuerpo_tg and "Expediente 1" not in cuerpo_tg
    assert not sender_repo.reclamar(conn), "no queda nada en la cola"

    # Borrar la cuenta de Telegram no toca la del correo.
    bot_repo.borrar_todo(conn, por_canal["telegram"][0])
    assert conn.execute("select usuario_id from suscripciones").fetchall() == [
        (por_canal["email"][0],)]
    assert conn.execute("select count(*) from destinos where tipo = 'email'").fetchone()[0] == 1

    # El aviso de hoy pasa a ser de ayer, para que el uno-por-día no tape el siguiente.
    conn.execute("update envios set fecha_lote = fecha_lote - 1")
    otro = dict(NUEVO, decreto="89/2026")
    r = corrida(HISTORIAL + [NUEVO, otro])
    assert (r["movimientos_nuevos"], r["encolados"]) == (1, 1)
    assert conn.execute("select suscripcion_id from envios where estado = 'pendiente'"
                        ).fetchall() == [(por_canal["email"][1],)]
    transp = despachar()
    assert len(transp["email"].enviados) == 1 and not transp["telegram"].enviados


# --- la migración del hash --------------------------------------------------
#
# Cambiar la fórmula del hash sin recalcular las filas guardadas hace que la
# próxima corrida vea TODO el historial como nuevo, lo inserte y encole un
# aviso con el expediente entero. Es el bug de los 44 movimientos, disparado
# por nosotros en vez de por el PJ.

import hashlib as _hashlib


def _hash_viejo(mov):
    """La fórmula anterior: sobre los strings crudos del WS, sin normalizar."""
    crudo = "|".join(" ".join((mov.get(c) or "").split())
                     for c in ("fecha", "tipo", "decreto", "sede"))
    return _hashlib.sha256(crudo.encode("utf-8")).hexdigest()


def _sembrar_con_hash_viejo(conn, movs):
    """Deja el expediente como estaba ANTES de la migración."""
    exp_id = conn.execute("select id from expedientes").fetchone()[0]
    conn.execute("delete from movimientos")
    for m in movs:
        conn.execute(
            "insert into movimientos (expediente_id, fecha, tipo, decreto,"
            " sede, hash, historico) values (%s, %s, %s, %s, %s, %s, true)",
            (exp_id, chequeo.reglas.parse_fecha(m["fecha"]), m["tipo"],
             m["decreto"] or None, m["sede"], _hash_viejo(m)))
    return exp_id


def test_despues_de_migrar_la_corrida_no_encola_nada(base, monkeypatch):
    """LA prueba de la migración. Si los hashes viejos quedaran, la primera
    corrida posterior insertaría todo de nuevo y avisaría el historial
    entero."""
    from db.migraciones import _cargar_migracion

    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)          # crea el expediente
    _sembrar_con_hash_viejo(conn, HISTORIAL)
    antes = conn.execute("select count(*) from movimientos").fetchone()[0]
    conn.execute("delete from envios")

    _cargar_migracion().recalcular(conn)

    conn.execute("update expedientes set ultimo_chequeo_at = now()"
                 " - interval '1 day'")
    r = _corrida(conn, monkeypatch, HISTORIAL)

    assert r["movimientos_nuevos"] == 0, "el historial entró como nuevo"
    assert r["encolados"] == 0
    assert conn.execute(
        "select count(*) from movimientos").fetchone()[0] == antes


def test_sin_migrar_el_historial_entero_entraria_como_nuevo(base, monkeypatch):
    """La contraprueba. Sin esto, el test de arriba pasaría igual si la
    migración no hiciera nada."""
    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)
    _sembrar_con_hash_viejo(conn, HISTORIAL)
    conn.execute("delete from envios")

    conn.execute("update expedientes set ultimo_chequeo_at = now()"
                 " - interval '1 day'")
    r = _corrida(conn, monkeypatch, HISTORIAL)      # SIN migrar

    assert r["movimientos_nuevos"] == len(HISTORIAL)


def test_la_migracion_es_idempotente(base, monkeypatch):
    """Por eso no hay tabla de migraciones: el hash nuevo es función pura de
    la fila, así que correrla dos veces da lo mismo que una."""
    from db.migraciones import _cargar_migracion

    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)
    _sembrar_con_hash_viejo(conn, HISTORIAL)

    mig = _cargar_migracion()
    mig.recalcular(conn)
    hashes = conn.execute(
        "select hash from movimientos order by id").fetchall()
    cambiados, borrados = mig.recalcular(conn)

    assert (cambiados, borrados) == (0, 0)
    assert conn.execute(
        "select hash from movimientos order by id").fetchall() == hashes


def test_la_migracion_junta_los_que_solo_diferian_en_tildes(base, monkeypatch):
    """Dos filas que se distinguían solo por la tilde son el MISMO movimiento
    escrito de dos formas. Se queda la más vieja, que es la que ya se avisó."""
    from db.migraciones import _cargar_migracion

    conn = base
    _alta(conn)
    _corrida(conn, monkeypatch, HISTORIAL)
    con_tilde = {"fecha": "01/03/2026", "tipo": "Casillero Término",
                 "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"}
    sin_tilde = dict(con_tilde, tipo="Casillero Termino")
    primero = _sembrar_con_hash_viejo(conn, [con_tilde, sin_tilde]) and conn.execute(
        "select min(id) from movimientos").fetchone()[0]

    cambiados, borrados = _cargar_migracion().recalcular(conn)

    assert borrados == 1
    assert conn.execute("select count(*) from movimientos").fetchone()[0] == 1
    assert conn.execute("select id from movimientos").fetchone()[0] == primero


# --- el alta guarda lo que vio ---------------------------------------------

def test_el_alta_guarda_los_movimientos_que_consulto(base, monkeypatch):
    """Consultaba el WS, guardaba la fecha del último y tiraba el resto: MIS
    EXPEDIENTES decía "último movimiento 09/09" y ULTIMOS contestaba que no
    había ninguno. Dos pantallas del mismo bot afirmando cosas distintas."""
    conn = base
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda s, u, i, timeout=None: _respuesta(HISTORIAL))
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '999', now())", (usuario_id,))

    datos = bot_sesion.datos_del_expediente(
        lambda i: chequeo.pj.consultar_iue(None, None, i), IUE)
    bot_repo.alta(conn, usuario_id, IUE, IUE, datos["sede"], "si",
                  datos["ultimo_mov_at"], datos["movimientos"])

    assert conn.execute(
        "select count(*) from movimientos").fetchone()[0] == len(HISTORIAL)
    # Todos históricos: son los que ya habían pasado cuando se dio de alta.
    assert conn.execute(
        "select bool_and(historico) from movimientos").fetchone()[0] is True
    # Y la fecha de la lista coincide con lo que hay guardado.
    assert conn.execute(
        "select ultimo_mov_at from expedientes").fetchone()[0] == conn.execute(
        "select max(fecha) from movimientos").fetchone()[0]


def test_el_alta_no_encola_ningun_aviso(base, monkeypatch):
    """El aviso de bienvenida no es el historial (sección 10). Si los
    movimientos del alta no fueran históricos, la primera corrida real los
    arrastraría al primer aviso."""
    conn = base
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda s, u, i, timeout=None: _respuesta(HISTORIAL))
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '999', now())", (usuario_id,))
    datos = bot_sesion.datos_del_expediente(
        lambda i: chequeo.pj.consultar_iue(None, None, i), IUE)
    bot_repo.alta(conn, usuario_id, IUE, IUE, datos["sede"], "si",
                  datos["ultimo_mov_at"], datos["movimientos"])

    # Desde el 14/09/2026 el alta con lo consultado sella la consulta, así que
    # el worker no lo toma hasta que pase el intervalo (sección 14.5).
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    r1 = _corrida(conn, monkeypatch, HISTORIAL)
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    r2 = _corrida(conn, monkeypatch, HISTORIAL + [NUEVO])

    assert r1["movimientos_nuevos"] == 0, "los volvió a insertar"
    assert r1["encolados"] == 0
    assert r2["movimientos_nuevos"] == 1 and r2["encolados"] == 1
    transp = transporte.TransporteFalso()
    envio = sender_repo.reclamar(conn)[0]
    sender_envio.procesar(conn, {"telegram": transp}, envio, "https://ej.uy", "x")
    # El aviso lista SOLO el movimiento nuevo, no el historial del alta.
    assert len(transp.enviados) == 1


def test_el_nivel_inicial_de_la_base_coincide_con_politicas(base):
    """Dos lugares dicen con qué nivel arranca una suscripción: el default de
    la columna y `politicas.NIVEL_INICIAL`. Si divergen, el alta por bot usa
    uno y cualquier insert que no nombre la columna usa el otro, y nadie ve un
    error: solo que a unos les llegan más avisos que a otros."""
    conn = base
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    exp = conn.execute(
        "insert into expedientes (iue, iue_original) values (%s, %s)"
        " returning id", (IUE, IUE)).fetchone()[0]
    # Sin nombrar `nivel`: sale el default de la columna.
    conn.execute(
        "insert into suscripciones (usuario_id, expediente_id, alias,"
        " optin_texto) values (%s, %s, 'x', 'si')", (usuario_id, exp))

    por_defecto = conn.execute("select nivel from suscripciones").fetchone()[0]
    assert por_defecto == politicas.NIVEL_INICIAL


def test_el_alta_arranca_en_el_nivel_inicial(base, monkeypatch):
    conn = base
    sus = _alta(conn)
    assert conn.execute(
        "select nivel from suscripciones where id = %s",
        (sus["id"],)).fetchone()[0] == politicas.NIVEL_INICIAL


def test_la_pagina_muestra_los_movimientos_historicos(base):
    """`historico` significa NO AVISAR, no NO MOSTRAR.

    El alta guarda todo lo que consultó marcado `historico`, para no mandarle
    a nadie su propio historial de primer aviso. La página de estado actual
    filtraba por ese mismo campo, y el resultado era el peor posible: alguien
    que se da de alta hoy abre la página de SU expediente y no ve NADA, sobre
    un expediente que acabamos de leer entero. Se vio con veinte movimientos
    guardados en dieciséis días y una página vacía que además decía
    "20 movimientos, agrupados en 0 días".

    Es la misma distinción que separa `ULTIMOS` de un aviso: lo que empujamos
    se filtra, lo que la persona pide, no.
    """
    from web import repositorio as web_repo

    conn = base
    sus = _alta(conn)
    exp_id = conn.execute(
        "select expediente_id from suscripciones where id = %s",
        (sus["id"],)).fetchone()[0]

    conn.execute(
        "insert into movimientos (expediente_id, fecha, tipo, hash, historico)"
        " values (%s, %s, %s, %s, true)",
        (exp_id, date(2026, 9, 8), "Mesa De Giro", "h-historico"))

    vistos = web_repo.movimientos_para_ver(conn, exp_id)
    assert len(vistos) == 1
    assert vistos[0]["tipo"] == "Mesa De Giro"


def test_un_rebote_por_sns_bloquea_el_destino_de_esa_direccion(base):
    """El SQL de verdad: sin distinguir mayúsculas, y dos veces sin error.

    SNS puede entregar el mismo evento más de una vez. La segunda tiene que
    ser inofensiva y decir que no bloqueó nada.
    """
    from sender import repositorio as sender_repo
    _alta(base)
    assert sender_repo.bloquear_por_direccion(base, "PRUEBA@Ejemplo.uy") == 1
    bloqueado, = base.execute(
        "select bloqueado_at is not null from destinos"
        " where valor = 'prueba@ejemplo.uy'").fetchone()
    assert bloqueado
    assert sender_repo.bloquear_por_direccion(base, "prueba@ejemplo.uy") == 0
    assert sender_repo.bloquear_por_direccion(base, "nadie@ejemplo.uy") == 0


def test_los_topes_por_hora_cuentan_en_postgres_y_se_barren(base):
    """El upsert que devuelve el acumulado, el pico del día y el barrido,
    contra el SQL de verdad: el doble imita el upsert, no lo prueba."""
    from datetime import timedelta
    import topes

    ahora = datetime.now(politicas.TZ)
    assert topes.consumir(base, "prueba", 2, ahora)
    assert topes.consumir(base, "prueba", 2, ahora)
    assert not topes.consumir(base, "prueba", 2, ahora)
    topes.consumir(base, topes.GLOBAL, 99, ahora)
    topes.consumir(base, topes._POR_USUARIO + "7", 99, ahora)
    topes.consumir(base, topes._POR_USUARIO + "7", 99, ahora)
    topes.consumir(base, topes.MAILS_VERIFICACION, 99, ahora)
    assert topes.picos_del_dia(base, ahora.date()) == {
        "global": 1, "por_usuario": 2, "mails_verificacion": 1,
        "mails_renovacion": 0}
    viejo = ahora - timedelta(hours=politicas.HORAS_RETENCION_TOPES + 2)
    topes.consumir(base, "prueba", 2, viejo)
    assert topes.barrer(base, ahora) == 1


def test_el_maximo_del_dia_se_queda_con_el_mayor(base):
    import metricas
    hoy = date.today()
    for valor in (300, 900, 100):
        metricas.maximo(base, hoy, "prueba_maximo", valor)
    assert base.execute("select valor from metricas_diarias where fecha = %s and clave = %s",
                        (hoy, "prueba_maximo")).fetchone()[0] == 900


def test_la_cola_que_se_cuenta_es_la_que_se_despacha(base):
    """`hay_envios_esperando` y `reclamar` usan el mismo criterio (14.4)."""
    from sender import repositorio as srepo
    assert srepo.hay_envios_esperando(base) is False
    assert srepo.reclamar(base, 10) == []


def test_dentro_del_dia_todas_las_lecturas_van_del_mas_viejo_al_mas_nuevo(base):
    """EL WS LISTA LO MÁS NUEVO PRIMERO, también dentro de un día (inferido el
    14/09/2026 de las secuencias guardadas: "Mesa de Giro > Decreto > Despacho
    del Juez" en 12 días, que leída al revés es el camino). Guardado en ese
    orden, el id más bajo es el más nuevo. La página del aviso y el correo
    ordenaban `fecha, id` y daban vuelta el día: el correo habría dicho "Ahora
    está en" la oficina más vieja."""
    import dias
    from web import repositorio as web_repo
    from sender import repositorio as sender_repo

    conn = base
    sus = _alta(conn)
    exp_id = conn.execute("select expediente_id from suscripciones where id = %s",
                          (sus["id"],)).fetchone()[0]
    # En el orden en que los devuelve el WS: lo más nuevo primero.
    for i, tipo in enumerate(["Mesa De Giro", "Decreto", "Despacho Del Juez"]):
        conn.execute(
            "insert into movimientos (expediente_id, fecha, tipo, hash, historico)"
            " values (%s, %s, %s, %s, false)", (exp_id, date(2026, 9, 8), tipo, f"h-orden-{i}"))
    hoy = conn.execute("select (now() at time zone 'UTC')::date").fetchone()[0]

    cronologico = ["Despacho Del Juez", "Decreto", "Mesa De Giro"]
    lecturas = {
        "página de estado": web_repo.movimientos_para_ver(conn, exp_id),
        "correo": sender_repo.movimientos_del_lote(conn, exp_id, hoy, "UTC"),
    }
    for nombre, filas in lecturas.items():
        assert [f["tipo"] for f in filas] == cronologico, nombre
        # B228: la última del día es donde está, en todas las lecturas igual.
        assert dias.donde_esta(filas) == ("Mesa de giro", date(2026, 9, 8)), nombre
        # Las filas de acá no traen número de decreto, y la detección es por
        # el campo (sección 6.1): "Decreto" sin número cuenta como oficina.
        assert dias.paso_por(filas) == (["Despacho del juez", "Decreto", "Mesa de giro"], date(2026, 9, 8)), nombre


def test_los_decretos_son_todos_salvo_que_se_pida_un_limite(base):
    """B162 (10/10/2026). `bot_repo.decretos` cortaba en 50 por defecto, y la
    página de resoluciones —«todas las que registramos»— heredaba el corte. Hoy
    `limite=None` son todos y el bot pide uno de más que su tope. Contra
    Postgres porque `limit NULL` y el orden son del SQL, que un doble no ve."""
    conn = base
    sus = _alta(conn)
    exp_id = conn.execute("select expediente_id from suscripciones where id = %s",
                          (sus["id"],)).fetchone()[0]
    for i in range(60):
        conn.execute(
            "insert into movimientos (expediente_id, fecha, tipo, decreto, hash, historico)"
            " values (%s, %s, 'Decreto', %s, %s, true)",
            (exp_id, date(2026, 9, 28) - timedelta(days=i), f"{300 - i}/2026", f"h-dec-{i}"))
    todos = bot_repo.decretos(conn, exp_id)
    assert len(todos) == 60
    assert todos[0]["decreto"] == "300/2026" and todos[-1]["decreto"] == "241/2026"
    pocos = bot_repo.decretos(conn, exp_id, limite=politicas.DECRETOS_EN_EL_BOT + 1)
    assert [d["decreto"] for d in pocos] == [d["decreto"] for d in todos][:51]


def test_los_intentos_de_una_pregunta_se_cuentan_y_vuelven_a_cero(base):
    conn = base
    sus = _alta(conn)
    uid = conn.execute("select usuario_id from suscripciones where id = %s",
                       (sus["id"],)).fetchone()[0]
    bot_repo.guardar_estado(conn, uid, eligiendo="BAJA")
    antes = bot_repo.estado(conn, uid)["actualizado_at"]
    assert bot_repo.sumar_intento(conn, uid) == 1
    assert bot_repo.sumar_intento(conn, uid) == 2
    e = bot_repo.estado(conn, uid)
    assert e["intentos"] == 2 and e["actualizado_at"] == antes, "un intento no renueva el plazo"
    bot_repo.guardar_estado(conn, uid)
    assert bot_repo.estado(conn, uid)["intentos"] == 0


def test_la_migracion_de_intentos_es_idempotente_y_es_la_columna_del_esquema(base):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "m004", "db/migraciones/004_conversaciones_intentos.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    base.execute(m.DDL)
    base.execute(m.DDL)
    esquema = " ".join(pathlib.Path("db/schema.sql").read_text().split())
    assert "intentos int not null default 0" in esquema
    assert "intentos int not null default 0" in " ".join(m.DDL.split())


def test_la_migracion_de_edictos_es_idempotente_y_sale_del_esquema(base):
    """La 006 toma las tablas de `db/schema.sql`: una sola definición."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "m006", "db/migraciones/006_edictos_avisos.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # SIN `edictos_rastreos_usados` (16/10/2026): la migración 026 la descartó,
    # así que dropearla acá revienta. La 006 tampoco la crea más —su `ddl()`
    # sale de `db/schema.sql`, donde ya no está—, y por eso el conjunto de
    # abajo, que sale del módulo, sigue cuadrando sin tocarlo.
    base.execute("drop table edictos_avisos_huellas; drop table edictos_descartados;"
                 " drop table edictos_tokens; drop table edictos_avisos;"
                 " drop table edictos_cambios_nombre; drop table edictos_seguimientos;"
                 " drop table edictos_dias;"
                 " drop table edictos_llenados;")
    for _ in range(2):
        for sentencia in m.ddl():
            base.execute(sentencia)
    tablas = {r[0] for r in base.execute(
        "select table_name from information_schema.tables"
        " where table_name like 'edictos_%'").fetchall()}
    # LA LISTA SALE DEL MÓDULO Y NO DE UNA COPIA ACÁ (14.5): una tabla nueva
    # en la 006 entra sola a este test en vez de quedar sin cubrir.
    # LA QUE SE RESTA NO ES DE ESTA MIGRACIÓN y el `drop` de arriba no la toca:
    # `edictos_busquedas` es de la 021. Se nombra, en vez de filtrar por algo,
    # para que una tabla nueva de la 006 siga entrando sola a este test (14.5).
    # `edictos_iues` estaba acá hasta el 05/10/2026, y se fue con la 022.
    # `edictos_bajas_nombre` es de la 038.
    assert tablas - {"edictos_busquedas", "edictos_pj", "edictos_bajas_nombre"} == set(m.TABLAS)


@pytest.mark.parametrize("motivo, publicaciones", [
    ("nuevo", "{}"), ("rastreo", "{31}"), ("rastreo", "{0}"), ("rastreo", "{5,31}")])
def test_un_aviso_de_edicto_guarda_publicaciones_dentro_de_su_rango_y_al_menos_una(
        base, motivo, publicaciones):
    """De una coincidencia se guarda el número de publicación y nada más (R8,
    extensión). Un aviso "nuevo" sin ninguno no tendría qué mostrar; fuera del
    rango leído, el número no sale de esa búsqueda. El rastreo sin coincidencias
    es la excepción, con su propio test."""
    import psycopg
    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    # Una fecha por número, para que el `check` que salte sea el del rango y no
    # el de las fechas, que tiene su propio test.
    cuantos = 0 if publicaciones == "{}" else publicaciones.count(",") + 1
    fechas = "{" + ",".join(["2099-01-05"] * cuantos) + "}"
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "insert into edictos_avisos (usuario_id, destino_id, motivo,"
            " publicacion_desde, publicacion_hasta, publicaciones, fechas, fecha_desde, fecha_hasta)"
            " values (%s, %s, %s, 1, 30, %s, %s, '2099-01-01', '2099-01-30')",
            (usuario_id, destino, motivo, publicaciones, fechas))


def test_un_aviso_de_edicto_guarda_una_fecha_por_cada_numero(base):
    """La fecha es el mismo dato que el número, y la que sobrevive a la rotación
    (R8, 15/09/2026): una sin la otra no se guarda."""
    import psycopg
    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "insert into edictos_avisos (usuario_id, destino_id, motivo,"
            " publicacion_desde, publicacion_hasta, publicaciones, fecha_desde, fecha_hasta)"
            " values (%s, %s, 'nuevo', 5, 5, '{5}', '2099-01-05', '2099-01-05')",
            (usuario_id, destino))


def test_apagar_los_edictos_de_un_expediente_se_lleva_sus_avisos_y_no_los_del_nombre(base):
    """Migración 019: el aviso de un expediente cuelga de la suscripción y el de
    una búsqueda por nombre no.

    SE EJERCE EL EFECTO Y NO LA DECLARACIÓN (14.3): un test de la forma de la
    columna —que es nullable, que tiene `cascade`— puede dar verde con el
    `cascade` puesto en otra tabla. Lo que decide es qué pasa al borrar la
    suscripción, y que el aviso de la búsqueda por nombre **sobreviva**: ese no
    es de ningún expediente, y perderlo sería borrarle a la persona el resultado
    de una búsqueda que sigue siendo suya.
    """
    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    suscripcion = conn.execute("select id from suscripciones").fetchone()[0]
    # Los edictos llegan solos: el interruptor arranca prendido.
    assert conn.execute("select edictos_avisar from suscripciones where id = %s",
                        (suscripcion,)).fetchone()[0] is True
    comun = ("insert into edictos_avisos (usuario_id, destino_id, suscripcion_id, motivo,"
             " publicacion_desde, publicacion_hasta, publicaciones, fechas,"
             " fecha_desde, fecha_hasta)"
             " values (%s, %s, %s, 'nuevo', 5, 5, '{5}', '{2099-01-05}',"
             " '2099-01-05', '2099-01-05') returning id")
    del_expediente = conn.execute(comun, (usuario_id, destino, suscripcion)).fetchone()[0]
    del_nombre = conn.execute(comun, (usuario_id, destino, None)).fetchone()[0]

    conn.execute("delete from suscripciones where id = %s", (suscripcion,))
    quedan = {f[0] for f in conn.execute("select id from edictos_avisos").fetchall()}
    assert del_expediente not in quedan, "el aviso del expediente sobrevivió a su suscripción"
    assert del_nombre in quedan, "se borró el aviso de una búsqueda por nombre"


def test_sin_tope_el_reenvio_sale_igual_y_sigue_contando(base):
    """B318: `tope=None` no mira `reenvios`, y los cuenta igual.

    LAS DOS MITADES SON LA DECISIÓN. Que salga con el contador por encima del
    tope es lo que hace que un edicto propio se pueda volver a abrir siempre;
    que lo sume es lo que deja rastro de cuántos mensajes salieron.

    Y SE VERIFICA CONTRA LA BASE Y NO CONTRA EL DOBLE, porque lo que decide es
    el `where` del `update`: un doble con la firma correcta no dice nada sobre
    qué filas toca.
    """
    from web import repositorio as web_repo
    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    aviso = conn.execute(
        "insert into edictos_avisos (usuario_id, destino_id, motivo,"
        " publicacion_desde, publicacion_hasta, publicaciones, fechas,"
        " fecha_desde, fecha_hasta, estado, reenvios)"
        " values (%s, %s, 'nuevo', 5, 5, '{5}', '{2099-01-05}',"
        " '2099-01-05', '2099-01-05', 'enviado', 99) returning id",
        (usuario_id, destino)).fetchone()[0]

    assert web_repo.reenviar_aviso_edictos(conn, aviso, politicas.MAX_REENVIOS_ENLACE_EDICTOS) is False, \
        "con tope, 99 reenvíos tienen que frenarlo"
    assert web_repo.reenviar_aviso_edictos(conn, aviso, None) is True, \
        "sin tope tiene que salir igual"
    estado, reenvios = conn.execute(
        "select estado, reenvios from edictos_avisos where id = %s",
        (aviso,)).fetchone()
    assert estado == "pendiente"
    assert reenvios == 100, "el reenvío sin tope tiene que quedar contado"


def test_con_dos_nombres_de_la_misma_persona_las_lecturas_no_eligen_una_al_azar(base):
    """EL REEMPLAZO DEL TRIPWIRE DE LA 020 (etapa 5 de B269, 07/10/2026).

    `bases.una_fila` reventaba si una cuenta tenía dos nombres, para que el día
    que apareciera el segundo el código se parara y se viera. La etapa 5 hizo de
    dos un estado legítimo, así que reventar sería un 500 nuestro. Lo que la
    guarda protegía —que ninguna lectura ELIJA una fila al azar (14.1)— se
    conserva de otra forma, y este es el test que lo ejerce contra Postgres:

    - `seguimiento_edictos` (la lectura que no recibe un id) devuelve None con
      varias, en vez de la primera;
    - `nombres_vigilados` las trae a todas y NO trae el nombre (R8);
    - `nombre_vigilado` filtra por la cuenta: el id viene del `callback_data`,
      que lo manda el cliente y no es confiable.
    """
    import bot.repositorio as brepo
    import web.repositorio as wrepo

    conn = base
    uid, otra = (conn.execute("insert into usuarios default values returning id"
                              ).fetchone()[0] for _ in range(2))
    a = brepo.activar_edictos(conn, uid, "Inventado Uno", "Ana", False, alias="mamá")
    # Con uno solo, la lectura sin id devuelve ese, que es el caso de siempre.
    assert brepo.seguimiento_edictos(conn, uid)["id"] == a
    b = brepo.activar_edictos(conn, uid, "Inventado Dos", "Beto", False, alias="yo")
    assert brepo.seguimiento_edictos(conn, uid) is None, (
        "con dos, sin id no se elige una: devolvería la equivocada sin que se vea")

    lista = brepo.nombres_vigilados(conn, uid)
    assert [(f["id"], f["alias"]) for f in lista] == [(a, "mamá"), (b, "yo")]
    for fila in lista:
        assert "apellidos" not in fila and "nombres" not in fila, (
            "la lista no puede mostrar el nombre ni por descuido (R8)")
    assert brepo.cuantos_nombres_vigilados(conn, uid) == 2

    assert brepo.nombre_vigilado(conn, uid, b)["nombres"] == "Beto"
    assert brepo.nombre_vigilado(conn, otra, b) is None, (
        "un id ajeno no devuelve el nombre de otra persona")
    # El alias no se repite dentro de la cuenta: el unique lo hace cumplir.
    with pytest.raises(Exception):
        with conn.transaction():
            brepo.activar_edictos(conn, uid, "Inventado Tres", "Carla", False, alias="yo")


def test_cambiar_el_alias_de_un_nombre_no_toca_el_de_otra_cuenta(base):
    """B269 (h), 14/10/2026: `cambiar_alias_vigilado` filtra por `usuario_id`
    ADEMÁS del id, porque el id viene de un `callback_data` y eso lo manda el
    cliente (14.6).

    **ESTE TEST EXISTE PORQUE LA MUTACIÓN LO PIDIÓ**: sacarle el `and usuario_id
    = %s` al update no ponía nada en rojo, y con dobles no se puede ver —un doble
    no filtra, busca la fila por id—. O sea que la protección estaba escrita y
    **no la ejercía nada**, que es lo que la 14.8 manda decir o arreglar.

    Y VERIFICA LAS DOS DIRECCIONES: que el propio se cambie, y que el ajeno no
    se toque ni devuelva error —un update que no encuentra fila no falla, así
    que lo único que lo distingue es mirar la fila del otro—.
    """
    import bot.repositorio as brepo

    conn = base
    uid, otra = (conn.execute("insert into usuarios default values returning id"
                              ).fetchone()[0] for _ in range(2))
    mio = brepo.activar_edictos(conn, uid, "Inventado Uno", "Ana", False, alias="mamá")
    ajeno = brepo.activar_edictos(conn, otra, "Inventado Dos", "Beto", False, alias="yo")

    def nombre_y_ventana(seg_id):
        return conn.execute(
            "select apellidos, nombres, nombre_desde from edictos_seguimientos"
            " where id = %s", (seg_id,)).fetchone()

    # SE COMPARA CONTRA LO QUE HABÍA, no contra un valor escrito: `nombre_desde`
    # es hoy cuando se activa sin rastreo, y esperar None habría sido afirmar un
    # valor en vez de medir que no cambió.
    antes = nombre_y_ventana(mio)
    brepo.cambiar_alias_vigilado(conn, uid, mio, "papá")
    assert brepo.nombre_vigilado(conn, uid, mio)["alias"] == "papá"

    # EL ID AJENO CON MI CUENTA: no cambia nada y no revienta.
    brepo.cambiar_alias_vigilado(conn, uid, ajeno, "secuestrado")
    assert brepo.nombre_vigilado(conn, otra, ajeno)["alias"] == "yo", (
        "el alias de otra cuenta se cambió con un id de un botón")

    # Y NO TOCA EL NOMBRE NI LA BÚSQUEDA, que es la decisión de B269 (h).
    assert nombre_y_ventana(mio) == antes, (
        "cambiar el alias movió el nombre o la ventana de la búsqueda")
    assert conn.execute("select count(*) from edictos_cambios_nombre where usuario_id = %s",
                        (uid,)).fetchone()[0] == 0, (
        "cambiar el alias no puede gastar un cambio de nombre de R8")


def test_el_alta_con_nombre_lo_usa_y_el_automatico_salta_el_que_la_persona_eligio(base):
    """B700: el alta por correo puede traer el nombre que la persona eligió. Y como el automático es «Expediente N», con
    mayúscula, una persona que escribió «Expediente 2» a mano no puede hacer chocar el siguiente automático contra el
    `unique` de la cuenta: se saltea ese número, comparado sin distinguir mayúsculas como `por_alias`."""
    conn = base
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    a = bot_repo.alta(conn, uid, "999-99991/2099", "999-99991/2099", None, "si", alias="Expediente 2")
    b = bot_repo.alta(conn, uid, "999-99992/2099", "999-99992/2099", None, "si")
    assert (a["alias"], b["alias"]) == ("Expediente 2", "Expediente 3")


def test_el_alias_automatico_es_el_primero_libre_y_no_choca_con_uno_que_quedo(base):
    """Con `count(*) + 1` una fila borrada en el medio daba un alias que ya
    existía y el unique reventaba con un 500."""
    import bot.repositorio as brepo
    conn = base
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    uno = brepo.activar_edictos(conn, uid, "Inventado Uno", "Ana", False)
    dos = brepo.activar_edictos(conn, uid, "Inventado Dos", "Beto", False)
    alias = lambda i: conn.execute("select alias from edictos_seguimientos where id = %s",
                                   (i,)).fetchone()[0]
    assert (alias(uno), alias(dos)) == ("nombre 1", "nombre 2")
    # Se va el primero: queda 'nombre 2', y contar daba 'nombre 2' otra vez.
    conn.execute("delete from edictos_seguimientos where id = %s", (uno,))
    tres = brepo.activar_edictos(conn, uid, "Inventado Tres", "Carla", False)
    assert alias(tres) == "nombre 1", "el primero libre, no «cuántos hay más uno»"


def test_con_dos_nombres_la_tanda_cierra_cada_uno_por_su_fila(base, monkeypatch):
    """EL BUG LATENTE DE LA ETAPA 5 (07/10/2026): el `update` del final de
    `_guardar` iba `where usuario_id`, sin el nombre, mientras su guarda de
    arriba sí lo filtraba. Con dos nombres buscados cerrar uno pisaba
    `ultima_publicacion_leida` y `rastreo_hecho_at` del OTRO, o sea que le daba
    por hecha una búsqueda que no se hizo (14.2: las dos mitades de una misma
    función no coincidían).

    EL CASO DISCRIMINA: el primero tiene la búsqueda pendiente y el segundo ya la
    hizo, con una marca de última publicación que el primero no puede tocar.
    """
    import tanda_edictos
    from datetime import timedelta
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    pendiente = bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True,
                                         alias="mamá")
    hecho = bot_repo.activar_edictos(conn, uid, "Otro Distinto", "Beto", False,
                                     alias="yo")
    marca = "2099-01-05 10:00+00"
    conn.execute("update edictos_seguimientos set rastreo_hecho_at = %s,"
                 " ultima_publicacion_leida = 999 where id = %s", (marca, hecho))
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 101, 10)", (hoy - timedelta(days=1),))
    _completar_ventana(conn, hoy, 10)
    entrada = edictos.Entrada("INVENTADO EJEMPLO, ANA. Edicto Nro. 1 - Aviso Nro. 1",
                              1, 1, False, pagina_desde=1, pagina_hasta=1)

    cuenta = tanda_edictos.correr(conn, hoy, lambda f: [entrada])
    assert cuenta["rastreos"] == 1

    cerrado = conn.execute("select rastreo_hecho_at is not null, ultima_publicacion_leida"
                           "  from edictos_seguimientos where id = %s", (pendiente,)).fetchone()
    assert cerrado == (True, 101)
    intacto = conn.execute("select rastreo_hecho_at = %s, ultima_publicacion_leida"
                           "  from edictos_seguimientos where id = %s", (marca, hecho)).fetchone()
    assert intacto == (True, 999), (
        "cerrar el primero no puede tocar la marca del segundo")
    # y el aviso es del nombre que lo encontró, con su id
    avisos = conn.execute("select seguimiento_id, publicaciones from edictos_avisos"
                          " where motivo = 'rastreo'").fetchall()
    assert avisos == [(pendiente, [101])]


def test_la_demora_y_el_tope_miran_la_fila_y_no_la_cuenta(base):
    """Los otros dos sitios de la tanda que asumían un nombre por cuenta (etapa
    5): `_avisar_demora` y `_avisar_tope` preguntaban «¿sigue pendiente?» por
    `usuario_id`. Con el primer nombre ya resuelto y el segundo pendiente,
    contestaban que sí por el segundo y mandaban el aviso por el primero."""
    import tanda_edictos
    from datetime import timedelta
    conn = base
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    resuelto = bot_repo.activar_edictos(conn, uid, "Inventado Uno", "Ana", True, alias="mamá")
    pendiente = bot_repo.activar_edictos(conn, uid, "Inventado Dos", "Beto", True, alias="yo")
    conn.execute("update edictos_seguimientos set rastreo_hecho_at = now() where id = %s",
                 (resuelto,))
    conn.execute("update edictos_seguimientos set rastreo_pedido_at = now() - interval '2 days'")
    ahora = datetime.now(politicas.TZ)
    segs = {s["id"]: s for s in tanda_edictos.seguimientos(conn)}

    assert tanda_edictos._avisar_demora(conn, segs[resuelto], ahora) == 0
    assert tanda_edictos._avisar_tope(conn, segs[resuelto]) == 0
    assert conn.execute("select count(*) from edictos_avisos").fetchone()[0] == 0, (
        "al que ya se resolvió no se le avisa que espera")

    assert tanda_edictos._avisar_demora(conn, segs[pendiente], ahora) == 1
    assert conn.execute("select seguimiento_id from edictos_avisos").fetchall() == [(pendiente,)]
    # y la marca es de la PERSONA: el tope del mismo día no le manda otro
    assert tanda_edictos._avisar_tope(conn, segs[pendiente]) == 0


@pytest.mark.parametrize("como", ["termina", "se_borra"])
def test_la_marca_de_demora_vuelve_a_null_y_la_busqueda_siguiente_avisa_otra_vez(base, como):
    """El aviso de demora o de tope es uno por búsqueda, no uno por persona
    (B694): la marca `usuarios.edictos_demora_avisada_at` se borra cuando la
    búsqueda que la puso termina o se borra, y la búsqueda siguiente vuelve a
    avisar. Contra Postgres y con la tanda entera, no con las funciones sueltas:
    la marca se limpia al empezar la tanda, así que una llamada directa a
    `_avisar_demora` no ejercería el arreglo.

    Y el control del otro lado, en el mismo test: mientras la primera sigue
    esperando, un segundo nombre pedido después del aviso no recibe otro."""
    import tanda_edictos
    conn = base
    hoy = datetime.now(politicas.TZ).date()
    sin_archivo = lambda f: []  # noqa: E731 — archivo vacío: la búsqueda queda esperando
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    primera = bot_repo.activar_edictos(conn, uid, "Inventado Uno", "Ana", True, alias="mamá")
    conn.execute("update edictos_seguimientos set rastreo_pedido_at = now() - interval '5 days'"
                 " where id = %s", (primera,))

    assert tanda_edictos.correr(conn, hoy, sin_archivo)["demoras"] == 1
    # El aviso salió hace cuatro días, uno después de pedirla: así la segunda
    # búsqueda, pedida hace dos, es posterior al aviso y ya pasó el umbral.
    conn.execute("update usuarios set edictos_demora_avisada_at = now() - interval '4 days'"
                 " where id = %s", (uid,))

    segunda = bot_repo.activar_edictos(conn, uid, "Inventado Dos", "Beto", True, alias="yo")
    conn.execute("update edictos_seguimientos set rastreo_pedido_at = now() - interval '2 days'"
                 " where id = %s", (segunda,))
    assert tanda_edictos.correr(conn, hoy, sin_archivo)["demoras"] == 0, (
        "con la primera esperando todavía, la persona ya sabe que espera")

    if como == "termina":
        conn.execute("update edictos_seguimientos set rastreo_hecho_at = now() where id = %s",
                     (primera,))
    else:
        bot_repo.apagar_edictos(conn, uid, primera)

    assert tanda_edictos.correr(conn, hoy, sin_archivo)["demoras"] == 1, (
        "la búsqueda que puso la marca ya no espera: la siguiente avisa otra vez")
    motivos = conn.execute("select seguimiento_id from edictos_avisos where motivo = 'demora'"
                           " order by id").fetchall()
    esperados = [(primera,), (segunda,)] if como == "termina" else [(segunda,)]
    assert motivos == esperados
    # Y la marca nueva es de la segunda: la tanda siguiente no la borra ni avisa de nuevo.
    assert tanda_edictos.correr(conn, hoy, sin_archivo)["demoras"] == 0


@pytest.mark.parametrize("quien", ["bot", "web"])
def test_apagar_un_nombre_se_lleva_sus_avisos_y_deja_los_del_otro(base, quien):
    """Decisión 2 y 6, contra Postgres: la cascada de `seguimiento_id` borra los
    enlaces de ESE nombre y nada más, y las cuentas sobreviven (R8). LAS DOS
    operaciones —la del bot y la de la web— hacen lo mismo y las dos se ejercen:
    una sola cubierta dejaba la otra volver a borrar por cuenta."""
    import web.repositorio as wrepo
    repo = bot_repo if quien == "bot" else wrepo
    conn = base
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    did = conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                       " values (%s, 'telegram', '1', now()) returning id", (uid,)).fetchone()[0]
    a = bot_repo.activar_edictos(conn, uid, "Inventado Uno", "Ana", True, alias="mamá")
    b = bot_repo.activar_edictos(conn, uid, "Inventado Dos", "Beto", True, alias="yo")
    for seg in (a, b):
        conn.execute("insert into edictos_avisos (usuario_id, destino_id, motivo,"
                     " publicaciones, seguimiento_id) values (%s, %s, 'demora', '{}', %s)",
                     (uid, did, seg))
    cupos_antes = conn.execute("select count(*) from edictos_busquedas").fetchone()[0]

    repo.apagar_edictos(conn, uid, a)

    assert [r[0] for r in conn.execute("select id from edictos_seguimientos").fetchall()] == [b]
    assert conn.execute("select seguimiento_id from edictos_avisos").fetchall() == [(b,)]
    assert conn.execute("select count(*) from edictos_busquedas").fetchone()[0] == cupos_antes, (
        "las cuentas sobreviven a apagar: si se fueran, apagar y prender saltearía el límite")


def test_la_ventana_de_busquedas_baja_con_la_edad_y_ninguna_vuelve_a_entrar(base):
    """La tabla B, de punta a punta contra Postgres (migración 021).

    LAS TRES DIRECCIONES QUE DECIDEN EL DISEÑO:

    1. **El techo baja con la edad**: una cuenta nueva tiene seis y una de más de
       noventa días, dos. La edad sale de la PRIMERA búsqueda y no del alta, que
       es lo que se rompe en silencio si se implementa al revés.
    2. **Ninguna búsqueda vuelve a entrar en la cuenta después de haber salido**,
       que es el invariante por el que se eligió la tabla B contra la que
       ensanchaba la ventana: pasado el mes, las viejas no cuentan más.
    3. **Con el conteo por encima del techo devuelve cero y su fecha**, nunca un
       número negativo: es lo que pasa al cambiar de tramo.
    """
    from datetime import timedelta
    import bot.repositorio as brepo
    import edictos

    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    ahora = datetime.now(politicas.TZ)

    # 1. Sin ninguna, el techo del primer tramo.
    assert edictos.busquedas_restantes(brepo.busquedas_edictos(conn, usuario_id),
                                       ahora) == (6, None)

    # Se registran seis en la primera semana: cuenta nueva, techo seis.
    for dias in (6, 5, 4, 3, 2, 1):
        brepo.registrar_busqueda_edictos(conn, usuario_id)
        conn.execute("update edictos_busquedas set hecha_at = %s where hecha_at > %s",
                     (ahora - timedelta(days=dias), ahora - timedelta(minutes=1)))
    hechas = brepo.busquedas_edictos(conn, usuario_id)
    assert len(hechas) == 6
    quedan, libre = edictos.busquedas_restantes(hechas, ahora)
    assert quedan == 0, "gastó las seis del primer tramo"
    # 3. Cero y su fecha: la más vieja sale de la ventana a los 30 días.
    assert libre == hechas[0] + timedelta(days=30)

    # 2. Cuarenta días después: la cuenta tiene 46 días —segundo tramo, techo
    # cuatro— y NINGUNA de las seis sigue en la ventana de 30.
    despues = ahora + timedelta(days=40)
    assert edictos.tramo_de_busquedas((despues - hechas[0]).days) == (4, 30)
    assert edictos.busquedas_restantes(hechas, despues) == (4, None), (
        "una búsqueda que salió de la ventana volvió a entrar")

    # 1 otra vez, del otro lado: pasados noventa días el techo es dos.
    viejo = ahora + timedelta(days=100)
    assert edictos.tramo_de_busquedas((viejo - hechas[0]).days) == (2, 30)


def test_un_rastreo_sin_coincidencias_tambien_es_un_aviso(base):
    """El mensaje de fin sale aunque no haya coincidencias (R8, decisión 2)."""
    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    conn.execute(
        "insert into edictos_avisos (usuario_id, destino_id, motivo,"
        " publicacion_desde, publicacion_hasta, publicaciones, fecha_desde, fecha_hasta)"
        " values (%s, %s, 'rastreo', 1, 30, '{}', '2099-01-01', '2099-01-30')",
        (usuario_id, destino))


def test_la_migracion_del_aviso_de_demora_es_idempotente_y_es_lo_que_dice_el_esquema(base):
    """B180 (b), 20/09/2026. La base se arma desde `db/schema.sql`, así que si
    las sentencias corren dos veces sin cambiar nada, el esquema ya dice lo
    mismo que la migración: una base nueva y una migrada nacen iguales.

    LAS DOS DIRECCIONES. Un aviso de demora entra sin rango y sin fechas,
    porque no leyó ninguna publicación; y uno CON rango no entra, porque en la
    página se leería como un rastreo hecho. Lo que no se puede usar no está.
    """
    import importlib.util
    import psycopg
    conn = base
    spec = importlib.util.spec_from_file_location(
        "m012", "db/migraciones/012_aviso_de_demora.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for _ in range(2):
        for sentencia in m.SENTENCIAS:
            conn.execute(sentencia)

    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    conn.execute(
        "insert into edictos_avisos (usuario_id, destino_id, motivo, publicaciones)"
        " values (%s, %s, 'demora', '{}')", (usuario_id, destino))
    assert conn.execute(
        "select publicacion_desde, fecha_desde from edictos_avisos"
        " where motivo = 'demora'").fetchone() == (None, None)

    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.transaction():
            conn.execute(
                "insert into edictos_avisos (usuario_id, destino_id, motivo, publicaciones,"
                " publicacion_desde, publicacion_hasta, fechas, fecha_desde, fecha_hasta)"
                " values (%s, %s, 'demora', '{5}', 5, 5, '{2099-01-05}',"
                " '2099-01-05', '2099-01-05')", (usuario_id, destino))
    # Y la marca de una vez por episodio existe y se borra con el seguimiento.
    conn.execute("insert into edictos_seguimientos (usuario_id, apellidos, nombres, alias)"
                 " values (%s, 'Inventado Ejemplo', 'Nombre', 'mamá')", (usuario_id,))
    conn.execute("update usuarios set edictos_demora_avisada_at = now()"
                 " where id = %s", (usuario_id,))
    conn.execute("delete from edictos_seguimientos where usuario_id = %s", (usuario_id,))


def test_el_seguimiento_de_edictos_contra_postgres(base):
    """Activar, cambiar y apagar (R8). Lo que sobrevive a apagar son las dos
    cuentas sin nombre: las búsquedas hechas y los cambios. El nombre y los
    avisos se van."""
    from datetime import timedelta
    conn = base
    _alta(conn)
    usuario_id = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]

    assert bot_repo.busquedas_edictos(conn, usuario_id) == []
    seg_id = bot_repo.activar_edictos(conn, usuario_id, "Inventado Ejemplo", "Nombre", True)
    seg = bot_repo.seguimiento_edictos(conn, usuario_id)
    assert seg["rastreo_pedido_at"] is not None and seg["nombre_desde"] is None
    assert seg["alias"] == "nombre 1", "sin alias pedido, el automático"
    assert len(bot_repo.busquedas_edictos(conn, usuario_id)) == 1

    bot_repo.cambiar_nombre_edictos(conn, seg_id, "Otro Inventado", "Nombre", False)
    assert bot_repo.seguimiento_edictos(conn, usuario_id)["nombre_desde"] is None
    ahora = datetime.now(politicas.TZ)
    assert len(bot_repo.cambios_nombre_edictos(conn, usuario_id, ahora - timedelta(days=1))) == 1

    conn.execute("insert into edictos_avisos (usuario_id, destino_id, motivo,"
                 " publicacion_desde, publicacion_hasta, publicaciones, fechas, fecha_desde,"
                 " fecha_hasta, seguimiento_id) values (%s, %s, 'rastreo', 1, 30, '{5}',"
                 " '{2099-01-05}', '2099-01-01', '2099-01-30', %s)",
                 (usuario_id, destino, seg_id))
    # Y UNO DE ANTES DE LA 027, con los dos campos en nulo: apagado el último
    # nombre, lo que queda es un enlace que abre una página vacía, y se va (R8).
    conn.execute("insert into edictos_avisos (usuario_id, destino_id, motivo,"
                 " publicacion_desde, publicacion_hasta, publicaciones, fechas, fecha_desde,"
                 " fecha_hasta) values (%s, %s, 'rastreo', 1, 30, '{5}', '{2099-01-05}',"
                 " '2099-01-01', '2099-01-30')", (usuario_id, destino))
    bot_repo.apagar_edictos(conn, usuario_id, seg_id)
    assert bot_repo.seguimiento_edictos(conn, usuario_id) is None
    assert conn.execute("select count(*) from edictos_avisos").fetchone()[0] == 0
    # LA CUENTA SOBREVIVE A APAGAR (R8): apagar y prender no da otra búsqueda.
    assert len(bot_repo.busquedas_edictos(conn, usuario_id)) == 1
    assert len(bot_repo.cambios_nombre_edictos(conn, usuario_id, ahora - timedelta(days=1))) == 1

    bot_repo.activar_edictos(conn, usuario_id, "Inventado Ejemplo", "Nombre", False)
    seg = bot_repo.seguimiento_edictos(conn, usuario_id)
    assert seg["rastreo_pedido_at"] is None and seg["nombre_desde"] is not None


def test_otra_busqueda_con_otro_nombre_contra_postgres(base):
    """B284, y antes los intentos de B236: otra búsqueda cambia el nombre, vuelve
    la búsqueda a pendiente, borra los avisos del anterior y SUMA UNA AL CUPO, sin
    contar un cambio de nombre.

    ACTUALIZA Y NO INSERTA porque el nombre nuevo reemplaza al anterior, y porque
    el código sigue asumiendo un nombre por cuenta: el esquema admite N desde la
    migración 020, y la lectura revienta a propósito si vuelven dos.
    """
    from datetime import timedelta
    conn = base
    _alta(conn)
    uid = conn.execute("select id from usuarios").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    assert bot_repo.busquedas_edictos(conn, uid) == []
    seg_id = bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True,
                                      solo_busqueda=True)
    assert len(bot_repo.busquedas_edictos(conn, uid)) == 1
    conn.execute("update edictos_seguimientos set rastreo_hecho_at = now(),"
                 " ultima_publicacion_leida = 9 where usuario_id = %s", (uid,))
    conn.execute("insert into edictos_avisos (usuario_id, destino_id, motivo,"
                 " publicacion_desde, publicacion_hasta, publicaciones, fechas, fecha_desde,"
                 " fecha_hasta, seguimiento_id) values (%s, %s, 'rastreo', 1, 30, '{5}',"
                 " '{2099-01-05}', '2099-01-01', '2099-01-30', %s)", (uid, destino, seg_id))

    bot_repo.nueva_busqueda_edictos(conn, seg_id, "Otro Inventado", "Ana")
    seg = bot_repo.seguimiento_edictos(conn, uid)
    assert (seg["apellidos"], seg["rastreo_hecho_at"]) == ("Otro Inventado", None)
    assert seg["rastreo_pedido_at"] is not None and seg["solo_busqueda"]
    assert conn.execute("select ultima_publicacion_leida from edictos_seguimientos"
                        " where usuario_id = %s", (uid,)).fetchone()[0] is None
    assert conn.execute("select count(*) from edictos_avisos").fetchone()[0] == 0
    hechas = bot_repo.busquedas_edictos(conn, uid)
    assert len(hechas) == 2 and hechas == sorted(hechas), "de la más vieja a la más nueva"
    ahora = datetime.now(politicas.TZ)
    assert bot_repo.cambios_nombre_edictos(conn, uid, ahora - timedelta(days=1)) == []

    # Y CON ESAS DOS FECHAS, EL CUPO SALE DE LA MISMA LISTA (tabla B).
    quedan, libre = edictos.busquedas_restantes(hechas, ahora)
    assert quedan == politicas.TRAMOS_BUSQUEDAS_EDICTOS[0][1] - 2 and libre is None


def test_borrar_todo_se_lleva_las_busquedas_de_edictos(base):
    """R8: las dos cuentas sobreviven a apagar y a cambiar el nombre, y NINGUNA
    sobrevive a BORRAR TODO, porque ahí la persona pidió que no quede nada. Lo
    sostiene el `on delete cascade` de la migración 021."""
    conn = base
    _alta(conn)
    uid = conn.execute("select id from usuarios").fetchone()[0]
    bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True, solo_busqueda=True)
    assert len(bot_repo.busquedas_edictos(conn, uid)) == 1
    bot_repo.borrar_todo(conn, uid)
    assert conn.execute("select count(*) from edictos_busquedas").fetchone()[0] == 0


class _ClienteEdictos:
    """El Poder Judicial falso para el archivo: un estado por fecha."""

    def __init__(self, por_fecha):
        self.por_fecha, self.pedidas, self.pedidos = por_fecha, [], 0

    def publicacion(self, fecha):
        # El cliente real cuenta sus pedidos, y la bajada los suma a
        # `metricas.PEDIDOS_PJ`: un doble que no lo hiciera daría confianza
        # falsa sobre un contador (sección 14.3).
        self.pedidas.append(fecha)
        self.pedidos += 1
        return self.por_fecha.get(fecha, ("sin_publicacion", None, None))


def _pdf_edictos():
    import io
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=100, height=100)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def test_el_archivo_de_edictos_contra_postgres(base, tmp_path, monkeypatch):
    """La bajada, los reintentos, la rotación en la misma corrida, el número
    correlativo y el llenado anotado (R8, decisión 2)."""
    from datetime import timedelta
    import archivo_edictos as ae
    import metricas
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    monkeypatch.setattr(politicas, "INTENTOS_DIA_EDICTOS", 2)
    hoy = date(2099, 1, 20)
    pdf = _pdf_edictos()
    dia = lambda n: hoy - timedelta(days=n)

    # Sin nada registrado, la bajada mira solo hoy: llenar es otro paso.
    c = _ClienteEdictos({hoy: ("leida", 105, pdf)})
    assert ae.bajar(conn, c, tmp_path, hoy) == {"leida": 1, "borrados": 0}
    assert c.pedidas == [hoy]

    # El llenado cubre la ventana hasta ayer, y queda anotado.
    c = _ClienteEdictos({dia(3): ("leida", 101, pdf), dia(2): ("no_leida", None, None),
                         dia(1): ("leida", 104, pdf)})
    r = ae.llenar(conn, c, tmp_path, hoy)
    assert r["leida"] == 2 and r["no_leida"] == 1 and r["sin_publicacion"] == 7
    fila = conn.execute("select desde, hasta, numero_desde, numero_hasta, leidas, no_leidas"
                        " from edictos_llenados").fetchone()
    assert fila == (dia(10), dia(1), 101, 104, 2, 1)
    assert (tmp_path / f"{dia(1):%Y-%m-%d}.pdf").read_bytes() == pdf
    # 101 y 104 con un día sin leer en el medio: falta una (102 o 103), no dos.
    assert metricas.del_dia(conn, hoy).get(metricas.EDICTOS_PUBLICACIONES_PERDIDAS) == 1

    # Mañana: lo nuevo, el reintento del día sin leer y la rotación del más viejo.
    manana = hoy + timedelta(days=1)
    (tmp_path / f"{dia(11):%Y-%m-%d}.pdf").write_bytes(pdf)
    conn.execute("insert into edictos_dias (fecha, estado) values (%s, 'sin_publicacion')", (dia(11),))
    c = _ClienteEdictos({dia(2): ("leida", 102, pdf), manana: ("leida", 106, pdf)})
    r = ae.bajar(conn, c, tmp_path, manana)
    assert sorted(c.pedidas) == [dia(2), manana]
    assert r["leida"] == 2 and r["borrados"] == 1
    assert not (tmp_path / f"{dia(11):%Y-%m-%d}.pdf").exists()
    assert conn.execute("select count(*) from edictos_dias where fecha < %s",
                        (manana - timedelta(days=10),)).fetchone()[0] == 0

    # Un día que no se pudo leer se reintenta hasta el tope, y después queda hueco.
    conn.execute("update edictos_dias set estado = 'no_leida', bytes = null, intentos = 2"
                 " where fecha = %s", (dia(3),))
    c = _ClienteEdictos({})
    ae.bajar(conn, c, tmp_path, manana)
    assert dia(3) not in c.pedidas

    # Y ESE DÍA ES EL ÚNICO AGUJERO DEFINITIVO (B109, 17/09/2026): no se
    # reintenta más, así que se cuenta aparte de "sin leer", que es casi
    # siempre algo que todavía no pasó. Se mira por el TOPE de intentos: con
    # uno por debajo no cuenta, porque la corrida siguiente lo va a reintentar.
    assert ae.sin_reintentos(conn, manana) == 1
    conn.execute("update edictos_dias set intentos = 1 where fecha = %s", (dia(3),))
    assert ae.sin_reintentos(conn, manana) == 0, "todavía se recupera solo"
    conn.execute("update edictos_dias set intentos = 2 where fecha = %s", (dia(3),))

    # EL ATRASO DEL ARCHIVO se mide contra el día más nuevo registrado, que es
    # lo que decide si la bajada todavía se pone al día sola.
    assert ae.atraso_del_archivo(conn, manana) == 0
    assert ae.atraso_del_archivo(conn, manana + timedelta(days=7)) == 7

    # El candado: el segundo que llega no lo toma.
    with ae.candado(conn) as primero:
        import psycopg
        with psycopg.connect(DSN, autocommit=True) as otra:
            with ae.candado(otra) as segundo:
                assert primero and not segundo


def test_un_dia_leido_sin_tamano_no_entra(base):
    """La restricción que ata "leída" a que haya un archivo."""
    psycopg = pytest.importorskip("psycopg")
    with pytest.raises(psycopg.errors.CheckViolation):
        base.execute("insert into edictos_dias (fecha, estado) values ('2099-01-05', 'leida')")


def _completar_ventana(conn, hoy, dias):
    """Los días de la ventana que falten, como sin publicación: la tanda no da
    ningún rastreo por hecho con el archivo incompleto (15/09/2026)."""
    from datetime import timedelta
    for n in range(1, dias + 1):
        conn.execute("insert into edictos_dias (fecha, estado) values (%s, 'sin_publicacion')"
                     " on conflict (fecha) do nothing", (hoy - timedelta(days=n),))


def test_el_llenado_se_parte_y_empieza_por_lo_mas_nuevo(base, tmp_path, monkeypatch):
    """Unos 375 pedidos en una corrida serían un barrido: van de a
    MAX_PUBLICACIONES_LLENADO_POR_NOCHE, y cada corrida queda anotada."""
    from datetime import timedelta
    import archivo_edictos as ae
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    pdf = _pdf_edictos()
    dia = lambda n: hoy - timedelta(days=n)
    publicado = {dia(n): ("leida", 110 - n, pdf) for n in range(1, 11)}
    c = _ClienteEdictos(publicado)
    r = ae.llenar(conn, c, tmp_path, hoy, maximo=3)
    assert c.pedidas == [dia(1), dia(2), dia(3)] and r["leida"] == 3 and r["faltan"] == 7
    c = _ClienteEdictos(publicado)
    ae.llenar(conn, c, tmp_path, hoy, maximo=3)
    assert c.pedidas == [dia(4), dia(5), dia(6)]
    assert conn.execute("select desde, hasta, leidas from edictos_llenados order by id"
                        ).fetchall() == [(dia(3), dia(1), 3), (dia(6), dia(4), 3)]


def test_sin_la_ventana_completa_el_rastreo_espera(base, monkeypatch):
    """El rastreo es uno solo por persona: sobre un archivo a medio llenar se
    gastaría en menos de lo que dice."""
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 101, 10)", (hoy,))
    cuenta = tanda_edictos.correr(conn, hoy, lambda f: [])
    assert cuenta["rastreos"] == 0 and cuenta["sin_archivo"] == 1
    assert conn.execute("select count(*) from edictos_avisos").fetchone()[0] == 0
    _completar_ventana(conn, hoy, 10)
    assert tanda_edictos.correr(conn, hoy, lambda f: [])["rastreos"] == 1


def test_si_la_bajada_de_la_noche_falla_la_tanda_corre_igual_y_no_gasta_rastreos(
        base, monkeypatch, tmp_path):
    """La corrida de las 20:00 baja y corre la tanda en el mismo proceso
    (15/09/2026). Si la bajada falla, la tanda corre sobre lo que hay, y con el
    archivo incompleto no da ningún rastreo por hecho. El resumen separa "no
    corrió" de "corrió y no encontró nada"."""
    from datetime import timedelta
    import archivo_edictos as ae
    import metricas as _m
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    # La tanda mira el interruptor desde el 20/09/2026 (la bajada no).
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    hoy = date(2099, 1, 20)

    def bajada_rota(*a, **k):
        raise RuntimeError("sin red")
    monkeypatch.setattr(ae, "bajar", bajada_rota)
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 101, 10)", (hoy - timedelta(days=1),))

    cuenta = tanda_edictos.noche(conn, None, tmp_path, hoy, lambda f: [])
    assert cuenta["rastreos"] == 0 and cuenta["sin_archivo"] == 1
    del_dia = _m.del_dia(conn, hoy)
    assert del_dia[_m.EDICTOS_TANDAS_CORRIDAS] == 1
    assert del_dia[_m.EDICTOS_BAJADAS_FALLIDAS] == 1

    _completar_ventana(conn, hoy, 10)
    assert tanda_edictos.noche(conn, None, tmp_path, hoy, lambda f: [])["rastreos"] == 1


def test_con_el_seguimiento_apagado_la_bajada_corre_igual_y_la_tanda_no(
        base, monkeypatch, tmp_path):
    """20/09/2026, el día que se cargó el timer de la noche en producción.

    LA BAJADA NO DEPENDE DEL SEGUIMIENTO: el archivo se llena y se mantiene
    ANTES de prender, y tener la ventana completa es la condición para prender
    (R8). La corrida de la noche le exigía además el interruptor, así que con
    edictos apagado **salía sin bajar nada**, systemd la marcaba `failed` todas
    las noches y el resumen no lo decía: timer prendido, archivo sin mantenerse
    por esa vía y nadie enterándose (14.1).

    LAS DOS DIRECCIONES, que es lo que hace que esto no se pueda aflojar de un
    lado sin que se vea del otro: apagado baja y no corre la tanda; prendido
    hace las dos.
    """
    import archivo_edictos as ae
    import metricas as _m
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    hoy = date(2099, 1, 20)

    bajadas = []
    monkeypatch.setattr(ae, "bajar", lambda *a, **k: bajadas.append(True))

    assert tanda_edictos.noche(conn, None, tmp_path, hoy, lambda f: []) is None
    assert bajadas == [True], "la bajada corre con el seguimiento apagado"
    assert _m.del_dia(conn, hoy).get(_m.EDICTOS_TANDAS_CORRIDAS, 0) == 0, \
        "y la tanda no, porque no hay a quién avisarle"

    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    assert tanda_edictos.noche(conn, None, tmp_path, hoy, lambda f: []) is not None
    assert bajadas == [True, True]
    assert _m.del_dia(conn, hoy)[_m.EDICTOS_TANDAS_CORRIDAS] == 1


def test_la_tanda_de_edictos_contra_postgres(base, monkeypatch):
    """El rastreo termina en un aviso aunque no haya coincidencias; lo nuevo avisa
    de a una publicación; un día sin leer se relee cuando se lee (R8, decisión 2).
    Nombres inventados (R5)."""
    from datetime import timedelta
    import edictos
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    dia = lambda n: hoy - timedelta(days=n)

    def usuario(apellidos, nombres, chat):
        uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                     " values (%s, 'telegram', %s, now())", (uid, chat))
        bot_repo.activar_edictos(conn, uid, apellidos, nombres, True)
        return uid

    ana = usuario("Inventado Ejemplo", "Ana", "1")
    beto = usuario("Otro Distinto", "Beto", "2")
    for n, (fecha, estado) in enumerate([(dia(5), "leida"), (dia(4), "no_leida"),
                                         (dia(3), "leida")], start=101):
        conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                     " values (%s, %s, %s, %s)",
                     (fecha, estado, n if estado == "leida" else None,
                      10 if estado == "leida" else None))

    _completar_ventana(conn, hoy, 10)

    entrada = lambda t, d=None, h=None: edictos.Entrada(t, 1, 1, False,
                                                        pagina_desde=d, pagina_hasta=h)
    publicado = {dia(5): [entrada("INVENTADO EJEMPLO, ANA. Edicto Nro. 1 - Aviso Nro. 1", 7, 8)],
                 dia(3): [entrada("NADIE, NADA. Edicto Nro. 2 - Aviso Nro. 2")]}
    leidas = []

    def leer(fecha):
        leidas.append(fecha)
        return publicado.get(fecha, [])

    cuenta = tanda_edictos.correr(conn, hoy, leer)
    assert cuenta["rastreos"] == 2 and cuenta["avisos"] == 2
    assert sorted(leidas) == [dia(5), dia(3)], "cada publicación se lee una vez para todos"
    filas = dict((u, (p, f, fd, fh, sl)) for u, p, f, fd, fh, sl in conn.execute(
        "select usuario_id, publicaciones, fechas, fecha_desde, fecha_hasta, dias_sin_leer"
        " from edictos_avisos where motivo = 'rastreo'").fetchall())
    assert filas[ana] == ([101], [dia(5)], dia(5), dia(3), [dia(4)]), \
        "la fecha va junto al número: es la que sobrevive a la rotación"
    assert filas[beto] == ([], [], dia(5), dia(3), [dia(4)]), "sin coincidencias, el aviso sale igual"
    # LA PÁGINA DE CADA COINCIDENCIA, alineada con la publicación (B128).
    paginas = dict((u, (d, h)) for u, d, h in conn.execute(
        "select usuario_id, paginas_desde, paginas_hasta from edictos_avisos"
        " where motivo = 'rastreo'").fetchall())
    assert paginas == {ana: ([7], [8]), beto: ([], [])}
    # CUÁNTAS LEYÓ, QUE NO ES EL RANGO DE NÚMEROS (B83): acá van del 101 al 103,
    # así que restar los extremos diría 3, y leídas hay 2. El mensaje de fin usa
    # esta columna justamente porque la resta miente con un día sin leer en el
    # medio, que es el caso de este test.
    leidas_por_usuario = dict(conn.execute(
        "select usuario_id, publicaciones_leidas from edictos_avisos"
        " where motivo = 'rastreo'").fetchall())
    assert leidas_por_usuario == {ana: 2, beto: 2}
    seg = conn.execute("select rastreo_hecho_at, ultima_publicacion_leida, dias_por_releer"
                       " from edictos_seguimientos where usuario_id = %s", (ana,)).fetchone()
    assert seg[0] is not None and seg[1] == 103 and seg[2] == [dia(4)]

    # Al día siguiente: una publicación nueva y el día que faltaba, ya leído.
    manana = hoy + timedelta(days=1)
    conn.execute("update edictos_dias set estado = 'leida', numero = 102, bytes = 10"
                 " where fecha = %s", (dia(4),))
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 104, 10)", (hoy,))
    publicado[dia(4)] = [entrada("INVENTADO EJEMPLO, ANA MARIA. Edicto Nro. 3 - Aviso Nro. 3", 3, 3)]
    publicado[hoy] = [entrada("INVENTADO EJEMPLO, ANA. Edicto Nro. 4 - Aviso Nro. 4")]
    leidas.clear()
    cuenta = tanda_edictos.correr(conn, manana, leer)
    assert cuenta["rastreos"] == 0 and sorted(leidas) == [dia(4), hoy]
    nuevos = conn.execute("select publicaciones, fechas from edictos_avisos where motivo = 'nuevo'"
                          " and usuario_id = %s order by id", (ana,)).fetchall()
    assert [f[0] for f in nuevos] == [[102], [104]], "de a una publicación por aviso"
    assert [f[1] for f in nuevos] == [[dia(4)], [hoy]]
    # La que no se pudo ubicar queda nula, y la página la lee entera.
    assert conn.execute("select paginas_desde, paginas_hasta from edictos_avisos"
                        " where motivo = 'nuevo' and usuario_id = %s order by id",
                        (ana,)).fetchall() == [([3], [3]), ([None], [None])]
    assert conn.execute("select count(*) from edictos_avisos where motivo = 'nuevo'"
                        " and usuario_id = %s", (beto,)).fetchone()[0] == 0
    assert conn.execute("select dias_por_releer from edictos_seguimientos where usuario_id = %s",
                        (ana,)).fetchone()[0] == []

    # Una tanda más, sin nada nuevo: no se relee nada ni se repiten avisos.
    leidas.clear()
    assert tanda_edictos.correr(conn, manana, leer)["avisos"] == 0 and leidas == []


def test_una_busqueda_resuelta_no_mira_hacia_adelante(base, monkeypatch):
    """B179, 20/09/2026. /buscar_edictos pide el rastreo y no prende nada: la
    tanda lo resuelve igual y después NO compara contra las publicaciones
    nuevas, así que esa persona no recibe ningún aviso 'nuevo'.

    EL CASO ES ASIMÉTRICO A PROPÓSITO (14.3): las dos personas tienen el mismo
    nombre y aparecen en las mismas publicaciones, y la única diferencia es la
    marca. Con las dos iguales, saltear o no saltear darían lo mismo.

    Y LA FILA NO SE BORRA al resolverse: la página del resultado vuelve a
    buscar el nombre adentro de la publicación, así que sin la fila el enlace
    que acabamos de mandar no muestra nada.
    """
    from datetime import timedelta
    import edictos
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    dia = lambda n: hoy - timedelta(days=n)

    def usuario(chat, solo_busqueda):
        uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                     " values (%s, 'telegram', %s, now())", (uid, chat))
        bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True,
                                 solo_busqueda=solo_busqueda)
        return uid

    busca = usuario("1", True)
    sigue = usuario("2", False)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 101, 10)", (dia(5),))
    _completar_ventana(conn, hoy, 10)

    entrada = edictos.Entrada("INVENTADO EJEMPLO, ANA. Edicto Nro. 1 - Aviso Nro. 1",
                              1, 1, False, pagina_desde=1, pagina_hasta=1)
    publicado = {dia(5): [entrada]}
    leer = lambda f: publicado.get(f, [])

    assert tanda_edictos.correr(conn, hoy, leer)["rastreos"] == 2, \
        "la búsqueda usa el mismo rastreo y la misma tanda"
    rastreos = dict(conn.execute(
        "select usuario_id, cardinality(publicaciones) from edictos_avisos"
        " where motivo = 'rastreo'").fetchall())
    assert rastreos == {busca: 1, sigue: 1}, "las dos reciben su resultado"

    # Al día siguiente sale una publicación nueva con el mismo nombre.
    manana = hoy + timedelta(days=1)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 102, 10)", (hoy,))
    publicado[hoy] = [entrada]
    tanda_edictos.correr(conn, manana, leer)
    nuevos = dict(conn.execute(
        "select usuario_id, count(*) from edictos_avisos where motivo = 'nuevo'"
        " group by usuario_id").fetchall())
    assert nuevos == {sigue: 1}, "la búsqueda no pidió avisos de publicaciones nuevas"
    assert conn.execute("select count(*) from edictos_seguimientos where usuario_id = %s",
                        (busca,)).fetchone()[0] == 1, "la fila sostiene el enlace"


def test_una_busqueda_de_una_vez_relee_sus_dias_sin_leer(base, monkeypatch):
    """B1175. El resultado dice «Lo volvemos a intentar y, si aparece algo, te avisamos»: la tanda relee esos días, y
    solo esos. Lo que ya se avisó no sale otra vez."""
    from datetime import timedelta
    import edictos
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    dia = lambda n: hoy - timedelta(days=n)
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True, solo_busqueda=True)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes) values (%s, 'leida', 101, 10)", (dia(5),))
    for n in (2, 3, 4):
        conn.execute("insert into edictos_dias (fecha, estado, intentos) values (%s, 'no_leida', 1)", (dia(n),))
    _completar_ventana(conn, hoy, 10)

    def entrada(numero):
        return edictos.Entrada(f"INVENTADO EJEMPLO, ANA. Edicto Nro. {numero} - Aviso Nro. {numero}",
                               numero, numero, False, pagina_desde=1, pagina_hasta=1)

    publicado, leidas = {dia(5): [entrada(1)]}, []

    def leer(f):
        leidas.append(f)
        return publicado.get(f, [])

    def avisos():
        return conn.execute("select motivo, fechas, dias_sin_leer from edictos_avisos order by id").fetchall()

    tanda_edictos.correr(conn, hoy, leer)
    assert avisos() == [("rastreo", [dia(5)], [dia(4), dia(3), dia(2)])]
    hecho = conn.execute("select rastreo_hecho_at from edictos_seguimientos").fetchone()[0]

    # Se bajan dos de los tres: uno repite el edicto ya avisado y el otro no tenía publicación. Hay además una nueva.
    conn.execute("update edictos_dias set estado = 'leida', numero = 102, bytes = 10 where fecha = %s", (dia(4),))
    conn.execute("update edictos_dias set estado = 'sin_publicacion' where fecha = %s", (dia(3),))
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes) values (%s, 'leida', 104, 10)", (hoy,))
    publicado[dia(4)], publicado[hoy] = [entrada(1)], [entrada(9)]
    leidas.clear()
    manana = hoy + timedelta(days=1)
    assert tanda_edictos.correr(conn, manana, leer, solo_rastreos=True)["avisos"] == 0 and leidas == [], \
        "releer es de la tanda de la noche"
    cuenta = tanda_edictos.correr(conn, manana, leer)
    assert leidas == [dia(4)], "solo el que le faltaba, nunca una publicación posterior"
    assert cuenta["avisos"] == 0 and cuenta["rastreos"] == 0 and len(avisos()) == 1

    # El último trae un edicto que no había salido: llega como resultado de la búsqueda.
    conn.execute("update edictos_dias set estado = 'leida', numero = 103, bytes = 10 where fecha = %s", (dia(2),))
    publicado[dia(2)] = [entrada(2)]
    leidas.clear()
    cuenta = tanda_edictos.correr(conn, manana, leer)
    assert leidas == [dia(2)] and cuenta["avisos"] == 1 and cuenta["rastreos"] == 0
    assert avisos()[1:] == [("rastreo", [dia(2)], [])]
    assert conn.execute("select rastreo_hecho_at, dias_por_releer from edictos_seguimientos").fetchone() == (hecho, [])

    leidas.clear()
    assert tanda_edictos.correr(conn, manana, leer)["avisos"] == 0 and leidas == []


def test_la_tanda_respeta_el_tope_de_rastreos_del_dia(base, monkeypatch):
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "MAX_RASTREOS_EDICTOS_DIA", 1)
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    for chat in ("1", "2"):
        uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                     " values (%s, 'telegram', %s, now())", (uid, chat))
        bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 101, 10)", (hoy,))
    _completar_ventana(conn, hoy, 10)
    cuenta = tanda_edictos.correr(conn, hoy, lambda f: [])
    assert cuenta["rastreos"] == 1 and cuenta["tope"] == 1
    assert conn.execute("select count(*) from edictos_seguimientos"
                        " where rastreo_hecho_at is null").fetchone()[0] == 1
    assert tanda_edictos.correr(conn, hoy, lambda f: [])["tope"] == 1, \
        "el tope es del día, no de la corrida"
    # Y AL QUE QUEDÓ AFUERA SE LE AVISA (B274, 25/09/2026). Acá se verifica el
    # CABLEADO —que la tanda lo llame— y no la función, que tiene el suyo: sin
    # esto, sacar la llamada dejaba el test de la función en verde y la persona
    # sin mensaje, que es exactamente el silencio que B271 midió.
    avisos = conn.execute("select motivo, cardinality(publicaciones)"
                          "  from edictos_avisos where motivo = 'tope'").fetchall()
    assert avisos == [("tope", 0)], "uno solo, y sin rango: no leyó ninguna"


def test_sin_limites_la_tanda_no_aplica_el_tope_del_dia(base, monkeypatch):
    """B234: en el banco, con `EDICTOS_SIN_LIMITES_PRUEBA`, el tope global no
    corre. Mismo caso que el de arriba, con la política apagada."""
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "MAX_RASTREOS_EDICTOS_DIA", 1)
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", False)
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    for chat in ("1", "2"):
        uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                     " values (%s, 'telegram', %s, now())", (uid, chat))
        bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 101, 10)", (hoy,))
    _completar_ventana(conn, hoy, 10)
    cuenta = tanda_edictos.correr(conn, hoy, lambda f: [])
    assert cuenta["rastreos"] == 2 and cuenta["tope"] == 0


def test_la_tanda_no_escribe_si_el_nombre_cambio_mientras_leia(base, monkeypatch):
    import tanda_edictos
    conn = base
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    hoy = date(2099, 1, 20)
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                 " values (%s, 'leida', 101, 10)", (hoy,))

    _completar_ventana(conn, hoy, 10)

    def leer(fecha):
        bot_repo.cambiar_nombre_edictos(conn, uid, "Otro Inventado", "Ana", False)
        return []
    tanda_edictos.correr(conn, hoy, leer)
    assert conn.execute("select count(*) from edictos_avisos").fetchone()[0] == 0
    assert conn.execute("select rastreo_hecho_at from edictos_seguimientos").fetchone()[0] is None


def test_la_migracion_de_las_paginas_es_idempotente_y_da_las_columnas_permitidas(base):
    """B128: la migración 008 deja `edictos_avisos` con las columnas de la lista
    permitida, ni una más, y el check exige una página por publicación."""
    import importlib.util
    from tests.test_edictos_paginas import COLUMNAS_PERMITIDAS
    spec = importlib.util.spec_from_file_location(
        "m008", "db/migraciones/008_paginas_de_la_coincidencia.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for _ in range(2):          # idempotente
        for sentencia in m.SENTENCIAS:
            base.execute(sentencia)
    columnas = {c for (c,) in base.execute(
        "select column_name from information_schema.columns"
        " where table_name = 'edictos_avisos'").fetchall()}
    assert columnas == set(COLUMNAS_PERMITIDAS)
    _alta(base)
    uid, destino = base.execute("select usuario_id, id from destinos").fetchone()
    fila = ("insert into edictos_avisos (usuario_id, destino_id, motivo, publicacion_desde,"
            " publicacion_hasta, publicaciones, fechas, paginas_desde, paginas_hasta,"
            " fecha_desde, fecha_hasta) values (%s, %s, 'nuevo', 7, 7, '{7}', %s, %s, %s,"
            " %s, %s)")
    hoy = date(2099, 1, 5)
    base.execute(fila, (uid, destino, [hoy], [3], [4], hoy, hoy))
    with pytest.raises(Exception):
        with base.transaction():
            base.execute(fila, (uid, destino, [hoy], [3, 4], [4, 5], hoy, hoy))


def test_la_migracion_del_ultimo_fallo_es_idempotente_y_copia_solo_los_que_fallaron(base):
    """B47: el relleno copia la hora a `ultimo_fallo_at` solo donde hay fallos
    pendientes, para que la espera del backoff siga igual."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("m009", "db/migraciones/009_ultimo_fallo.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    base.execute("insert into expedientes (iue, iue_original, ultimo_chequeo_at, fallos) values"
                 " ('999-99999/2099', '999-99999/2099', now() - interval '3 hours', 2),"
                 " ('02-88888/2088', '02-88888/2088', now() - interval '1 hour', 0)")
    for _ in range(2):
        for sentencia in m.SENTENCIAS:
            base.execute(sentencia)
    filas = dict(base.execute("select iue, ultimo_fallo_at = ultimo_chequeo_at"
                              " from expedientes").fetchall())
    assert filas == {"999-99999/2099": True, "02-88888/2088": None}


def test_un_dia_partido_en_dos_consultas_se_lee_en_el_orden_del_web_service(base):
    """B138: EL ORDEN LO DABA EL ID, o sea el orden en que insertamos.

    Sirve mientras todas las filas de un día entren en la misma consulta. Con
    la cadencia de producción un día puede recibir movimientos en dos, y la
    fila nueva entra con un id más alto: ordenada por id, cae última aunque el
    web service la liste en el medio. Acá la segunda consulta trae un
    movimiento que va PRIMERO en el día.
    """
    import dias
    from web import repositorio as web_repo
    from worker import reglas, repositorio as worker_repo

    conn = base
    sus = _alta(conn)
    exp_id = conn.execute("select expediente_id from suscripciones where id = %s",
                          (sus["id"],)).fetchone()[0]
    dia = "08/09/2026"
    # Primera consulta: dos movimientos. El WS lista lo más nuevo primero.
    primera = [{"fecha": dia, "tipo": "Decreto", "decreto": "9/2026"},
               {"fecha": dia, "tipo": "Despacho Del Juez"}]
    worker_repo.guardar_movimientos(conn, exp_id, reglas.filas_de(primera))
    # Segunda consulta, el mismo día: el movimiento nuevo cae EN EL MEDIO de
    # los dos que ya teníamos. Rompe las dos cosas a la vez: **corre la
    # posición del que estaba** —el decreto pasa de segundo a tercero— y **el
    # id lo pone último**, porque es el que se insertó al final.
    segunda = [primera[0], {"fecha": dia, "tipo": "Mesa De Giro"}, primera[1]]
    nuevos = worker_repo.guardar_movimientos(conn, exp_id, reglas.filas_de(segunda))

    assert [n["tipo"] for n in nuevos] == ["Mesa De Giro"], "solo el nuevo avisa"
    leidos = [m["tipo"] for m in web_repo.movimientos_para_ver(conn, exp_id)]
    assert leidos == ["Despacho Del Juez", "Mesa De Giro", "Decreto"], (
        "del más viejo al más nuevo, que es el orden del web service")
    assert [m[0] for m in conn.execute(
        "select posicion from movimientos where expediente_id = %s "
        "order by posicion", (exp_id,)).fetchall()] == [1, 2, 3], (
        "las posiciones se recalculan en cada consulta, no solo al insertar")
    # Y el id dice lo contrario, que es justo lo que este test protege.
    por_id = [m[0] for m in conn.execute(
        "select tipo from movimientos where expediente_id = %s order by id desc",
        (exp_id,)).fetchall()]
    assert por_id != leidos


def test_un_dia_de_tres_oficinas_se_ve_en_el_orden_de_paso_de_punta_a_punta(
        base, monkeypatch):
    """B233 (decisión del responsable, 10/10/2026): «dentro de un día, el orden
    es el de paso (primero → último), que es lo que «pasó de A a B» afirma».

    El web service lista lo más nuevo primero, así que lo que llega es
    [Despacho, Actuaria, Mesa] y el paso fue Mesa → Actuaria → Despacho. Cada
    tramo tenía su test por separado —la lectura de la base, el recorrido, la
    frase—; esto es la cadena entera, desde la respuesta del Poder Judicial
    hasta la página que abre la persona, con la base y la web de verdad. El caso
    es ASIMÉTRICO: el orden de inserción (el id) es el contrario del de paso, así
    que leer por id da el recorrido al revés.
    """
    from datetime import timedelta
    conn = base
    sus = _alta(conn)
    sede = "Jdo.Ldo. Ejemplo 2ºT"
    dia = "03/09/2026"
    en_el_orden_del_ws = ["Despacho Del Juez", "Oficina Actuaria", "Mesa De Giro"]
    _corrida(conn, monkeypatch, [
        {"fecha": dia, "tipo": tipo, "decreto": "", "sede": sede}
        for tipo in en_el_orden_del_ws])
    por_id = [m[0] for m in conn.execute(
        "select tipo from movimientos order by id").fetchall()]
    assert por_id == en_el_orden_del_ws, "el id es el orden de inserción, el del WS"

    token = bot_repo.token_de_vista(conn, sus["id"],
                                    datetime.now(politicas.TZ) + timedelta(days=30))
    html = _web_real(monkeypatch).get(f"/v/{token}").get_data(as_text=True)

    # El recorrido es un renglón por día (B1134), en el orden de paso, con las flechas solo para la vista.
    import re
    i = html.index('<li class="recorrido">')
    recorrido = html[i:html.index("</li>", i)]
    visible = " ".join(re.sub(r'<span class="solo-lector">.*?</span>|<[^>]+>', "", recorrido).split())
    assert visible.endswith("Mesa de giro → Oficina actuaria → Despacho del juez"), "paso: primero → último"
    # «Está en» es la ÚLTIMA oficina del día, no la primera de la lista del WS ni
    # la más vieja.
    ficha = re.search(r'<li class="ficha__estado">(.*?)</li>', html, re.S).group(1)
    assert "Despacho del juez" in ficha
    assert "Mesa de giro" not in ficha and "Oficina actuaria" not in ficha


def test_la_misma_oficina_dos_veces_en_un_dia_se_guarda_dos_veces(base):
    """B138: la segunda pasada se perdía contra el unique (fecha, tipo, decreto,
    sede), y con ella el recorrido del día quedaba incompleto.

    Y LA PRIMERA CONSERVA SU HASH DE SIEMPRE: la ocurrencia entra solo desde la
    segunda, así que nada de lo guardado cambió de identidad y no hubo
    migración de hashes.
    """
    from worker import reglas, repositorio as worker_repo

    conn = base
    sus = _alta(conn)
    exp_id = conn.execute("select expediente_id from suscripciones where id = %s",
                          (sus["id"],)).fetchone()[0]
    # En el orden del web service, de lo más nuevo a lo más viejo. Las dos
    # pasadas por Mesa De Giro van juntas y el decreto es el MÁS VIEJO del día:
    # así la lista leída al derecho y al revés no dice lo mismo, que es lo que
    # hace que este test pueda fallar.
    movs = [{"fecha": "09/09/2026", "tipo": "Mesa De Giro"},
            {"fecha": "09/09/2026", "tipo": "Mesa De Giro"},
            {"fecha": "09/09/2026", "tipo": "Decreto", "decreto": "10/2026"}]
    nuevos = worker_repo.guardar_movimientos(conn, exp_id, reglas.filas_de(movs))

    assert len(nuevos) == 3, "las tres filas entran"
    guardadas = conn.execute(
        "select tipo, posicion, ocurrencia, hash from movimientos "
        "where expediente_id = %s order by posicion", (exp_id,)).fetchall()
    assert [(f[0], f[1], f[2]) for f in guardadas] == [
        ("Decreto", 1, 1), ("Mesa De Giro", 2, 1), ("Mesa De Giro", 3, 2)]
    # LA PRIMERA MESA DE GIRO CONSERVA EL HASH DE SIEMPRE: la ocurrencia entra
    # solo desde la segunda, así que nada de lo guardado cambió de identidad.
    assert guardadas[1][3] == reglas.hash_de(date(2026, 9, 9), "Mesa De Giro",
                                             None, None)
    assert guardadas[2][3] != guardadas[1][3]
    # Y correr de nuevo no encola nada: sigue siendo idempotente.
    assert worker_repo.guardar_movimientos(conn, exp_id, reglas.filas_de(movs)) == []


def test_una_repeticion_de_un_dia_viejo_no_avisa(base):
    """B138: la guarda que impide avisar repeticiones viejas.

    Hasta el 19/09/2026 la segunda pasada por la misma oficina el mismo día no
    se guardaba nunca. Con la ocurrencia en el hash, la primera consulta con el
    código nuevo las ve como nuevas, y lo nuevo se encola: alguien recibiría un
    aviso de una Mesa De Giro de hace meses. Es el bug de los 44 por otra
    puerta, y por eso no alcanza con acordarse de correr el script antes de
    desplegar.

    LO QUE NO SILENCIA, y es la mitad que importa: una repetición del día MÁS
    NUEVO sí es que el expediente se volvió a mover, y avisa.
    """
    from worker import reglas, repositorio as worker_repo

    conn = base
    sus = _alta(conn)
    exp_id = conn.execute("select expediente_id from suscripciones where id = %s",
                          (sus["id"],)).fetchone()[0]
    # Lo que ya teníamos: un día viejo y uno nuevo, sin repeticiones.
    antes = [{"fecha": "10/09/2026", "tipo": "Oficios"},
             {"fecha": "03/09/2026", "tipo": "Mesa De Giro"}]
    worker_repo.guardar_movimientos(conn, exp_id, reglas.filas_de(antes))

    # La consulta siguiente trae las dos repeticiones que antes se perdían: una
    # del día viejo y otra del más nuevo.
    ahora = [{"fecha": "10/09/2026", "tipo": "Oficios"},
             {"fecha": "10/09/2026", "tipo": "Oficios"},
             {"fecha": "03/09/2026", "tipo": "Mesa De Giro"},
             {"fecha": "03/09/2026", "tipo": "Mesa De Giro"}]
    nuevos = worker_repo.guardar_movimientos(conn, exp_id, reglas.filas_de(ahora))

    assert [n["fecha"].isoformat() for n in nuevos] == ["2026-09-10"], (
        "la repetición del día más nuevo avisa; la del día viejo no")
    historicas = conn.execute(
        "select fecha, historico from movimientos where expediente_id = %s "
        "and ocurrencia > 1 order by fecha", (exp_id,)).fetchall()
    assert [(f[0].isoformat(), f[1]) for f in historicas] == [
        ("2026-09-03", True), ("2026-09-10", False)]


def _busqueda_al_pedirla(base, monkeypatch):
    """Ana pidió su búsqueda; Beto sigue hacia adelante. Nombres inventados (R5).

    `requests` REVIENTA SI SE LO LLAMA (B208): la búsqueda al pedirla corre cada
    minuto y no le puede pedir nada al Poder Judicial, así que el test no se
    apoya en leer el código para saberlo."""
    from datetime import timedelta
    import requests
    import edictos

    def explota(*a, **k):
        raise AssertionError("la búsqueda al pedirla no le pide nada al Poder Judicial")
    monkeypatch.setattr(requests.Session, "request", explota)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", explota)
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    conn = base
    hoy = date(2099, 1, 20)
    dia = lambda n: hoy - timedelta(days=n)

    def usuario(apellidos, nombres, chat, con_rastreo):
        uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                     " values (%s, 'telegram', %s, now())", (uid, chat))
        bot_repo.activar_edictos(conn, uid, apellidos, nombres, con_rastreo)
        return uid

    ana = usuario("Inventado Ejemplo", "Ana", "1", True)
    beto = usuario("Otro Distinto", "Beto", "2", False)
    for n, fecha in [(101, dia(5)), (102, dia(3))]:
        conn.execute("insert into edictos_dias (fecha, estado, numero, bytes)"
                     " values (%s, 'leida', %s, 10)", (fecha, n))
    _completar_ventana(conn, hoy, 10)
    entrada = lambda t: edictos.Entrada(t, 1, 1, False)
    publicado = {dia(5): [entrada("INVENTADO EJEMPLO, ANA. Edicto Nro. 1 - Aviso Nro. 1")],
                 dia(3): [entrada("OTRO DISTINTO, BETO. Edicto Nro. 2 - Aviso Nro. 2")]}
    return conn, hoy, ana, beto, publicado


def test_la_busqueda_al_pedirla_resuelve_solo_los_rastreos(base, monkeypatch):
    """Cada minuto, solo lo pedido: el seguimiento hacia adelante es de la tanda
    de la noche, y lo que se cuenta una vez por noche no se cuenta cada minuto."""
    import metricas as _m
    import tanda_edictos
    conn, hoy, ana, beto, publicado = _busqueda_al_pedirla(base, monkeypatch)
    leidas = []

    def leer(fecha):
        leidas.append(fecha)
        return publicado.get(fecha, [])

    cuenta = tanda_edictos.correr(conn, hoy, leer, solo_rastreos=True)
    assert cuenta["rastreos"] == 1 and cuenta["avisos"] == 1
    avisos = conn.execute("select usuario_id, motivo, publicaciones from edictos_avisos"
                          " order by id").fetchall()
    assert avisos == [(ana, "rastreo", [101])], "a Beto no se le mira hacia adelante"
    assert conn.execute("select ultima_publicacion_leida from edictos_seguimientos"
                        " where usuario_id = %s", (beto,)).fetchone()[0] is None
    del_dia = _m.del_dia(conn, hoy)
    assert del_dia.get(_m.EDICTOS_RASTREOS_HECHOS) == 1
    assert _m.EDICTOS_TANDAS_CORRIDAS not in del_dia, "la tanda de la noche es otra cosa"

    # Y EL MINUTO SIGUIENTE, SIN NADA PEDIDO, NO LEE NI CUENTA NADA.
    leidas.clear()
    assert tanda_edictos.correr(conn, hoy, leer, solo_rastreos=True)["rastreos"] == 0
    assert leidas == [] and _m.del_dia(conn, hoy) == del_dia


def test_B1289_una_publicacion_que_no_se_extrae_queda_sin_leer_y_la_tanda_corre(
        base, tmp_path, monkeypatch):
    """B1289 (b1277 P1). Una publicación que baja bien y cuya extracción falla (el
    hijo con techo de memoria o de tiempo, que `se_puede_abrir` no ve) quedaba
    `leida` con el PDF solo. La bajada no la reintentaba y la tanda de la noche
    reventaba con `FileNotFoundError` PARA TODOS LOS NOMBRES SEGUIDOS, todas las
    noches: ningún aviso por nombre salía. Ahora es un día sin leer: se reintenta,
    y la tanda lee el resto con el archivo de verdad."""
    from datetime import timedelta
    import archivo_edictos as ae
    import edictos
    import tanda_edictos
    conn, hoy, ana, _beto, _ = _busqueda_al_pedirla(base, monkeypatch)
    dia = lambda n: hoy - timedelta(days=n)
    conn.execute("update edictos_dias set estado = 'no_leida', numero = null, intentos = 0"
                 " where fecha = %s", (dia(4),))

    def no_se_extrae(datos):
        raise MemoryError("el techo del hijo")
    monkeypatch.setattr(edictos, "paginas_de_pdf", no_se_extrae)
    cliente = _ClienteEdictos({dia(4): ("leida", 102, _pdf_edictos())})
    assert ae.bajar_dia(conn, cliente, tmp_path, dia(4), hoy) == ae.NO_LEIDA
    assert conn.execute("select estado, numero, intentos from edictos_dias where fecha = %s",
                        (dia(4),)).fetchone() == ("no_leida", None, 1)
    assert list(tmp_path.iterdir()) == []

    # La corrida siguiente la vuelve a pedir: está en los reintentos.
    cliente = _ClienteEdictos({})
    ae.bajar(conn, cliente, tmp_path, hoy)
    assert dia(4) in cliente.pedidas

    # Y la tanda de la noche corre con el archivo real, sin `FileNotFoundError`, y
    # a Ana no se le da el rastreo por hecho con un día sin leer.
    cuenta = tanda_edictos.correr(conn, hoy, tanda_edictos.leer_del_archivo(str(tmp_path)))
    assert cuenta["rastreos"] == 0
    assert conn.execute("select rastreo_hecho_at from edictos_seguimientos"
                        " where usuario_id = %s", (ana,)).fetchone()[0] is None


def test_la_busqueda_al_pedirla_que_no_lee_nada_cuenta_una_falla_y_no_se_gasta(
        base, monkeypatch):
    import metricas as _m
    import tanda_edictos
    conn, hoy, ana, _beto, _ = _busqueda_al_pedirla(base, monkeypatch)
    cuenta = tanda_edictos.correr(conn, hoy, lambda fecha: None, solo_rastreos=True)
    assert cuenta["fallidos"] == 1 and cuenta["rastreos"] == 0
    assert _m.del_dia(conn, hoy).get(_m.EDICTOS_RASTREOS_FALLIDOS) == 1
    assert _m.EDICTOS_RASTREOS_HECHOS not in _m.del_dia(conn, hoy) or \
        _m.del_dia(conn, hoy)[_m.EDICTOS_RASTREOS_HECHOS] == 0
    assert conn.execute("select rastreo_hecho_at from edictos_seguimientos"
                        " where usuario_id = %s", (ana,)).fetchone()[0] is None
    assert conn.execute("select count(*) from edictos_avisos").fetchone()[0] == 0


def test_un_derivado_ILEGIBLE_no_le_dice_a_nadie_que_no_encontramos_nada(
        base, monkeypatch):
    """B297, SEGUNDA MITAD (02/10/2026, decisión del responsable).

    **EL CAMINO ENTERO, Y ES EL QUE ESTUVO ROTO EN PRODUCCIÓN DURANTE DÍAS.**
    Con el `.pre` partido por los `\r`, `leer_del_archivo` devolvía lo que
    alcanzó a leer, así que el día contaba como leído, el rastreo se daba por
    hecho y a la persona le salía **«no encontramos el nombre que buscabas en
    ningún edicto»** sobre un archivo que no se leyó. En edictos un falso
    negativo puede ser un plazo corriendo (sección 5).

    LO QUE ESTE TEST SOSTIENE, en las cuatro puntas que importan: el rastreo
    **no** queda hecho, **no** se escribe ningún aviso, la falla **se cuenta**
    —y ése es el camino hasta el resumen, que es lo que faltaba— y la búsqueda
    al pedirla devuelve 1, o sea que la cuenta de fallas del día sube y pasado
    el tope deja de intentar.
    """
    import metricas as _m
    import tanda_edictos
    conn, hoy, ana, _beto, _ = _busqueda_al_pedirla(base, monkeypatch)
    ahora = datetime(2099, 1, 20, 10, 0, tzinfo=politicas.TZ)

    def ilegible(carpeta):
        def leer(fecha):
            raise tanda_edictos.ArchivoIlegible(f"el precomputado del {fecha}")
            yield   # pragma: no cover  (generador, como el real)
        return leer
    monkeypatch.setattr(tanda_edictos, "leer_del_archivo", ilegible)

    assert tanda_edictos.buscar_pedidas(DSN, ahora) == 1
    del_dia = _m.del_dia(conn, hoy)
    assert del_dia.get(_m.EDICTOS_LECTURA_FALLIDA) == 1, (
        "un derivado ilegible no llegó a ninguna métrica: el error se logueaba "
        "en cada búsqueda y ningún instrumento lo levantaba, que es lo que "
        "tapó B297 durante días")
    assert del_dia.get(_m.EDICTOS_RASTREOS_FALLIDOS) == 1
    assert not del_dia.get(_m.EDICTOS_RASTREOS_HECHOS)
    assert conn.execute("select rastreo_hecho_at from edictos_seguimientos"
                        " where usuario_id = %s", (ana,)).fetchone()[0] is None, (
        "el rastreo quedó marcado como hecho sobre un archivo que no se pudo leer")
    assert conn.execute("select count(*) from edictos_avisos").fetchone()[0] == 0, (
        "salió un aviso: a la persona se le dice «no pudimos buscar», nunca "
        "«no encontramos»")


def test_la_busqueda_al_pedirla_deja_de_intentar_pasado_el_tope_de_fallas(
        base, monkeypatch):
    """Una falla que se repite no se reintenta 1.440 veces por día (B208)."""
    from datetime import timedelta
    import metricas as _m
    import tanda_edictos
    conn, hoy, ana, _beto, publicado = _busqueda_al_pedirla(base, monkeypatch)
    ahora = datetime(2099, 1, 20, 10, 0, tzinfo=politicas.TZ)   # en horario judicial

    def rompe(*a, **k):
        raise RuntimeError("una falla que no se esperaba")
    monkeypatch.setattr(tanda_edictos, "leer_del_archivo", lambda carpeta: rompe)
    for _ in range(politicas.MAX_FALLAS_RASTREOS_DIA):
        assert tanda_edictos.buscar_pedidas(DSN, ahora) == 1
    assert _m.del_dia(conn, hoy)[_m.EDICTOS_RASTREOS_FALLIDOS] == politicas.MAX_FALLAS_RASTREOS_DIA

    llamadas = []
    monkeypatch.setattr(tanda_edictos, "leer_del_archivo",
                        lambda carpeta: lambda f: llamadas.append(f) or publicado.get(f, []))
    assert tanda_edictos.buscar_pedidas(DSN, ahora) == 0
    assert llamadas == [], "pasado el tope no se intenta más en el día"
    assert _m.del_dia(conn, hoy)[_m.EDICTOS_RASTREOS_FALLIDOS] == politicas.MAX_FALLAS_RASTREOS_DIA

    # AL DÍA SIGUIENTE VUELVE A INTENTAR, y el rastreo sale.
    assert tanda_edictos.buscar_pedidas(DSN, ahora + timedelta(days=1)) == 0
    assert conn.execute("select rastreo_hecho_at is not null from edictos_seguimientos"
                        " where usuario_id = %s", (ana,)).fetchone()[0]


# --- borrar todo desde el correo (B148) ---------------------------------------

def _web_real(monkeypatch):
    """La web con la base de verdad. El transporte de correo es uno falso y queda
    en `cliente.transporte`: desde B257 la web despacha en el acto, así que es ahí
    donde se ven los correos que salen de un pedido de la persona."""
    from web import app as mod_app
    transp = transporte.TransporteFalso()
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=transp,
                            remitente="avisos@ej.uy", base_url="https://ej.uy")
    app.config["TESTING"] = True
    cliente = app.test_client()
    cliente.transporte = transp
    return cliente


def _borrar_hasta_el_correo(conn, monkeypatch):
    """Alta por correo, y el pedido de borrar todo desde la página de la baja,
    hasta el correo que confirma. Devuelve (cliente, usuario, baja, enlace)."""
    import re
    import textos
    sus = _alta(conn)
    usuario = conn.execute("select usuario_id from suscripciones where id = %s",
                           (sus["id"],)).fetchone()[0]
    baja = sender_repo.token_de_baja(conn, sus["id"])
    cliente = _web_real(monkeypatch)
    r = cliente.post(f"/b/{baja}/borrar")
    assert textos.BORRAR_PEDIDO_TITULO in r.get_data(as_text=True)
    # B257: el correo ya salió, en el acto, y no espera al sender.
    assert conn.execute("select estado from envios where motivo = 'borrar'"
                        ).fetchone()[0] == "enviado"
    assert sender_repo.reclamar(conn) == [], "no queda nada para el sender"
    cuerpo = cliente.transporte.enviados[0].get_content()
    enlace = re.search(r"https://ej\.uy(/borrar/[\w-]+)", cuerpo).group(1)
    return cliente, usuario, baja, enlace


def test_borrar_todo_desde_el_correo_de_punta_a_punta(base, monkeypatch):
    """B148, opción (B) del responsable: el botón de la baja NO borra, manda un
    correo; el enlace del correo muestra qué se borra y NO borra al abrirlo; el
    POST de ese enlace borra todo con la misma función que /borrar_todo."""
    import textos
    conn = base
    cliente, usuario, baja, enlace = _borrar_hasta_el_correo(conn, monkeypatch)
    # EL ENLACE VENCE, al revés que la baja: es lo único irreversible.
    horas = conn.execute("select extract(epoch from vence_at - now()) / 3600"
                         " from tokens where tipo = 'borrar'").fetchone()[0]
    assert politicas.HORAS_ENLACE_BORRAR - 1 < horas <= politicas.HORAS_ENLACE_BORRAR
    existe = lambda: conn.execute("select count(*) from usuarios where id = %s",
                                  (usuario,)).fetchone()[0] == 1

    # El GET del enlace, que es lo que hace un escáner de correo, no borra nada.
    r = cliente.get(enlace)
    assert r.status_code == 200 and textos.BORRAR_TITULO in r.get_data(as_text=True)
    assert existe(), "abrir el enlace no puede borrar"

    r = cliente.post(enlace)
    assert textos.BORRAR_HECHO_TITULO in r.get_data(as_text=True)
    assert not existe(), "confirmar borra el usuario"
    assert conn.execute("select count(*) from destinos").fetchone()[0] == 0
    # Y el enlace ya no existe: se fue con la cascada, que es cierto.
    assert cliente.get(enlace).status_code == 404


# --- los envíos que pide la persona salen en el acto (B257) -------------------

def _envio_pendiente(conn, suscripcion_id, destino_id, motivo="renovacion"):
    return conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
        " values (%s, %s, %s, %s) returning id",
        (suscripcion_id, destino_id, HOY, motivo)).fetchone()[0]


def _estado_del_envio(conn, envio_id):
    return conn.execute("select estado from envios where id = %s",
                        (envio_id,)).fetchone()[0]


def test_el_enlace_nuevo_sale_en_el_acto_y_no_espera_al_sender(base, monkeypatch):
    """B257 (10/10/2026, decisión del responsable): «los tres tramos que
    responden a una acción de la persona se envían en el acto». Con el sender
    cada 15 minutos, quien tocaba «mandame un correo nuevo» esperaba 7,5 de media
    y hasta 15. Acá, con la base y la web de verdad: la fila queda `enviado`, el
    correo salió, y al sender no le queda nada."""
    import metricas
    import textos
    conn = base
    sus = _alta(conn)
    destino = conn.execute("select id from destinos").fetchone()[0]
    aviso = conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo, estado)"
        " values (%s, %s, %s, 'movimiento', 'enviado') returning id",
        (sus["id"], destino, HOY)).fetchone()[0]
    token = sender_repo.crear_token(conn, sus["id"], "vista",
                                    datetime.now(politicas.TZ) + timedelta(days=30), aviso)
    cliente = _web_real(monkeypatch)
    r = cliente.post(f"/v/{token}/renovar")
    assert textos.RENOVACION_PEDIDA_TITULO in r.get_data(as_text=True)
    assert conn.execute("select estado from envios where motivo = 'renovacion'"
                        ).fetchone()[0] == "enviado"
    assert len(cliente.transporte.enviados) == 1
    assert sender_repo.reclamar(conn) == [], "no queda nada para el sender"
    assert metricas.del_dia(conn, HOY)[metricas.ENVIOS_EN_EL_ACTO] == 1


def test_el_despacho_en_el_acto_deja_en_la_cola_lo_que_no_puede_mandar(base):
    """El filtro por canal es lo que evita quemar la fila: la web arma el
    transporte de correo y nada más, y un envío de Telegram reclamado ahí se
    marcaría fallido por «sin transporte» en vez de esperar al sender, que sí lo
    tiene. Lo mismo con un correo sin configurar, que falla siempre y permanente."""
    import metricas
    conn = base
    sus = _alta(conn)
    usuario = conn.execute("select usuario_id from suscripciones where id = %s",
                           (sus["id"],)).fetchone()[0]
    correo = conn.execute("select id from destinos where tipo = 'email'").fetchone()[0]
    telegram = conn.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at)"
        " values (%s, 'telegram', 'chat-inventado', now()) returning id",
        (usuario,)).fetchone()[0]
    de_telegram = _envio_pendiente(conn, sus["id"], telegram)
    de_correo = _envio_pendiente(conn, sus["id"], correo)
    transp = transporte.TransporteFalso()

    assert sender_envio.despachar_ahora(
        conn, de_telegram, {"email": transp}, "https://ej.uy", "avisos@ej.uy") is None
    assert _estado_del_envio(conn, de_telegram) == "pendiente", "no se quemó"
    sin_configurar = transporte.TransporteSinConfigurar("sin credenciales")
    assert sender_envio.despachar_ahora(
        conn, de_correo, {"email": sin_configurar}, "https://ej.uy", "avisos@ej.uy") is None
    assert _estado_del_envio(conn, de_correo) == "pendiente", "tampoco este"
    assert transp.enviados == []
    assert metricas.del_dia(conn, HOY)[metricas.ENVIOS_EN_EL_ACTO_A_LA_COLA] == 2
    assert metricas.ENVIOS_EN_EL_ACTO not in metricas.del_dia(conn, HOY)


def test_un_fallo_blando_en_el_acto_vuelve_a_la_cola_por_el_camino_de_siempre(base):
    import metricas
    conn = base
    sus = _alta(conn)
    correo = conn.execute("select id from destinos where tipo = 'email'").fetchone()[0]
    envio = _envio_pendiente(conn, sus["id"], correo)
    cae = transporte.TransporteFalso(
        falla_con=transporte.Resultado(ok=False, error="casilla llena"))
    assert sender_envio.despachar_ahora(
        conn, envio, {"email": cae}, "https://ej.uy", "avisos@ej.uy") == "reintentar"
    assert _estado_del_envio(conn, envio) == "reintentar"
    assert conn.execute("select proximo_intento_at is not null from envios where id = %s",
                        (envio,)).fetchone()[0], "vuelve con su espera, como siempre"
    assert metricas.del_dia(conn, HOY)[metricas.ENVIOS_EN_EL_ACTO_A_LA_COLA] == 1


def test_despachar_dos_veces_el_mismo_envio_manda_una_sola(base):
    """El segundo intento encuentra la fila ya tomada: no hay correo duplicado."""
    import metricas
    conn = base
    sus = _alta(conn)
    correo = conn.execute("select id from destinos where tipo = 'email'").fetchone()[0]
    envio = _envio_pendiente(conn, sus["id"], correo)
    transp = transporte.TransporteFalso()
    args = (conn, envio, {"email": transp}, "https://ej.uy", "avisos@ej.uy")
    assert sender_envio.despachar_ahora(*args) == "enviado"
    assert sender_envio.despachar_ahora(*args) is None
    assert len(transp.enviados) == 1
    assert _estado_del_envio(conn, envio) == "enviado"


def test_el_clic_de_baja_del_cliente_de_correo_no_borra_todo(base, monkeypatch):
    """El POST de /b/<token> es el que manda `List-Unsubscribe-Post` con un
    clic desde el cliente de correo. Da de baja y nada más: lo irreversible
    tiene su ruta propia y su confirmación (B148)."""
    import textos
    conn = base
    sus = _alta(conn)
    baja = sender_repo.token_de_baja(conn, sus["id"])
    cliente = _web_real(monkeypatch)
    r = cliente.get(f"/b/{baja}")
    assert textos.BORRAR_OFERTA_TITULO in r.get_data(as_text=True)
    cliente.post(f"/b/{baja}")
    assert conn.execute("select count(*) from usuarios").fetchone()[0] == 1
    assert conn.execute("select count(*) from envios where motivo = 'borrar'"
                        ).fetchone()[0] == 0


def test_el_enlace_para_borrar_vence_y_no_borra_nada(base, monkeypatch):
    import textos
    conn = base
    cliente, usuario, _baja, enlace = _borrar_hasta_el_correo(conn, monkeypatch)
    conn.execute("update tokens set vence_at = now() - interval '1 minute'"
                 " where tipo = 'borrar'")
    for pedido in (cliente.get, cliente.post):
        r = pedido(enlace)
        assert r.status_code == 410
        assert textos.BORRAR_VENCIDO_TITULO in r.get_data(as_text=True)
    assert conn.execute("select count(*) from usuarios where id = %s",
                        (usuario,)).fetchone()[0] == 1


def test_el_pedido_de_borrar_tiene_tope_por_dia_y_no_gasta_el_aviso(base, monkeypatch):
    """El tope es por persona: frena llenarle la casilla a la propia persona.
    Y el correo que confirma queda fuera del tope de uno por día, como la
    renovación: el aviso del mismo día sale igual."""
    import textos
    conn = base
    sus = _alta(conn)
    baja = sender_repo.token_de_baja(conn, sus["id"])
    cliente = _web_real(monkeypatch)
    for _ in range(politicas.MAX_PEDIDOS_BORRAR_DIA):
        assert cliente.post(f"/b/{baja}/borrar").status_code == 200
    r = cliente.post(f"/b/{baja}/borrar")
    assert r.status_code == 429 and textos.BORRAR_TOPE_TITULO in r.get_data(as_text=True)
    hoy = conn.execute("select fecha_lote from envios limit 1").fetchone()[0]
    destino = conn.execute("select id from destinos").fetchone()[0]
    assert worker_repo.encolar_envio(conn, sus["id"], destino, hoy), \
        "el aviso del día no choca con los pedidos de borrar"


def test_sin_correo_que_funcione_no_se_pide_nada(base, monkeypatch):
    import textos
    conn = base
    sus = _alta(conn)
    conn.execute("update destinos set bloqueado_at = now()")
    baja = sender_repo.token_de_baja(conn, sus["id"])
    r = _web_real(monkeypatch).post(f"/b/{baja}/borrar")
    assert textos.BORRAR_SIN_CORREO_TITULO in r.get_data(as_text=True)
    assert conn.execute("select count(*) from envios").fetchone()[0] == 0


def test_la_migracion_de_borrar_es_idempotente_y_queda_aplicada(base):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "m014", "db/migraciones/014_borrar_desde_el_correo.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for _ in range(2):
        for sentencia in m.SENTENCIAS:
            base.execute(sentencia)
    assert base.execute(m.APLICADA).fetchone()[0] is True


def test_la_busqueda_descartada_no_cuenta_como_hecha(base, monkeypatch):
    """B227: si el nombre cambia mientras se lee, el guardado no escribe nada y
    la búsqueda queda pendiente para la corrida siguiente. Esa corrida
    descartada NO cuenta como búsqueda hecha: si contara, el tope del día
    contaría una de más."""
    import metricas as _m
    import tanda_edictos
    conn, hoy, ana, _beto, publicado = _busqueda_al_pedirla(base, monkeypatch)

    def leer(fecha):
        conn.execute("update edictos_seguimientos set apellidos = 'Cambiado Ejemplo'"
                     " where usuario_id = %s", (ana,))
        return publicado.get(fecha, [])

    cuenta = tanda_edictos.correr(conn, hoy, leer, solo_rastreos=True)
    assert cuenta["rastreos"] == 0 and cuenta["avisos"] == 0
    assert _m.del_dia(conn, hoy).get(_m.EDICTOS_RASTREOS_HECHOS, 0) == 0
    assert conn.execute("select rastreo_hecho_at from edictos_seguimientos"
                        " where usuario_id = %s", (ana,)).fetchone()[0] is None
    # Y la corrida siguiente la hace, con el nombre que quedó.
    cuenta = tanda_edictos.correr(conn, hoy, lambda f: publicado.get(f, []), solo_rastreos=True)
    assert cuenta["rastreos"] == 1
    assert _m.del_dia(conn, hoy).get(_m.EDICTOS_RASTREOS_HECHOS) == 1


def test_la_fuente_de_edictos_por_iue_sale_de_los_expedientes_que_sigue(base):
    """B269 ETAPA 2: de dónde salen las IUE que se miran.

    LA FUENTE ES `suscripciones` Y NO UNA TABLA PROPIA (decisión del
    responsable del 27/09/2026, que es la del 26/09: el seguimiento llega por
    defecto al dar de alta un expediente y se apaga por expediente). El
    interruptor es `suscripciones.edictos_avisar`, de la migración 019.

    CONTRA POSTGRES Y NO CON UN DOBLE: lo que se prueba es una consulta, y una
    consulta con un doble prueba el doble (14.3).
    """
    import tanda_edictos as tanda
    sus_id = _alta(base)["id"]
    assert sus_id

    # por defecto el aviso está prendido, que es la decisión del 26/09
    filas = tanda.iues_a_mirar(base)
    assert [f["suscripcion_id"] for f in filas] == [sus_id]
    assert filas[0]["iue"] == IUE, "la IUE sale de `expedientes`, no de una tabla nueva"
    assert filas[0]["alias"]

    # y se apaga POR EXPEDIENTE
    base.execute("update suscripciones set edictos_avisar = false where id = %s",
                 (sus_id,))
    assert tanda.iues_a_mirar(base) == []

    # prendido de vuelta, pero la suscripción dada de baja: tampoco
    base.execute("update suscripciones set edictos_avisar = true, activa = false"
                 " where id = %s", (sus_id,))
    assert tanda.iues_a_mirar(base) == [], (
        "una suscripción de baja no puede seguir mirando edictos: el "
        "interruptor vive y muere con ella")


def test_la_fuente_y_el_cruce_se_enchufan_sin_tocar_el_precomputado(base, tmp_path):
    """Las dos etapas juntas, que es lo único que no se puede probar por
    separado: las IUE que da la fuente son las que el cruce sabe buscar.

    Y SE VERIFICA LA PROPIEDAD DE R8 EN EL CAMINO COMPLETO: con la IUE del
    expediente que nadie publicó, el precomputado no se lee —el archivo tiene
    un `.pre` que revienta si alguien lo abre—.
    """
    import archivo_edictos as archivo
    import edictos as mod_edictos
    import tanda_edictos as tanda
    _alta(base)
    iues = [f["iue"] for f in tanda.iues_a_mirar(base)]
    assert iues

    # UNA PUBLICACIÓN DE OTRO EXPEDIENTE. La IUE del alta de este archivo es
    # `999-99999/2099`, así que la del edicto tiene que ser otra: con la misma
    # el cruce coincide y el caso que se quería probar no se prueba. La primera
    # versión de este test las puso iguales y lo delató el `ValueError` del
    # precomputado de juguete, que es justo lo que no tenía que leerse.
    fecha = date(2099, 1, 12)
    paginas = [(0, "Cítase a OTRO INVENTADO, LUIS. I.U.E. 2-88888/2088. "
                   "Edicto Nro. 5 - Aviso Nro. 7\n")]
    entradas = list(mod_edictos.entradas_de_paginas(paginas))
    archivo.ruta_indice_iue(tmp_path, fecha).write_text(
        mod_edictos.guardar_indice_iue(entradas), encoding="utf-8")
    archivo.ruta_precomputado(tmp_path, fecha).write_text(
        "no es un precomputado: si esto se lee, el test se pone rojo\n",
        encoding="utf-8")

    assert tanda.cruzar_iues_del_archivo(tmp_path, fecha, iues) == {}, (
        "la IUE del expediente seguido no está en esta publicación, así que no "
        "hay nada que traer y el precomputado no se toca")

    # Y LA OTRA MITAD, con la IUE del expediente seguido en el edicto y un
    # precomputado de verdad: la entrada vuelve, o sea que las dos etapas se
    # enchufan de punta a punta.
    otra = date(2099, 1, 13)
    suyas = [(0, "Cítase a INVENTADO EJEMPLO, ANA. I.U.E. 999-99999/2099. "
                 "Edicto Nro. 8 - Aviso Nro. 9\n")]
    es = list(mod_edictos.entradas_de_paginas(suyas))
    archivo.ruta_indice_iue(tmp_path, otra).write_text(
        mod_edictos.guardar_indice_iue(es), encoding="utf-8")
    archivo.ruta_precomputado(tmp_path, otra).write_text(
        mod_edictos.guardar_precomputado(es), encoding="utf-8")
    hallado = tanda.cruzar_iues_del_archivo(tmp_path, otra, iues)
    assert list(hallado) == iues
    assert [e.edicto for e in hallado[iues[0]]] == [8]


def _archivo_de_un_anio(conn, carpeta, hoy):
    """Los doce meses cubiertos, con UNA publicación leída de otro expediente.

    Hace falta porque la búsqueda hacia atrás por IUE espera la ventana del
    ARCHIVO completa, igual que la de nombre espera la suya: una búsqueda sobre
    un archivo a medio llenar cubre menos de lo que dice, y su aviso queda como
    la marca de que ya se hizo.

    Y CON UNA PUBLICACIÓN LEÍDA Y NO CON NINGUNA, porque un año sin ninguna no
    es un caso real y además no es el que se quiere probar: lo que se prueba es
    que la búsqueda termina en un aviso cuando NO encuentra, no cuando no hubo
    nada que leer. Ese otro caso tiene su propio camino y su propia cuenta.
    """
    import politicas as _p
    conn.execute(
        "insert into edictos_dias (fecha, estado)"
        " select d::date, 'sin_publicacion' from generate_series(%s::date, %s::date,"
        " interval '1 day') d",
        (hoy - timedelta(days=_p.DIAS_ARCHIVO_EDICTOS), hoy))
    ajena = hoy - timedelta(days=30)
    _publicacion_con(carpeta, ajena,
                     "Citase a OTRO INVENTADO, LUIS. I.U.E. 2-88888/2088. "
                     "Edicto Nro. 5 - Aviso Nro. 400\n")
    # `bytes` NO ES OPCIONAL CON 'leida': el esquema exige que los dos vayan
    # juntos, que es la forma de 14.6 —lo que no se puede usar no está—.
    conn.execute("update edictos_dias set estado = 'leida', numero = 400,"
                 " bytes = 1 where fecha = %s", (ajena,))


def _publicacion_con(carpeta, fecha, texto):
    """Una publicación de juguete en el archivo, con su índice y su precomputado."""
    import archivo_edictos as archivo
    import edictos as mod_edictos
    es = list(mod_edictos.entradas_de_paginas([(0, texto)]))
    archivo.ruta_indice_iue(carpeta, fecha).write_text(
        mod_edictos.guardar_indice_iue(es), encoding="utf-8")
    archivo.ruta_precomputado(carpeta, fecha).write_text(
        mod_edictos.guardar_precomputado(es), encoding="utf-8")
    return es


def _alta_con_telegram(conn):
    """Un alta con un destino de Telegram verificado, que es lo que la tanda
    necesita para tener a quién avisarle."""
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    conn.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at)"
        " values (%s, 'telegram', %s, now())", (usuario_id, f"chat{usuario_id}"))
    return usuario_id, bot_repo.alta(conn, usuario_id, IUE, IUE, None, "si")


def test_la_busqueda_hacia_atras_por_iue_deja_un_aviso_aunque_no_encuentre(base, tmp_path):
    """B269 ETAPA 4: la búsqueda hacia atrás sobre el archivo de doce meses.

    EL AVISO SALE IGUAL SIN COINCIDENCIAS (R8): sin él, el silencio se lee como
    «no hay edictos de tu expediente», que es lo que la sección 5 dice que no
    podemos afirmar. Y ES LA MARCA de que la búsqueda ya se hizo, así que la
    corrida siguiente no la repite.
    """
    import tanda_edictos as tanda
    hoy = date(2099, 6, 1)
    usuario_id, sus = _alta_con_telegram(base)
    _archivo_de_un_anio(base, tmp_path, hoy)

    cuenta = tanda.correr_iues(base, hoy, tmp_path)
    assert cuenta["rastreos"] == 1 and cuenta["avisos"] == 1
    filas = base.execute(
        "select motivo, suscripcion_id, publicaciones, publicacion_desde,"
        " publicacion_hasta from edictos_avisos where usuario_id = %s",
        (usuario_id,)).fetchall()
    assert filas == [("rastreo", sus["id"], [], 400, 400)], (
        "un aviso, de ese expediente, sin coincidencias, con lo que se leyó")

    # Y LA SEGUNDA CORRIDA NO LA REPITE: el aviso es la marca.
    assert tanda.correr_iues(base, hoy, tmp_path)["rastreos"] == 0
    assert base.execute("select count(*) from edictos_avisos where usuario_id = %s",
                        (usuario_id,)).fetchone()[0] == 1


def test_un_edicto_del_expediente_que_sigue_se_avisa_UNA_vez(base, tmp_path):
    """Lo que evita avisar diez veces el mismo edicto, que se publica diez días
    hábiles (artículo 89): la aparición del día siguiente se SUMA a su aviso y
    no manda ningún mensaje nuevo (B315).

    **ESTE TEST AFIRMABA LO CONTRARIO DE SU NOMBRE HASTA EL 06/10/2026**, y es
    el caso de 14.3 completo: se llamaba `..._se_avisa_UNA_vez` y su aserción
    era `avisos == 2` sobre el MISMO edicto en dos publicaciones. La mutación
    pasaba igual, porque ejercía la propiedad débil —que la misma publicación no
    se mire dos veces—, y de ahí salió la línea de CLAUDE.md que daba la fuerte
    por implementada. El nombre decía la decisión; la aserción, el bug.

    LAS TRES COSAS QUE SE EJERCEN, y las tres son el efecto y no la forma:

    1. **un mensaje**, no dos: las dos publicaciones del mismo edicto dan un
       solo aviso;
    2. **las dos apariciones quedan guardadas**, que es lo que hace crecer
       «salió en N publicaciones» en la historia del expediente;
    3. **y la corrida siguiente no suma de nuevo**: sin la idempotencia por
       número de publicación, cada noche duplicaría las posiciones.
    """
    import archivo_edictos as archivo
    import tanda_edictos as tanda
    hoy = date(2099, 6, 1)
    usuario_id, sus = _alta_con_telegram(base)
    _archivo_de_un_anio(base, tmp_path, hoy)

    # La búsqueda hacia atrás primero, sobre un archivo sin publicaciones.
    tanda.correr_iues(base, hoy, tmp_path)

    # Y AHORA UNA PUBLICACIÓN CON SU EDICTO, dos días seguidos, que es como el
    # Poder Judicial publica el mismo edicto: mismo número de edicto y misma
    # IUE, o sea la MISMA HUELLA, y otro número de aviso.
    for fecha, numero in ((date(2099, 5, 20), 500), (date(2099, 5, 21), 501)):
        _publicacion_con(tmp_path, fecha,
                         f"Citase a INVENTADO EJEMPLO, ANA. I.U.E. {IUE}. "
                         f"Edicto Nro. 8 - Aviso Nro. {numero}\n")
        base.execute("update edictos_dias set estado = 'leida', numero = %s,"
                     " bytes = 1 where fecha = %s", (numero, fecha))
    assert archivo.ruta_indice_iue(tmp_path, date(2099, 5, 20)).exists()

    cuenta = tanda.correr_iues(base, hoy, tmp_path)
    assert cuenta["avisos"] == 1, (
        f"un edicto es un mensaje, no uno por publicación: {cuenta}")
    assert cuenta["apariciones"] == 1, (
        f"la segunda aparición tiene que quedar guardada: {cuenta}")
    # Y LA CORRIDA SIGUIENTE NO VUELVE A AVISAR NI A SUMAR NINGUNA.
    otra = tanda.correr_iues(base, hoy, tmp_path)
    assert otra["avisos"] == 0 and otra["apariciones"] == 0, otra

    filas = base.execute(
        "select publicaciones, fechas, huellas from edictos_avisos"
        " where usuario_id = %s and motivo = 'nuevo' order by id",
        (usuario_id,)).fetchall()
    assert len(filas) == 1, f"quedó más de un aviso del mismo edicto: {filas}"
    nums, fechas, huellas = filas[0]
    assert nums == [500, 501], f"las dos apariciones, en orden: {nums}"
    assert fechas == [date(2099, 5, 20), date(2099, 5, 21)], fechas
    assert len(set(huellas)) == 1, f"es un edicto y no dos: {huellas}"

    # Y LA HISTORIA DEL EXPEDIENTE LO CUENTA COMO UNO, CON LAS DOS FECHAS, que
    # es para lo que las apariciones se guardan (B313, punto 5).
    import bot.repositorio as bot_repo
    hist = bot_repo.edictos_del_expediente(base, sus["id"])
    assert len(hist) == 1, hist
    assert hist[0]["publicaciones"] == 2, hist[0]
    assert (hist[0]["fecha"], hist[0]["hasta"]) == (date(2099, 5, 20),
                                                    date(2099, 5, 21)), hist[0]


def _aviso_con_huella(conn, usuario_id, suscripcion_id, motivo, fecha, huella, hace_dias):
    """Un aviso de edictos con UNA huella, creado hace `hace_dias` días (la hora la
    pone la base, no el reloj del test)."""
    destino = conn.execute("select id from destinos where usuario_id = %s",
                           (usuario_id,)).fetchone()[0]
    conn.execute(
        "insert into edictos_avisos (usuario_id, destino_id, suscripcion_id, motivo,"
        " publicacion_desde, publicacion_hasta, publicaciones, fechas, lineas, huellas,"
        " fecha_desde, fecha_hasta, creado_at)"
        " values (%s, %s, %s, %s, 5, 5, '{5}', %s, '{1}', %s, '2099-01-01', '2099-01-30',"
        " now() - make_interval(days => %s))",
        (usuario_id, destino, suscripcion_id, motivo, [fecha], [huella], hace_dias))


def test_un_edicto_publicado_antes_y_hallado_hoy_se_marca_hallado_hoy(base):
    """B328 (2), decisión del responsable (08/10/2026): la banda «Hoy encontramos»
    mide cuándo LO ENCONTRAMOS. Un edicto que salió hace meses y que la búsqueda
    hacia atrás encontró hoy tiene `fecha` vieja y `hallado` de hoy; antes la banda
    se encendía por `fecha` y lo dejaba sin marcar. Contra Postgres, porque lo que
    decide es el SQL (el `creado_at` del aviso, en la zona de Montevideo)."""
    usuario_id, sus = _alta_con_telegram(base)
    _aviso_con_huella(base, usuario_id, sus["id"], "rastreo", date(2099, 1, 5), "h-viejo", 0)
    hoy = base.execute("select (now() at time zone 'America/Montevideo')::date").fetchone()[0]
    historia = bot_repo.edictos_del_expediente(base, sus["id"])
    assert len(historia) == 1, historia
    assert historia[0]["fecha"] == date(2099, 1, 5), "salió hace mucho"
    assert historia[0]["hallado"] == hoy, "y lo encontramos hoy"


def test_un_edicto_que_ya_habiamos_avisado_no_vuelve_a_ser_hallado_hoy(base):
    """La otra mitad: una aparición nueva de un edicto que ya habíamos avisado no
    cambia el día en que lo encontramos. Si tomara el aviso más nuevo, cada noche
    que el edicto sigue publicándose volvería a encender la banda."""
    usuario_id, sus = _alta_con_telegram(base)
    _aviso_con_huella(base, usuario_id, sus["id"], "nuevo", date(2099, 1, 5), "h-uno", 7)
    _aviso_con_huella(base, usuario_id, sus["id"], "nuevo", date(2099, 1, 6), "h-uno", 0)
    hoy = base.execute("select (now() at time zone 'America/Montevideo')::date").fetchone()[0]
    historia = bot_repo.edictos_del_expediente(base, sus["id"])
    assert len(historia) == 1 and historia[0]["publicaciones"] == 2, historia
    assert historia[0]["hallado"] == hoy - timedelta(days=7), historia[0]


def test_B909_la_ficha_dice_que_no_encontramos_edictos_solo_con_la_busqueda_hecha_y_sin_publicaciones(base):
    """B909 n.º 6 (bandeja 25/11/2026 14:35): «No encontramos edictos publicados de este expediente.» Contra Postgres,
    porque lo decide el SQL. Sin la búsqueda hecha no afirma nada; con un aviso con publicaciones, aunque sea sin
    huellas (que `edictos_del_expediente` deja afuera), tampoco; con los edictos apagados, tampoco."""
    usuario_id, sus = _alta_con_telegram(base)
    destino = base.execute("select id from destinos where usuario_id = %s", (usuario_id,)).fetchone()[0]

    def aviso(motivo, publicaciones, huellas):
        base.execute(
            "insert into edictos_avisos (usuario_id, destino_id, suscripcion_id, motivo, publicacion_desde,"
            " publicacion_hasta, publicaciones, fechas, lineas, huellas, fecha_desde, fecha_hasta)"
            " values (%s, %s, %s, %s, 5, 5, %s, %s, %s, %s, '2099-01-01', '2099-01-30')",
            (usuario_id, destino, sus["id"], motivo, publicaciones,
             [date(2099, 1, 5)] * len(publicaciones), [1] * len(publicaciones), huellas))

    assert bot_repo.sin_edictos_tras_buscar(base, sus["id"]) is False, "sin la búsqueda hecha no afirma nada"
    aviso("rastreo", [], None)
    assert bot_repo.sin_edictos_tras_buscar(base, sus["id"]) is True
    base.execute("update suscripciones set edictos_avisar = false where id = %s", (sus["id"],))
    assert bot_repo.sin_edictos_tras_buscar(base, sus["id"]) is False, "con los edictos apagados no lo dice"
    base.execute("update suscripciones set edictos_avisar = true where id = %s", (sus["id"],))
    aviso("nuevo", [5], None)
    assert bot_repo.edictos_del_expediente(base, sus["id"]) == [], "el sin huellas no está en la historia"
    assert bot_repo.sin_edictos_tras_buscar(base, sus["id"]) is False, "y aun así hay un edicto: no lo niega"
    assert bot_repo.sin_edictos_tras_buscar(base, sus["id"] + 1000) is False


def test_un_edicto_DISTINTO_del_mismo_expediente_si_avisa_aparte(base, tmp_path):
    """LA OTRA MITAD DE B315, y es la que separa «un edicto» de «una
    publicación»: dos edictos distintos del mismo expediente son dos huellas, y
    el segundo manda su mensaje aunque el primero ya tenga aviso.

    Sin esto, el arreglo del aviso por noche se comería el aviso de un edicto
    nuevo —que es justo lo que la persona tiene que saber— y nada fallaría.
    """
    import tanda_edictos as tanda
    hoy = date(2099, 6, 1)
    usuario_id, _ = _alta_con_telegram(base)
    _archivo_de_un_anio(base, tmp_path, hoy)
    tanda.correr_iues(base, hoy, tmp_path)

    def publicar(fecha, numero, edicto):
        _publicacion_con(tmp_path, fecha,
                         f"Citase a INVENTADO EJEMPLO, ANA. I.U.E. {IUE}. "
                         f"Edicto Nro. {edicto} - Aviso Nro. {numero}\n")
        base.execute("update edictos_dias set estado = 'leida', numero = %s,"
                     " bytes = 1 where fecha = %s", (numero, fecha))

    publicar(date(2099, 5, 20), 500, 8)
    assert tanda.correr_iues(base, hoy, tmp_path)["avisos"] == 1
    # OTRO EDICTO, otro número, el día siguiente.
    publicar(date(2099, 5, 21), 501, 9)
    cuenta = tanda.correr_iues(base, hoy, tmp_path)
    assert cuenta["avisos"] == 1, f"un edicto nuevo tiene que avisar: {cuenta}"
    assert cuenta["apariciones"] == 0, cuenta
    assert base.execute(
        "select count(*) from edictos_avisos where usuario_id = %s"
        " and motivo = 'nuevo'", (usuario_id,)).fetchone()[0] == 2


def test_la_tanda_diaria_por_iue_no_avisa_cuando_no_hay_nada_nuevo(base, tmp_path):
    """EL DÍA NORMAL NO MANDA NINGÚN MENSAJE, que es lo que pasa 364 días al año.

    El rastreo hacia atrás sale SIEMPRE, con coincidencias o sin ellas, porque
    «miramos doce meses y no hay nada» es información y se da una sola vez. La
    tanda de todos los días es lo contrario: si avisara en vacío sería un
    mensaje diario por expediente, o sea el ruido que el nivel existe para
    evitar (sección 5).

    Lo que lo separa es `_rastreo_iue_hecho`: el aviso del rastreo ES la marca
    de que ya se hizo, así que la segunda corrida entra por el camino de lo
    nuevo, que solo escribe por coincidencia.

    EL ARCHIVO TIENE UNA PUBLICACIÓN LEÍDA y es de otro expediente: el caso que
    se prueba es «hay algo que leer y no es tuyo», no «no hubo nada que leer»,
    que tiene su propio camino y su propia cuenta (14.1).

    QUÉ SOSTIENE LA MUTACIÓN Y QUÉ NO (14.8). La del catálogo da vuelta
    `_rastreo_iue_hecho`, así que el rastreo se repite todos los días: ese es un
    ruido diario y lo agarra la aserción. **La otra mitad —que el camino de lo
    nuevo no escriba en vacío— no se puede mutar sin reventar**: probado el
    03/10/2026, iterar las publicaciones leídas en vez de las coincidencias
    termina en `KeyError` dentro de `_paginas`, y un rojo por excepción no
    prueba que la aserción discrimine (14.3). Esa mitad la garantiza la forma
    del código —el bucle recorre las coincidencias y no hay ninguna rama que
    inserte sin una— y no una guarda que alguien pueda sacar.
    """
    import tanda_edictos as tanda
    hoy = date(2099, 6, 1)
    usuario_id, _ = _alta_con_telegram(base)
    _archivo_de_un_anio(base, tmp_path, hoy)

    assert tanda.correr_iues(base, hoy, tmp_path)["rastreos"] == 1

    # Y DE AHÍ EN ADELANTE, NADA: el archivo no cambió y no hay ningún edicto
    # de este expediente.
    for _ in range(3):
        cuenta = tanda.correr_iues(base, hoy, tmp_path)
        assert cuenta["avisos"] == 0, "la tanda diaria avisó sin tener nada nuevo"
        assert cuenta["rastreos"] == 0, "el rastreo hacia atrás se repitió"

    assert base.execute(
        "select count(*) from edictos_avisos where usuario_id = %s",
        (usuario_id,)).fetchone()[0] == 1, "quedó más de un aviso"


def test_apagar_los_edictos_de_un_expediente_corta_los_avisos(base, tmp_path):
    """El interruptor de B269 etapa 4, de punta a punta: apagado, el camino por
    IUE no mira ese expediente ni escribe nada."""
    import tanda_edictos as tanda
    hoy = date(2099, 6, 1)
    usuario_id, sus = _alta_con_telegram(base)
    _archivo_de_un_anio(base, tmp_path, hoy)
    base.execute("update suscripciones set edictos_avisar = false where id = %s",
                 (sus["id"],))
    assert tanda.correr_iues(base, hoy, tmp_path) == {
        "rastreos": 0, "avisos": 0, "sin_archivo": 0, "sin_destino": 0,
        "apariciones": 0}
    assert base.execute("select count(*) from edictos_avisos where usuario_id = %s",
                        (usuario_id,)).fetchone()[0] == 0


def test_con_el_archivo_incompleto_la_busqueda_por_iue_espera_y_se_cuenta(base, tmp_path):
    """Mismo criterio que por nombre: su aviso es la marca de que se hizo, así
    que hacerla sobre un archivo a medio llenar la congela incompleta."""
    import tanda_edictos as tanda
    import metricas as _m
    hoy = date(2099, 6, 1)
    usuario_id, sus = _alta_con_telegram(base)

    # LA VENTANA NO ESTÁ CUBIERTA Y SÍ HAY UNA PUBLICACIÓN LEGIBLE, que es lo
    # que distingue este caso del de abajo: si la guarda no estuviera, la
    # búsqueda correría sobre esa sola publicación y su aviso quedaría como la
    # marca de una búsqueda de doce meses que miró un día.
    base.execute("insert into edictos_dias (fecha, estado)"
                 " select d::date, 'sin_publicacion' from generate_series("
                 "%s::date, %s::date, interval '1 day') d",
                 (hoy - timedelta(days=30), hoy))
    suya = hoy - timedelta(days=20)
    _publicacion_con(tmp_path, suya,
                     f"Citase a INVENTADO EJEMPLO, ANA. I.U.E. {IUE}. "
                     f"Edicto Nro. 8 - Aviso Nro. 300\n")
    base.execute("update edictos_dias set estado = 'leida', numero = 300,"
                 " bytes = 1 where fecha = %s", (suya,))

    cuenta = tanda.correr_iues(base, hoy, tmp_path)
    assert cuenta["sin_archivo"] == 1 and cuenta["rastreos"] == 0
    assert _m.del_dia(base, hoy).get(_m.EDICTOS_IUE_SIN_ARCHIVO) == 1
    assert base.execute("select count(*) from edictos_avisos where usuario_id = %s",
                        (usuario_id,)).fetchone()[0] == 0

    # Y EL OTRO LADO, QUE ES EL CASO DE B181: la ventana FIGURA cubierta —las
    # filas dicen que la publicación se leyó— y los archivos no están. Tampoco
    # sale el aviso, porque sería la marca de una búsqueda que no leyó nada.
    base.execute("delete from edictos_dias")
    _archivo_de_un_anio(base, tmp_path, hoy)
    for sobra in tmp_path.iterdir():
        sobra.unlink()
    cuenta = tanda.correr_iues(base, hoy, tmp_path)
    assert cuenta["sin_archivo"] == 1 and cuenta["rastreos"] == 0
    assert base.execute("select count(*) from edictos_avisos where usuario_id = %s",
                        (usuario_id,)).fetchone()[0] == 0


def test_la_migracion_que_descarta_la_018_es_idempotente_y_reversible(base, request):
    """B269 etapa 2: la 022, que ESPERA UNA DECISIÓN y por eso vive en
    `db/migraciones/espera/`.

    SE PRUEBA AUNQUE NO SE APLIQUE, que es lo que pidió el responsable: borrar
    una tabla no tiene vuelta atrás, así que lo que se puede hacer sin él es
    dejarla escrita y **probada contra Postgres**.

    LAS TRES COSAS QUE TIENE QUE CUMPLIR: borrar, no hacer nada la segunda vez,
    y negarse si la tabla tiene filas —porque el motivo del descarte es que
    nunca tuvo un escritor, y si tiene datos esa afirmación dejó de ser cierta
    y la decisión se toma de nuevo—.

    Y LA CUARTA, DEL 03/10/2026: **EL VOLCADO QUEDA FUERA DEL REPO**. La regla
    de la sección 16 pide guardar antes de borrar, y la primera versión escribía
    en el directorio donde se corre, que para este test es la raíz del repo: o
    sea que **era este test el que dejaba los CSV adentro**, y los frenó
    `test_ningun_archivo_de_datos_crudos_versionado` cuando un `git add -A` los
    levantó. Se verifica lo que PASA y no cómo está declarado (14.3): que el
    archivo aparezca en `local/volcados/`, que está en el `.gitignore`, y que no
    aparezca ninguno en la raíz.
    """
    import os
    import pathlib
    import subprocess
    import sys
    from datetime import date

    DSN = dsn_de_prueba(pathlib.Path(__file__).resolve().parents[1])
    def correr(script):
        return subprocess.run([sys.executable, script],
                              env={**os.environ, "DATABASE_URL": DSN},
                              capture_output=True, text=True)
    def existe():
        return base.execute(
            "select to_regclass('public.edictos_iues') is not null").fetchone()[0]

    # LA BASE DE ESTE TEST SALE DE `schema.sql`, QUE YA NO LA TIENE (05/10/2026):
    # la 022 se aplicó y los tres pasos sacaron la tabla del esquema. Así que la
    # crea la 018, que por eso NO se borró del repo sino del directorio que el
    # guardia mira — y eso mismo es el paso 3, la reversión, probado dos veces.
    assert not existe(), "schema.sql no puede traerla: la 022 ya se aplicó"
    r = correr("db/migraciones/espera/018_edictos_por_iue.py")
    assert r.returncode == 0, r.stderr
    assert existe()

    raiz = pathlib.Path(__file__).resolve().parents[1]

    # Y SE LIMPIA LA RAÍZ AL TERMINAR, PASE O FALLE (03/10/2026). Hace falta por
    # la mutación que devuelve el volcado al directorio donde se corre: con ella
    # puesta este test se pone rojo —que es lo que se le pide— **y el CSV queda
    # adentro del repo**, así que el commit siguiente lo frena R6. El harness
    # restaura el fuente que mutó, no lo que el test escribió.
    def _limpiar():
        for sobra in raiz.glob("edictos_iues-*.csv"):
            sobra.unlink()
    request.addfinalizer(_limpiar)

    # EL NOMBRE LLEVA LA FECHA, así que una corrida del mismo día lo pisa: se
    # borra antes para que lo que se verifique sea que ESTA corrida lo escribió
    # y no que quedó uno de otra vez.
    esperado = raiz / "local" / "volcados" / f"edictos_iues-{date.today().isoformat()}.csv"
    esperado.unlink(missing_ok=True)

    # 1. borra
    r = correr("db/migraciones/022_descartar_edictos_iues.py")
    assert r.returncode == 0, r.stderr
    assert not existe()

    # Y el volcado quedó AFUERA: en `local/`, que el `.gitignore` cubre, y no
    # en la raíz, donde un `git add -A` lo mete al repo.
    assert not list(raiz.glob("edictos_iues-*.csv")), \
        "el volcado quedó en la raíz del repo (sección 16, R6)"
    assert esperado.exists(), "el volcado no apareció en local/volcados/"

    # 2. la segunda vez no hace nada, y lo dice
    r = correr("db/migraciones/022_descartar_edictos_iues.py")
    assert r.returncode == 0, r.stderr
    assert "ya estaba" in r.stdout

    # 3. reversible con la 018, que es lo que la propia migración declara
    r = correr("db/migraciones/espera/018_edictos_por_iue.py")
    assert r.returncode == 0, r.stderr
    assert existe()

    # 4. y con filas se niega, sin tocar nada
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    base.execute("insert into edictos_iues (usuario_id, iue, iue_original)"
                 " values (%s, '999-99999/2099', '999-99999/2099')", (uid,))
    r = correr("db/migraciones/022_descartar_edictos_iues.py")
    assert r.returncode == 1, "borró una tabla con datos"
    assert "tiene 1 filas" in r.stderr
    assert existe()


def test_dos_coincidencias_en_la_misma_publicacion_son_dos_FILAS(base, tmp_path):
    """B307, Y ES EL CASO QUE LA MEDICIÓN ENCONTRÓ. Una publicación puede traer
    dos entradas de la misma IUE: **203 de las 246 publicaciones del archivo de
    producción tienen alguna IUE repetida, 129 IUE distintas, hasta 16 entradas**
    (04/10/2026). Con una posición por publicación habría que elegir una línea y
    tirar la otra, y entonces la entrada que no quedó se lee por página y el
    número de edictos de B308 subcontaría.

    SE EJERCE EL EFECTO (14.3): dos posiciones, con el número de publicación
    REPETIDO, y las dos líneas distintas. Un caso con una sola coincidencia por
    publicación se leería igual con el código viejo y con el nuevo.
    """
    import tanda_edictos as tanda
    hoy = date(2099, 6, 1)
    usuario_id, sus = _alta_con_telegram(base)
    _archivo_de_un_anio(base, tmp_path, hoy)
    tanda.correr_iues(base, hoy, tmp_path)  # la búsqueda hacia atrás, sin nada

    # DOS EDICTOS DISTINTOS DEL MISMO EXPEDIENTE, en la misma publicación.
    _publicacion_con(tmp_path, date(2099, 5, 20),
                     f"Citase a INVENTADO EJEMPLO, ANA. I.U.E. {IUE}. "
                     f"Edicto Nro. 8 - Aviso Nro. 500\n"
                     f"Citase a OTRO INVENTADO, LUIS. I.U.E. {IUE}. "
                     f"Edicto Nro. 9 - Aviso Nro. 501\n")
    base.execute("update edictos_dias set estado = 'leida', numero = 500,"
                 " bytes = 1 where fecha = %s", (date(2099, 5, 20),))

    assert tanda.correr_iues(base, hoy, tmp_path)["avisos"] == 1, "un aviso por publicación"
    nums, lineas, huellas = base.execute(
        "select publicaciones, lineas, huellas from edictos_avisos"
        " where usuario_id = %s and motivo = 'nuevo'", (usuario_id,)).fetchone()
    assert nums == [500, 500], f"el número se repite, una posición por coincidencia: {nums}"
    assert lineas == [0, 1], f"las dos líneas, en el orden del documento: {lineas}"
    assert len(set(huellas)) == 2, (
        f"dos edictos distintos son dos huellas, que es el número de B308: {huellas}")


def test_el_aviso_a_quien_ya_estaba_sale_UNA_VEZ_y_no_lo_tapa_el_tope(base):
    """B305, 05/10/2026: el mensaje a quien ya tenía un expediente cuando
    edictos se prendió.

    LAS DOS COSAS QUE LO DEFINEN, Y LAS DOS CONTRA POSTGRES:

    1. **UNA SOLA VEZ**, y la marca es el histórico de `envios` —ninguna
       columna nueva (14.4)—. Correr el disparador dos veces no encola dos.
    2. **NO LO TAPA EL TOPE DE UN MENSAJE POR DÍA**: un expediente que se movió
       ese mismo día tiene su `movimiento` encolado con la misma fecha, y sin la
       exención el unique lo rechazaría. A un aviso que se repite el tope lo
       posterga; a este, que sale una vez, **lo elimina**.
    """
    import subprocess
    import sys

    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    did = base.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at)"
        " values (%s, 'email', 'ej@ej.uy', now()) returning id", (uid,)).fetchone()[0]
    eid = base.execute(
        "insert into expedientes (iue, iue_original) values ('999-99999/2099',"
        " '999-99999/2099') returning id").fetchone()[0]
    sid = base.execute(
        "insert into suscripciones (usuario_id, expediente_id, alias, optin_texto,"
        " edictos_avisar) values (%s, %s, 'divorcio', 'si', true) returning id",
        (uid, eid)).fetchone()[0]
    # EL MISMO DÍA, UN AVISO DE MOVIMIENTO: es el caso que el tope taparía.
    base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
                 " values (%s, %s, current_date, 'movimiento')", (sid, did))
    base.commit()

    def correr():
        return subprocess.run(
            [sys.executable, "scripts/avisar_edictos_a_los_de_antes.py", "--aplicar"],
            env={**os.environ, "DATABASE_URL": DSN}, capture_output=True, text=True)

    r = correr()
    assert r.returncode == 0, r.stderr
    def cuantos():
        return base.execute(
            "select count(*) from envios where suscripcion_id = %s"
            " and motivo = 'edictos_ya_estabas'", (sid,)).fetchone()[0]
    assert cuantos() == 1, "el tope del día lo tapó"

    # 2. La segunda corrida no encola otro.
    r = correr()
    assert r.returncode == 0, r.stderr
    assert cuantos() == 1, "salió dos veces"


def test_apagar_la_vigilancia_de_una_cuenta_no_toca_los_contadores_de_LA_OTRA(base):
    """R8, LA SEGUNDA LECTURA DE «LAS DOS CUENTAS» (16/10/2026, aclarada por el
    responsable: la dijo pensando en una cuenta de USUARIO, en el contexto de
    B349 —una misma persona con cuenta en Telegram y en la web—).

    La primera lectura, que ya estaba y queda, es la de los dos CONTADORES de
    una misma cuenta: `edictos_cambios_nombre` y `edictos_busquedas` sobreviven
    a apagar, porque si se fueran, apagar y prender saltearía el límite
    (`test_edictos_apagar_web.py`, con un doble que anota el SQL).

    Esta es la otra: **apagar la búsqueda de la cuenta A deja los dos
    contadores de la cuenta B exactamente iguales, y al revés.** Va contra
    Postgres de verdad y no contra un doble, porque lo que podría llevarse las
    filas de otra cuenta es un `where` de más o de menos en el SQL, y eso un
    doble que anota la consulta no lo ve.
    """
    from web import repositorio as web_repo

    conn = base
    cuentas = {}
    for quien, correo in (("A", "a@ejemplo.uy"), ("B", "b@ejemplo.uy")):
        usuario_id = conn.execute(
            "insert into usuarios default values returning id").fetchone()[0]
        destino = conn.execute(
            "insert into destinos (usuario_id, tipo, valor, verificado_at)"
            " values (%s, 'email', %s, now()) returning id",
            (usuario_id, correo)).fetchone()[0]
        seg = conn.execute(
            "insert into edictos_seguimientos (usuario_id, apellidos, nombres, alias)"
            " values (%s, 'Inventado Ejemplo', 'Nombre Inventado', %s) returning id",
            (usuario_id, f"cuenta {quien}")).fetchone()[0]
        aviso = conn.execute(
            "insert into edictos_avisos (usuario_id, destino_id, seguimiento_id,"
            " motivo, publicacion_desde, publicacion_hasta, publicaciones, fechas,"
            " fecha_desde, fecha_hasta)"
            " values (%s, %s, %s, 'rastreo', 1, 30, '{5}', '{2099-01-05}',"
            " '2099-01-01', '2099-01-30') returning id",
            (usuario_id, destino, seg)).fetchone()[0]
        # LOS DOS CONTADORES, uno de cada clase: el de cambios de nombre y el
        # de búsquedas hacia atrás, que es el que cuenta el cupo desde B284.
        conn.execute("insert into edictos_cambios_nombre (usuario_id) values (%s)",
                     (usuario_id,))
        conn.execute("insert into edictos_busquedas (usuario_id) values (%s)",
                     (usuario_id,))
        cuentas[quien] = {"usuario": usuario_id, "seg": seg, "aviso": aviso}

    def contadores(usuario_id):
        return tuple(conn.execute(
            f"select count(*) from {t} where usuario_id = %s", (usuario_id,)
        ).fetchone()[0] for t in ("edictos_cambios_nombre", "edictos_busquedas"))

    def vigilancias(usuario_id):
        return tuple(conn.execute(
            f"select count(*) from {t} where usuario_id = %s", (usuario_id,)
        ).fetchone()[0] for t in ("edictos_seguimientos", "edictos_avisos"))

    for quien, otro in (("A", "B"), ("B", "A")):
        antes_del_otro = (contadores(cuentas[otro]["usuario"]),
                          vigilancias(cuentas[otro]["usuario"]))
        web_repo.apagar_edictos(conn, cuentas[quien]["usuario"], cuentas[quien]["seg"])
        # Lo suyo se fue: el nombre y el aviso con su enlace.
        assert vigilancias(cuentas[quien]["usuario"]) == (0, 0), quien
        # Y SUS DOS CONTADORES QUEDAN, que es la primera lectura de la propiedad.
        assert contadores(cuentas[quien]["usuario"]) == (1, 1), quien
        # LO DEL OTRO, EXACTAMENTE IGUAL: contadores y vigilancia.
        assert (contadores(cuentas[otro]["usuario"]),
                vigilancias(cuentas[otro]["usuario"])) == antes_del_otro, (
            f"apagar en la cuenta {quien} tocó algo de la cuenta {otro}")


# --- B370: de una excepción de base no sale el valor (16/10/2026) ------------
#
# VIVEN ACÁ Y NO EN `test_errores.py` PORQUE NECESITAN POSTGRES: la
# `UniqueViolation` tiene que ser la REAL, con su `DETAIL` y su diagnóstico.
# Una fabricada a mano no trae ninguno de los dos, así que el test pasaría sin
# tocar lo que pasó en producción (14.3).
CENTINELA_B370 = "Inventad" + "ez Nombreinventado"


def _unique_de_verdad(base):
    """La excepción REAL, de Postgres, con su `DETAIL` y su diagnóstico.

    NO SE FABRICA A MANO: una `UniqueViolation` construida en Python no trae
    `diag` ni `DETAIL`, así que el test pasaría sin tocar lo que pasó de verdad
    (14.3, un doble que no imita al real da confianza falsa).
    """
    import psycopg
    base.execute("create table if not exists centinela_b370 ("
                 " usuario_id bigint, apellidos text, nombres text,"
                 " constraint centinela_b370_unico unique (usuario_id, apellidos, nombres))")
    for _ in range(2):
        try:
            base.execute("insert into centinela_b370 (usuario_id, apellidos, nombres)"
                         " values (7, %s, %s)", (CENTINELA_B370, CENTINELA_B370))
        except psycopg.errors.UniqueViolation as e:
            return e
    pytest.fail("el unique no saltó: el caso no se reprodujo")


def test_de_una_unique_real_no_sale_el_valor_ni_el_DETAIL(base):
    e = _unique_de_verdad(base)
    # El DETAIL está en la excepción: si no, este test no probaría nada.
    assert CENTINELA_B370 in str(e), "el caso no se reprodujo: la excepción no trae el valor"

    salida = errores.traza(e)
    assert CENTINELA_B370 not in salida, "el nombre salió en la traza"
    assert "DETAIL" not in salida, "el DETAIL salió en la traza"
    # Y lo que SÍ tiene que estar, porque sin esto no se puede diagnosticar:
    assert "UniqueViolation" in salida and "sqlstate=23505" in salida, salida
    assert "centinela_b370_unico" in salida, salida
    assert "test_integracion.py" in salida, "se perdieron los marcos del traceback"


def test_lo_que_se_loguea_tampoco_lo_trae(base, caplog):
    e = _unique_de_verdad(base)
    log = logging.getLogger("prueba.b370")
    with caplog.at_level(logging.ERROR):
        errores.loguear(log, "update %s falló", e, 42)
    texto = "\n".join(r.getMessage() for r in caplog.records)
    assert "update 42 falló" in texto, texto
    assert CENTINELA_B370 not in texto, "el nombre salió en el log"
    assert "DETAIL" not in texto


def test_una_excepcion_que_envuelve_a_una_de_base_tampoco_la_filtra(base):
    """La de arriba limpiada no alcanza si otra la envuelve y repite el valor."""
    e = _unique_de_verdad(base)
    try:
        try:
            raise e
        except Exception as dentro:
            raise RuntimeError(f"no se pudo vigilar {CENTINELA_B370}") from dentro
    except RuntimeError as afuera:
        salida = errores.traza(afuera)
    assert CENTINELA_B370 not in salida, "el valor salió por la excepción de arriba"
    assert "UniqueViolation" in salida and "RuntimeError" in salida, salida




def test_el_SI_de_vigilar_un_nombre_de_punta_a_punta_y_el_nombre_repetido(base, monkeypatch):
    """EL CAMINO QUE USA UNA PERSONA, Y HASTA HOY NO TENÍA NINGÚN TEST (B370,
    16/10/2026). El 16/10 a las 14:00 UTC el responsable tocó «Sí, buscalo» en
    producción y recibió «Algo falló de nuestro lado»: era un nombre que esa
    cuenta ya vigilaba, el unique lo rechazó y la excepción subió hasta el
    manejador del bucle.

    VA CONTRA POSTGRES porque lo que falló es **la restricción**, y un doble que
    la imite afirma lo que uno le programó. Los dos caminos: el nombre nuevo
    —que tiene que quedar buscado— y el repetido, que tiene que contestar su
    texto y **no** crear una segunda fila.

    EL NOMBRE ES INVENTADO ENTERO (R5).
    """
    from bot import repositorio as repo

    conn = base
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True, raising=False)
    monkeypatch.setattr(bot_sesion, "_disparar_busqueda", lambda *a, **k: None)
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'email', 'buscar@ejemplo.uy', now())", (usuario_id,))

    def contestar(texto, explicito=False):
        # `explicito` ES SOLO PARA EL COMANDO, y es la diferencia que hizo fallar
        # la primera versión de este test: una respuesta mandada como si fuera un
        # comando no contesta la pregunta abierta, la descarta.
        return bot_sesion.responder(conn, repo, usuario_id, texto,
                                    lambda iue: {}, explicito=explicito)

    apellidos, nombres = "Inventadez Ejemplo", "Nombreinventado"
    # --- el camino feliz: apellidos, nombres, alias y el «sí» ----------------
    contestar("buscar", explicito=True)
    contestar(apellidos)
    contestar(nombres)
    contestar("mamá")
    respuesta = contestar("si")
    assert textos.EDICTOS_YA_VIGILADO not in respuesta, respuesta
    assert repo.cuantos_nombres_vigilados(conn, usuario_id) == 1, respuesta

    # --- el repetido, con OTRA CAJA: el unique no lo vería ------------------
    # CON UN NOMBRE YA VIGILADO, `vigilar` CONTESTA LA LISTA y el segundo nombre
    # entra por el botón «Vigilar otro nombre», que es el argumento `OTRO`: es el
    # camino exacto que recorrió el responsable el 16/10.
    contestar("buscar OTRO", explicito=True)
    contestar(apellidos.upper())
    repetido = contestar(nombres.lower())
    assert repetido == textos.EDICTOS_YA_VIGILADO, repetido
    assert repo.cuantos_nombres_vigilados(conn, usuario_id) == 1, "creó otra fila"

    # --- Y LA RED, SALTEANDO EL CHEQUEO PREVIO: la restricción es la verdad --
    # Es la carrera: dos mensajes de la misma cuenta que se cruzan. Se simula
    # llamando a la activación directo, que es lo que hace el «sí».
    estado = bot_sesion.edictos_activar(conn, repo, usuario_id, apellidos, nombres,
                                        alias="otro")
    assert estado == bot_sesion.ACTIVADO_YA_VIGILADO, estado
    assert repo.cuantos_nombres_vigilados(conn, usuario_id) == 1
    # Y LA CONEXIÓN SIGUE USABLE después del rechazo, que es lo que el savepoint
    # protege: sin él, lo próximo que toque la base revienta con otro error.
    assert conn.execute("select 1").fetchone()[0] == 1


def test_toda_migracion_se_puede_correr_sobre_el_esquema_final_sin_romper(base):
    """«ES IDEMPOTENTE» DEJA DE SER UNA FRASE DE CADA DOCSTRING (B379, 17/10/2026).

    La 020 lo afirmaba y no era cierto: sobre una base donde ya estaba aplicada
    reventaba. Lo encontró armar el CI, no leer. Este test corre **cada migración
    del directorio** como la corre un humano —un proceso con `DATABASE_URL`— sobre
    la base de los tests, que es el esquema final, y exige que todas terminen en
    cero. Una migración nueva entra sola.

    EL CAMINO REAL Y NO UN DOBLE: cada una corre como subproceso, con su `main()`
    y su `APLICADA`, igual que en `desplegar.sh`. Lo que NO cubre, dicho: que
    aplicar la migración sobre el esquema VIEJO produzca el esquema final, porque
    no hay un esquema viejo en el repo (la copia de producción es R6 y vive en
    `local/`). Eso lo cubren los casos negativos de `test_esquema.py`.
    """
    import subprocess
    import sys

    raiz = pathlib.Path(__file__).resolve().parents[1]
    migraciones = sorted((raiz / "db" / "migraciones").glob("[0-9]*.py"))
    assert len(migraciones) >= 20, "no encontré las migraciones: el test no probó nada"
    rotas = []
    for m in migraciones:
        r = subprocess.run([sys.executable, str(m)], capture_output=True, text=True,
                           env={**os.environ, "DATABASE_URL": DSN}, timeout=120)
        if r.returncode != 0:
            rotas.append((m.name, (r.stderr or r.stdout).strip().splitlines()[-1][:120]))
    assert not rotas, f"estas migraciones NO son idempotentes sobre el esquema final: {rotas}"


def test_B599_el_lote_de_un_aviso_no_repite_lo_que_la_persona_vio_en_su_alta(base):
    """B se da de alta y ve M; el mismo día aparece N. El aviso de B (el correo y la página que abre) lista N y NO M.
    Sin `optin_at` el lote es el de siempre: lo no histórico visto ese día."""
    from web import repositorio as web_repo
    from sender import repositorio as sender_repo

    conn = base
    sus = _alta(conn)
    exp_id = conn.execute("select expediente_id from suscripciones where id = %s",
                          (sus["id"],)).fetchone()[0]
    optin = conn.execute(
        "update suscripciones set optin_at = '2026-09-10 12:00+00' where id = %s returning optin_at",
        (sus["id"],)).fetchone()[0]
    for tipo, visto, h in (("Mesa De Giro", "2026-09-10 09:00+00", "h-b599-m"),
                           ("Decreto", "2026-09-10 15:00+00", "h-b599-n")):
        conn.execute(
            "insert into movimientos (expediente_id, fecha, tipo, hash, historico, visto_at)"
            " values (%s, '2026-09-10', %s, %s, false, %s)", (exp_id, tipo, h, visto))
    dia = date(2026, 9, 10)

    for nombre, leer in (("sender", sender_repo.movimientos_del_lote), ("web", web_repo.movimientos_del_lote)):
        con_optin = [f["tipo"] for f in leer(conn, exp_id, dia, "UTC", optin)]
        assert con_optin == ["Decreto"], f"{nombre}: el aviso de quien se suscribió a las 12 no debe traer lo de las 9"
        sin_optin = [f["tipo"] for f in leer(conn, exp_id, dia, "UTC")]
        assert sorted(sin_optin) == ["Decreto", "Mesa De Giro"], f"{nombre}: sin optin_at el lote no cambia"

    d = sender_repo.datos(conn, conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
        " select %s, d.id, '2026-09-10', 'movimiento' from destinos d limit 1 returning id",
        (sus["id"],)).fetchone()[0])
    assert d["optin_at"] == optin, "el sender trae el optin_at de la suscripción para filtrar el lote"

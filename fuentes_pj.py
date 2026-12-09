"""El estado de cada fuente del Poder Judicial y sus episodios de caída.

Por qué existe. Las unidades de expe pueden estar todas sanas con la consulta pública
del Poder Judicial caída o en mantenimiento, y eso no lo ve nadie mirando las unidades. Esto es lo que se entera.

QUÉ HACE: cada consulta real que expe ya hace (la vuelta del worker, la bajada de edictos) llama a
`registrar(conn, fuente, tipo)` con lo que pasó, y de ahí salen dos tablas: `pj_fuentes` (cuántas
fallas seguidas lleva cada fuente y desde cuándo) y `pj_episodios` (cuándo empezó y terminó cada
caída). El vigía lee los episodios y avisa. **No le pide nada más al Poder Judicial.**

No guarda nada de nadie: ni IUE, ni nombre, ni el texto de la respuesta. Una fuente, un tipo y una hora.

Lo que no cubre: el decreto en vivo y las consultas de la persona (alta, bot) no registran. Una
fuente caída se vuelve a probar cada `MINUTOS_REINTENTO_PJ` aunque no haya consultas (`reclamar_prueba`).
"""

from datetime import datetime, timedelta

import politicas

OK = "ok"
MANTENIMIENTO = "mantenimiento"
ERROR = "error"
SIN_RESPUESTA = "sin_respuesta"
FALLAS = (MANTENIMIENTO, ERROR, SIN_RESPUESTA)

EXPEDIENTES = "expedientes"
DECRETO = "decreto"
EDICTOS = "edictos"
FUENTES = (EXPEDIENTES, DECRETO, EDICTOS)

# Cómo se nombra cada fuente en el aviso al responsable.
NOMBRE = {EXPEDIENTES: "la consulta de expedientes",
          DECRETO: "la lectura de resoluciones",
          EDICTOS: "los edictos"}
QUE_PASA = {MANTENIMIENTO: "está en mantenimiento",
            ERROR: "contesta con error",
            SIN_RESPUESTA: "no responde"}


def clasificar_excepcion(exc):
    """Qué tipo de caída es lo que lanzó una consulta. Importa lo que se ve, no la causa real:
    `mantenimiento` solo si el servicio dijo que lo está."""
    import requests

    nombre = type(exc).__name__
    if nombre == "Mantenimiento":
        return MANTENIMIENTO
    if isinstance(exc, (requests.Timeout, requests.ConnectionError, TimeoutError,
                        ConnectionError)):
        return SIN_RESPUESTA
    return ERROR


def registrar(conn, fuente, tipo, ahora=None):
    """Anota el resultado de una consulta real a `fuente`.

    `tipo` es `OK` o una de `FALLAS`. Con `OK` las fallas seguidas vuelven a cero y se cierra el
    episodio abierto. Con una falla se suma, y al llegar a `FALLAS_PJ_PARA_AVISAR` seguidas que
    abarquen `MINUTOS_PJ_PARA_AVISAR` se abre el episodio, con inicio en la primera falla."""
    assert fuente in FUENTES and (tipo == OK or tipo in FALLAS), (fuente, tipo)
    ahora = ahora or datetime.now(politicas.TZ)
    if tipo == OK:
        conn.execute(
            """insert into pj_fuentes (fuente, ultimo_ok_at) values (%s, %s)
               on conflict (fuente) do update
                  set fallas_seguidas = 0, primera_falla_at = null,
                      ultima_falla_at = null, ultimo_ok_at = excluded.ultimo_ok_at""",
            (fuente, ahora))
        conn.execute("update pj_episodios set fin = %s where fuente = %s and fin is null",
                     (ahora, fuente))
        return
    conn.execute(
        """insert into pj_fuentes (fuente, fallas_seguidas, primera_falla_at, ultima_falla_at,
                                   ultimo_tipo)
           values (%s, 1, %s, %s, %s)
           on conflict (fuente) do update
              set primera_falla_at = case when pj_fuentes.fallas_seguidas = 0
                                          then excluded.primera_falla_at
                                          else pj_fuentes.primera_falla_at end,
                  fallas_seguidas = pj_fuentes.fallas_seguidas + 1,
                  ultima_falla_at = excluded.ultima_falla_at,
                  ultimo_tipo = excluded.ultimo_tipo""",
        (fuente, ahora, ahora, tipo))
    conn.execute(
        """insert into pj_episodios (fuente, tipo, inicio)
           select fuente, ultimo_tipo, primera_falla_at from pj_fuentes
            where fuente = %s and fallas_seguidas >= %s
              and %s - primera_falla_at >= %s * interval '1 minute'
           on conflict (fuente) where fin is null do nothing""",
        (fuente, politicas.FALLAS_PJ_PARA_AVISAR, ahora, politicas.MINUTOS_PJ_PARA_AVISAR))


def desde_texto(texto):
    """`mantenimiento` si la página dice que lo está, y `error` si no."""
    from scripts import consulta_expedientes as pj
    return MANTENIMIENTO if pj.MARCA_MANTENIMIENTO.search(texto or "") else ERROR


def registrar_si_puede(conn, fuente, tipo):
    """Lo mismo, pero NUNCA lanza: el registro de salud no puede tumbar la consulta que mide."""
    import logging
    try:
        with conn.transaction():
            registrar(conn, fuente, tipo)
    except Exception as e:                    # noqa: BLE001
        logging.getLogger("fuentes_pj").warning(
            "no se pudo registrar el estado de %s: %s", fuente, type(e).__name__)


def podar(conn, ahora=None):
    """Borra los episodios terminados hace más de `DIAS_EPISODIOS_PJ` días."""
    ahora = ahora or datetime.now(politicas.TZ)
    conn.execute("delete from pj_episodios where fin < %s",
                 (ahora - timedelta(days=politicas.DIAS_EPISODIOS_PJ),))


def reclamar_prueba(conn, fuente, ahora=None):
    """True si a esta fuente le toca una prueba de reintento, y la reclama en el mismo paso.

    Solo si la fuente viene fallando (`fallas_seguidas` > 0) y pasaron `MINUTOS_REINTENTO_PJ` desde
    la última prueba: **a lo sumo una prueba cada 20 minutos por fuente**, sin importar cuántos
    procesos esperen. El `update` es el candado: dos reintentos a la vez no pueden reclamar los dos."""
    ahora = ahora or datetime.now(politicas.TZ)
    fila = conn.execute(
        """update pj_fuentes set ultima_prueba_at = %s
            where fuente = %s and fallas_seguidas > 0
              and (ultima_prueba_at is null
                   or ultima_prueba_at <= %s - %s * interval '1 minute')
            returning 1""",
        (ahora, fuente, ahora, politicas.MINUTOS_REINTENTO_PJ)).fetchone()
    return fila is not None


def fallando_desde(conn, fuente):
    """Desde cuándo viene fallando la fuente, o None si no falla."""
    fila = conn.execute(
        "select primera_falla_at from pj_fuentes where fuente = %s and fallas_seguidas > 0",
        (fuente,)).fetchone()
    return fila[0] if fila else None


def cae(conn, fuente):
    """True si la fuente viene fallando ahora (o tiene un reintento pendiente)."""
    return fallando_desde(conn, fuente) is not None


def ultimo_ok(conn, fuente):
    """La hora de la última consulta que salió bien a esa fuente, o None."""
    fila = conn.execute("select ultimo_ok_at from pj_fuentes where fuente = %s", (fuente,)).fetchone()
    return fila[0] if fila else None


def dias_sin_leer(conn, desde, agotados=False):
    """Los días de edictos que quedaron sin mirar porque el servicio no contestó, del más viejo al más nuevo: los que
    todavía se reintentan o, con `agotados`, los que ya gastaron sus intentos."""
    return [f[0] for f in conn.execute(
        "select fecha from edictos_dias where estado = 'no_leida' and fecha >= %s and (intentos >= %s) = %s"
        " order by fecha", (desde, politicas.INTENTOS_DIA_EDICTOS, agotados)).fetchall()]


def linea(conn, fuente, cuando=None):
    """La línea para la persona («el Poder Judicial no responde…») o VACÍO. NUNCA lanza ni deja la
    transacción abortada: es un agregado a una pantalla, y si la tabla no está o la base falla, la
    pantalla sale como siempre. Con `cuando=None` usa la última consulta buena de la fuente."""
    import logging
    import textos
    try:
        with conn.transaction():
            if not cae(conn, fuente):
                return ""
            return textos.pj_caido(True, cuando if cuando is not None else ultimo_ok(conn, fuente))
    except Exception as e:                    # noqa: BLE001
        logging.getLogger("fuentes_pj").warning("no se pudo leer si %s responde: %s",
                                                fuente, type(e).__name__)
        return ""


def pendientes(conn):
    """Lo que quedó sin hacer por la caída: (expedientes con fallos, días de edictos sin leer).

    Sale de los datos mismos y no de una lista aparte: sobrevive a un reinicio sin guardar nada más."""
    exp = conn.execute(
        """select count(*) from expedientes e where e.fallos > 0
              and exists (select 1 from suscripciones s where s.expediente_id = e.id and s.activa)"""
    ).fetchone()[0]
    dias = conn.execute("select count(*) from edictos_dias where estado = 'no_leida'").fetchone()[0]
    return exp, dias


def liberar_expedientes(conn, desde):
    """Los expedientes que fallaron DURANTE la caída vuelven a estar al día para el worker.

    El worker espera más tras cada fallo (backoff exponencial); tras una caída del servicio eso son
    horas de espera por algo que no era culpa del expediente. Solo toca los que fallaron desde que
    empezó la caída: los que fallan por otro motivo siguen con su espera."""
    conn.execute(
        "update expedientes set fallos = 0, ultimo_fallo_at = null"
        " where fallos > 0 and ultimo_fallo_at >= %s", (desde,))


def recordatorios(conn, ahora=None):
    """Las caídas abiertas que ya se avisaron y llevan más de 24 horas sin otro recordatorio."""
    ahora = ahora or datetime.now(politicas.TZ)
    corte = ahora - timedelta(hours=politicas.HORAS_RECORDATORIO_PJ)
    return conn.execute(
        """select id, 'recordatorio', fuente, tipo, inicio, fin from pj_episodios
            where fin is null and avisado_at is not null and inicio <= %s
              and coalesce(recordado_at, avisado_at) <= %s order by inicio""",
        (corte, corte)).fetchall()


def por_avisar(conn):
    """Los avisos pendientes, en orden: [(id, 'caida'|'vuelta', fuente, tipo, inicio, fin)]."""
    caidas = conn.execute(
        """select id, 'caida', fuente, tipo, inicio, fin from pj_episodios
            where avisado_at is null and fin is null order by inicio""").fetchall()
    vueltas = conn.execute(
        """select id, 'vuelta', fuente, tipo, inicio, fin from pj_episodios
            where avisado_at is not null and fin is not null and vuelta_avisada_at is null
            order by fin""").fetchall()
    return list(caidas) + list(vueltas)


def marcar_avisado(conn, episodio_id, cual, ahora=None):
    ahora = ahora or datetime.now(politicas.TZ)
    columna = {"caida": "avisado_at", "vuelta": "vuelta_avisada_at",
               "recordatorio": "recordado_at"}[cual]
    conn.execute(f"update pj_episodios set {columna} = %s where id = %s", (ahora, episodio_id))


def cerrar_sin_aviso(conn, ahora=None):
    """Un episodio que empezó y terminó sin que nadie lo avisara no se avisa a destiempo."""
    ahora = ahora or datetime.now(politicas.TZ)
    conn.execute(
        """update pj_episodios set avisado_at = %s, vuelta_avisada_at = %s
            where avisado_at is null and fin is not null""", (ahora, ahora))

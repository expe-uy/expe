"""SQL del resumen diario. Sale solo agregado; la excepción es `sin_consultar_hace_mucho` (IUE, solo para administración). Un
listado de «expedientes más consultados» sería una vista sobre casos de personas y no va.
"""

from psycopg.rows import dict_row

import politicas


def envios_del_dia(conn, fecha):
    """Avisos por motivo y estado. Sale de `envios` y no de un contador
    aparte: la tabla ya tiene el dato y dos fuentes se desincronizan."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select motivo, estado, count(*) as n
              from envios
             where fecha_lote = %s
             group by motivo, estado
             order by motivo, estado
            """,
            (fecha,),
        )
        return cur.fetchall()


def totales(conn):
    """Foto de hoy, no del día que se reporta: suscripciones y usuarios
    activos son un stock, no un flujo."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select (select count(*) from suscripciones where activa)
                     as suscripciones_activas,
                   (select count(distinct usuario_id) from suscripciones
                     where activa) as usuarios_activos,
                   (select count(*) from expedientes e
                     where exists (select 1 from suscripciones s
                                    where s.expediente_id = e.id and s.activa))
                     as expedientes_seguidos
            """
        )
        return cur.fetchone()


def tipos_desconocidos_nuevos(conn, fecha, tz=None):
    """Los que aparecieron por primera vez ese día, con su acumulado.

    El acumulado importa más que la novedad: un tipo visto una vez puede
    esperar, uno que cruzó el umbral degrada el nivel MENOS de todos los que
    lo eligieron.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select tipo, veces, expedientes_distintos
              from tipos_desconocidos
             where (primera_vez at time zone %s)::date = %s
             order by veces desc, tipo
            """,
            (tz or str(politicas.TZ), fecha),
        )
        return cur.fetchall()


def tipos_desconocidos_sobre_umbral(conn, umbral_veces, umbral_expedientes):
    """Los que hay que clasificar ya, hayan aparecido hoy o no.

    Un tipo que cruzó el umbral hace tres días y sigue sin clasificar tiene
    que seguir apareciendo en el resumen: si solo se reportaran los nuevos,
    dejaría de verse justo cuando más importa.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select tipo, veces, expedientes_distintos
              from tipos_desconocidos
             where veces > %s or expedientes_distintos > %s
             order by veces desc, tipo
            """,
            (umbral_veces, umbral_expedientes),
        )
        return cur.fetchall()


def retardo_de_publicacion(conn, fecha, dias=30, tz=None):
    """Retardo de publicación del PJ (`visto_at` menos `fecha`), solo de movimientos no históricos, porque los del alta darían
    meses. None si no hay qué medir.
    """
    tz = tz or str(politicas.TZ)  # el día se corta en Montevideo, no en la zona de la sesión de la base
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select count(*) as n,
                   min((visto_at at time zone %s)::date - fecha) as minimo,
                   max((visto_at at time zone %s)::date - fecha) as maximo,
                   percentile_cont(0.5) within group (
                       order by (visto_at at time zone %s)::date - fecha) as mediana
              from movimientos
             where not historico
               and visto_at >= (%s::date - %s * interval '1 day')::timestamp at time zone %s
            """,
            (tz, tz, tz, fecha, dias, tz),
        )
        fila = cur.fetchone()
        return fila if fila and fila["n"] else None


def sin_consultar_hace_mucho(conn, horas):
    """Expedientes con suscripción activa sin consultar hace demasiado: detecta un timer que no disparó o un backoff atascado, que
    del lado de la persona se ve como un expediente quieto.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select e.iue, e.ultimo_chequeo_at, e.fallos,
                   extract(epoch from (now() - e.ultimo_chequeo_at)) / 3600
                       as horas
              from expedientes e
             where exists (select 1 from suscripciones s
                            where s.expediente_id = e.id and s.activa)
               and (e.ultimo_chequeo_at is null
                    or e.ultimo_chequeo_at < now() - %s * interval '1 hour')
             order by e.ultimo_chequeo_at asc nulls first
            """,
            (horas,),
        )
        return cur.fetchall()


def sedes_seguidas(conn):
    """Las sedes distintas de los expedientes con suscripción activa.

    Solo el nombre de la sede, que es una oficina y no un dato de nadie. Qué
    expediente está en cada una no sale de acá.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            select distinct e.sede
              from expedientes e
             where e.sede is not null
               and exists (select 1 from suscripciones s
                            where s.expediente_id = e.id and s.activa)
             order by e.sede
            """)
        return [fila[0] for fila in cur.fetchall()]

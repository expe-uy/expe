"""
SQL del resumen diario.

Lo que sale de acá es agregado: cuentas, no filas, sin direcciones ni
expedientes concretos. La excepción es `sin_consultar_hace_mucho`, que devuelve
las IUEs que el worker dejó de consultar: van solo al resumen de administración,
para mirarlas a mano. Si alguna vez se hace la página de métricas,
la misma regla: un listado de "expedientes con más consultas" deja de ser una
métrica y pasa a ser una vista sobre casos de personas.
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
    """Cuánto tarda el PJ en publicar un movimiento, medido con lo que ya hay.

    Cada movimiento guarda `fecha`
    —la que el PJ le pone— y `visto_at` —cuándo lo encontramos nosotros—. La
    resta es el retardo de publicación, y sale gratis.

    Es lo que dice si la
    ventana del worker está bien puesta: si el retardo típico es de un día, la
    primera corrida de la mañana es la que importa; si fuera de horas, la
    ventana tendría que ser otra.

    Solo movimientos no históricos. Los que entran por el alta o por la
    primera corrida traen `visto_at` de cuando la persona se suscribió, que no
    tiene nada que ver con cuándo el PJ los publicó: contarlos daría un
    retardo de meses que no significa nada.

    Devuelve None mientras no haya nada que medir, que es distinto de cero.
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
    """Expedientes con suscripción activa que llevan demasiado sin consultarse.

    Es la falla que no se ve. Un expediente que dejamos de consultar no
    produce ningún error: produce una pantalla que sigue mostrando lo de
    siempre, y del lado de la persona eso es indistinguible de un expediente
    quieto.

    No detecta que el PJ publique después de una consulta correcta. Detecta
    lo otro: el timer que no disparó, el proceso que murió, el expediente que
    se quedó atrás en el backoff.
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

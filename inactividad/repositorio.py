"""
SQL del job de inactividad.

Escribe en `suscripciones` y `envios`, y lee también `expedientes`, `tokens` y
`destinos`. No consulta al PJ: decide con lo que el
worker ya escribió.
"""

from psycopg.rows import dict_row

from worker import repositorio as worker_repositorio


def candidatos_aviso(conn, corte_movimiento, corte_aviso, corte_seguir, limite=500):
    """Suscripciones activas cuyo expediente está quieto hace demasiado.

    Los dos `not exists` son lo que evita el aviso repetido:

    - Sin el primero, un expediente quieto genera un aviso por día durante los
      `politicas.DIAS_HASTA_BAJA` que faltan para la baja.
    - Sin el segundo, alguien que contestó que sí lo quiere seguir recibiría
      el mismo aviso al día siguiente, porque contestar no mueve
      `ultimo_mov_at`.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select s.id as suscripcion_id, x.ultimo_mov_at
              from suscripciones s
              join expedientes x on x.id = s.expediente_id
             where s.activa
               and x.ultimo_mov_at is not null
               and x.ultimo_mov_at < %s
               and not exists (select 1 from envios e
                                where e.suscripcion_id = s.id
                                  and e.motivo = 'inactividad'
                                  and e.fecha_lote > %s)
               and not exists (select 1 from tokens t
                                where t.suscripcion_id = s.id
                                  and t.tipo = 'seguir'
                                  and t.usado_at is not null
                                  and t.usado_at > %s)
             order by s.id
             limit %s
            """,
            (corte_movimiento, corte_aviso, corte_seguir, limite),
        )
        return cur.fetchall()


def destinos_de(conn, suscripcion_id):
    """Los entregables. Uno sin verificar o bloqueado no entra: mandarle es
    quemar reputación de dominio."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select d.id
              from destinos d
              join suscripciones s on s.usuario_id = d.usuario_id
             where s.id = %s
               and d.verificado_at is not null
               and d.bloqueado_at is null
            """,
            (suscripcion_id,),
        )
        return cur.fetchall()


def encolar_aviso(conn, suscripcion_id, destino_id, fecha_lote):
    """El sender lo manda. Este job no manda nada.

    Es el encolado del worker con otro motivo: un solo `insert ... on conflict`,
    así el `where` del índice del tope diario se escribe en un solo lugar."""
    return worker_repositorio.encolar_envio(conn, suscripcion_id, destino_id,
                                            fecha_lote, worker_repositorio.MOTIVO_INACTIVIDAD)


def candidatos_baja(conn, corte_movimiento, corte_baja, limite=500):
    """Las que ya fueron avisadas, pasó el plazo y nadie contestó que sí.

    Se vuelve a exigir que el expediente siga quieto: si se movió entre el
    aviso y hoy, la persona está recibiendo novedades y darla de baja sería
    cortarle los avisos de un expediente vivo.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select distinct s.id as suscripcion_id
              from suscripciones s
              join expedientes x on x.id = s.expediente_id
              join envios e on e.suscripcion_id = s.id
                           and e.motivo = 'inactividad'
             where s.activa
               and x.ultimo_mov_at < %s
               and e.fecha_lote <= %s
               and not exists (select 1 from tokens t
                                where t.suscripcion_id = s.id
                                  and t.tipo = 'seguir'
                                  and t.usado_at is not null
                                  and t.usado_at >= e.fecha_lote)
             order by s.id
             limit %s
            """,
            (corte_movimiento, corte_baja, limite),
        )
        return cur.fetchall()


def dar_de_baja(conn, suscripcion_id):
    conn.execute("update suscripciones set activa = false where id = %s",
                 (suscripcion_id,))

"""
SQL del job de inactividad.

Escribe en `suscripciones` y `envios`, y lee también `expedientes`, `tokens` y
`destinos`. No consulta al PJ: decide con lo que el
worker ya escribió.
"""

from datetime import timedelta

from psycopg.rows import dict_row

import politicas

from worker import repositorio as worker_repositorio


# Los avisos de inactividad de la vuelta en curso que llegaron a mandarse: las fechas de lote de `envios` con motivo
# `inactividad`, `enviado`, posteriores al último movimiento del expediente (un movimiento empieza una vuelta nueva) y
# sin un «seguir» contestado desde ese aviso (contestar también la cierra). Es un fragmento correlacionado: espera `s`
# (suscripciones) y `x` (expedientes) afuera. Lo usan el job, para decidir el segundo aviso y la baja, y el sender, para
# saber si el aviso que arma es el segundo; está escrito una vez para que los dos no cuenten distinto.
CICLO = """
    select e.fecha_lote
      from envios e
     where e.suscripcion_id = s.id
       and e.motivo = 'inactividad'
       and e.estado = 'enviado'
       and e.fecha_lote > x.ultimo_mov_at
       and not exists (select 1 from tokens t
                        where t.suscripcion_id = s.id
                          and t.tipo = 'seguir'
                          and t.usado_at is not null
                          and t.usado_at >= e.fecha_lote)
"""


def candidatos_aviso(conn, corte_movimiento, corte_aviso, corte_seguir, limite=500):
    """Suscripciones activas quietas que todavía no recibieron los dos avisos; sirve para el primero y el segundo. No repite: un
    aviso en cola cuenta, quien contestó que sí no vuelve a recibirlo y con los dos mandados no sale un tercero.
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
               and (select count(distinct c.fecha_lote) from (""" + CICLO + """) c) < %s
             order by s.id
             limit %s
            """,
            (corte_movimiento, corte_aviso, corte_seguir, politicas.AVISOS_ANTES_DE_LA_BAJA, limite),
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
    """Las que recibieron los dos avisos (solo cuentan los `enviado`), pasó `DIAS_HASTA_BAJA` desde el último y nadie contestó que
    sí. Se vuelve a exigir que el expediente siga quieto.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select s.id as suscripcion_id
              from suscripciones s
              join expedientes x on x.id = s.expediente_id
              cross join lateral (select count(distinct c.fecha_lote) as avisos,
                                         max(c.fecha_lote) as ultimo
                                    from (""" + CICLO + """) c) ciclo
             where s.activa
               and x.ultimo_mov_at < %s
               and ciclo.avisos >= %s
               and ciclo.ultimo <= %s
             order by s.id
             limit %s
            """,
            (corte_movimiento, politicas.AVISOS_ANTES_DE_LA_BAJA, corte_baja, limite),
        )
        return cur.fetchall()


def fecha_de_baja(es_el_segundo, lote):
    """El día en que se deja de seguir, tal como lo dice el aviso del lote `lote`: `DIAS_HASTA_BAJA` después del
    segundo aviso, que el primero cuenta por adelantado. Si el segundo sale tarde, la fecha se corre para después, nunca
    para antes. Es la misma cuenta que hace `candidatos_baja` en SQL."""
    avisos_que_faltan = 1 if es_el_segundo else politicas.AVISOS_ANTES_DE_LA_BAJA
    return lote + avisos_que_faltan * timedelta(days=politicas.DIAS_HASTA_BAJA)


def dar_de_baja(conn, suscripcion_id):
    conn.execute("update suscripciones set activa = false where id = %s",
                 (suscripcion_id,))

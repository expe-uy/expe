"""
SQL del sender.

Toca solo la cola. No consulta al PJ ni escribe movimientos: si el proveedor
de mail falla, se reintenta el envío sin volver a molestar al Poder Judicial.
"""

import secrets

from psycopg.rows import dict_row

import politicas


# Qué envíos están listos para salir. Una sola definición para `reclamar` y
# para `hay_envios_esperando`: dos copias del mismo criterio divergen solas
# y ahí la cola que se cuenta no sería la que se despacha.
_LISTOS = """(estado = 'pendiente'
          or (estado = 'reintentar' and proximo_intento_at <= now()))"""


def hay_envios_esperando(conn):
    """True si quedan envíos listos para salir."""
    return conn.execute(
        f"select 1 from envios where {_LISTOS} limit 1").fetchone() is not None


def reclamar(conn, limite=politicas.MAX_ENVIOS_POR_CORRIDA):
    """Toma envíos pendientes y los marca `enviando` en la misma transacción.

    El `skip locked` deja correr dos senders en paralelo sin pisarse, y marcar
    ANTES de llamar al proveedor es lo que evita el mail duplicado: si el
    proceso muere entre "el proveedor aceptó" y "guardé el proveedor_id", la
    fila queda en `enviando` y no vuelve a la cola sola.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            update envios
               set estado = 'enviando'
             where id in (select id
                            from envios
                           where """ + _LISTOS + """
                           order by proximo_intento_at nulls first, id
                           limit %s
                             for update skip locked)
            returning id, suscripcion_id, destino_id, fecha_lote, motivo, intentos
            """,
            (limite,),
        )
        return cur.fetchall()


def reclamar_uno(conn, envio_id, canales):
    """Toma UN envío listo, el que la web acaba de encolar porque la persona lo
    está esperando, SOLO si su destino es de uno de `canales`.

    El mismo `_LISTOS` y el mismo `skip locked` que `reclamar`: si el sender lo
    tomó en el medio, esto devuelve None y no pasa nada. **El filtro por canal
    es lo que evita quemar la fila**: la web arma el transporte de correo y nada
    más, y un envío de Telegram reclamado ahí se marcaría fallido por «sin
    transporte» en vez de esperar al sender que sí lo tiene.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            update envios
               set estado = 'enviando'
             where id in (select id
                            from envios
                           where id = %s and """ + _LISTOS + """
                             and destino_id in (select id from destinos
                                                 where tipo = any(%s))
                             for update skip locked)
            returning id, suscripcion_id, destino_id, fecha_lote, motivo, intentos
            """,
            (envio_id, list(canales)),
        )
        return cur.fetchone()


def datos(conn, envio_id):
    """Todo lo que hace falta para armar el mail.

    R1: no se trae la carátula. No está en la tabla y no se consulta al PJ.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select e.id, e.fecha_lote, e.motivo,
                   s.id as suscripcion_id, s.alias, s.nivel, s.optin_at,
                   x.id as expediente_id, x.ultimo_mov_at, x.ultimo_chequeo_at, x.sede,
                   d.id as destino_id, d.tipo as destino_tipo,
                   d.valor as destino_valor, d.ultimo_msg_at,
                   s.usuario_id
              from envios e
              join suscripciones s on s.id = e.suscripcion_id
              join expedientes  x on x.id = s.expediente_id
              join destinos     d on d.id = e.destino_id
             where e.id = %s
            """,
            (envio_id,),
        )
        return cur.fetchone()


def movimientos_del_lote(conn, expediente_id, fecha_lote, tz, optin_at=None):
    """Los movimientos que entraron ese día.

    Se agrupa por `visto_at`, o sea cuándo los vimos nosotros, y no por
    `fecha`: el PJ carga varios días juntos, y lo que junta el aviso es la
    corrida, no la fecha del movimiento.

    Con `optin_at` (cuándo se suscribió ESTA persona) solo entra lo visto desde
    entonces: lo que ya vio en su alta no se le repite en el aviso del mismo día.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select fecha, tipo, decreto
              from movimientos
             where expediente_id = %s
               and not historico
               and (visto_at at time zone %s)::date = %s
               and (%s::timestamptz is null or visto_at >= %s::timestamptz)
             -- Dentro del día, por la posición: el `id` es el orden de
             -- inserción, que se equivoca el día que un día recibe
             -- movimientos en dos consultas. `nulls last` por las filas
             -- que no tienen posición.
             order by fecha, posicion nulls last, id desc
            """,
            (expediente_id, tz, fecha_lote, optin_at, optin_at),
        )
        return cur.fetchall()



def tipos_del_ultimo_dia(conn, expediente_id):
    """Los tipos del último día con movimientos guardados.

    El último día y no el último movimiento, a propósito: el web service no da
    hora y el orden dentro de la fecha es el de su lista, que no es un dato
    nuestro. Preguntar "¿el último día pasó por Archivo?" no
    depende de ese orden; "¿el último movimiento es Archivo?" sí.

    Incluye los históricos: acá no se está armando un aviso de novedades sino
    mirando en qué estado quedó el expediente, y un expediente que se dio de
    alta ya archivado tiene ese pase entre lo que vino en la primera carga.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select tipo
              from movimientos
             where expediente_id = %s
               and fecha = (select max(fecha) from movimientos
                             where expediente_id = %s)
            """,
            (expediente_id, expediente_id),
        )
        return [f["tipo"] for f in cur.fetchall()]

def crear_token(conn, suscripcion_id, tipo, vence_at, envio_id=None):
    """`envio_id` ata el token al aviso que lo mandó.

    Es lo que hace que el link abra el lote de SU aviso y no lo último que
    pasó: alguien que entra tres semanas después va a leer la resolución que
    le avisamos, no otra. Confundir dos resoluciones de un expediente no es un
    detalle de interfaz.
    """
    token = secrets.token_urlsafe(32)
    conn.execute(
        "insert into tokens (token, suscripcion_id, envio_id, tipo, vence_at)"
        " values (%s, %s, %s, %s, %s)",
        (token, suscripcion_id, envio_id, tipo, vence_at),
    )
    return token


def token_de_baja(conn, suscripcion_id):
    """Uno solo por suscripción, reusado siempre.

    No vence y es idempotente: un unsubscribe que falla se
    convierte en denuncia de spam, que cuesta más que cualquier cosa que el
    token estuviera protegiendo.
    """
    cur = conn.execute(
        "select token from tokens where suscripcion_id = %s and tipo = 'baja'"
        " limit 1",
        (suscripcion_id,),
    )
    fila = cur.fetchone()
    if fila:
        return fila[0]
    return crear_token(conn, suscripcion_id, "baja", None)


def marcar_enviado(conn, envio_id, proveedor_id):
    conn.execute(
        "update envios set estado = 'enviado', proveedor_id = %s, error = null"
        " where id = %s",
        (proveedor_id, envio_id),
    )


def marcar_reintento(conn, envio_id, error, espera):
    """Rebote blando: vuelve a la cola cuando pase la espera."""
    conn.execute(
        "update envios"
        "   set estado = 'reintentar',"
        "       intentos = intentos + 1,"
        "       proximo_intento_at = now() + %s,"
        "       error = %s"
        " where id = %s",
        (espera, error[:500], envio_id),
    )


def marcar_fallido(conn, envio_id, error):
    conn.execute(
        "update envios set estado = 'fallido', intentos = intentos + 1,"
        " error = %s where id = %s",
        (error[:500], envio_id),
    )


def marcar_descartado(conn, envio_id, detalle):
    """No hubo nada que mandar. NO es un fallo, y por eso tiene estado propio:
    contarlo como rebote arruina la única métrica que dice si el mail llega.

    El detalle va en `error` por no agregar una columna para un solo texto.
    """
    conn.execute(
        "update envios set estado = 'descartado', error = %s where id = %s",
        (detalle[:500], envio_id),
    )


def marcar_ultimo_mensaje(conn, destino_id):
    """Sella `destinos.ultimo_msg_at`.

    Sostiene el límite de 1 mensaje por segundo por chat de Telegram. Vive en
    la base y no en memoria del proceso porque dos senders corriendo a la vez
    tendrían cada uno su propio "último mensaje" y entre los dos pasarían el
    límite sin que ninguno lo viera.
    """
    conn.execute(
        "update destinos set ultimo_msg_at = now() where id = %s",
        (destino_id,),
    )


def bloquear_destino(conn, destino_id):
    """Rebote duro. Seguir mandando a una dirección muerta quema la
    reputación del dominio."""
    conn.execute(
        "update destinos set bloqueado_at = now() where id = %s and bloqueado_at is null",
        (destino_id,),
    )


def bloquear_por_direccion(conn, direccion):
    """Rebote permanente o queja que SES avisó DESPUÉS de aceptar el envío.

    Llega por SNS a `web/ses.py`. Va por dirección y no por el id del envío,
    porque el mail de verificación del alta no pasa por `envios`. Devuelve
    cuántos destinos bloqueó: 0 si la dirección no es de nadie o ya estaba
    bloqueada, que es lo que hace idempotente la reentrega de SNS.
    """
    cur = conn.execute(
        "update destinos set bloqueado_at = now()"
        " where tipo = 'email' and lower(valor) = lower(%s)"
        "   and bloqueado_at is null",
        (direccion,),
    )
    return cur.rowcount

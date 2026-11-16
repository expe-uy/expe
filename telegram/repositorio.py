"""
SQL del adaptador de Telegram.

Lo único propio del canal es cómo se identifica a la persona: el `chat_id`
la identifica, y el bot nunca ve su teléfono salvo que lo comparta.
"""


PREFIJO = "telegram:"


def usuario_por_chat(conn, chat_id):
    fila = conn.execute(
        "select usuario_id from destinos where tipo = 'telegram' and valor = %s",
        (str(chat_id),)).fetchone()
    return fila[0] if fila else None


def crear_usuario_con_chat(conn, chat_id, optin_texto):
    """Usuario y destino, en el momento del /start.

    A diferencia del alta por mail, acá no hay tabla de pendientes ni link de
    verificación: un `chat_id` no se puede escribir, existe únicamente porque
    esa persona le habló al bot. La identidad está probada por el acto.
    """
    usuario_id = conn.execute(
        "insert into usuarios default values returning id").fetchone()[0]
    conn.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at, optin_texto)"
        " values (%s, 'telegram', %s, now(), %s)",
        (usuario_id, str(chat_id), optin_texto))
    return usuario_id


def update_ya_visto(conn, update_id):
    """True si ya lo procesamos. `update_id` es monótono creciente.

    El prefijo deja dicho de qué canal es cada clave: la tabla es genérica
    (`message_id`), y un número suelto no dice de dónde vino.
    """
    cur = conn.execute(
        "insert into webhooks_vistos (message_id) values (%s)"
        " on conflict (message_id) do nothing",
        (f"{PREFIJO}{update_id}",))
    return cur.rowcount == 0


def pertenece(conn, usuario_id, suscripcion_id):
    """El `callback_data` viene del cliente y no es confiable.

    Sin esta validación, cualquiera que edite el dato de un botón puede dar de
    baja o cambiarle el nivel a la suscripción de otra persona.
    """
    return conn.execute(
        "select 1 from suscripciones where id = %s and usuario_id = %s",
        (suscripcion_id, usuario_id)).fetchone() is not None

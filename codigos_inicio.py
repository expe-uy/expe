"""Los códigos de un solo uso del «Iniciar» de Telegram.

Solo si la persona toca «Seguir por Telegram» (un POST propio de ese botón, no el de la búsqueda) la web valida de nuevo lo que
escribió (un número de expediente o un nombre) y deja un código; el enlace al bot lleva `?start=c_<código>`, sin la IUE ni el nombre.
El bot canjea el código una sola vez y retoma el pedido donde estaba.

Los límites: 15 minutos, se borra al usar y limpieza cada hora. El código vence a los 15 minutos, la
fila se BORRA al canjearla (no se marca usada) y el mantenimiento, que corre cada hora, borra toda fila de más de 15 minutos: ninguna
vive más de 75. Nunca se guarda junto a un correo, una IP ni una cuenta. El código y el dato nunca van a un log (R8: el nombre nunca).
"""

import json
import re
import secrets

import politicas

PREFIJO = "c_"
EXPEDIENTE, EDICTOS = "expediente", "edictos"
_FORMA = re.compile(r"^c_([A-Za-z0-9_-]{43})$")


def en_el_start(parametro):
    """El código dentro del parámetro de un `/start`, o None si no tiene la forma. Distingue mayúsculas: el código las usa."""
    encontrado = _FORMA.match(parametro or "")
    return encontrado.group(1) if encontrado else None


def crear(conn, tipo, dato, ahora):
    """Un código nuevo para un pedido YA validado, o None si hay demasiados vivos (la tabla tiene techo). Solo se llama desde el POST del botón."""
    borrar_vencidos(conn, ahora)
    vivos = conn.execute("select count(*) from codigos_inicio").fetchone()[0]
    if vivos >= politicas.TOPE_CODIGOS_INICIO:
        return None
    codigo = secrets.token_urlsafe(32)
    conn.execute(
        "insert into codigos_inicio (codigo, tipo, dato, creado_at) values (%s, %s, %s, %s)",
        (codigo, tipo, dato, ahora))
    return codigo


def crear_de_expediente(conn, iue, ahora):
    return crear(conn, EXPEDIENTE, iue, ahora)


def crear_de_nombre(conn, apellidos, nombres, ahora):
    dato = json.dumps({"apellidos": apellidos, "nombres": nombres}, ensure_ascii=False)
    return crear(conn, EDICTOS, dato, ahora)


def canjear(conn, codigo, ahora):
    """`(tipo, dato)` si el código vale, y lo BORRA de la tabla; None si está vencido, ya canjeado o no existe (sin decir cuál)."""
    fila = conn.execute(
        "delete from codigos_inicio where codigo = %s and creado_at > %s - make_interval(mins => %s) returning tipo, dato",
        (codigo, ahora, politicas.MINUTOS_CODIGO_INICIO)).fetchone()
    if fila is None:
        # Un código vencido que alguien intenta usar se borra igual: no queda esperando a la limpieza.
        conn.execute("delete from codigos_inicio where codigo = %s", (codigo,))
        return None
    tipo, dato = fila[0], fila[1]
    if tipo == EDICTOS:
        dato = json.loads(dato)
    return tipo, dato


def borrar_vencidos(conn, ahora):
    """Se borra toda fila de más de 15 minutos; con el mantenimiento horario ninguna pasa de 75. Devuelve cuántas."""
    cur = conn.execute(
        "delete from codigos_inicio where creado_at <= %s - make_interval(mins => %s)",
        (ahora, politicas.MINUTOS_CODIGO_INICIO))
    return cur.rowcount

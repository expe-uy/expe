"""Códigos de un solo uso de «Seguir por Telegram»: el enlace al bot lleva `?start=c_<código>`, sin IUE ni nombre, y el bot lo
canjea una vez.
Vencen a los 15 minutos, la fila se borra al canjear y el mantenimiento horario borra las viejas. No se guardan junto a un
correo, IP o cuenta, y nunca van a un log (R8).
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

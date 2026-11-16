"""El registro corto de las búsquedas sin cuenta. La IP de TODA búsqueda, 48 horas; 90 días si salta una alerta.

Las IP se guardan un par de días porque sin ellas no se puede rastrear el comportamiento de un ataque.
Es el registro del que se sacan conclusiones forenses (qué IP, a qué ritmo, desde qué subred), y por eso NO lleva el nombre ni la IUE buscados: esos solo existen, cifrados,
para las conexiones y subredes marcadas (`ataques.py`). Las cabeceras van en un sobre cifrado con la clave pública; sin clave el sobre queda vacío (la IP, la hora, el
User-Agent y la cadencia se guardan igual).

LAS ALERTAS (`alertar`) hacen dos cosas: las filas de las últimas 48 horas pasan a conservarse 90 días (`conservar_hasta`) y, una vez por día, el aviso crítico lo dice,
sin ninguna IP. Nunca falla el pedido: cualquier error se loguea por su clase.
"""
import ipaddress
import json
import logging
from datetime import timedelta

import ataques
import metricas
import politicas
import sobre_sellado

log = logging.getLogger("registro_busquedas")

ALERTA_UMBRAL_DIA = "umbral_del_dia"
ALERTA_TECHO = "techo_del_dia"
ALERTA_CONEXION = "conexion_marcada"
ALERTA_SUBRED = "subred_marcada"


def subred(ip):
    """La subred para contar: /24 en IPv4 y /48 en IPv6 (más ancha que el /64 de la conexión). Lo que no es una dirección queda como vino."""
    try:
        d = ipaddress.ip_address(ip)
    except ValueError:
        return ip or "?"
    if d.version == 6 and d.ipv4_mapped:
        d = d.ipv4_mapped
    return str(ipaddress.ip_network(f"{d}/{24 if d.version == 4 else 48}", strict=False))


def registrar(conn, ahora, ip, tipo, resultado, user_agent=None, cabeceras=None, prueba_resuelta=None, clave=None):
    """Una fila por búsqueda, SIN el nombre ni la IUE. Nunca levanta; devuelve True si guardó."""
    try:
        with conn.transaction():
            return _registrar(conn, ahora, ip, tipo, resultado, user_agent, cabeceras, prueba_resuelta, clave)
    except Exception as e:  # Solo la clase
        log.warning("registro corto falló: %s", type(e).__name__)
        _contar_falla(conn, ahora, metricas.REGISTRO_NO_GRABADO)
        return False


def _registrar(conn, ahora, ip, tipo, resultado, user_agent, cabeceras, prueba_resuelta, clave):
    previo = conn.execute("select max(momento) from registro_busquedas where ip = %s and momento > %s",
                          (ataques._completa(ip), ahora - timedelta(hours=politicas.HORAS_REGISTRO_BUSQUEDAS))).fetchone()[0]
    intervalo = (ahora - previo).total_seconds() if previo else None
    clave = clave if clave is not None else ataques.clave_publica()
    sobre = None
    if clave and cabeceras:
        sobre = sobre_sellado.sellar(clave, json.dumps(
            {k: v for k, v in cabeceras.items() if k.lower() not in ataques.CABECERAS_EXCLUIDAS}, ensure_ascii=False).encode("utf-8"))
    hay_alerta = conn.execute("select 1 from registro_alertas where dia = %s", (ahora.date(),)).fetchone() is not None
    conservar = ahora + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA) if hay_alerta else None
    conn.execute(
        """insert into registro_busquedas (tipo, ip, red, subred, momento, intervalo_s, user_agent, sobre, prueba_resuelta, resultado, conservar_hasta)
           values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (tipo, ataques._completa(ip), ataques._red(ip), subred(ip), ahora, intervalo, (user_agent or "")[:300] or None, sobre,
         prueba_resuelta, resultado, conservar))
    return True


def _contar_falla(conn, ahora, clave):
    """Una falla del registro no puede ser silenciosa: se cuenta, y el resumen diario alerta. Si ni contar se puede, queda el log."""
    try:
        metricas.contar(conn, ahora.date(), clave)
    except Exception as e:
        log.warning("registro corto: tampoco se pudo contar la falla: %s", type(e).__name__)


def _avisar(mensaje):
    import alertas
    try:
        alertas.avisar(mensaje)
    except Exception as e:
        log.warning("registro corto: no se pudo mandar el aviso: %s", type(e).__name__)


def alertar(conn, ahora, motivo, avisar=None):
    """Salta una alerta: las filas de las últimas 48 horas y las que vengan hoy se conservan 90 días. El aviso crítico sale UNA vez por día, sin IP.

    Devuelve True si fue la primera alerta del día. Nunca levanta."""
    try:
        with conn.transaction():
            primera = conn.execute("select 1 from registro_alertas where dia = %s limit 1", (ahora.date(),)).fetchone() is None
            conn.execute("insert into registro_alertas (dia, motivo, momento) values (%s, %s, %s) on conflict do nothing", (ahora.date(), motivo, ahora))
            conn.execute(
                """update registro_busquedas set conservar_hasta = %s
                    where momento >= %s and (conservar_hasta is null or conservar_hasta < %s)""",
                (ahora + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA), ahora - timedelta(hours=politicas.HORAS_REGISTRO_BUSQUEDAS),
                 ahora + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA)))
            if primera:
                metricas.contar(conn, ahora.date(), metricas.REGISTRO_ALERTA)
        if primera:
            (avisar or _avisar)(
                f"Búsquedas sin cuenta: saltó una alerta ({motivo.replace('_', ' ')}) a las {ahora:%H:%M}. Se conserva por "
                f"{politicas.ATAQUES_DIAS_DE_VIDA} días el registro de las últimas {politicas.HORAS_REGISTRO_BUSQUEDAS} horas (IP, subred y cadencia). "
                f"Se lee con scripts/leer_ataques.py.")
        return primera
    except Exception as e:
        log.warning("registro corto: la alerta falló: %s", type(e).__name__)
        _contar_falla(conn, ahora, metricas.REGISTRO_ALERTA_NO_GRABADA)
        return False


def borrar_vencidos(conn, ahora):
    """Mantenimiento: lo de más de 48 horas, salvo lo que una alerta conserva (90 días) o lo marcado «denuncia». Devuelve cuántas filas."""
    n = conn.execute(
        """delete from registro_busquedas where momento < %s and not denuncia and (conservar_hasta is null or conservar_hasta < %s)""",
        (ahora - timedelta(hours=politicas.HORAS_REGISTRO_BUSQUEDAS), ahora)).rowcount
    conn.execute("delete from registro_alertas where dia < %s", ((ahora - timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA)).date(),))
    return n

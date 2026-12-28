#!/usr/bin/env python3
"""El reintento cada `politicas.MINUTOS_REINTENTO_PJ` mientras una fuente del Poder Judicial está caída. Por cada fuente a la que
le toca prueba hace una consulta: el expediente que más tiempo lleva fallando (si contesta, se les saca la espera a los que
fallaron) o la publicación del día no leído más viejo, sin gastar intentos en `edictos_dias` (si contesta, corre `bajar`).
`fuentes_pj.reclamar_prueba` asegura una sola prueba por fuente. Tras volver, el worker puede tardar hasta una hora.
  DATABASE_URL=postgresql://... python3 -m reintento_pj
"""

import logging
import os
import sys
from datetime import datetime

import archivo_edictos
import fuentes_pj
import maquina
import politicas
from worker import chequeo
from worker import repositorio as repo

log = logging.getLogger("reintento_pj")


def _estado_ok(conn, fuente):
    """True si la fuente quedó sin fallas seguidas (la prueba salió bien)."""
    return fuentes_pj.fallando_desde(conn, fuente) is None


def probar_expedientes(conn, sesion, ahora):
    if not fuentes_pj.reclamar_prueba(conn, fuentes_pj.EXPEDIENTES, ahora):
        return "no toca"
    desde = fuentes_pj.fallando_desde(conn, fuentes_pj.EXPEDIENTES)
    exp = repo.expediente_caido(conn)
    if exp is None:
        return "nada pendiente"
    chequeo.procesar(conn, sesion, exp, ahora.date())
    if not _estado_ok(conn, fuentes_pj.EXPEDIENTES):
        return "sigue caída"
    fuentes_pj.liberar_expedientes(conn, desde)
    return "volvió"


def probar_edictos(conn, sesion, ahora, carpeta=None, crear_cliente=None):
    if not fuentes_pj.reclamar_prueba(conn, fuentes_pj.EDICTOS, ahora):
        return "no toca"
    fila = conn.execute("select min(fecha) from edictos_dias where estado = 'no_leida'").fetchone()
    if not fila or fila[0] is None:
        return "nada pendiente"
    crear_cliente = crear_cliente or archivo_edictos.Cliente
    cliente = crear_cliente(sesion)
    estado, _, _ = cliente.publicacion(fila[0])
    if estado in (archivo_edictos.LEIDA, archivo_edictos.SIN_PUBLICACION):
        fuentes_pj.registrar(conn, fuentes_pj.EDICTOS, fuentes_pj.OK, ahora)
        archivo_edictos.bajar(conn, crear_cliente(sesion),
                              carpeta or archivo_edictos.directorio(), ahora.date())
        return "volvió"
    fuentes_pj.registrar(conn, fuentes_pj.EDICTOS,
                         cliente.ultimo_tipo or fuentes_pj.ERROR, ahora)
    return "sigue caída"


def paso(conn, sesion, ahora=None, carpeta=None, crear_cliente=None):
    """Una pasada: una prueba por fuente que le toque. Devuelve qué pasó con cada una."""
    ahora = ahora or datetime.now(politicas.TZ)
    return {fuentes_pj.EXPEDIENTES: probar_expedientes(conn, sesion, ahora),
            fuentes_pj.EDICTOS: probar_edictos(conn, sesion, ahora, carpeta, crear_cliente)}


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    codigo = maquina.exigir_instancia()
    if codigo:
        return codigo
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    import psycopg
    import requests
    chequeo.identificar_user_agent()
    with psycopg.connect(dsn, autocommit=True) as conn, requests.Session() as sesion:
        with archivo_edictos.candado(conn) as tomado:
            # El candado de la bajada de edictos: si la está corriendo otro proceso, no se pisa
            if not tomado:
                log.info("reintento_pj: la bajada de edictos está corriendo; sale")
                return 0
            log.info("reintento_pj: %s", paso(conn, sesion))
    return 0


if __name__ == "__main__":
    sys.exit(main())

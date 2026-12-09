#!/usr/bin/env python3
"""
Job de inactividad.

Avisa cuando un expediente lleva quieto `politicas.MESES_INACTIVIDAD`; si nadie
contesta que lo quiere seguir, manda un segundo aviso `politicas.DIAS_HASTA_BAJA`
después, y solo sin respuesta a los dos da de baja la suscripción, otros
`DIAS_HASTA_BAJA` más tarde. Por qué el plazo es largo está junto a la constante, en
`politicas.py`: dar de baja una causa viva es el peor error posible acá.

Proceso aparte, con cadencia diaria. No es un paso del worker: la cadencia es
otra, y mezclado un bug de inactividad podría frenar el chequeo.

Este job NO manda mails. Encola en `envios` y el sender manda.

Uso:
    DATABASE_URL=postgresql://... python3 -m inactividad.job
"""

import argparse
import calendar
import logging
import os
import sys
from datetime import date, datetime, time, timedelta

import psycopg

import metricas
import politicas
from inactividad import repositorio as repo

log = logging.getLogger("inactividad")


def restar_meses(fecha, meses):
    """Resta meses cuidando el desborde de día: el 31 de marzo menos un mes
    es el 28 o 29 de febrero, no una fecha inválida."""
    total = fecha.year * 12 + (fecha.month - 1) - meses
    anio, mes = divmod(total, 12)
    mes += 1
    return date(anio, mes, min(fecha.day, calendar.monthrange(anio, mes)[1]))


def correr(conn, hoy=None, limite=500):
    hoy = hoy or datetime.now(politicas.TZ).date()
    corte_movimiento = restar_meses(hoy, politicas.MESES_INACTIVIDAD)
    corte_plazo = hoy - timedelta(days=politicas.DIAS_HASTA_BAJA)
    # `usado_at` es timestamptz: el corte de "contestó que sí hace poco" se
    # compara contra la misma ventana de inactividad.
    corte_seguir = datetime.combine(corte_movimiento, time.min,
                                    tzinfo=politicas.TZ)

    # Las bajas van primero. Los dos SQL ya se excluyen por el conteo de avisos
    # mandados (menos de dos para avisar, dos para la baja); el orden es la
    # segunda red: una suscripción dada de baja deja de estar activa y no
    # recibe un aviso en la misma corrida.
    bajas = 0
    for fila in repo.candidatos_baja(conn, corte_movimiento, corte_plazo, limite):
        repo.dar_de_baja(conn, fila["suscripcion_id"])
        bajas += 1
    if bajas:
        metricas.contar(conn, hoy, metricas.BAJAS_INACTIVIDAD, bajas)
        log.info("suscripciones dadas de baja por inactividad: %d", bajas)

    avisados = 0
    for fila in repo.candidatos_aviso(conn, corte_movimiento, corte_plazo,
                                      corte_seguir, limite):
        for destino in repo.destinos_de(conn, fila["suscripcion_id"]):
            if repo.encolar_aviso(conn, fila["suscripcion_id"], destino["id"], hoy):
                avisados += 1
    if avisados:
        log.info("avisos de inactividad encolados: %d", avisados)

    return {"bajas": bajas, "avisos": avisados}


def main():
    argparse.ArgumentParser(description="Job de inactividad.").parse_args()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1

    with psycopg.connect(dsn, autocommit=True) as conn:
        total = correr(conn)
    log.info("listo: %s", total)
    return 0


if __name__ == "__main__":
    sys.exit(main())

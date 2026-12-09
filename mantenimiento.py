#!/usr/bin/env python3
"""
Barrido periódico.

Borra lo que venció: las altas pendientes, las audiencias que ya pasaron, el registro de ataques y el
registro corto, y los contadores por hora. Corre aparte de
todo lo demás, con cadencia horaria, porque el plazo de confirmación es de
horas y no de días.

Por qué existe en vez de barrer solo de forma oportunista: si nadie usa el
formulario durante una semana, las filas de esa semana se quedan igual. Y la
tabla de altas pendientes guarda direcciones y expedientes de gente que no es usuaria de nada y
que puede no haber pedido esto nunca. Sin barrido, la protección contra ocupar
una casilla ajena se convierte con el tiempo en el rastro que queríamos evitar.

Uso:
    DATABASE_URL=postgresql://... python3 -m mantenimiento
"""

import argparse
import logging
import os
import sys
from datetime import datetime, timedelta

import psycopg

import ataques
import registro_busquedas
import audiencias_db
import codigos_inicio
import metricas
import politicas
import topes
from web import repositorio as repo

log = logging.getLogger("mantenimiento")


VENCIDAS = metricas.ALTAS_VENCIDAS


def barrer(conn, ahora=None):
    ahora = ahora or datetime.now(politicas.TZ)
    # Se borra pasada la gracia, no al vencer: durante la gracia el link
    # vencido todavía sirve para reofrecer el mismo expediente en un clic.
    corte = ahora - timedelta(hours=politicas.HORAS_GRACIA_ALTA)
    borradas = repo.borrar_altas_vencidas(conn, corte)
    if borradas:
        # Contador diario agregado: cuántas se pidieron y nunca se
        # confirmaron. Sirve para revisar el plazo más adelante con datos, y
        # no guarda de quién ni de qué expediente era ninguna.
        metricas.contar(conn, ahora.date(), VENCIDAS, borradas)
        log.info("altas pendientes vencidas borradas: %d", borradas)
    # Una audiencia cuya fecha pasó se borra con sus recordatorios.
    pasadas = audiencias_db.borrar_pasadas(conn, ahora.date())
    if pasadas:
        log.info("audiencias pasadas borradas: %d", pasadas)
    # Los códigos del «Iniciar» de Telegram vencidos: el mantenimiento corre cada hora, así que ninguno vive más de 75 minutos.
    codigos = codigos_inicio.borrar_vencidos(conn, ahora)
    if codigos:
        log.info("códigos de inicio vencidos borrados: %d", codigos)
    # El registro de ataques se borra a los 90 días, salvo lo marcado «denuncia».
    atq = ataques.borrar_vencidos(conn, ahora)
    if atq:
        log.info("registro de ataques vencido borrado: %d", atq)
    # El registro corto: 48 horas, salvo lo que una alerta conserva (90 días) o lo marcado «denuncia».
    corto = registro_busquedas.borrar_vencidos(conn, ahora)
    if corto:
        log.info("registro corto de búsquedas vencido borrado: %d", corto)
    return {VENCIDAS: borradas}


def main():
    argparse.ArgumentParser(description="Barrido periódico.").parse_args()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1

    with psycopg.connect(dsn, autocommit=True) as conn:
        total = barrer(conn)
        # Los contadores por hora de `topes.py`: cuántas veces, sin qué.
        total["topes_por_hora"] = topes.barrer(conn)
    log.info("listo: %s", total)
    return 0


if __name__ == "__main__":
    sys.exit(main())

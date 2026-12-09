#!/usr/bin/env python3
"""
El último día en que cada cuenta hizo algo por su cuenta, para el parte de la noche: cuántos usuarios estuvieron activos.

`usuarios.ultima_actividad_dia` es una fecha sola, sin hora y sin historia: cada interacción la pisa con el día de hoy, y borrar la
cuenta la borra con la fila. Los totales del día van a `metricas_diarias`, que es un agregado.

ES ADITIVA Y DE UN PASO: una columna nula, que el código desplegado no nombra (no es `not null`). Es idempotente
(`if not exists`). CÓMO SE REVIERTE: `REVERTIR` (borra la columna; el código anterior no la usa).

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/039_actividad_del_dia.py
"""

import os
import sys

APLICADA = ("select exists (select from information_schema.columns where table_schema = 'public' "
            "and table_name = 'usuarios' and column_name = 'ultima_actividad_dia')")
SENTENCIAS = [
    "alter table usuarios add column if not exists ultima_actividad_dia date",
]

REVERTIR = "alter table usuarios drop column if exists ultima_actividad_dia"


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            for sentencia in SENTENCIAS:
                conn.execute(sentencia)
    print("listo: el día de la última actividad de cada cuenta (solo la fecha)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

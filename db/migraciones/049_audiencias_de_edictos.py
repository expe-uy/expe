#!/usr/bin/env python3
"""
De dónde salió una audiencia: de una resolución o de un edicto del expediente.

Los textos de la audiencia nombran su origen («la resolución del…», «el edicto publicado el…»): sin esto dirían resolución de una
que salió de un edicto. De un edicto entra solo fecha, hora y el día en que se publicó (R7), y solo de lo que alguien sigue.

ES ADITIVA Y DE UN PASO: una columna con valor por defecto; el código anterior no la nombra. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra la columna). Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/049_audiencias_de_edictos.py
"""

import os
import sys

APLICADA = ("select exists (select 1 from information_schema.columns where table_schema = 'public' "
            "and table_name = 'audiencias' and column_name = 'de_edicto')")
SENTENCIAS = [
    "alter table audiencias add column if not exists de_edicto boolean not null default false",
]

REVERTIR = "alter table audiencias drop column if exists de_edicto"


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
    print("listo: de dónde salió cada audiencia")
    return 0


if __name__ == "__main__":
    sys.exit(main())

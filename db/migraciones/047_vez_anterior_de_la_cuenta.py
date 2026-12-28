#!/usr/bin/env python3
"""
Cuándo se abrió la cuenta la vez anterior.

`tokens_cuenta.usado_antes_at` es la visita anterior a `usado_at`. La cuenta lo muestra al pie («La última vez que se abrió fue el…»)
para que la persona note si alguien más entró con su enlace. Es solo una fecha y hora: ni quién, ni desde dónde.

ES ADITIVA Y DE UN PASO: una columna que admite nulo; el código anterior no la nombra. No rellena nada: hasta la segunda visita, la
página no muestra la línea. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra la columna; se pierde solo esa fecha). Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/047_vez_anterior_de_la_cuenta.py
"""

import os
import sys

APLICADA = ("select exists (select 1 from information_schema.columns where table_schema = 'public' "
            "and table_name = 'tokens_cuenta' and column_name = 'usado_antes_at')")
SENTENCIAS = [
    "alter table tokens_cuenta add column if not exists usado_antes_at timestamptz",
]

REVERTIR = "alter table tokens_cuenta drop column if exists usado_antes_at"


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
    print("listo: la visita anterior de cada cuenta")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
Suma `conversaciones.intentos` en una base que ya existe (sección 8: una
pregunta abierta no deja enganchado a nadie).

Es idempotente (`add column if not exists`), así que sigue valiendo lo que dice
`db/migraciones/__init__.py`: no hace falta registro de migraciones. La columna
es la de `db/schema.sql`, y un test de integración cruza las dos.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/004_conversaciones_intentos.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'conversaciones' and column_name = 'intentos')"""

DDL = ("alter table conversaciones "
       "add column if not exists intentos int not null default 0")


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(DDL)
    print("listo: conversaciones.intentos existe")
    return 0


if __name__ == "__main__":
    sys.exit(main())

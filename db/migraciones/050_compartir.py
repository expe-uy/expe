#!/usr/bin/env python3
"""
El enlace para compartir: deja mirar un resumen de la cuenta, sin poder cambiar nada.

Va en su propia tabla y no en `tokens_cuenta`: así ninguna ruta que cambia algo lo reconoce. Uno por cuenta; se va con ella.

ES ADITIVA Y DE UN PASO: una tabla nueva que el código anterior no nombra. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra la tabla y con ella los enlaces compartidos). Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/050_compartir.py
"""

import os
import sys

APLICADA = "select to_regclass('public.tokens_compartir') is not null"
SENTENCIAS = [
    "create table if not exists tokens_compartir ("
    " token text primary key,"
    " usuario_id bigint not null unique references usuarios(id) on delete cascade,"
    " creado_at timestamptz not null default now())",
    # EL PERMISO VA CON LA TABLA (13/10/2026).
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on tokens_compartir to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists tokens_compartir"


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
    print("listo: el enlace para compartir")
    return 0


if __name__ == "__main__":
    sys.exit(main())

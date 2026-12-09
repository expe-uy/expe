#!/usr/bin/env python3
"""
Las bajas de nombre vigilado, sin el nombre: dejar de vigilar uno y anotar otro cuenta como un cambio de nombre (R8, medida 3).

`edictos_bajas_nombre` guarda la cuenta y el momento de cada nombre que dejó de vigilar, y nada más: ni el nombre ni el alias. Al anotar un
nombre, una baja de los últimos `DIAS_VENTANA_CAMBIOS_NOMBRE` días se consume y suma un cambio en `edictos_cambios_nombre`.

ES ADITIVA: una tabla nueva, ninguna columna de una tabla vieja, así que el código desplegado ni la nombra. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra la tabla; el código anterior no la usa).

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/038_bajas_de_nombre.py
"""

import os
import sys

APLICADA = ("select exists (select from information_schema.tables "
            "where table_schema = 'public' and table_name = 'edictos_bajas_nombre')")
SENTENCIAS = [
    """create table if not exists edictos_bajas_nombre (
         usuario_id  bigint not null references usuarios(id) on delete cascade,
         borrado_at  timestamptz not null default now()
       )""",
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on edictos_bajas_nombre to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists edictos_bajas_nombre"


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
    print("listo: bajas de nombre vigilado (la cuenta y el momento; nunca el nombre)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

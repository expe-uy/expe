#!/usr/bin/env python3
"""
El segundo nombre y el segundo apellido de un nombre que se busca en los edictos.

La persona los confirma desde un edicto que es suyo, y con eso no se le avisa de los que dicen otro. Son parte de su propio nombre.

ES ADITIVA Y DE UN PASO: dos columnas que admiten nulo; el código anterior no las nombra. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra las columnas; se pierde solo eso). Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/048_precisar_nombre.py
"""

import os
import sys

APLICADA = ("select exists (select 1 from information_schema.columns where table_schema = 'public' "
            "and table_name = 'edictos_seguimientos' and column_name = 'segundo_apellido')")
SENTENCIAS = [
    "alter table edictos_seguimientos add column if not exists segundo_nombre text",
    "alter table edictos_seguimientos add column if not exists segundo_apellido text",
]

REVERTIR = "alter table edictos_seguimientos drop column if exists segundo_nombre, drop column if exists segundo_apellido"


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
    print("listo: el segundo nombre y apellido de los nombres buscados")
    return 0


if __name__ == "__main__":
    sys.exit(main())

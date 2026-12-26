#!/usr/bin/env python3
"""
Cuándo se buscó por última vez cada nombre vigilado.

`edictos_seguimientos.revisado_at` lo pone la tanda de edictos cada vez que compara las publicaciones contra ese nombre (también si no
había ninguna nueva). La cuenta lo muestra: «Lo buscamos todos los días. La última vez, el …». Es solo una fecha y hora, sin ningún dato
del resultado (R8).

ES ADITIVA Y DE UN PASO: una columna que admite nulo; el código anterior no la nombra. No rellena nada: hasta la primera tanda, la página
usa la fecha de la búsqueda hacia atrás. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra la columna; se pierde solo la hora de la última búsqueda). Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/046_ultima_busqueda_de_un_nombre.py
"""

import os
import sys

APLICADA = ("select exists (select 1 from information_schema.columns where table_schema = 'public' "
            "and table_name = 'edictos_seguimientos' and column_name = 'revisado_at')")
SENTENCIAS = [
    "alter table edictos_seguimientos add column if not exists revisado_at timestamptz",
]

REVERTIR = "alter table edictos_seguimientos drop column if exists revisado_at"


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
    print("listo: la última búsqueda de cada nombre vigilado")
    return 0


if __name__ == "__main__":
    sys.exit(main())

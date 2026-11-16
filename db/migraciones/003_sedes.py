#!/usr/bin/env python3
"""
Crea `cargas_sedes` y `sedes` en una base que ya existe (CLAUDE.md, sección 2).

EL DDL NO SE COPIA ACÁ: se lee de `db/schema.sql`, entre las marcas
`-- sedes:inicio` y `-- sedes:fin`, por lo mismo que la 002 (sección 14.4).
Es idempotente (`create table if not exists`).

Crea las tablas vacías. Llenarlas es otra cosa y la hace
`scripts/cargar_sedes.py`, con sus propias guardas.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/003_sedes.py
"""

import os
import pathlib
import re
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): `sedes`, que es la que
# usa el código; `cargas_sedes` viene en el mismo bloque.
APLICADA = "select to_regclass('public.sedes') is not null"

ESQUEMA = pathlib.Path(__file__).resolve().parents[1] / "schema.sql"


def ddl():
    m = re.search(r"-- sedes:inicio\n(.*?)-- sedes:fin", ESQUEMA.read_text(),
                  re.S)
    if m is None:
        raise SystemExit("no está el bloque de sedes en db/schema.sql")
    return m.group(1)


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(ddl())
    print("listo: cargas_sedes y sedes existen")
    return 0


if __name__ == "__main__":
    sys.exit(main())

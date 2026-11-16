#!/usr/bin/env python3
"""
Crea `topes_por_hora` en una base que ya existe (sección 8, "Contra la
automatización").

EL DDL NO SE COPIA ACÁ: se lee de `db/schema.sql`, entre las marcas
`-- topes:inicio` y `-- topes:fin`. Dos copias de la misma tabla divergen solas
(sección 14.4), y la que se olvida es la de la migración, que corre una vez.

Es idempotente (`create table if not exists`), así que sigue valiendo lo que
dice `db/migraciones/__init__.py`: no hace falta registro de migraciones.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/002_topes_por_hora.py
"""

import os
import pathlib
import re
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la tabla que deja.
APLICADA = "select to_regclass('public.topes_por_hora') is not null"

ESQUEMA = pathlib.Path(__file__).resolve().parents[1] / "schema.sql"


def ddl():
    m = re.search(r"-- topes:inicio\n(.*?)-- topes:fin", ESQUEMA.read_text(),
                  re.S)
    if m is None:
        raise SystemExit("no está el bloque de topes en db/schema.sql")
    return m.group(1)


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(ddl())
    print("listo: topes_por_hora existe")
    return 0


if __name__ == "__main__":
    sys.exit(main())

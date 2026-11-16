#!/usr/bin/env python3
"""
Crea las tablas propias del seguimiento de edictos: el seguimiento, los cambios
de nombre, los avisos y sus tokens (14/09/2026).

Van aparte de `envios` y `tokens` porque esas cuelgan de una suscripción, y el
seguimiento de edictos no: un error en edictos no puede frenar los avisos de
expedientes (sección 10). Es idempotente (`if not exists`), así que sigue
valiendo lo que dice `db/migraciones/__init__.py`. Las tablas son las de
`db/schema.sql`, y un test de integración cruza las dos.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/006_edictos_avisos.py
"""

import os
import re
import sys
from pathlib import Path

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143). No alcanza con que
# exista `edictos_avisos`: esta migración crea las tablas Y agrega dos
# columnas a una que puede venir del esquema, así que lo que se pregunta es
# por la última, que es lo que la distingue de una base a medio migrar.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'edictos_avisos' and column_name = 'publicaciones_leidas')"""

ESQUEMA = Path(__file__).resolve().parent.parent / "schema.sql"


# LAS TABLAS QUE CREA ESTA MIGRACIÓN, arriba y no adentro de `ddl()`, para que
# su test compare contra ESTA lista y no contra una copia escrita a mano: una
# lista copiada no tiene verificación (14.5). `edictos_iues` NO está acá, y no
# es un olvido: la crea la 018.
# Y `edictos_rastreos_usados` SALIÓ EL 16/10/2026, con la migración 026: `ddl()`
# busca cada tabla de esta lista en `db/schema.sql`, y la 026 la sacó de ahí, así
# que dejarla acá hacía que la 006 **reventara** con un `NoneType` al no
# encontrarla. No falla en producción —la 006 ya está aplicada— pero sí en el
# test de idempotencia, que es el que la corre de nuevo.
TABLAS = ("edictos_seguimientos", "edictos_cambios_nombre",
          "edictos_dias", "edictos_llenados",
          "edictos_avisos", "edictos_tokens")


def ddl():
    """Las dos sentencias, tomadas del esquema: una sola definición."""
    texto = ESQUEMA.read_text()
    sentencias = []
    for tabla in TABLAS:
        m = re.search(rf"create table {tabla} \((.*?)\n\);", texto, re.S)
        sentencias.append(f"create table if not exists {tabla} ({m.group(1)}\n)")
    # LA FECHA DE CADA COINCIDENCIA (15/09/2026), para una base donde la tabla ya
    # existía: `if not exists` no la agrega. En producción la 006 no se aplicó
    # todavía, así que ahí entra con la tabla y con su `check`.
    sentencias.append("alter table edictos_avisos"
                      " add column if not exists fechas date[] not null default '{}'")
    # CUÁNTAS PUBLICACIONES LEYÓ EL RASTREO (15/09/2026, B83). Mismo motivo que
    # la de arriba: en una base donde la tabla ya existe, `if not exists` no la
    # agrega. Nullable, así que entra sin tocar las filas que ya estén.
    sentencias.append("alter table edictos_avisos"
                      " add column if not exists publicaciones_leidas int")
    return sentencias


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            for sentencia in ddl():
                conn.execute(sentencia)
    print("listo: las tablas de edictos existen")
    return 0


if __name__ == "__main__":
    sys.exit(main())

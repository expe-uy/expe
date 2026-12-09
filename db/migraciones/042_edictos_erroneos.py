#!/usr/bin/env python3
"""
«Edicto erróneo» (B1055, 02/12/2026): quien recibe un aviso de edicto por NOMBRE puede marcar ese edicto como que no es suyo, y no se le
vuelve a avisar de él. La vigilancia del nombre sigue prendida.

Dos tablas nuevas, y las dos solo con hashes (R2, R8):
  - `edictos_avisos_huellas (aviso_id, huella)`: la huella de cada edicto que trae un aviso por nombre. Sin ella el enlace no sabe qué
    edicto marcar: el aviso por nombre guardaba solo las páginas. Es un hash del número de edicto y la IUE (`edictos.huella_de`): no se
    invierte sin tener ya el archivo. Se va con el aviso (cascada).
  - `edictos_descartados (seguimiento_id, huella, creado_at)`: lo que la persona marcó como erróneo, para ese nombre vigilado. Ni el
    nombre, ni la IUE, ni el texto. Se va con el nombre vigilado (cascada), o sea al dejar de vigilar y con BORRAR TODO.

ES ADITIVA Y DE UN PASO: dos tablas nuevas; el código anterior no las lee. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra las dos tablas; se pierde solo qué edictos marcó cada persona como erróneos).

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/042_edictos_erroneos.py
"""

import os
import sys

APLICADA = ("select (select count(*) from information_schema.tables where table_schema = 'public' "
            "and table_name in ('edictos_avisos_huellas', 'edictos_descartados')) = 2")
SENTENCIAS = [
    """create table if not exists edictos_avisos_huellas (
         aviso_id bigint not null references edictos_avisos(id) on delete cascade,
         huella   text   not null,
         primary key (aviso_id, huella)
       )""",
    """create table if not exists edictos_descartados (
         seguimiento_id bigint not null references edictos_seguimientos(id) on delete cascade,
         huella         text   not null,
         creado_at      timestamptz not null default now(),
         primary key (seguimiento_id, huella)
       )""",
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on edictos_avisos_huellas, edictos_descartados to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists edictos_descartados; drop table if exists edictos_avisos_huellas"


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
    print("listo: edictos marcados como erróneos (solo huellas, se van con el nombre)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

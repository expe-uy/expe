#!/usr/bin/env python3
"""
Los códigos de un solo uso del «Iniciar» de Telegram (B1027): la web deja el pedido ya validado y el bot lo retoma con `/start c_<código>`.

`codigos_inicio` guarda el código, qué es (un expediente o un nombre de edictos), el dato ya validado y cuándo se creó. El código
vence a los 15 minutos (`politicas.MINUTOS_CODIGO_INICIO`), la fila se borra al canjearla y el mantenimiento horario borra toda la de más
de 15 minutos: ninguna vive más de 75 (R8: no se acumula una lista de nombres). El código nunca va a un log.

ES ADITIVA Y DE UN PASO: una tabla nueva que nada lee todavía. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra la tabla; el código anterior no la usa).

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/041_codigos_inicio.py
"""

import os
import sys

APLICADA = ("select exists (select from information_schema.tables "
            "where table_schema = 'public' and table_name = 'codigos_inicio')")
SENTENCIAS = [
    """create table if not exists codigos_inicio (
         codigo     text primary key,
         tipo       text not null check (tipo in ('expediente', 'edictos')),
         dato       text not null,
         creado_at  timestamptz not null default now()
       )""",
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on codigos_inicio to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists codigos_inicio"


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
    print("listo: códigos de un solo uso del inicio por Telegram (vencen a los 15 minutos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

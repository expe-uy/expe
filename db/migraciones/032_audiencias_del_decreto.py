#!/usr/bin/env python3
"""
Las audiencias que un decreto convoca (B580, 29/10/2026) y los recordatorios que la persona pide.

EXTENSIÓN DE R2, DECIDIDA POR EL RESPONSABLE (B316 punto 3): se guarda el DATO —fecha y hora— y nunca el texto
del decreto ni un párrafo. Tampoco nada derivable de la IUE o de un nombre (R1): `uid` es ALEATORIO y es lo que viaja
en el `.ics` hacia el calendario de la persona. La hora es nula cuando el decreto convoca con fecha y sin hora
(«hora sin leer»). Una audiencia se borra al pasar su fecha, con sus recordatorios, en la corrida de mantenimiento.

Es idempotente. CÓMO SE REVIERTE: `REVERTIR`; pierde solo audiencias y recordatorios, que se vuelven a leer del decreto.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/032_audiencias_del_decreto.py
"""

import os
import sys

APLICADA = "select to_regclass('public.audiencias') is not null and to_regclass('public.recordatorios_audiencia') is not null"

SENTENCIAS = [
    """create table if not exists audiencias (
         id            bigserial primary key,
         expediente_id bigint not null references expedientes(id) on delete cascade,
         fecha         date not null,
         hora          time,
         anio_inferido boolean not null default false,
         fecha_anterior date,
         hora_anterior  time,
         decreto       text,
         decreto_fecha date not null,
         uid           text not null unique,
         creado_at     timestamptz not null default now()
       )""",
    "create unique index if not exists audiencias_unica on audiencias (expediente_id, fecha, coalesce(hora, '00:00'))",
    "create index if not exists audiencias_fecha on audiencias (fecha)",
    """create table if not exists recordatorios_audiencia (
         id             bigserial primary key,
         audiencia_id   bigint not null references audiencias(id) on delete cascade,
         suscripcion_id bigint not null references suscripciones(id) on delete cascade,
         antes          text not null check (antes in ('semana','dia','hora')),
         enviar_at      timestamptz not null,
         enviado_at     timestamptz,
         unique (audiencia_id, suscripcion_id, antes)
       )""",
    "create index if not exists recordatorios_audiencia_pendientes on recordatorios_audiencia (enviar_at) where enviado_at is null",
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on audiencias, recordatorios_audiencia to expe;
           grant usage, select on sequence audiencias_id_seq, recordatorios_audiencia_id_seq to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists recordatorios_audiencia; drop table if exists audiencias"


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
    print("listo: audiencias del decreto (fecha y hora, nunca el texto) y sus recordatorios")
    return 0


if __name__ == "__main__":
    sys.exit(main())

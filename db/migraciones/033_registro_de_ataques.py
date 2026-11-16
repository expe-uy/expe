#!/usr/bin/env python3
"""
El registro de ataques a la búsqueda por nombre (B587, 30/10/2026): EXCEPCIÓN A R8 DECIDIDA POR EL RESPONSABLE Y BAJO SU RESPONSABILIDAD.

Ante un ataque se guarda lo necesario para denunciarlo: la IP, la hora, el User-Agent, el resultado y —CIFRADOS con una clave pública cuya privada tiene solo
el responsable— las cabeceras y los nombres que intentó buscar. Dos tablas APARTE: sin referencias a `usuarios`, `suscripciones`, `destinos` ni nombres
vigilados, y sin ninguna columna con un nombre en claro. Se borran a los 90 días (`mantenimiento`), salvo las marcadas «denuncia».

Es idempotente. CÓMO SE REVIERTE: `REVERTIR`; pierde solo el registro, que no alimenta nada.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/033_registro_de_ataques.py
"""

import os
import sys

APLICADA = "select to_regclass('public.ataques_conexiones') is not null and to_regclass('public.ataques_pedidos') is not null"

SENTENCIAS = [
    """create table if not exists ataques_conexiones (
         red                text primary key,
         marcada_at         timestamptz not null,
         hasta              timestamptz not null,
         pruebas_invalidas  int not null default 0,
         ventana_desde      timestamptz,
         ultima_ip          text
       )""",
    "alter table ataques_conexiones add column if not exists ultima_ip text",
    """create table if not exists ataques_pedidos (
         id               bigserial primary key,
         red              text not null,
         ip               text not null,
         momento          timestamptz not null,
         user_agent       text,
         resultado        int not null,
         motivo           text not null,
         prueba_resuelta  boolean,
         sobre            bytea not null,
         denuncia         boolean not null default false,
         subred           text
       )""",
    "alter table ataques_pedidos add column if not exists subred text",
    "create index if not exists ataques_pedidos_momento on ataques_pedidos (momento)",
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on ataques_conexiones, ataques_pedidos to expe;
           grant usage, select on sequence ataques_pedidos_id_seq to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists ataques_pedidos; drop table if exists ataques_conexiones"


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
    print("listo: registro de ataques (IP, hora, User-Agent y un sobre cifrado; nunca un nombre en claro)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

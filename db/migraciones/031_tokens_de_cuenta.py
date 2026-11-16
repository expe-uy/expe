#!/usr/bin/env python3
"""
El token de CUENTA: una página que lista los expedientes de quien entra por correo (23/10/2026, B27).

POR QUÉ: en Telegram `/expedientes` lista todo; por correo cada expediente tiene SU enlace (el de cada aviso) y no
hay un índice. Hace falta una credencial por cuenta —`tokens` cuelga de UNA suscripción y no sirve—.

**ES UNA CREDENCIAL MÁS PODEROSA QUE LA DE UN EXPEDIENTE** (6.3): abre la lista de todos los expedientes de la cuenta,
y de ahí cada uno. Por eso: 256 bits de entropía (`secrets.token_urlsafe(32)`), **vence** (`vence_at` no es nulo) y
**se va sola con la cuenta** (`on delete cascade`: borrar todo la borra). No guarda nada de nadie: ni IUE, ni alias,
ni carátula; solo de qué usuario es y hasta cuándo.

Es idempotente. CÓMO SE REVIERTE: `REVERTIR`, acá abajo; no pierde nada que no se vuelva a crear.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/031_tokens_de_cuenta.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143).
APLICADA = "select to_regclass('public.tokens_cuenta') is not null"

SENTENCIAS = [
    """create table if not exists tokens_cuenta (
         token      text primary key,
         usuario_id bigint not null references usuarios(id) on delete cascade,
         vence_at   timestamptz not null,
         usado_at   timestamptz,
         creado_at  timestamptz not null default now()
       )""",
    "create index if not exists tokens_cuenta_usuario on tokens_cuenta (usuario_id)",
    # EL PERMISO VA CON LA TABLA (13/10/2026).
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on tokens_cuenta to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists tokens_cuenta"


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
    print("listo: el token de cuenta, que vence y se va con la cuenta")
    return 0


if __name__ == "__main__":
    sys.exit(main())

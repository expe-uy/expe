#!/usr/bin/env python3
"""
El registro corto de las búsquedas sin cuenta (B587, sumas de Fede del 30/10/2026 18:55 a 18:58): LA IP DE TODA BÚSQUEDA, 48 HORAS, Y 90 DÍAS SI SALTA UNA ALERTA.

Fede, literal: «Incluso un forense te va a decir que guardes el log un par de días de los números de IP. Si no, es muy difícil rastrear también el comportamiento.»
Sin el nombre ni la IUE buscados. Las cabeceras van en un `sobre` cifrado con la clave pública (el servidor no las puede leer). Tablas aparte, sin referencias a nada.

(La columna `subred` de `ataques_pedidos` está en la 033, que todavía no se desplegó en ningún lado: no necesita una migración aparte.)

Es idempotente. CÓMO SE REVIERTE: `REVERTIR`; pierde el registro corto, que no alimenta nada.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/034_registro_de_busquedas.py
"""

import os
import sys

APLICADA = "select to_regclass('public.registro_busquedas') is not null and to_regclass('public.registro_alertas') is not null"

SENTENCIAS = [
    """create table if not exists registro_busquedas (
         id              bigserial primary key,
         tipo            text not null check (tipo in ('edictos','expediente')),
         ip              text not null,
         red             text not null,
         subred          text not null,
         momento         timestamptz not null,
         intervalo_s     double precision,
         user_agent      text,
         sobre           bytea,
         prueba_resuelta boolean,
         resultado       int not null,
         conservar_hasta timestamptz,
         denuncia        boolean not null default false
       )""",
    "create index if not exists registro_busquedas_momento on registro_busquedas (momento)",
    "create index if not exists registro_busquedas_ip on registro_busquedas (ip, momento)",
    """create table if not exists registro_alertas (
         dia     date not null,
         motivo  text not null,
         momento timestamptz not null,
         primary key (dia, motivo)
       )""",
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on registro_busquedas, registro_alertas to expe;
           grant usage, select on sequence registro_busquedas_id_seq to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists registro_busquedas; drop table if exists registro_alertas"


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
    print("listo: registro corto de búsquedas (IP, subred, hora, cadencia; nunca un nombre ni una IUE)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

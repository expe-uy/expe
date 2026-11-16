#!/usr/bin/env python3
"""
El conteo del lenguaje judicial: dos tablas que NO guardan a nadie (B402, 04/11/2026; spec `docs/specs/B402-lenguaje-judicial-spec.md`).

`lenguaje_palabras`: cuántas veces apareció cada PALABRA DEL VOCABULARIO CERRADO esa semana, por fuente (edictos, movimientos, decretos).
`lenguaje_formulas`: cuántas veces apareció cada FÓRMULA (una oración con sus IUE, fechas, montos y números tapados), por la huella; cuántas FUENTES DISTINTAS la trajeron; y su `texto`, que es NULO hasta
que `fuentes_distintas` llega a `politicas.FUENTES_PARA_GUARDAR_FORMULA` (5) y que nunca se borra.

**SIN NINGUNA COLUMNA DE PERSONA, SUSCRIPCIÓN, TOKEN, IUE, NÚMERO DE EDICTO NI HASH DE UNIDAD** (un test mira `information_schema.columns`): lo único que dice una fila es «esta palabra o esta oración apareció tantas
veces esta semana», nunca dónde ni para quién. Los decretos NO suman fuentes distintas: una persona puede abrir el mismo decreto veinte veces y no hay forma de saberlo sin guardar la asociación.

ES ADITIVA: dos tablas nuevas, ninguna columna de una tabla vieja, así que el código desplegado ni las nombra. Es idempotente (`if not exists`). CÓMO SE REVIERTE: `REVERTIR` (borra las dos tablas; no hay nada
más que deshacer, y el código nuevo con el interruptor apagado no las toca).

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/037_lenguaje.py
"""

import os
import sys

APLICADA = ("select exists (select from information_schema.tables "
            "where table_schema = 'public' and table_name = 'lenguaje_formulas')")

SENTENCIAS = [
    """create table if not exists lenguaje_palabras (
         semana  date not null,
         fuente  text not null check (fuente in ('edictos', 'movimientos', 'decretos')),
         palabra text not null,
         veces   bigint not null default 0,
         primary key (semana, fuente, palabra)
       )""",
    """create table if not exists lenguaje_formulas (
         semana            date not null,
         fuente            text not null check (fuente in ('edictos', 'movimientos', 'decretos')),
         huella            text not null,
         veces             bigint not null default 0,
         fuentes_distintas int not null default 0,
         texto             text,
         primary key (semana, fuente, huella)
       )""",
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on lenguaje_palabras, lenguaje_formulas to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists lenguaje_formulas; drop table if exists lenguaje_palabras"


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
    print("listo: conteo del lenguaje judicial (palabras de un vocabulario cerrado y fórmulas; nunca un nombre, una IUE ni una persona)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

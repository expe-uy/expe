#!/usr/bin/env python3
"""
La pregunta anual de un nombre vigilado en los edictos: «¿Seguimos?».

Cinco columnas en `edictos_seguimientos`: cuándo contestó que sí, cuántas preguntas van de la vuelta, cuándo salió la última, cuándo se intentó
mandar y el código del enlace con el que contesta. No guarda nada nuevo de la persona.

ES ADITIVA: columnas nuevas, nulas o con valor por defecto; el código anterior no las nombra. No borra ni cambia datos. Es idempotente.
CÓMO SE REVIERTE: `REVERTIR`. Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/045_confirmar_nombre_cada_anio.py
"""

import os
import sys

APLICADA = ("select exists (select 1 from information_schema.columns where table_schema = 'public' "
            "and table_name = 'edictos_seguimientos' and column_name = 'confirmar_token')")
SENTENCIAS = [
    """alter table edictos_seguimientos
         add column if not exists confirmado_at timestamptz,
         add column if not exists preguntas smallint not null default 0,
         add column if not exists preguntado_at timestamptz,
         add column if not exists intento_at timestamptz,
         add column if not exists confirmar_token text""",
    "create unique index if not exists edictos_seguimientos_confirmar_token on edictos_seguimientos (confirmar_token)",
]

REVERTIR = ("alter table edictos_seguimientos drop column if exists confirmado_at, drop column if exists preguntas, "
            "drop column if exists preguntado_at, drop column if exists intento_at, drop column if exists confirmar_token")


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
    print("listo: la pregunta anual de los nombres vigilados")
    return 0


if __name__ == "__main__":
    sys.exit(main())

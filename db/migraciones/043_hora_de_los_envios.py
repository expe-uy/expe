#!/usr/bin/env python3
"""
La hora de cada envío, para medir cuánto espera un aviso en la cola (B1007).

`envios.creado_at` es cuándo se encoló y `envios.enviado_at` cuándo el proveedor lo aceptó; el sender la pone en el mismo UPDATE que
pasa el estado a `enviado`, así que en todo lo demás queda nula. No suma ningún otro dato.

ES ADITIVA Y DE UN PASO: dos columnas, una con valor por defecto y la otra nula; el código anterior no las nombra. No rellena nada: las
filas que ya estaban quedan con `enviado_at` nulo y con `creado_at` en la hora en que corrió esta migración, que no es cuándo se
encolaron. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra las dos columnas; se pierden solo las horas). Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/043_hora_de_los_envios.py
"""

import os
import sys

APLICADA = ("select (select count(*) from information_schema.columns where table_schema = 'public' "
            "and table_name = 'envios' and column_name in ('creado_at', 'enviado_at')) = 2")
SENTENCIAS = [
    "alter table envios add column if not exists creado_at timestamptz not null default now()",
    "alter table envios add column if not exists enviado_at timestamptz",
]

REVERTIR = "alter table envios drop column if exists enviado_at; alter table envios drop column if exists creado_at"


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
    print("listo: la hora en que se encoló y en que salió cada envío")
    return 0


if __name__ == "__main__":
    sys.exit(main())

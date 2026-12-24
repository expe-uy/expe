#!/usr/bin/env python3
"""
El sello del recordatorio de audiencia, por destino (B1291, b1279 P2).

`recordatorios_audiencia.destinos_enviados` lista los `destinos.id` por los que ese recordatorio ya salió. El sender no le vuelve a mandar
a uno que está en la lista, y pone `enviado_at` recién cuando ningún destino quedó con una falla blanda. Así, si Telegram salió y el correo
falló, el correo se reintenta en la pasada siguiente y Telegram no se repite. Guarda solo números de destino, ningún dato del expediente.

ES ADITIVA Y DE UN PASO: una columna con valor por defecto (`{}`); el código anterior no la nombra. No rellena nada: los recordatorios ya
sellados siguen sellados por `enviado_at`. Es idempotente (`if not exists`).
CÓMO SE REVIERTE: `REVERTIR` (borra la columna; un recordatorio a medio salir vuelve a salir por todos los canales, o sea uno de más).
Primero se vuelve atrás el código.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/044_recordatorio_por_destino.py
"""

import os
import sys

APLICADA = ("select exists (select 1 from information_schema.columns where table_schema = 'public' "
            "and table_name = 'recordatorios_audiencia' and column_name = 'destinos_enviados')")
SENTENCIAS = [
    "alter table recordatorios_audiencia add column if not exists destinos_enviados bigint[] not null default '{}'",
]

REVERTIR = "alter table recordatorios_audiencia drop column if exists destinos_enviados"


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
    print("listo: el sello del recordatorio de audiencia por destino")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
Separa el último intento fallido de la última consulta (18/09/2026, B47).

`registrar_fallo` sellaba `expedientes.ultimo_chequeo_at`, así que la marca
"Última consulta" de la página, el bot y el aviso podía ser un intento que no
trajo nada: decía que miramos cuando no pudimos mirar (sección 14.5). Ahora el
fallo va a `ultimo_fallo_at`, la cola del worker espera sobre la más nueva de
las dos, y una consulta buena la limpia.

EL RELLENO NO PUEDE RECUPERAR LO QUE SE PISÓ: en un expediente con fallos
pendientes, `ultimo_chequeo_at` es la hora del último fallo y la de la última
consulta buena ya no está en ningún lado. Se copia al campo nuevo, para que la
espera del backoff siga igual; la marca de esos expedientes se corrige con su
próxima consulta buena.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/009_ultimo_fallo.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja, que
# es justo la que faltaba el 19/09/2026 cuando el bot de prueba dejó de
# contestar y el síntoma no decía nada del esquema.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'expedientes' and column_name = 'ultimo_fallo_at')"""

SENTENCIAS = [
    "alter table expedientes add column if not exists ultimo_fallo_at timestamptz",
    """update expedientes set ultimo_fallo_at = ultimo_chequeo_at
        where fallos > 0 and ultimo_fallo_at is null""",
]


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
    print("listo: el fallo tiene su propio campo")
    return 0


if __name__ == "__main__":
    sys.exit(main())

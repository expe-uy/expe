#!/usr/bin/env python3
"""
El enlace de confirmación del alta por correo, usado (B607, 31/10/2026; decisión del chat de decisiones, bandeja de las 20:00).

Hasta hoy, al confirmar, la fila de `altas_pendientes` se BORRABA: tocar «Sí» dos veces, abrir dos pestañas o volver atrás encontraba el enlace sin fila y decía
«venció hace tiempo». Ahora la fila se MARCA con `usado_at` y se vacía de datos personales (el correo y lo pedido quedan en blanco): lo único que recuerda es que
ese enlace ya se usó, para decir «ya quedó hecho». El barrido por vencimiento la borra igual.

ES ADITIVA: una columna que admite nulos, sin valor por defecto. Un código viejo que no la nombra sigue andando (regla de las columnas `NOT NULL`: no aplica).
Es idempotente. CÓMO SE REVIERTE: `REVERTIR`; el código nuevo vuelve a la conducta anterior si la columna no está? NO: con la columna borrada el código nuevo falla,
así que se revierte el despliegue primero y la columna después.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/035_alta_usada.py
"""

import os
import sys

APLICADA = ("select exists (select from information_schema.columns "
            "where table_name = 'altas_pendientes' and column_name = 'usado_at')")

SENTENCIAS = [
    "alter table altas_pendientes add column if not exists usado_at timestamptz",
]

REVERTIR = "alter table altas_pendientes drop column if exists usado_at"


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
    print("listo: altas_pendientes.usado_at (el enlace usado se recuerda sin datos personales)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

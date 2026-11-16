#!/usr/bin/env python3
"""
Parte `expedientes.ultimo_chequeo_at` en dos (14/09/2026, sección 14.5).

Ese campo decía cuándo consultamos y, además, nulo decidía la primera corrida
del worker. Como el alta no lo sellaba para no romper la primera corrida, lo
que el Poder Judicial publicaba entre el alta y esa corrida quedaba histórico y
no se avisaba. Ahora la primera corrida se decide con `historial_cargado_at`.

El relleno marca como cargado todo expediente que ya se consultó o que ya
tiene movimientos guardados. Es idempotente (`if not exists` y `where ... is
null`), así que sigue valiendo lo que dice `db/migraciones/__init__.py`.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/005_historial_cargado.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'expedientes' and column_name = 'historial_cargado_at')"""

DDL = ("alter table expedientes "
       "add column if not exists historial_cargado_at timestamptz")

RELLENO = """
update expedientes e
   set historial_cargado_at = coalesce(
           e.ultimo_chequeo_at,
           (select min(m.visto_at) from movimientos m where m.expediente_id = e.id))
 where e.historial_cargado_at is null
   and (e.ultimo_chequeo_at is not null
        or exists (select 1 from movimientos m where m.expediente_id = e.id))
"""


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            conn.execute(DDL)
            n = conn.execute(RELLENO).rowcount
    print(f"listo: expedientes.historial_cargado_at existe; {n} filas rellenadas")
    return 0


if __name__ == "__main__":
    sys.exit(main())

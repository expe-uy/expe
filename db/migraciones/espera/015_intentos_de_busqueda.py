#!/usr/bin/env python3
"""
Los intentos de la búsqueda hacia atrás (21/09/2026, B236).

Un error de tipeo o una variante del nombre gastaba la única búsqueda sin
encontrar nada. Desde B236 son hasta `politicas.MAX_INTENTOS_BUSQUEDA_EDICTOS`
por cuenta en las primeras `HORAS_INTENTOS_BUSQUEDA_EDICTOS` desde la primera.

SE CUENTAN EN LA MISMA FILA QUE YA DECÍA QUE LA BÚSQUEDA SE USÓ, SIN EL NOMBRE
(R8, medida 3): `pedido_at` sigue siendo la primera y `intentos` cuántas lleva.
Guardar los nombres probados armaría la lista de nombres de terceros que alguien
buscó, que es lo que R8 prohíbe. Y como la fila, se borra con BORRAR TODO.

LOS INTENTOS SE FUERON EL 27/09/2026 (B284), Y LAS DOS CONSTANTES QUE ESTE TEXTO
CITA YA NO EXISTEN. Se anota acá porque una migración se lee como el estado de
las cosas y no como su fecha: quien busque `MAX_INTENTOS_BUSQUEDA_EDICTOS` desde
este archivo no la va a encontrar. Lo que las reemplazó es el cupo de la tabla B
(`politicas.TRAMOS_BUSQUEDAS_EDICTOS`), que cuenta en `edictos_busquedas`, de la
migración 021. **LAS COLUMNAS NO SE BORRAN**: qué forma final tiene
`edictos_rastreos_usados` lo decide el cupo único de B278, y borrarlas ahora
sería una migración que probablemente haya que rehacer.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/015_intentos_de_busqueda.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'edictos_rastreos_usados' and column_name = 'intentos')"""

SENTENCIAS = [
    """alter table edictos_rastreos_usados
       add column if not exists intentos int not null default 1""",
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
    print("listo: la búsqueda hacia atrás cuenta sus intentos")
    return 0


if __name__ == "__main__":
    sys.exit(main())

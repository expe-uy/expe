#!/usr/bin/env python3
"""
Agrega a `edictos_avisos` la página de cada coincidencia (18/09/2026, B128).

QUÉ SE GUARDA: DE CADA PUBLICACIÓN DONDE HUBO COINCIDENCIA, LA PÁGINA DONDE
EMPIEZA Y LA PÁGINA DONDE TERMINA, y nada más. Ni el desplazamiento dentro de la
página, ni el texto, ni qué entrada. Van alineadas con `publicaciones`, igual que
`fechas`, y un elemento nulo quiere decir que no se pudo ubicar y se lee la
publicación entera.

POR QUÉ: la página del resultado extraía el texto de las 213 páginas de cada
publicación para encontrar una entrada que está en una o dos. Con doce
publicaciones eran 2.553 páginas y la mayor parte de los 18,4 segundos que
tardaba en abrir.

Las dos columnas son nullables: `null` es un aviso anterior a esta migración, y
ahí la página lee la publicación entera, como hasta ahora.

Es idempotente: las columnas van con `if not exists` y los checks se reescriben.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/008_paginas_de_la_coincidencia.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'edictos_avisos' and column_name = 'paginas_desde')"""

SENTENCIAS = [
    "alter table edictos_avisos add column if not exists paginas_desde int[]",
    "alter table edictos_avisos add column if not exists paginas_hasta int[]",
    "alter table edictos_avisos drop constraint if exists edictos_avisos_paginas_check",
    """alter table edictos_avisos add constraint edictos_avisos_paginas_check
         check ((paginas_desde is null and paginas_hasta is null)
                or (cardinality(paginas_desde) = cardinality(publicaciones)
                    and cardinality(paginas_hasta) = cardinality(publicaciones)))""",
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
    print("listo: edictos_avisos guarda la página de cada coincidencia")
    return 0


if __name__ == "__main__":
    sys.exit(main())

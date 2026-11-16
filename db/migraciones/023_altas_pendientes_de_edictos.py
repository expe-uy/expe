#!/usr/bin/env python3
"""
El alta de edictos por web, antes de verificar el correo (B186 (1), 03/10/2026).

QUÉ FALTABA: `altas_pendientes` guarda un alta pedida por web mientras espera
que se verifique el correo, y solo sabe guardar **un expediente** —`iue` es
`not null` y no hay dónde poner un nombre—. El alta de edictos por web necesita
guardar los apellidos y los nombres, que es lo que la persona declara ahí.

UNA SOLA TABLA Y NO DOS, Y ES LA DECISIÓN DE ESTA MIGRACIÓN. El hecho es uno
—un alta pedida por web, esperando que se verifique el correo— y dos tablas
serían **dos barridos, dos plazos y dos clases de token para lo mismo** (14.4),
con la que decide de verdad siendo la que corra primero. Lo que cambia entre las
dos altas es QUÉ se pidió, no el hecho de estar esperando.

EL `check` ES LA MITAD QUE IMPORTA: exige que venga **exactamente una** de las
dos formas, o un expediente o un nombre. Sin él la tabla admite una fila con las
dos cosas —o con ninguna— y el que la lea después tiene que adivinar qué alta
es, que es justo lo que un campo nullable invita a hacer (14.6: lo que no se
puede usar no está).

LOS APELLIDOS Y LOS NOMBRES SON DATOS DE UNA PERSONA QUE TODAVÍA NO ES USUARIA
DE NADA, igual que la dirección y el número que la tabla ya guarda, así que
valen las mismas dos cosas que el esquema ya dice de ella: **no hay usuario ni
destino hasta que se verifique**, y **las filas se borran al vencer**, con el
barrido de `mantenimiento.py`. Sin ese barrido esta tabla sería el rastro que el
resto del sistema evita construir, y con los nombres adentro lo sería más.

NO SE APLICA SOLA: `desplegar.sh` frena cuando llega una migración.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/023_altas_pendientes_de_edictos.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): las dos columnas nuevas y
# que `iue` dejó de ser obligatoria. Las tres cosas, porque una sola no la
# distingue de una migración a medias.
APLICADA = """select (select count(*) from information_schema.columns
                       where table_schema = 'public'
                         and table_name = 'altas_pendientes'
                         and (column_name in ('apellidos', 'nombres')
                              or (column_name = 'iue'
                                  and is_nullable = 'YES'))) = 3"""

SENTENCIAS = [
    "alter table altas_pendientes alter column iue drop not null",
    "alter table altas_pendientes add column if not exists apellidos text",
    "alter table altas_pendientes add column if not exists nombres text",
    # EXACTAMENTE UNA DE LAS DOS FORMAS. `drop` antes de `add` para que correrla
    # dos veces no falle: `add constraint` no tiene `if not exists`.
    "alter table altas_pendientes drop constraint if exists altas_pendientes_forma_check",
    """alter table altas_pendientes add constraint altas_pendientes_forma_check
       check ((iue is not null and apellidos is null and nombres is null)
              or (iue is null and apellidos is not null and nombres is not null))""",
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
    print("listo: `altas_pendientes` guarda un expediente O un nombre")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
La línea del precomputado de cada coincidencia, con su huella (B307, 03/10/2026).

QUÉ RESUELVE: la página del resultado abre la publicación y **extrae sus páginas
para encontrar una entrada que ya sabemos dónde está**. Con el aviso que coincidió
en 50 publicaciones son 6,71 s en el servidor, el 67 % del techo de 10 que fijó el
responsable, así que uno con más apariciones lo pasa. Con la línea guardada son
**0,018 s**, medido el 03/10/2026 sobre el archivo real.

Y EL MOTIVO NO ES LA VELOCIDAD, QUE ES LO QUE HAY QUE RETENER: leer por página
extrae el texto de las dos páginas enteras, y leer el precomputado hasta una
posición parsea las ~480 entradas anteriores. **Saltear sin parsear no lee ni una
entrada de un tercero**, que es la propiedad por la que el índice por IUE existe
(R8, decisión 2) y la que este derivado extiende al camino por nombre.

LA LÍNEA ES UN DATO DE LA MISMA CLASE QUE LA PÁGINA QUE B128 YA GUARDA: una
posición en un documento público, sin ningún nombre. El `.iue` guarda exactamente
eso desde el 27/09, y por eso acá no hay una clase de dato nueva.

LA HUELLA ES LA MITAD QUE LO VUELVE SEGURO, y sale del caso del 02/10: **una
regeneración del `.pre` corre las líneas**, y una línea corrida no muestra una
versión vieja de la misma entrada sino **la entrada de otra persona**. Junto a la
línea va un hash de (número de edicto, IUE) de la entrada que coincidió, y al leer
se verifica: si no coincide, se cae a la lectura por página —la de hoy, que sigue
viva— y eso se loguea y se cuenta en el resumen (14.1: el que decide no hacer lo
previsto deja rastro).

**ES UN HASH Y NO EL PAR EN CLARO**, y no es una formalidad: para el camino por
nombre, guardar la IUE al lado de un nombre declarado es exactamente lo que R8,
extensión marca «NO, y no cambia». El hash no se puede invertir sin tener la
entrada, o sea sin tener ya el archivo y la línea.

Y DE AHÍ SALE B308 SIN NINGUNA COLUMNA MÁS (decisión del responsable, 03/10/2026):
dos coincidencias del mismo edicto tienen **la misma huella**, así que «cuántos
edictos» son las huellas distintas del aviso. El aviso puede decir el número sin
guardar un contador, y el número es el del momento del cruce, que es el que
afirma.

CARDINALIDAD UNO A UNO CON `publicaciones`, con el mismo `check` que
`paginas_desde`/`paginas_hasta` (B128): o están las dos columnas con un elemento
por publicación, o están las dos en null. Una lista más corta que la otra deja al
que lea emparejando por posición contra un arreglo de otro largo, que es un dato
mal atribuido sin que nada falle.

LOS AVISOS DE ANTES QUEDAN EN NULL, y el lector cae a la página: son los que ya se
enviaron, y rellenarlos pide leer el archivo. El relleno en frío va aparte
(`scripts/rellenar_lineas_edictos.py`), no en la migración: una migración que lee
el archivo de edictos deja de ser una sentencia y pasa a ser un proceso.

NO SE APLICA SOLA: `desplegar.sh` frena cuando llega una migración.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/024_lineas_de_la_coincidencia.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): las dos columnas y su check.
APLICADA = """select (select count(*) from information_schema.columns
                       where table_schema = 'public'
                         and table_name = 'edictos_avisos'
                         and column_name in ('lineas', 'huellas')) = 2
              and exists (select 1 from pg_constraint
                          where conrelid = 'edictos_avisos'::regclass
                            and conname = 'edictos_avisos_lineas_check')"""

SENTENCIAS = [
    "alter table edictos_avisos add column if not exists lineas int[]",
    "alter table edictos_avisos add column if not exists huellas text[]",
    # UNA LÍNEA Y UNA HUELLA POR PUBLICACIÓN, O NINGUNA DE LAS DOS. `drop` antes
    # de `add` para que correrla dos veces no falle: `add constraint` no tiene
    # `if not exists`.
    "alter table edictos_avisos drop constraint if exists edictos_avisos_lineas_check",
    """alter table edictos_avisos add constraint edictos_avisos_lineas_check
       check ((lineas is null and huellas is null)
              or (cardinality(lineas) = cardinality(publicaciones)
                  and cardinality(huellas) = cardinality(publicaciones)))""",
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
    print("listo: `edictos_avisos` guarda la línea y la huella de cada coincidencia")
    return 0


if __name__ == "__main__":
    sys.exit(main())

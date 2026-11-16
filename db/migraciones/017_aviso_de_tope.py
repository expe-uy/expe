#!/usr/bin/env python3
"""
El aviso de que hoy la búsqueda no entró en el día (25/09/2026, B274).

EL CASO, del responsable: «la persona que llega al tope se le tiene que avisar
que se llegó al tope de consultas y que la consulta se activará al día
siguiente». Hasta hoy, un rastreo que quedaba afuera del tope diario
(`politicas.MAX_RASTREOS_EDICTOS_DIA`) **no producía ningún mensaje**: la tanda
lo salteaba, el resumen lo contaba, y la persona se quedaba esperando con el
texto del alta prometiéndole que le escribíamos (medido en B271).

POR QUÉ UN MOTIVO NUEVO Y NO EL DE `demora`: son dos estados distintos y un
mismo texto para los dos es la falla de 14.5. En `demora` **falta material** —el
archivo no cubre la ventana— y no se puede decir cuándo; acá está todo y lo
único que pasó es que **hoy ya no entra**, así que se puede decir exactamente
cuándo: mañana, y sin volver a pedir nada.

LA MARCA DE UNA VEZ POR EPISODIO ES LA QUE YA EXISTE, `demora_avisada_at`, y
pasa a significar **«ya le dijimos una vez que su búsqueda está esperando»**.
Una segunda columna sería una segunda idea de lo mismo (14.4), y además
decirle dos veces que espera —una por cada motivo nuestro— es exactamente lo
que esa marca existe para no hacer.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/017_aviso_de_tope.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): que el motivo nuevo entre.
APLICADA = """select exists (
    select 1 from pg_constraint
     where conname = 'edictos_avisos_motivo_check'
       and pg_get_constraintdef(oid) like '%tope%')"""

SENTENCIAS = [
    "alter table edictos_avisos drop constraint if exists edictos_avisos_motivo_check",
    """alter table edictos_avisos add constraint edictos_avisos_motivo_check
       check (motivo in ('rastreo', 'nuevo', 'demora', 'tope'))""",
    # EL MISMO TRATO QUE `demora` EN LOS OTROS DOS CHECKS: un aviso de tope
    # tampoco trae nada de una lectura que no hubo, y sin esto una fila de tope
    # con un rango adentro se mostraría como un rastreo hecho.
    "alter table edictos_avisos drop constraint if exists edictos_avisos_rango_check",
    """alter table edictos_avisos add constraint edictos_avisos_rango_check
       check ((motivo in ('rastreo', 'demora', 'tope')
               or cardinality(publicaciones) >= 1)
              and publicacion_desde <= all (publicaciones)
              and publicacion_hasta >= all (publicaciones))""",
    "alter table edictos_avisos drop constraint if exists edictos_avisos_demora_check",
    """alter table edictos_avisos add constraint edictos_avisos_demora_check
       check (motivo not in ('demora', 'tope')
              or (publicacion_desde is null and publicacion_hasta is null
                  and fecha_desde is null and fecha_hasta is null
                  and cardinality(publicaciones) = 0))""",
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
    print("listo: el aviso de que hoy no entró tiene su motivo")
    return 0


if __name__ == "__main__":
    sys.exit(main())

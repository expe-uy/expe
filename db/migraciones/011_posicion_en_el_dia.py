#!/usr/bin/env python3
"""
La posición dentro del día y la ocurrencia de cada movimiento (19/09/2026, B138).

DOS COSAS QUE HOY NO SE PUEDEN MOSTRAR BIEN, y las dos se arreglan con esto:

1. **LA REPETICIÓN SE PIERDE.** La identidad de un movimiento es el hash de
   fecha, tipo, decreto y sede, así que dos pasadas por Mesa De Giro el mismo
   día se colapsan en una (sección 5, «Colapsamos… a propósito»). La ocurrencia
   —la k-ésima vez que esa oficina aparece ese día, contada desde la más vieja—
   entra al hash **solo desde la segunda**, así que **ningún hash guardado
   cambia y no hay migración de hashes**: lo único que entra nuevo es la fila
   que antes se perdía.
2. **EL ORDEN LO DA EL ID**, o sea el orden en que insertamos. Sirve mientras
   todas las filas de un día entren en la misma consulta; el día que un día
   reciba movimientos en dos consultas —con la cadencia de producción puede
   pasar— la fila nueva entra con un id más alto y se ordena mal.

EL RELLENO DE `posicion` SALE DEL ORDEN DE INSERCIÓN, Y ESO ES VÁLIDO PORQUE SE
MIDIÓ: en producción, de 75 días con movimientos en 2 expedientes, **ninguno
recibió filas en más de una consulta** (19/09/2026, a pedido del responsable).
O sea que hoy el orden de inserción ES el orden del web service. Si no se
hubiera medido, este relleno sería una suposición sobre datos guardados.

**LA POSICIÓN CUENTA DESDE LA MÁS VIEJA**: 1 es la primera del día. El web
service lista de lo más nuevo a lo más viejo, también dentro del día, así que
dentro de un día el orden de lectura es `id desc` y por eso el relleno va en
ese orden. Con esto, `order by fecha, posicion` es el orden en que se lee, que
es el único que usan todas las lecturas (14.2, «dos caminos que muestran el
mismo dato en distinto orden»).

LO QUE NO HACE: no toca ningún hash y no marca nada como nuevo. Las
repeticiones que ya pasaron entran con una corrida aparte que las guarda como
históricas; si entraran como nuevas, se avisarían (el bug de los 44).

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/011_posicion_en_el_dia.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'movimientos' and column_name = 'ocurrencia')"""

SENTENCIAS = [
    "alter table movimientos add column if not exists posicion int",
    "alter table movimientos add column if not exists ocurrencia int not null default 1",
    # Solo las que no la tienen: correrla de nuevo no reordena nada.
    """update movimientos m set posicion = n.fila
         from (select id, row_number() over (partition by expediente_id, fecha
                                             order by id desc) as fila
                 from movimientos) n
        where n.id = m.id and m.posicion is null""",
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
        faltan = conn.execute(
            "select count(*) from movimientos where posicion is null").fetchone()[0]
    print(f"listo: cada movimiento sabe su lugar en el día. Sin posición: {faltan}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
El motivo del mensaje a quien ya estaba suscripto (B305, 05/10/2026).

LA DECISIÓN ES DEL RESPONSABLE, del 03/10/2026, opción (a): quien ya tenía un
expediente tiene el interruptor de edictos en `true` por el default de la 019 y
**nadie se lo dijo**. El alta lo anuncia de ahora en adelante; para los que ya
estaban, un mensaje con la salida, **una sola vez**.

VA POR LA COLA DE `envios`, porque va a un usuario y la lista de excepciones de
la sección 10 es cerrada. Eso pide el motivo nuevo en el check, que es esto.

Y LA IDEMPOTENCIA SALE GRATIS: el histórico de `envios` dice si esa persona ya
lo recibió, así que **no hace falta ninguna columna ni ninguna marca**. Es la
misma forma que el aviso de un rastreo, que ES la marca de que se hizo (B269).

QUEDA EXENTO DEL TOPE DE UN MENSAJE POR DÍA, Y ESO NO ES LO MISMO QUE LAS OTRAS
TRES EXENCIONES. `renovacion`, `bienvenida` y `borrar` están afuera porque son
respuestas a algo que la persona hizo recién; este **es un aviso que mandamos
nosotros**, así que por ese criterio debería contar.

Lo que lo deja afuera es otra cosa: **sale UNA SOLA VEZ**. Para un aviso que se
repite, el tope lo posterga —el de mañana sale igual—; para uno único, el tope
**lo elimina**, y basta con que ese día el expediente se haya movido para que la
persona no se entere nunca de que le prendimos una función que no pidió. Un
mensaje de más en un día es barato; este silencio no.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/025_el_mensaje_a_quien_ya_estaba.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): que el motivo nuevo entre, y
# que el índice del tope lo deje afuera. Las dos, porque son el mismo cambio:
# con el check solo, el aviso se puede encolar y el unique lo rechaza el día que
# el expediente se movió.
APLICADA = """select exists (
    select 1 from pg_constraint
     where conname = 'envios_motivo_check'
       and pg_get_constraintdef(oid) like '%edictos_ya_estabas%')
  and exists (
    select 1 from pg_indexes
     where indexname = 'envios_uno_por_dia_idx'
       and indexdef like '%edictos_ya_estabas%')"""

SENTENCIAS = [
    "alter table envios drop constraint if exists envios_motivo_check",
    """alter table envios add constraint envios_motivo_check
       check (motivo in ('movimiento','desaparicion','reserva','inactividad',
                         'renovacion','bienvenida','borrar','edictos_ya_estabas'))""",
    "drop index if exists envios_uno_por_dia_idx",
    """create unique index envios_uno_por_dia_idx
         on envios (suscripcion_id, destino_id, fecha_lote)
      where motivo not in ('renovacion', 'bienvenida', 'borrar',
                           'edictos_ya_estabas')""",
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
    print("listo: el mensaje a quien ya estaba tiene su motivo, exento del tope diario")
    return 0


if __name__ == "__main__":
    sys.exit(main())

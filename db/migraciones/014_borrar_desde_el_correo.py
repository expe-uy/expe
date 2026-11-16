#!/usr/bin/env python3
"""
Borrar todo desde el correo, con un correo que confirma (21/09/2026, B148).

Quien se dio de alta por correo podía dejar de recibir avisos, pero para que
borráramos el resto tenía que escribirnos: `/borrar_todo` existe solo en
Telegram. El responsable decidió la opción (B): el botón no borra, manda un
correo con un enlace de un solo uso que vence, y recién ese enlace muestra la
página y ejecuta.

POR QUÉ UN TOKEN NUEVO Y NO EL DE BAJA. El de baja no vence nunca (sección 9)
y su POST es el que dispara el cliente de correo con un clic
(`List-Unsubscribe-Post`). Colgar de ahí lo único irreversible del producto
dejaría borrarle todo a otro a cualquiera que tenga un correo viejo. El token
`borrar` vence y se confirma desde la casilla de hoy.

POR QUÉ UN MOTIVO EN LA COLA. El correo cuelga de una suscripción que existe,
así que no entra en la lista cerrada de los que se saltean la cola (sección
10). Y queda FUERA DEL TOPE DE UNO POR DÍA, como `renovacion` y `bienvenida`:
es la respuesta a algo que la persona hizo recién.

EL ORDEN DEL DESPLIEGUE: EL CÓDIGO ANTES QUE ESTA MIGRACIÓN. El código nuevo
dice `on conflict ... where motivo not in ('renovacion','bienvenida','borrar')`,
que implica el predicado viejo del índice y anda con los dos. El código viejo
con el índice nuevo NO anda: su `where` no implica el predicado nuevo, y
Postgres no encuentra el índice. Aplicada antes de desplegar, el worker y la
inactividad fallarían al encolar hasta que llegue el código.

Es idempotente: los checks se reescriben y el índice se recrea.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/014_borrar_desde_el_correo.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): los tres cambios, por su
# definición y no por su nombre, que ya existía.
APLICADA = """select
    exists (select 1 from pg_constraint where conname = 'envios_motivo_check'
              and pg_get_constraintdef(oid) like '%borrar%')
    and exists (select 1 from pg_constraint where conname = 'tokens_tipo_check'
              and pg_get_constraintdef(oid) like '%borrar%')
    and exists (select 1 from pg_indexes where indexname = 'envios_uno_por_dia_idx'
              and indexdef like '%borrar%')"""

SENTENCIAS = [
    "alter table envios drop constraint if exists envios_motivo_check",
    """alter table envios add constraint envios_motivo_check
         check (motivo in ('movimiento','desaparicion','reserva',
                           'inactividad','renovacion','bienvenida','borrar'))""",
    "alter table tokens drop constraint if exists tokens_tipo_check",
    """alter table tokens add constraint tokens_tipo_check
         check (tipo in ('vista','seguir','baja','borrar'))""",
    "drop index if exists envios_uno_por_dia_idx",
    """create unique index envios_uno_por_dia_idx
         on envios (suscripcion_id, destino_id, fecha_lote)
         where motivo not in ('renovacion', 'bienvenida', 'borrar')""",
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
    print("listo: el token y el motivo `borrar` existen")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
Agrega el motivo `bienvenida` a `envios` (15/09/2026, BACKLOG B33).

POR QUÉ ES UN MOTIVO Y NO UN MAIL SUELTO. Los dos correos que no pasan por la
cola —la verificación del alta y el resumen— no pasan porque no cuelgan de
ninguna suscripción (sección 10). Este sí: cuando se manda, la suscripción
acaba de crearse. La lista de excepciones es cerrada, y este no necesita entrar.

Y QUEDA FUERA DEL TOPE DE UNO POR DÍA, como `renovacion` y por el mismo motivo:
es la respuesta a algo que la persona hizo recién, no un aviso que mandamos
nosotros. Si contara, darse de alta un día con movimiento se comería el aviso de
ese día.

Es idempotente: el check se reescribe con el valor nuevo y el índice se recrea.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/007_bienvenida.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143). Acá la existencia del
# `check` NO alcanza: el esquema ya trae uno con ese nombre, y lo que esta
# migración hace es reemplazarlo para que acepte `bienvenida`. Por eso se
# mira su definición y no su nombre.
APLICADA = """select exists (select 1 from pg_constraint
                where conname = 'envios_motivo_check'
                  and pg_get_constraintdef(oid) like '%bienvenida%')"""

SENTENCIAS = [
    "alter table envios drop constraint if exists envios_motivo_check",
    """alter table envios add constraint envios_motivo_check
         check (motivo in ('movimiento','desaparicion','reserva',
                           'inactividad','renovacion','bienvenida'))""",
    "drop index if exists envios_uno_por_dia_idx",
    """create unique index envios_uno_por_dia_idx
         on envios (suscripcion_id, destino_id, fecha_lote)
         where motivo not in ('renovacion', 'bienvenida')""",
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
    print("listo: el motivo bienvenida existe")
    return 0


if __name__ == "__main__":
    sys.exit(main())

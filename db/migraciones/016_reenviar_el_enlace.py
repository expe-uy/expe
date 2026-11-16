#!/usr/bin/env python3
"""
Volver a mandar el enlace de un resultado de edictos (24/09/2026, B266).

EL CASO, del responsable: alguien encuentra un edicto, y a la semana quiere
volver a mirarlo cuando va al juzgado. Hoy el único lugar que crea un token de
edictos es el sender al despachar el aviso, así que **si el enlace se perdió no
hay ninguna forma de volver a verlo**, y la búsqueda no se puede repetir porque
es una sola por cuenta (R8, medida 1).

LO QUE ESTA COLUMNA HABILITA ES REUSAR EL DESPACHO QUE YA EXISTE, que es lo que
pidió el responsable: volver el aviso a `pendiente` y el sender lo manda otra
vez, con un token nuevo, **por el canal verificado** —nunca en pantalla en el
momento (R8, medida 2)—. Y no es una búsqueda nueva: el resultado ya se entregó,
es el mismo aviso y el mismo nombre, así que no toca el límite.

POR QUÉ HACE FALTA LA COLUMNA Y NO ALCANZA CON VOLVER EL ESTADO A `pendiente`:
el mensaje de un aviso de rastreo dice que la búsqueda terminó, y mandado de
nuevo una semana después diría algo que no pasó (14.5). Con la cuenta, el sender
sabe que es un reenvío y usa su propio texto. Y de paso acota cuántas veces se
puede pedir: `politicas.MAX_REENVIOS_ENLACE_EDICTOS`, porque cada reenvío es un
mensaje que sale.

NO GUARDA NADA NUEVO SOBRE LA PERSONA (R8): es un entero por aviso, y el aviso
ya existía. Se va con él.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/016_reenviar_el_enlace.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'edictos_avisos' and column_name = 'reenvios')"""

SENTENCIAS = [
    """alter table edictos_avisos
       add column if not exists reenvios int not null default 0""",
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
    print("listo: el enlace de un resultado se puede volver a mandar")
    return 0


if __name__ == "__main__":
    sys.exit(main())

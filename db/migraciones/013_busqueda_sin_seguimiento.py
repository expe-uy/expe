#!/usr/bin/env python3
"""
La búsqueda hacia atrás sin dejar seguimiento activo (20/09/2026, B179).

`/edictos` hacía tres cosas: buscar en las publicaciones de los últimos seis
meses, activar el seguimiento y administrar lo ya activo. Se parte en dos
comandos, y **quien quiere mirar una sola vez deja de quedar suscripto sin
querer**.

POR QUÉ UNA MARCA Y NO UNA TABLA NUEVA. La tanda recorre
`edictos_seguimientos`: una búsqueda que viviera en otro lado necesitaría su
propia tanda, su propio aviso y su propia página, o sea tres copias de lo que
ya existe (14.4). Con la marca reusa todo —la tanda, el aviso, la página del
resultado, el candado, el tope del día y el aviso de demora— y lo único propio
es qué se hace cuando el rastreo se resuelve.

QUÉ HACE LA MARCA, EXACTAMENTE: la tanda resuelve el rastreo igual que
siempre y después **no mira hacia adelante**, así que esa persona no recibe
ningún aviso de publicación nueva. Eso es todo lo que la distingue.

LO QUE NO HACE, Y LA PRIMERA VERSIÓN DE ESTE ARCHIVO DECÍA QUE SÍ: borrar la
fila al resolverse. La página del resultado vuelve a buscar el nombre
declarado dentro de la publicación —por eso apagar el seguimiento borra los
avisos con sus enlaces— así que una fila borrada deja muerto el enlace que
acabamos de mandar. El nombre de una búsqueda vive lo mismo que el de un
seguimiento.

UNA SOLA FILA POR PERSONA, y no hizo falta tocar la clave. Quien pide una
búsqueda y después quiere el seguimiento no abre una segunda: la que tiene
**se convierte**, y por eso no gasta otro rastreo. Es el mismo nombre y el
mismo pedido.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/013_busqueda_sin_seguimiento.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'edictos_seguimientos' and column_name = 'solo_busqueda')"""

SENTENCIAS = [
    """alter table edictos_seguimientos
       add column if not exists solo_busqueda boolean not null default false""",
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
    print("listo: la búsqueda se puede pedir sin dejar seguimiento")
    return 0


if __name__ == "__main__":
    sys.exit(main())

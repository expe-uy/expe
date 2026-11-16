#!/usr/bin/env python3
"""
Apagar los edictos por expediente (26/09/2026, addendum del responsable a B279).

LA DECISIÓN, del responsable: con el replanteo del flujo el seguimiento de
edictos por IUE llega **por defecto** al dar de alta un expediente, avisado en el
alta, **y apagable por expediente**. Hoy la persona elige entrar a edictos; con
esto le llega sola, y un edicto se publica cuando no se pudo encontrar a alguien,
así que recibir uno del propio juicio puede asustar. El interruptor es lo que
hace que eso no sea irreversible ni total.

POR QUÉ EL ESQUEMA DE HOY NO LO SOPORTA, que es lo que hizo falta contestar antes
(medido el 26/09/2026): `edictos_avisos` cuelga de `usuario_id` y `destino_id`, y
**no tiene con qué decir de qué expediente es un aviso**; y
`edictos_seguimientos` tiene `usuario_id` como CLAVE PRIMARIA, o sea una fila por
persona, así que no puede guardar estado por expediente ni con una columna más.

LAS DOS COLUMNAS, Y POR QUÉ CADA UNA DONDE VA:

  - `edictos_avisos.suscripcion_id`: de qué expediente es este aviso. **Nullable
    a propósito**, y no es un descuido: los avisos de una búsqueda POR NOMBRE no
    son de ningún expediente, y ahí `null` es el dato correcto —lo que no se
    puede usar no está (14.6)—. Con `on delete cascade`, igual que las otras dos
    referencias de la tabla: un aviso de un expediente que ya no se sigue no
    significa nada, y apagar el seguimiento ya borra los avisos con sus enlaces.

  - `suscripciones.edictos_avisar`: el interruptor, **en `true`**, que es la
    decisión de que sea automático. Va en `suscripciones` y no en una tabla
    nueva porque describe un hecho DE ESA SUSCRIPCIÓN y vive y muere con ella:
    darla de baja se lo lleva sin que nadie se acuerde de nada.

LO QUE ESTA MIGRACIÓN NO HACE, dicho para que no se lea como el feature: nada la
lee todavía. La tanda no genera avisos por expediente hasta que el flujo nuevo
esté escrito, así que hoy el interruptor no apaga nada porque no hay nada
prendido. Es preparatoria, y el README lo dice.

R8 NO SE TOCA: ninguna de las dos columnas guarda nada sobre la persona ni sobre
ninguna coincidencia. Una dice de qué expediente —que la propia persona declaró
al darlo de alta— y la otra es un booleano suyo.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/019_edictos_por_expediente.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): las dos columnas que deja.
APLICADA = """select (select count(*) from information_schema.columns
                       where table_schema = 'public'
                         and (table_name, column_name) in
                             (('edictos_avisos', 'suscripcion_id'),
                              ('suscripciones', 'edictos_avisar'))) = 2"""

SENTENCIAS = [
    """alter table edictos_avisos
       add column if not exists suscripcion_id bigint
       references suscripciones(id) on delete cascade""",
    # El índice es por el cascade y por la consulta del interruptor: sin él,
    # borrar una suscripción recorre la tabla entera de avisos.
    """create index if not exists edictos_avisos_suscripcion
       on edictos_avisos (suscripcion_id)
       where suscripcion_id is not null""",
    """alter table suscripciones
       add column if not exists edictos_avisar boolean not null default true""",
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
    print("listo: los edictos se pueden apagar por expediente")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
La ventana deslizante de búsquedas hacia atrás (26/09/2026, tabla B).

QUÉ GUARDA: una fila por búsqueda hacia atrás, con el usuario y cuándo. **Nada
más.** Ni el nombre que se buscó, ni si encontró algo, ni cuántas entradas: eso
es exactamente lo que R8 no deja guardar, y para contar no hace falta.

ES LA MISMA FORMA QUE `edictos_cambios_nombre`, que R8 ya aprobó con estas
palabras: «los cambios de nombre se cuentan con su fecha y SIN el nombre».
Guardar los nombres probados habría armado la lista de nombres de terceros que
alguien buscó (14.6), y acá pasa lo mismo.

LAS TRES CONDICIONES, Y LAS TRES YA SON DE R8:
  - **se va con `BORRAR TODO`** (por la cascada de `usuarios`), porque ahí la
    persona pidió que no quede nada;
  - **sobrevive a apagar el seguimiento y a cambiar el nombre**, porque si no
    apagar y prender saltearía el límite. Es la asimetría que R8 ya escribió;
  - **no entra a ninguna métrica que lleve un nombre.**

LO ÚNICO QUE AGREGA SOBRE HOY es la secuencia de cuándo buscó una cuenta, que es
actividad de la persona y no información sobre a quién buscó — y que
`edictos_cambios_nombre` ya tiene.

Y LA EDAD DE LA CUENTA SALE DE ACÁ, de `min(hecha_at)`: sin columna nueva, sin
consulta nueva y sin un segundo reloj. Por eso la tabla no guarda «cuándo
empezó»: sería el mismo dato dos veces (14.4).

LO QUE ESTA MIGRACIÓN NO HACE: los límites viejos —los 2 cambios cada 90 días,
los 3 intentos y los 7 días de la IUE— **siguen en pie**. Caen con el flujo que
use esta ventana, porque sacarlos toca textos que van a revisión del
responsable, y escribirlos dos veces es lo que se está evitando.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/021_busquedas_de_edictos.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143).
APLICADA = "select to_regclass('public.edictos_busquedas') is not null"

SENTENCIAS = [
    """create table if not exists edictos_busquedas (
         id         bigserial primary key,
         usuario_id bigint not null references usuarios(id) on delete cascade,
         hecha_at   timestamptz not null default now()
       )""",
    # El índice es el de la consulta del mecanismo: las de una cuenta en la
    # ventana, de la más vieja a la más nueva.
    """create index if not exists edictos_busquedas_usuario
       on edictos_busquedas (usuario_id, hecha_at)""",
    # EL PERMISO VA CON LA TABLA (13/10/2026). Las migraciones corren como
    # `postgres`, y una tabla creada así es de `postgres` y NO le da nada al rol
    # con que corre el servicio: en producción el bot daba «permission denied»
    # en cada pedido de búsqueda hacia atrás, desde que existe esta tabla, y el
    # banco —donde todo es del mismo usuario— no lo podía mostrar. Se hace solo
    # si el rol existe, para no romper en una base de desarrollo.
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on edictos_busquedas to expe;
           grant usage, select on sequence edictos_busquedas_id_seq to expe;
         end if;
       end $$""",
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
    print("listo: las búsquedas hacia atrás se cuentan con su fecha y sin el nombre")
    return 0


if __name__ == "__main__":
    sys.exit(main())

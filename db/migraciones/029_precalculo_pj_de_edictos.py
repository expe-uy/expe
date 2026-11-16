#!/usr/bin/env python3
"""
Lo que dice el Poder Judicial de cada edicto, precalculado (17/10/2026, B383-d).

POR QUÉ: `/e/<token>/pj` consultaba al Poder Judicial mientras la persona
esperaba, y con el servicio lento la página decía «no pudimos consultar». Ahora
la consulta se hace una vez por edicto, en segundo plano, y se guarda acá.

**LA CLAVE ES EL EDICTO Y NO HAY NINGUNA COLUMNA QUE APUNTE A UNA PERSONA (R8).**
Ni `usuario_id`, ni `aviso_id`, ni el token, ni el nombre buscado, ni quién lo
pidió: la fila dice «del edicto N de la publicación P, la pregunta Q dio R», y
un test recorre las columnas y las claves foráneas para que siga siendo así.
LA IUE SÍ SE GUARDA, y es una decisión que se escribe acá: sin ella la corrida
nocturna no puede reintentar una consulta caída, y es la que el propio edicto
publica. No es la asociación que R8 prohíbe —un nombre con un expediente—: la
fila no sabe de qué nombre salió. **Si alguna vez aparece una forma de vincular
la fila a una cuenta, se para.**

**SIN EL TEXTO DEL DECRETO (R2) Y SIN LA DIRECCIÓN DEL PDF.** `datos` lleva lo
que la página dibuja —la sede, los medios con sus fechas, el rubro—, que es del
edicto y público. La dirección del PDF es una credencial y no se guarda: el
documento se vuelve a consultar al pedirlo.

Se va sola: la corrida nocturna borra lo que pasó de
`politicas.DIAS_VIGENCIA_PJ` días.

Es idempotente.

CÓMO SE REVIERTE: `REVERTIR`, acá abajo. No pierde nada que no se pueda volver a
pedir al Poder Judicial.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/029_precalculo_pj_de_edictos.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143).
APLICADA = "select to_regclass('public.edictos_pj') is not null"

SENTENCIAS = [
    """create table if not exists edictos_pj (
         publicacion    int not null,
         edicto         int not null,
         pregunta       text not null check (pregunta in ('juzgado', 'medios')),
         iue            text not null,
         estado         text not null
                        check (estado in ('consultando', 'ok', 'sin_datos', 'error')),
         datos          jsonb,
         intentos       int not null default 0,
         actualizado_at timestamptz not null default now(),
         primary key (publicacion, edicto, pregunta)
       )""",
    # La corrida nocturna busca lo caído y lo viejo por estado y fecha.
    """create index if not exists edictos_pj_estado
       on edictos_pj (estado, actualizado_at)""",
    # EL PERMISO VA CON LA TABLA (13/10/2026): una tabla creada por `postgres`
    # no le da nada al rol del servicio. Sin secuencia: la clave es compuesta.
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on edictos_pj to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists edictos_pj"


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
    print("listo: lo que dice el Poder Judicial de cada edicto se guarda por edicto, "
          "sin ninguna referencia a una persona")
    return 0


if __name__ == "__main__":
    sys.exit(main())

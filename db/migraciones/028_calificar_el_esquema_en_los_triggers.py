#!/usr/bin/env python3
"""
Calificar el esquema en las dos funciones de trigger (B358, 14/10/2026).

**EL HALLAZGO: HOY NO SE PUEDE RESTAURAR UN `pg_dump` DE PRODUCCIÓN.** Apareció
la noche del 13/10/2026 probando la restauración que el responsable puso como
condición para tocar producción, o sea que la condición encontró algo.

`pg_dump` escribe `SET search_path = ''` al principio de todo volcado desde
PostgreSQL 10, a propósito: un volcado no puede depender del search_path de
quien lo restaura. Las dos funciones de trigger del esquema referencian su tabla
**sin calificar**, así que al restaurar no la encuentran:

    ERROR:  relation "suscripciones" does not exist
    CONTEXTO:  PL/pgSQL function public.chequear_tope_suscripciones(...) line 13 at IF

Y como el trigger es `before insert`, **el INSERT de `suscripciones` falla y
arrastra a todo lo que la referencia**: `edictos_avisos`, `edictos_tokens`,
`envios` y `tokens`. Medido: 6 errores en la restauración; con la función
calificada a mano, **0 errores y los 8 conteos idénticos a producción**.

**SON LAS DOS, Y LA SEGUNDA NUNCA DIO SÍNTOMA** (medido el 14/10/2026 sobre
`db/schema.sql` y contra producción, que no tiene ninguna otra función):

| función | línea | referencia |
|---|---|---|
| `chequear_tope_suscripciones` | 705 | `from suscripciones` |
| `chequear_tope_renovaciones` | 743 | `from envios` |

La de renovaciones no se vio porque su trigger solo corre al insertar un envío
con motivo `renovacion`, y la restauración moría antes de llegar ahí. **Es la
misma falla esperando otro día**, que es por qué esta migración arregla las dos
y no la que apareció.

**DOS DEFENSAS, Y CADA UNA CUBRE LO QUE LA OTRA NO:**

1. **Calificar `public.`**, que es lo explícito: quien lea la función ve contra
   qué tabla va, sin tener que saber qué search_path había.
2. **`SET search_path = public, pg_temp` en la función**, que cubre **lo que no
   está escrito todavía**: una referencia nueva que alguien agregue sin
   calificar no vuelve a romper la restauración. `pg_temp` va al final y no al
   principio por seguridad: adelante, un objeto temporal con el nombre de una
   tabla secuestraría la consulta.

La redundancia es a propósito. Con solo (1), la próxima línea sin calificar
reabre el agujero **y no falla hasta el día que haya que restaurar** (14.1).
Con solo (2), la función se lee sin saber contra qué va.

**NO CREA TABLA NI SECUENCIA, ASÍ QUE NO LLEVA GRANT** (B354, verificado): solo
reemplaza dos funciones y no toca ninguna tabla. **Y no hace falta `grant
execute`**: un trigger se ejecuta sin que el rol que dispara tenga EXECUTE sobre
su función, y además `create function` le da EXECUTE a `public` por defecto. Lo
que sí se verifica después de aplicarla es que el rol de la aplicación pueda
insertar una suscripción, que es lo que dispara el trigger.

**EL CUERPO ES EL MISMO, letra por letra, salvo las dos líneas calificadas.**
Si alguna vez el esquema cambia estas funciones, esta migración queda vieja y lo
que manda es `db/schema.sql`: por eso `APLICADA` pregunta por lo que esto deja
—la calificación y el search_path— y no por el cuerpo entero.

Es idempotente: `create or replace`.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/028_calificar_el_esquema_en_los_triggers.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): las cuatro cosas, porque son
# el mismo cambio. Con la calificación sola, una referencia nueva sin calificar
# vuelve a romper la restauración; con el search_path solo, la función se lee
# sin saber contra qué tabla va.
APLICADA = """select
    (select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace
      where n.nspname = 'public'
        and p.proname in ('chequear_tope_suscripciones', 'chequear_tope_renovaciones')
        and p.prosrc like '%public.%'
        and p.proconfig::text like '%search_path=public%') = 2"""

SENTENCIAS = [
    """create or replace function chequear_tope_suscripciones() returns trigger
       language plpgsql
       set search_path = public, pg_temp
       as $fn$
       begin
         if not new.activa then
           return new;
         end if;

         -- Forma de UN argumento, que toma bigint. La de dos argumentos es
         -- (int, int) y `usuarios.id` es bigint: con ella el trigger falla en todo
         -- insert y no se puede crear ninguna suscripción. Para no compartir espacio
         -- de locks con el otro trigger, aquel usa el mismo id en negativo.
         perform pg_advisory_xact_lock(new.usuario_id);

         -- CALIFICADA (B358): sin `public.`, la restauración de un `pg_dump`
         -- —que fija `search_path = ''`— no encuentra la tabla y el INSERT falla.
         if (select count(*) from public.suscripciones
              where usuario_id = new.usuario_id
                and activa
                and id is distinct from new.id) >= 3 then
           raise exception 'tope de 3 expedientes activos por usuario (usuario_id=%)',
             new.usuario_id
             using errcode = 'check_violation';
         end if;

         return new;
       end;
       $fn$""",
    """create or replace function chequear_tope_renovaciones() returns trigger
       language plpgsql
       set search_path = public, pg_temp
       as $fn$
       begin
         if new.motivo <> 'renovacion' then
           return new;
         end if;

         -- En negativo, para no colisionar con el lock por usuario del otro trigger.
         perform pg_advisory_xact_lock(-new.suscripcion_id);

         -- CALIFICADA (B358), igual que la otra: esta nunca dio síntoma porque su
         -- trigger solo corre con un envío de motivo `renovacion`, y la
         -- restauración moría antes de llegar ahí.
         if (select count(*) from public.envios
              where suscripcion_id = new.suscripcion_id
                and motivo = 'renovacion'
                and fecha_lote = new.fecha_lote) >= 3 then
           raise exception 'tope de 3 renovaciones por día (suscripcion_id=%)',
             new.suscripcion_id
             using errcode = 'check_violation';
         end if;

         return new;
       end;
       $fn$""",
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
    print("listo: las dos funciones de trigger califican el esquema y fijan "
          "search_path. Un `pg_dump` de esta base ya se puede restaurar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

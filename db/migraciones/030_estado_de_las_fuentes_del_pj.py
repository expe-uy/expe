#!/usr/bin/env python3
"""
El estado de cada fuente del Poder Judicial y sus episodios de caída (23/10/2026, B463).

POR QUÉ: nadie se enteraba de que el Poder Judicial estaba caído (el 23/10 la consulta pública
estuvo en mantenimiento). `pj_fuentes` lleva las fallas seguidas de cada fuente; `pj_episodios`,
cuándo empezó y terminó cada caída y si ya se avisó. El vigía los lee.

**NINGUNA COLUMNA GUARDA NADA DE NADIE (R8, R5):** ni IUE, ni nombre, ni el texto de la respuesta.
Una fuente, un tipo y unas horas. Un test recorre las columnas para que siga así.

Los episodios terminados se podan solos a los 30 días (`fuentes_pj.podar`).

Es idempotente. CÓMO SE REVIERTE: `REVERTIR`, acá abajo; no pierde nada que no se vuelva a medir.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/030_estado_de_las_fuentes_del_pj.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143).
APLICADA = "select to_regclass('public.pj_episodios') is not null"

SENTENCIAS = [
    """create table if not exists pj_fuentes (
         fuente           text primary key
                          check (fuente in ('expedientes', 'decreto', 'edictos')),
         fallas_seguidas  int not null default 0,
         primera_falla_at timestamptz,
         ultima_falla_at  timestamptz,
         ultimo_tipo      text check (ultimo_tipo in ('mantenimiento', 'error', 'sin_respuesta')),
         ultimo_ok_at     timestamptz,
         -- B464: la última prueba de reintento, para que sea a lo sumo una cada 20 minutos por fuente
         ultima_prueba_at timestamptz
       )""",
    """create table if not exists pj_episodios (
         id                bigserial primary key,
         fuente            text not null check (fuente in ('expedientes', 'decreto', 'edictos')),
         tipo              text not null
                           check (tipo in ('mantenimiento', 'error', 'sin_respuesta')),
         inicio            timestamptz not null,
         fin               timestamptz,
         avisado_at        timestamptz,
         vuelta_avisada_at timestamptz,
         -- B464: el último recordatorio diario de una caída que pasa de 24 horas
         recordado_at      timestamptz
       )""",
    # A lo sumo un episodio abierto por fuente: el `on conflict` de `fuentes_pj.registrar` se apoya acá.
    """create unique index if not exists pj_episodios_abierto
       on pj_episodios (fuente) where fin is null""",
    # EL PERMISO VA CON LA TABLA (13/10/2026), y la secuencia con ella.
    """do $$ begin
         if exists (select from pg_roles where rolname = 'expe') then
           grant select, insert, update, delete on pj_fuentes, pj_episodios to expe;
           grant usage, select on sequence pj_episodios_id_seq to expe;
         end if;
       end $$""",
]

REVERTIR = "drop table if exists pj_episodios; drop table if exists pj_fuentes"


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
    print("listo: el estado de cada fuente del Poder Judicial y sus episodios de caída")
    return 0


if __name__ == "__main__":
    sys.exit(main())

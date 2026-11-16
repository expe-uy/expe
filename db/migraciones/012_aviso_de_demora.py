#!/usr/bin/env python3
"""
El aviso de que todavía no pudimos buscar (20/09/2026, B180 (b)).

Un rastreo hacia atrás queda pendiente hasta que el archivo cubra la ventana, y
eso puede tardar días. Hasta hoy la persona no se enteraba de nada: activaba y
esperaba, y el silencio se lee igual que "todavía no salió nada" (14.1, en la
pantalla donde más importa). Ahora, pasado el mismo umbral con el que el resumen
alerta al responsable (`politicas.HORAS_RASTREO_TRABADO`), le sale un aviso por
su canal diciendo que no pudimos buscar todavía.

QUÉ CAMBIA EN LA TABLA, Y POR QUÉ NO ES UNA TABLA NUEVA. El aviso de demora va
por `edictos_avisos` para heredar el despacho que ya existe —reclamo con `skip
locked`, reintentos, rebote duro y bloqueo del destino—, y lo que no tiene es
todo lo que describe una lectura: no leyó ninguna publicación, así que el rango
y las fechas quedan en `null` en vez de en ceros. LO QUE NO SE PUEDE USAR NO
ESTÁ (14.6): un cero se puede mostrar, un `null` no.

LA MARCA DE UNA VEZ POR EPISODIO va en `edictos_seguimientos.demora_avisada_at`.
Sin ella, cada corrida de la tanda mandaría el mismo mensaje todas las noches,
que es acoso y además enseña a ignorarlo. Se borra con el seguimiento.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/012_aviso_de_demora.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): el `check` que deja, que
# es propio de esta migración y no existe en el esquema.
APLICADA = """select exists (select 1 from pg_constraint
                where conname = 'edictos_avisos_demora_check')"""

SENTENCIAS = [
    # El motivo nuevo.
    "alter table edictos_avisos drop constraint if exists edictos_avisos_motivo_check",
    """alter table edictos_avisos add constraint edictos_avisos_motivo_check
       check (motivo in ('rastreo', 'nuevo', 'demora'))""",
    # El rango de lo leído deja de ser obligatorio: la demora no leyó nada.
    "alter table edictos_avisos alter column publicacion_desde drop not null",
    "alter table edictos_avisos alter column publicacion_hasta drop not null",
    "alter table edictos_avisos alter column fecha_desde drop not null",
    "alter table edictos_avisos alter column fecha_hasta drop not null",
    # EL CHECK DEL RANGO PASA A TENER NOMBRE. Se llamaba `edictos_avisos_check3`,
    # que es el nombre que le pone Postgres y depende del orden en que se
    # crearon los demás: un nombre así no se puede volver a nombrar con
    # confianza en la próxima migración.
    "alter table edictos_avisos drop constraint if exists edictos_avisos_check3",
    "alter table edictos_avisos drop constraint if exists edictos_avisos_rango_check",
    """alter table edictos_avisos add constraint edictos_avisos_rango_check
       check ((motivo in ('rastreo', 'demora') or cardinality(publicaciones) >= 1)
              and publicacion_desde <= all (publicaciones)
              and publicacion_hasta >= all (publicaciones))""",
    # Y LA DEMORA NO PUEDE TRAER NADA DE UNA LECTURA QUE NO HUBO. Sin esto, una
    # fila de demora con un rango adentro se mostraría como un rastreo hecho.
    "alter table edictos_avisos drop constraint if exists edictos_avisos_demora_check",
    """alter table edictos_avisos add constraint edictos_avisos_demora_check
       check (motivo <> 'demora'
              or (publicacion_desde is null and publicacion_hasta is null
                  and fecha_desde is null and fecha_hasta is null
                  and cardinality(publicaciones) = 0))""",
    # La marca de una vez por episodio.
    "alter table edictos_seguimientos add column if not exists demora_avisada_at timestamptz",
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
    print("listo: el aviso de demora tiene su motivo y su marca")
    return 0


if __name__ == "__main__":
    sys.exit(main())

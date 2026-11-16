#!/usr/bin/env python3
"""
Marca de sede suprimida en `sedes`, con su fuente y su fecha (19/09/2026, B174).

La guía de oficinas del Poder Judicial marca 68 fichas como «Suprimido», y 19
de ellas están cargadas en la tabla con dirección, teléfono y correo propio,
porque **el listado de autoridades no las marca**. Dos fuentes del mismo
organismo diciendo cosas distintas sobre si una sede existe.

**DECIDIDO POR EL RESPONSABLE (19/09/2026): no se vacían.** Las 19 comparten
domicilio con una sede que la guía no marca suprimida, así que el dato lleva al
edificio donde efectivamente hay que ir, y vaciarlo dejaría sin dirección justo
a quien tiene un expediente viejo de esa sección. Pero la sección 2 dice que una
suprimida no puede quedar usable, así que **no se ignora: se marca**.

LAS TRES COLUMNAS SON UNA SOLA COSA, y por eso van juntas: la marca no vale sin
decir QUIÉN lo dice y CUÁNDO lo leímos. Una marca sin fuente es la afirmación
sin verificar de la 14.3, y sin fecha es la vigencia que no se puede revisar
(R5, el corolario).

**LA FECHA ES CUÁNDO LEÍMOS LA GUÍA, NO DESDE CUÁNDO ESTÁ SUPRIMIDA**: eso
último no lo dice ninguna de las dos fuentes, y por eso ningún texto lo afirma.

No marca nada: eso lo hace `scripts/completar_sedes.py`, con su reporte y su
`--aplicar`. Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/010_sedes_suprimidas.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna que deja.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public'
                  and table_name = 'sedes' and column_name = 'suprimida')"""

SENTENCIAS = [
    "alter table sedes add column if not exists suprimida boolean not null default false",
    "alter table sedes add column if not exists suprimida_fuente text",
    "alter table sedes add column if not exists suprimida_leida_at date",
    # La marca sin fuente no se puede revisar, y una fuente sin marca no
    # significa nada: o están las tres o no está ninguna.
    """alter table sedes drop constraint if exists sedes_suprimida_con_fuente""",
    """alter table sedes add constraint sedes_suprimida_con_fuente check (
           (suprimida and suprimida_fuente is not null
            and suprimida_leida_at is not null)
           or (not suprimida and suprimida_fuente is null
               and suprimida_leida_at is null))""",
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
    print("listo: `sedes` puede decir que una sede figura suprimida, y quién lo dice")
    return 0


if __name__ == "__main__":
    sys.exit(main())

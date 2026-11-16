#!/usr/bin/env python3
"""
Más de un nombre por cuenta en edictos (26/09/2026, addendum del responsable).

LA DECISIÓN, con su motivo: **todos los modelos que quedan sobre la mesa
necesitan más de un nombre por cuenta** —el replanteo son dos, la variante D
también—, así que la migración hay que hacerla con cualquiera de ellos. Y va
ahora por una razón de tiempo: **producción tiene cero filas en esta tabla**, así
que hoy cuesta nada y con datos adentro costaría mucho.

QUÉ CAMBIA: `edictos_seguimientos` tenía `usuario_id` como CLAVE PRIMARIA, o sea
una fila por persona. Pasa a tener su propio `id` y la unicidad se mueve a
`(usuario_id, apellidos, nombres)`: el mismo nombre no se puede declarar dos
veces, y dos nombres distintos sí.

Y `demora_avisada_at` NO SE MUEVE CON LAS DEMÁS: se va a `usuarios`.

  - **Describe un hecho de la persona y no del nombre**: que ya le avisamos que
    su búsqueda está demorada, una vez por episodio (B180). Si viajara por
    nombre, tres nombres pendientes mandarían **tres avisos de demora** a la
    misma persona, y eso no falla: llega.
  - **Y va en `usuarios` por la vida útil, no por orden** (el argumento es del
    responsable): tiene que sobrevivir a apagar el seguimiento —si no, apagar y
    prender devuelve el aviso, que es el agujero que R8 ya tapó con los
    contadores— y tiene que morir con `BORRAR TODO`. `usuarios` es la única
    tabla que ya tiene exactamente esa vida, sin que nadie se acuerde de nada;
    una tabla propia la tendría solo si alguien recuerda no borrarla al apagar.
  - **Es el criterio de la 018 al revés**: allá una fila por persona era la razón
    para NO meterlo en `edictos_seguimientos`; acá una fila por persona es la
    razón para meterlo en la tabla de la persona.

LO QUE ESTA MIGRACIÓN NO HACE, y está escrito para que no se lea como el
feature: **el código sigue asumiendo un nombre por cuenta**, en quince lugares.
Adaptarlo de verdad —qué nombre para cada operación— es la decisión de producto
del replanteo y va con el flujo que la necesita. Lo que sí entra con esta
migración es **una guarda en cada lectura por usuario que falla ruidosamente si
vuelve más de una fila**: el esquema ya admite N, hoy sigue haciendo lo de
siempre con N=1, y el día que aparezca el segundo nombre el código se para y se
ve, en vez de elegir una fila al azar (14.1).

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/020_varios_nombres_por_cuenta.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna nueva en
# `usuarios` y la unicidad movida.
APLICADA = """select exists (select 1 from information_schema.columns
                where table_schema = 'public' and table_name = 'usuarios'
                  and column_name = 'edictos_demora_avisada_at')
              and exists (select 1 from pg_constraint
                where conname = 'edictos_seguimientos_nombre_unico')"""

SENTENCIAS = [
    """alter table usuarios
       add column if not exists edictos_demora_avisada_at timestamptz""",
    # La copia corre SOLO si la columna vieja todavía está: sin esta guarda, la
    # segunda corrida falla al nombrar una columna que ya se fue.
    """do $$
       begin
         if exists (select 1 from information_schema.columns
                     where table_schema = 'public'
                       and table_name = 'edictos_seguimientos'
                       and column_name = 'demora_avisada_at') then
           update usuarios u
              set edictos_demora_avisada_at = s.demora_avisada_at
             from edictos_seguimientos s
            where s.usuario_id = u.id and s.demora_avisada_at is not null;
           alter table edictos_seguimientos drop column demora_avisada_at;
         end if;
       end $$""",
    "alter table edictos_seguimientos drop constraint if exists edictos_seguimientos_pkey",
    """alter table edictos_seguimientos
       add column if not exists id bigserial primary key""",
    # LA GUARDA VA ADENTRO DEL SQL Y NO EN UN `except`: un error dentro de una
    # transacción de Postgres **la deja abortada**, así que atrapar el
    # "ya existe" y seguir dejaría el resto de la migración sin aplicar y sin
    # que nadie lo note. Lo agarró correr la migración dos veces (26/09/2026).
    """do $$
       begin
         if not exists (select 1 from pg_constraint
                         where conname = 'edictos_seguimientos_nombre_unico') then
           alter table edictos_seguimientos
             add constraint edictos_seguimientos_nombre_unico
             unique (usuario_id, apellidos, nombres);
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
        # «ES IDEMPOTENTE» ERA FALSO HASTA EL 17/10/2026, y lo encontró armar el CI
        # (B379), no leer la docstring: sobre una base donde la 020 ya estaba
        # aplicada —el esquema final, o la copia de producción— `SENTENCIAS`
        # intenta soltar la clave primaria `id`, de la que cuelga la FK de
        # `edictos_avisos`, y revienta. En producción no pasaba porque el despliegue
        # aplica solo las que FALTAN; pasa si alguien la corre dos veces a mano. Se
        # pregunta antes, igual que la 026: lo que la 14.3 prohíbe es la garantía
        # que se afirma en un comentario y nada la ejerce.
        if conn.execute(APLICADA).fetchone()[0]:
            print("ya estaba aplicada: no hay nada que hacer")
            return 0
        with conn.transaction():
            for sentencia in SENTENCIAS:
                conn.execute(sentencia)
    print("listo: una cuenta puede declarar más de un nombre")
    return 0


if __name__ == "__main__":
    sys.exit(main())

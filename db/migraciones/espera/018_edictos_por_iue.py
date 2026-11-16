#!/usr/bin/env python3
"""
Buscar edictos por IUE, además de por nombre (25/09/2026, B269).

POR QUÉ UNA TABLA Y NO UNA COLUMNA EN `edictos_seguimientos`: esa tabla tiene
`usuario_id` como clave primaria, o sea **una fila por persona**, y acá van
hasta `politicas.MAX_IUES_EDICTOS` por cuenta. Meterlo ahí obligaría a romper
la clave primaria de lo que hoy funciona.

Y NO ES LO QUE R8 PROHÍBE, que es la pregunta que hay que contestar antes de
guardar cualquier cosa de edictos. Lo prohibido es **la asociación entre un
nombre y un expediente que armamos nosotros al encontrar un edicto**: un índice
de personas. Acá la IUE **la declara la propia persona**, igual que cuando da de
alta un expediente, y sin un número dado no hay búsqueda posible sobre lo
guardado. R8 queda como está.

EL TOPE ES UN TRIGGER Y NO UNA CONSTRAINT, por lo mismo que el de las
suscripciones: «hasta 3 por usuario» no se puede expresar de forma declarativa.
El `3` vive en `politicas.MAX_IUES_EDICTOS` y acá hay una copia que **un test
cruza** (14.4: cuando la autoridad vive en otro lado, la constante de Python es
una copia y hace falta un test que la cruce).

SU DESCARTE ESTÁ DECIDIDO (27/09/2026, decisión del responsable sobre el plan de
cinco etapas de B269) Y TODAVÍA NO SE EJECUTÓ. La fuente de las IUE que se miran
para edictos va a ser **los expedientes que la persona ya sigue**
(`suscripciones.edictos_avisar`, migración 019), y no una lista declarada aparte,
así que esta tabla, su trigger y `politicas.MAX_IUES_EDICTOS` se van **en la
etapa 2**, con su reversión avisada como pide el README.

**NO SE CONSTRUYE NADA ENCIMA MIENTRAS TANTO**, y por eso se escribe acá y no solo
en el backlog: la tabla sigue en la base, no tiene un solo lector ni escritor en
el código, y sin esta nota se lee como una pieza esperando que la usen.

LO ÚNICO QUE LA HARÍA VOLVER, anotado con su condición: que aparezca el caso real
de querer los edictos de un expediente que **no** se sigue.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/018_edictos_por_iue.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143).
APLICADA = "select to_regclass('public.edictos_iues') is not null"

SENTENCIAS = [
    """create table if not exists edictos_iues (
         id                bigserial primary key,
         usuario_id        bigint not null references usuarios(id) on delete cascade,
         -- La IUE canónica, que es con la que se compara contra lo que trae
         -- cada entrada de la publicación; y la que escribió la persona, que
         -- es la que se le muestra (el formato es inconsistente entre sedes).
         iue               text not null,
         iue_original      text not null,
         agregada_at       timestamptz not null default now(),
         -- LA BÚSQUEDA HACIA ATRÁS, con la misma forma que la de nombre: se
         -- pide y se hace. Una por IUE, no una por cuenta: lo que la acota no
         -- es la privacidad —no arma ningún índice de personas— sino el costo
         -- de recorrer el archivo, que ya lo cubre el tope global del día.
         rastreo_pedido_at timestamptz,
         rastreo_hecho_at  timestamptz,
         -- Si la IUE se agregó después de que corriera su búsqueda hacia atrás,
         -- desde qué fecha se mira. Fecha y no número de publicación, por lo
         -- mismo que en los nombres: el número de la próxima no se sabe.
         desde             date,
         -- La tanda hacia adelante, igual que en los nombres.
         ultima_publicacion_leida int,
         dias_por_releer   date[] not null default '{}',
         -- Con esto prendido la tanda resuelve el rastreo y NO MIRA HACIA
         -- ADELANTE: es el que buscó una vez y no dejó nada activo.
         solo_busqueda     boolean not null default false,
         -- Que el aviso de demora salga una vez por episodio, como en B180.
         demora_avisada_at timestamptz,
         -- CUÁNTAS BÚSQUEDAS HACIA ATRÁS SE GASTARON CON ESTA IUE y desde
         -- cuándo corre la ventana para corregir. **Cambiar un IUE por otro no
         -- tiene tope** (decisión del responsable): lo que se acota es cuántas
         -- veces se recorre el archivo, no cuántas veces se corrige el número.
         intentos          int not null default 0,
         primer_intento_at timestamptz,
         unique (usuario_id, iue)
       )""",
    "create index if not exists edictos_iues_pendientes on edictos_iues (rastreo_pedido_at) "
    "where rastreo_pedido_at is not null and rastreo_hecho_at is null",
    """create or replace function chequear_tope_iues_edictos() returns trigger
       language plpgsql as $$
       begin
         -- Mismo lock por usuario que el tope de suscripciones: compartirlo
         -- solo serializa dos altas de la misma persona, que es lo que hay que
         -- serializar, y evita inventar un espacio de locks nuevo.
         perform pg_advisory_xact_lock(new.usuario_id);

         if (select count(*) from edictos_iues
              where usuario_id = new.usuario_id
                and id is distinct from new.id) >= 3 then
           raise exception 'tope de 3 IUE en edictos por usuario (usuario_id=%)',
             new.usuario_id
             using errcode = 'check_violation';
         end if;

         return new;
       end;
       $$""",
    "drop trigger if exists edictos_iues_tope on edictos_iues",
    """create trigger edictos_iues_tope
         before insert or update of usuario_id on edictos_iues
         for each row execute function chequear_tope_iues_edictos()""",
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
    print("listo: la búsqueda de edictos por IUE tiene su tabla y su tope")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
El alias de cada nombre vigilado, y de qué nombre es cada aviso
(B269 etapa 5, decisión 5 del responsable, 07/10/2026).

SON DOS COLUMNAS Y NO UNA, Y LA SEGUNDA ES UN HALLAZGO DE ESTA MISMA VUELTA:
**`edictos_avisos` no sabe de qué nombre es un aviso.** Lo tiene para los
expedientes desde la migración 019 —`suscripcion_id`, nulo en los avisos por
nombre— y el código de la web lo dice con todas las letras: «los distingue
`suscripcion_id`, que ya estaba en su lugar». Por nombre no hay nada
equivalente, y con un nombre por cuenta no hacía falta: era el único.

**CON DOS, LAS TRES COSAS QUE EL RESPONSABLE DECIDIÓ NO SE PUEDEN CUMPLIR SIN
ESTA COLUMNA, y ninguna de las tres falla ruidosamente:**

| | qué pasaría |
|---|---|
| la página del resultado (`_buscador_del_aviso`) | pregunta por «el nombre declarado» del usuario, y con dos **no sabe cuál buscar**: buscar el otro no encuentra nada y la página sale vacía (14.1) |
| «Dejar de vigilar» (decisión 2) | `apagar_edictos` borra **todos** los avisos de la persona, así que apagar un nombre rompe los enlaces del otro |
| el texto del quitar (decisión 6) | dice que dejan de abrir **los enlaces de ese nombre**, y sin la columna eso sería falso |

Así que esto **no es una decisión de producto nueva**: es el dato que falta
para que las que ya están tomadas se puedan cumplir sin mentir.

**Y SIMPLIFICA EL BORRADO EN VEZ DE COMPLICARLO:** con `on delete cascade`,
borrar la fila del nombre se lleva sus avisos y sus enlaces, que es lo que R8
pide, **sin un `delete` aparte por `usuario_id`** que no distingue de quién son.

**MEDIDO EN PRODUCCIÓN EL 07/10/2026 ANTES DE ESCRIBIRLA: 2 avisos de edictos,
los dos POR IUE** —los dos con `suscripcion_id`, cero por nombre—, así que el
relleno no le cambia el dato a ninguno y los dos quedan en `null`, que es lo
correcto.

**SIN `check` DE QUE SEA UNO O EL OTRO, y el motivo va escrito:** sería una
garantía linda —un aviso es de un expediente o de un nombre— y **no se puede
afirmar sobre las filas que ya están**: un aviso cuyo nombre se borró antes de
esta migración tendría los dos en nulo, y un `check` lo rechazaría al aplicar.
Nulo significa «no es de ningún nombre en particular», y el relleno lo deja así
solo donde de verdad no se puede saber.

POR QUÉ: con un nombre por cuenta, el aviso no necesita decir cuál es —no hay
otro—, y **el nombre no viaja a propósito** porque el aviso aparece en la
pantalla bloqueada (R1). Con dos, la persona recibe el aviso y **no sabe de
cuál de los dos es**. De las opciones que el plan le puso, el alias es la única
que no toca R1: ni la IUE ni el nombre viajan, y el alias lo puso ella.

Es la misma pieza que `suscripciones.alias`, y por el mismo motivo.

EL ESQUEMA YA ADMITÍA VARIAS FILAS DESDE LA 020 (26/09/2026): ahí `usuario_id`
dejó de ser la clave primaria y la unicidad se movió al nombre. Lo que no las
admitía es el código, que reventaba a propósito con dos —el tripwire
`bases.una_fila`, que esta etapa retiró y que queda explicado ahí—. Esta es la
columna que faltaba para poder hacerlo.

EL ALIAS NO PUEDE SER SOLO DÍGITOS NI TENER FORMA DE IUE, igual que el de un
expediente, y por la misma razón: si «2» pudiera ser un alias, el número de la
lista tendría dos lecturas y elegir una sería suponer. Eso lo valida el bot y no
un `check`: el motivo es que el mensaje de por qué no sirve es un texto de
usuario.

**ACÁ DECÍA QUE LO VALIDA `edictos.alias_valido`, Y ESA FUNCIÓN NO EXISTE**
(corregido el 14/10/2026, encontrado al verificar el stash de la etapa 5 contra
`main`). Lo valida `bot/sesion.py` en el paso `EDICTOS_ALIAS`, con
`comandos.parece_posicion` y `comandos.contiene_iue`, **que son las mismas de
`/alias` y con sus mismos textos** —un alias no puede ser un número ni una IUE
es un solo hecho, y dos redacciones serían dos (14.4)—, más el chequeo de
repetido antes del insert, porque el unique lo rechazaría con un 500 donde hace
falta una pregunta. Era un nombre inventado al escribir el docstring: la
garantía existe y el lugar era otro (14.3).

**POR QUÉ NO HAY CONTADOR NUEVO, y es una decisión y no un olvido.** El alias
de un expediente se asigna solo porque la IUE no puede viajar por ningún canal,
y para eso existe `usuarios.alias_seq`, que **nunca reutiliza un número**. Acá
el alias **se pide en el alta**, así que no hay nada que asignar. Y colgarlo de
`alias_seq` sería peor que no tenerlo: es el contador de los expedientes, así
que un nombre se llamaría «expediente 3» —falso— y además **le haría saltar la
numeración a los expedientes**, que es un contador para dos hechos (14.5).

EL RELLENO DE LAS FILAS QUE YA ESTÁN: `nombre N`, numerado por `id` dentro de
cada cuenta. No revela nada y no puede chocar con el unique.

**MEDIDO ANTES DE ESCRIBIRLO, el 07/10/2026: `edictos_seguimientos` tiene CERO
filas en producción** —2 usuarios, 1 cambio de nombre— **y cero en el banco**,
así que el relleno no le toca el alias a nadie. Se escribe igual porque la base
de desarrollo puede tener filas y porque un relleno que no existe es una
migración que falla donde nadie la probó.

**SIN VOLCADO PREVIO, Y EL MOTIVO VA ESCRITO** (sección 16): la regla pide
conservar el estado anterior de lo que **se regenera o se reemplaza**, y esto
solo AGREGA una columna. No borra ni pisa ninguna fila, y en Postgres 17 un
`add column` con valor constante no reescribe la tabla. Si alguna vez esta
migración pasa a tocar lo que ya hay, el volcado va antes que la sentencia.

**VIVE EN `espera/` PORQUE LA APLICA EL RESPONSABLE JUNTO CON EL DESPLIEGUE, y
es la mitad de una pareja que no se puede separar.** El código de la etapa 5
lee `alias` y `seguimiento_id`: desplegado sin esta migración, el bot revienta
al leerlos, y esta migración sin el código no cambia nada. Por eso **el código
y la 027 se mueven juntos** —el código a `main` y la 027 a `db/migraciones/`
en el mismo commit— y por eso, mientras la 027 esté acá, el código tampoco va
a `main` (B269, la fila): `desplegar.sh` no frena por una migración que está en
`espera/`, y un despliegue del código solo rompería sin avisar (14.7).

**ABRE POR LA CLAVE PRIMARIA SI FALTA**, y no es un detalle (07/10/2026). La 020
dejaba `edictos_seguimientos` sin clave en la primera corrida sobre una base
creada desde `db/schema.sql` —el banco quedó así—, y la `references` de abajo
**pide un unique del otro lado**: sin la clave, esta migración revienta en la
quinta sentencia con un error que habla de `edictos_avisos`, no de la clave.
Producción la tiene (verificado el 07/10/2026), así que ahí la primera
sentencia no hace nada. Va en SQL con su guarda, por el mismo motivo que las
otras: un error adentro de una transacción de Postgres la deja abortada.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/espera/027_alias_de_cada_nombre_vigilado.py
"""

import os
import sys

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): la columna y su unique, las
# dos, porque son el mismo cambio. Con la columna sola, dos nombres pueden
# llamarse igual y el número de la lista vuelve a tener dos lecturas.
APLICADA = """select exists (
    select 1 from information_schema.columns
     where table_name = 'edictos_seguimientos' and column_name = 'alias')
  and exists (
    select 1 from pg_constraint
     where conname = 'edictos_seguimientos_alias_unico')
  and exists (
    select 1 from information_schema.columns
     where table_name = 'edictos_avisos' and column_name = 'seguimiento_id')
  and exists (
    select 1 from pg_constraint
     where conname = 'edictos_avisos_seguimiento_fkey')"""

SENTENCIAS = [
    # LA CLAVE PRIMARIA, SI FALTA (ver arriba). Antes que todo lo demás, porque
    # la `references` de `edictos_avisos` necesita que `id` sea único.
    """do $$
       begin
         if not exists (select 1 from pg_constraint
                         where conrelid = 'edictos_seguimientos'::regclass
                           and contype = 'p') then
           alter table edictos_seguimientos add primary key (id);
         end if;
       end $$""",
    "alter table edictos_seguimientos add column if not exists alias text",
    # EL RELLENO VA ANTES DEL `not null`, y en la misma transacción: al revés,
    # la sentencia falla con filas adentro y la migración no es idempotente.
    """update edictos_seguimientos s
          set alias = 'nombre ' || n.fila
         from (select id, row_number() over (partition by usuario_id order by id) as fila
                 from edictos_seguimientos) n
        where n.id = s.id and s.alias is null""",
    "alter table edictos_seguimientos alter column alias set not null",
    """alter table edictos_seguimientos
         drop constraint if exists edictos_seguimientos_alias_unico""",
    """alter table edictos_seguimientos
         add constraint edictos_seguimientos_alias_unico unique (usuario_id, alias)""",
    # DE QUÉ NOMBRE ES CADA AVISO. `cascade` como las otras dos referencias de
    # la tabla: un aviso de un nombre que ya no se vigila no significa nada, y
    # es lo que hace que borrar el nombre se lleve sus enlaces (R8).
    # LA COLUMNA Y SU `references` EN DOS SENTENCIAS, por lo que la 020 enseñó
    # el mismo día: con `add column if not exists`, la columna ya puesta saltea
    # la sentencia entera **y la restricción con ella**, así que la segunda
    # corrida dejaría la columna sin su `cascade` y nada lo diría.
    "alter table edictos_avisos add column if not exists seguimiento_id bigint",
    """do $$
       begin
         if not exists (select 1 from pg_constraint
                         where conname = 'edictos_avisos_seguimiento_fkey') then
           alter table edictos_avisos
             add constraint edictos_avisos_seguimiento_fkey
             foreign key (seguimiento_id) references edictos_seguimientos(id)
             on delete cascade;
         end if;
       end $$""",
    # EL RELLENO SOLO DONDE NO HAY AMBIGÜEDAD: un aviso POR NOMBRE
    # (`suscripcion_id is null`) de una cuenta que tiene **exactamente una**
    # fila es de esa fila, sin dudas. Con dos ya no se puede saber, y ahí queda
    # nulo: inventar una sería hacer que la página busque el nombre equivocado,
    # que es justo lo que esta columna viene a evitar.
    """update edictos_avisos a
          set seguimiento_id = s.id
         from edictos_seguimientos s
        where s.usuario_id = a.usuario_id
          and a.suscripcion_id is null
          and a.seguimiento_id is null
          and (select count(*) from edictos_seguimientos x
                where x.usuario_id = a.usuario_id) = 1""",
    # Para encontrar los avisos de un nombre sin recorrer los de la persona.
    """create index if not exists edictos_avisos_seguimiento_idx
         on edictos_avisos (seguimiento_id)""",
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
    print("listo: alias por nombre vigilado, y cada aviso sabe de qué nombre es")
    return 0


if __name__ == "__main__":
    sys.exit(main())

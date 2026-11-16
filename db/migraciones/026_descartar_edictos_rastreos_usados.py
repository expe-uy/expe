#!/usr/bin/env python3
"""
Descartar `edictos_rastreos_usados` (B269, 07/10/2026).

LA DECISIÓN ES DEL RESPONSABLE (07/10/2026): **la fila no se traspasa.** La
tabla es la casa VIEJA del cupo de búsquedas hacia atrás de edictos; la casa
nueva es `edictos_busquedas`, que la 021 creó **vacía**, y desde B284
(27/09/2026) ninguna línea de producción lee ni escribe la vieja.

QUÉ SIGNIFICA NO TRASPASAR, dicho entero porque es lo que se pierde: la fila
que queda es un cupo ya usado, así que al borrarla **esa cuenta vuelve a tener
su búsqueda hacia atrás**. Su palabra: «la única cuenta afectada es la mía y el
cupo devuelto no me cambia nada que importe».

**EL HALLAZGO QUE ESTO NO BORRA**, y vive en `CLAUDE.md` 14.4: el cupo **se
reseteó solo el 27/09/2026** para quien ya lo había usado, porque un límite
cambió de casa sin traer lo que contaba. Lo que se va es la tabla; la forma
queda escrita, con su test en las dos direcciones y su mutación.

QUÉ TIENE ADENTRO, medido en producción el 07/10/2026: **una fila**, del
21/09/2026, de una de las dos cuentas del responsable. Por eso esto **no se
niega cuando hay filas**, al revés que la 022: acá tener filas es el caso
esperado, y lo que las conserva es el volcado.

POR QUÉ VIVE EN `espera/`, Y ESTÁ MEDIDO EN LA 022: el guardia del esquema
exige toda migración del directorio, así que una escrita y sin aplicar hace que
el banco no arranque, que el despliegue siguiente frene y que producción
arranque con un WARNING por algo que nadie decidió aplicar.

**EL PROCEDIMIENTO, Y LOS CUATRO PASOS VAN JUNTOS O NINGUNO:**

  1. mover este archivo a `db/migraciones/`;
  2. **mover `015_intentos_de_busqueda.py` a `espera/`**, porque su `APLICADA`
     pregunta por la columna `intentos` **de esta tabla** y acá se borra: con la
     015 en el directorio, aplicar esto la deja figurando como faltante, que es
     la trampa que la 022 documenta con la 018. **La 006 no se toca**:
     verificado, su `APLICADA` pregunta por `edictos_avisos`, que sigue viva;
  3. sacar `edictos_rastreos_usados` de `db/schema.sql`;
  4. sacarla de `tests/test_garantias.py` (`LIMITES_MUERTOS`) y del comentario
     de `bot/repositorio.py` que explica por qué se conservaba, **que pasa a
     pasado con su fecha** (14.3: la documentación de un problema propio
     envejece peor que la de una decisión).

**Y LOS CUATRO PASOS SON SIETE: MEDIDO EL 13/10/2026 ANTES DE MOVERLA.** Once
archivos la nombran, y **tres la USAN de verdad**, así que borrarla los pone en
rojo y lo que hay que decidir es qué miden ahora:

| dónde | qué hace hoy | qué hay que decidir |
|---|---|---|
| `tests/test_integracion.py:670` | `insert into edictos_rastreos_usados` | la fila que arma el caso sale de otra tabla, o el caso se va |
| `tests/test_integracion.py:1094` | la dropea para probar el guardia del esquema | qué tabla usa en su lugar |
| **`tests/test_edictos_apagar_web.py:138`** | **verifica que las DOS cuentas sobrevivan a apagar el seguimiento** | **es una propiedad de R8** (la asimetría de la medida 3): el cupo vive ahora en `edictos_busquedas`, así que el test tiene que pasar a mirar ESA, no quedarse con la mitad |

Los otros ocho la nombran en un comentario o en documentación y pasan a pasado
con su fecha. **El tercero es el que no se toca de apuro**: reescribirlo sin
saber qué tiene que medir es «ajustar un test para que pase» (14.3), y lo que
mide no es un detalle.

**POR ESO NO FUE CON LA ETAPA 5** (13/10/2026, decisión escrita esa noche): el
despliegue de la etapa 5 **no la necesita** —la 027 es la mitad de una pareja
con el código, y esto es limpieza independiente— y meterlas en el mismo cierre
pone dos cosas no relacionadas en un despliegue.

NO SE APLICA SOLA. `desplegar.sh` frena cuando llega una migración, y esta
además **borra una tabla con una fila adentro**: la decisión de correrla es del
responsable y se corre con él presente.

CÓMO SE REVIERTE: con `REVERTIR`, acá abajo, que es la tabla tal como estaba
—su clave, su `pedido_at` y la columna `intentos` de la 015— y **la fila vuelve
del volcado**, que es para lo que existe.

ACÁ DECÍA «volviendo a correr la 006 y la 015» Y DEJÓ DE SER CIERTO AL
APLICARLA (16/10/2026, encontrado al probar la vuelta en el banco): la 006
toma cada tabla de `db/schema.sql`, y este mismo paso 3 la saca de ahí, así que
la 006 ya no puede crearla —revienta al no encontrarla— y la 015 solo agregaba
la columna. **La vuelta atrás que estaba escrita no funcionaba**, y eso es
exactamente lo que una vuelta descrita y no probada esconde (14.3).

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/026_descartar_edictos_rastreos_usados.py
"""

import os
import pathlib
import sys
from datetime import date

# `parents[2]` ES EL REPO DESDE `db/migraciones/`, Y ESTE ARCHIVO HOY VIVE UN
# NIVEL MÁS ABAJO, en `espera/`. Son `parents[3]` desde acá: la 022 se fue al
# PADRE del repo al moverla y no falló —escribió fuera, con cara de haber
# andado— así que la ruta se resuelve **buscando el repo** y no contando
# directorios, que es lo que 14.7 pide de una ruta relativa que cambia de
# significado al mover el archivo.
def _raiz():
    p = pathlib.Path(__file__).resolve()
    for padre in p.parents:
        if (padre / "db" / "schema.sql").exists():
            return padre
    raise RuntimeError("no encuentro la raíz del repo desde " + str(p))


VOLCADOS = _raiz() / "local" / "volcados"

TABLA = "edictos_rastreos_usados"

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): al revés que las demás, acá
# lo aplicado es que la tabla NO esté.
APLICADA = f"select to_regclass('public.{TABLA}') is null"

SENTENCIAS = [f"drop table if exists {TABLA} cascade"]

# LA VUELTA ATRÁS, ESCRITA Y PROBADA EN EL BANCO (16/10/2026), no descrita en
# prosa: la tabla como estaba, con la columna que le agregó la 015. Después de
# correr esto, la fila se repone desde el CSV del volcado con un `\copy`.
# EL NOMBRE VA LITERAL Y NO INTERPOLADO, y con su `grant`: el test de B357
# recorre las migraciones buscando qué crean, y con `{TABLA}` adentro del
# `create table` **capturó «if» como nombre de tabla** y no pudo resolverlo. Que
# una vuelta atrás tenga que declarar lo que crea igual que una migración de ida
# es correcto: la tabla que vuelve necesita el permiso del rol de la aplicación
# tanto como la que nace (la falla del 13/10 a las 15:14, B354).
REVERTIR = """create table if not exists edictos_rastreos_usados (
  usuario_id bigint primary key references usuarios(id) on delete cascade,
  pedido_at  timestamptz not null default now(),
  intentos   int not null default 1
);
grant select, insert, update, delete on edictos_rastreos_usados to expe"""


def volcar(conn, destino):
    """La tabla a un archivo con fecha, ANTES de borrarla (sección 16).

    ACÁ EL VOLCADO NO ES UNA FORMALIDAD: la tabla tiene una fila, y es la única
    copia del hecho de que esa cuenta ya había usado su búsqueda hacia atrás.
    Sin esto, la decisión de no traspasarla sería irreversible.
    """
    with open(destino, "w", encoding="utf-8") as f:
        with conn.cursor().copy(
                f"copy {TABLA} to stdout with (format csv, header)") as copia:
            for bloque in copia:
                f.write(bytes(bloque).decode("utf-8"))
    return destino


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn) as conn:
        # DOS CONSULTAS Y NO UN `case`: Postgres evalúa el subselect aunque la
        # rama no se tome, así que preguntar el conteo y la existencia juntos
        # revienta cuando la tabla no está, y la migración dejaría de ser
        # idempotente. Lo aprendió la 022 corriéndola dos veces en el banco.
        existe = conn.execute(
            f"select to_regclass('public.{TABLA}') is not null").fetchone()[0]
        if not existe:
            print(f"ya estaba descartada: no hay nada que hacer")
            return 0
        hay = conn.execute(f"select count(*) from {TABLA}").fetchone()[0]
        VOLCADOS.mkdir(parents=True, exist_ok=True)
        volcado = volcar(
            conn, VOLCADOS / f"{TABLA}-{date.today().isoformat()}.csv")
        print(f"volcado antes de borrarla: {volcado} ({hay} fila/s)")
        with conn.transaction():
            for sentencia in SENTENCIAS:
                conn.execute(sentencia)
    print(f"listo: `{TABLA}` descartada. El cupo lo cuenta `edictos_busquedas` "
          f"(B284). La fila NO se traspasó, por decisión del responsable del "
          f"07/10/2026, y queda en el volcado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

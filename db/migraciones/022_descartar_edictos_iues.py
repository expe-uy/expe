#!/usr/bin/env python3
"""
Descartar `edictos_iues` (B269, etapa 2, 01/10/2026).

LA DECISIÓN, del responsable el 27/09/2026: **la fuente de las IUE que se miran
es `suscripciones` con `edictos_avisar`**, o sea los expedientes que la persona
ya sigue. Y no es una elección nueva: es la decisión del 26/09 —el seguimiento
de edictos llega por defecto al dar de alta un expediente y se apaga por
expediente—. Con eso **la 018 sobra entera**: su tabla, su trigger y
`politicas.MAX_IUES_EDICTOS`.

QUÉ MUERE CON ELLA, dicho porque es lo que la hace una decisión y no una
limpieza: **la pregunta del tope de 3 IUE aparte de los 3 expedientes**. Con la
unidad en el expediente, el tope ES el de expedientes y no hay dos topes que
explicar en una línea, que era el costo peor de tener las dos fuentes.

**LA 018 NUNCA TUVO UN LECTOR NI UN ESCRITOR EN EL CÓDIGO**, verificado: se
aplicó el 27/09 y quedó quieta. Así que esto no borra datos de nadie —la tabla
está vacía— y lo que saca es una tabla que ninguna línea usa.

POR QUÉ VIVE EN `espera/` Y NO EN `db/migraciones/`, Y ESTO SE MIDIÓ (01/10/2026):
**el guardia del esquema exige TODA migración del directorio** —`esquema.nombres()`
sale del `glob`, que es lo correcto (14.5: una lista a mano deja una afuera)— así
que una migración escrita y **sin aplicar** hace que:

  - **el banco no arranque**: contra una base de prueba `revisar` devuelve motivo
    («A la base le faltan migraciones: 022…»);
  - **el despliegue siguiente frene**: `faltan_en` la reporta;
  - y producción arranque con un WARNING que dice que le falta algo que nadie
    decidió aplicar.

**Y AL REVÉS TAMBIÉN, que es la trampa de verdad:** si esto se aplicara con la
018 todavía en el directorio, **la 018 pasaría a figurar como FALTANTE** —su
`APLICADA` pregunta si la tabla existe, y acá se borra— con los mismos tres
efectos. Medido el 01/10/2026 contra una base de prueba.

**EL PROCEDIMIENTO, ENTONCES, Y LOS TRES PASOS VAN JUNTOS O NINGUNO:**

  1. mover este archivo a `db/migraciones/`;
  2. **borrar `018_edictos_por_iue.py` del directorio**, porque su efecto se
     revirtió a propósito y el guardia no tiene cómo saberlo: el proyecto no
     tiene tabla de migraciones, a propósito;
  3. sacar `edictos_iues` de `db/schema.sql` y `politicas.MAX_IUES_EDICTOS`.

NO TIENE VUELTA ATRÁS, Y POR ESO NO SE APLICA SOLA. `desplegar.sh` frena
cuando llega una migración, y esta además **borra una tabla**: la decisión de
correrla es del responsable. Lo que hace este archivo es dejarla escrita y
probada.

CÓMO SE REVIERTE, que es lo que el README pide escribir antes de borrar algo:
volviendo a correr `018_edictos_por_iue.py`, que es idempotente y crea la tabla
y el trigger de nuevo —y que por eso **no se borra del repo sino del directorio
que el guardia mira**, moviéndola acá al lado—. **Lo que no vuelve son las filas**, y hoy no hay ninguna.

Es idempotente.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/022_descartar_edictos_iues.py
"""

import os
import pathlib
import sys
from datetime import date

# DÓNDE VA EL VOLCADO: `local/volcados/`, QUE ESTÁ FUERA DEL REPO (03/10/2026).
# La regla de la sección 16 pide que lo guardado quede **afuera del directorio
# que lee el sistema**, y la primera versión de esto escribía en el directorio
# donde se corre, que acá es la raíz del repo: el archivo quedó adentro, un
# `git add -A` lo levantó y **lo frenó `test_ningun_archivo_de_datos_crudos_versionado`**,
# que existe justo para eso (R6). O sea que la regla nueva la agarró el guardia
# viejo, y no la lectura.
# `parents[2]` ES EL REPO DESDE `db/migraciones/`. Eran `parents[3]` mientras
# el archivo vivía en `espera/`, y al moverlo (05/10/2026) **el volcado se fue
# al PADRE del repo y no falló**: escribió fuera, en el home, con cara de haber
# andado. Es 14.7, la ruta relativa que cambia de significado al mover el
# archivo, y acá en lo único que guarda lo que se va a borrar.
VOLCADOS = pathlib.Path(__file__).resolve().parents[2] / "local" / "volcados"

# LA CONSULTA QUE PRUEBA QUE ESTÁ APLICADA (B143): al revés que las demás, acá
# lo aplicado es que la tabla NO esté.
APLICADA = "select to_regclass('public.edictos_iues') is null"

SENTENCIAS = [
    # El trigger se va con la tabla, pero la función no: se nombra aparte para
    # que no quede una función huérfana que alguien lea como viva.
    "drop table if exists edictos_iues cascade",
    "drop function if exists chequear_tope_iues_edictos() cascade",
]


def volcar(conn, destino):
    """La tabla a un archivo con fecha, ANTES de borrarla (sección 16).

    LA REGLA NO DISTINGUE POR TAMAÑO (02/10/2026, decisión del responsable): el
    volcado sale aunque la tabla esté vacía, porque una excepción por tamaño es
    una excepción que hay que juzgar en el momento, y el momento de borrar es el
    peor para juzgarla. **Y así lo que hoy es una afirmación —que la tabla está
    vacía porque nunca tuvo un escritor— queda PROBADO en un archivo** en vez de
    recordado.
    """
    with open(destino, "w", encoding="utf-8") as f:
        with conn.cursor().copy(
                "copy edictos_iues to stdout with (format csv, header)") as copia:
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
        # SE MIRA ANTES DE BORRAR: si la tabla tiene filas, no se toca. Hoy
        # está vacía porque nunca tuvo un escritor, y el día que esto se corra
        # de verdad esa afirmación tiene que seguir siendo cierta, no recordada.
        # DOS CONSULTAS Y NO UN `case`: Postgres evalúa el subselect aunque
        # la rama no se tome, así que un `case when la tabla existe then
        # (select count(*)...)` revienta cuando NO existe. Lo agarró correr la
        # migración dos veces en el banco: la segunda salía con error en vez de
        # decir que ya estaba hecha, o sea que no era idempotente.
        existe = conn.execute(
            "select to_regclass('public.edictos_iues') is not null").fetchone()[0]
        if not existe:
            print("ya estaba descartada: no hay nada que hacer")
            return 0
        hay = conn.execute("select count(*) from edictos_iues").fetchone()[0]
        if hay > 0:
            print(f"NO: `edictos_iues` tiene {hay} filas. La 018 se descartó "
                  f"porque nunca tuvo un escritor; si tiene datos, alguien la "
                  f"usó y esto hay que decidirlo de nuevo.", file=sys.stderr)
            return 1
        VOLCADOS.mkdir(parents=True, exist_ok=True)
        volcado = volcar(
            conn, VOLCADOS / f"edictos_iues-{date.today().isoformat()}.csv")
        print(f"volcado de la tabla antes de borrarla: {volcado} "
              f"({hay} filas). SE GUARDA aunque esté vacía (sección 16)")
        with conn.transaction():
            for sentencia in SENTENCIAS:
                conn.execute(sentencia)
    print("listo: `edictos_iues` descartada. La fuente es `suscripciones` con "
          "`edictos_avisar` (B269, etapa 2)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

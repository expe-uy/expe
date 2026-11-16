#!/usr/bin/env python3
"""
Recalcula `movimientos.hash` con la fórmula normalizada.

POR QUÉ HACE FALTA UNA MIGRACIÓN Y NO ALCANZA CON CAMBIAR LA FUNCIÓN.

El hash es la identidad de un movimiento: el unique (expediente_id, hash) es
lo que hace que la segunda corrida del día no encole nada. Si se cambia la
fórmula y no se recalculan las filas guardadas, **la próxima corrida ve TODO
el historial como nuevo**: lo inserta, lo marca como no histórico, y encola un
aviso que lista el expediente entero. Es exactamente el bug de los 44
movimientos, disparado por nosotros en vez de por el PJ.

Por eso el cambio de fórmula y el recálculo van juntos, en la misma
transacción: no hay ningún momento en que la base tenga hashes viejos y el
código la fórmula nueva.

ES IDEMPOTENTE Y POR ESO NO HAY TABLA DE MIGRACIONES. El hash nuevo es una
función pura de la fila, así que correr esto dos veces da lo mismo que
correrlo una. Cuando haya una migración que no lo sea, ahí hará falta el
registro, no antes.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/001_hash_normalizado.py
    ... --dry-run     dice qué haría y no toca nada
"""

import argparse
import os
import pathlib
import sys

# Corre como script suelto desde cualquier lado, así que se agrega la raíz del
# repo al path en vez de exigir que se lo invoque como módulo.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import psycopg
from psycopg.rows import dict_row

from worker import reglas

# NO SE PUEDE VERIFICAR CONTRA EL ESQUEMA, Y ESTE ES EL MOTIVO (B143). Las
# demás migraciones dejan una columna, una tabla o un `check`, así que se les
# puede preguntar a la base si están aplicadas. Esta recalcula `movimientos.hash`
# con la fórmula nueva, y **un hash es función pura de la fila**: no deja
# ninguna marca en el esquema y correrla dos veces da lo mismo que una. Mirar
# una fila y recalcularle el hash diría si esa fila está al día, no si la
# migración corrió, y sobre una tabla vacía no diría nada.
#
# Se declara acá en vez de dejar el archivo sin `APLICADA`, porque una ausencia
# muda y un olvido se leen igual: un test exige que toda migración tenga una
# cosa o la otra.
SIN_VERIFICACION = ("recalcula hashes, que son función pura de la fila: no "
                    "deja nada en el esquema que se pueda consultar")



def recalcular(conn, dry_run=False):
    """Devuelve (actualizados, duplicados_borrados). Todo en una transacción."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select id, expediente_id, fecha, tipo, decreto, sede,"
                    "       hash from movimientos order by id")
        filas = cur.fetchall()

    nuevos = {f["id"]: reglas.hash_de(f["fecha"], f["tipo"], f["decreto"],
                                      f["sede"]) for f in filas}

    # Dos filas que antes se distinguían solo por tildes o por caja son el
    # MISMO movimiento escrito de dos formas, así que ahora colisionan. Se
    # queda la más vieja, que es la que ya se avisó. Borrar es correcto acá y
    # aun así se loggea una por una: si esto borra de más, tiene que verse.
    vistos, duplicados = {}, []
    for f in filas:
        clave = (f["expediente_id"], nuevos[f["id"]])
        if clave in vistos:
            duplicados.append((f["id"], vistos[clave], f["tipo"]))
        else:
            vistos[clave] = f["id"]

    cambian = [f for f in filas
               if f["hash"] != nuevos[f["id"]]
               and f["id"] not in {d[0] for d in duplicados}]

    print(f"{len(filas)} movimientos, {len(cambian)} cambian de hash, "
          f"{len(duplicados)} duplicados")
    for id_dup, id_queda, tipo in duplicados:
        print(f"  duplicado: {id_dup} es el mismo que {id_queda} ({tipo!r})")

    if dry_run:
        print("dry-run: no se tocó nada")
        return 0, 0

    with conn.transaction():
        if duplicados:
            conn.execute("delete from movimientos where id = any(%s)",
                         ([d[0] for d in duplicados],))
        # DOS PASADAS. Con una sola, un hash nuevo puede chocar contra el hash
        # viejo de una fila que todavía no se actualizó, y el unique lo
        # rechaza aunque el estado final sea válido. El valor intermedio es
        # único por construcción.
        conn.execute("update movimientos set hash = 'migrando:' || id")
        for f in cambian:
            conn.execute("update movimientos set hash = %s where id = %s",
                         (nuevos[f["id"]], f["id"]))
        for f in filas:
            if f["hash"] == nuevos[f["id"]] and f["id"] not in {
                    d[0] for d in duplicados}:
                conn.execute("update movimientos set hash = %s where id = %s",
                             (nuevos[f["id"]], f["id"]))

    return len(cambian), len(duplicados)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1

    with psycopg.connect(dsn) as conn:
        cambiados, borrados = recalcular(conn, args.dry_run)
    print(f"listo: {cambiados} actualizados, {borrados} duplicados borrados")
    return 0


if __name__ == "__main__":
    sys.exit(main())

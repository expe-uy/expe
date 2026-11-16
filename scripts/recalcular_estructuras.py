"""
Vuelve a calcular `sedes.estructura` con el clasificador de hoy.

La estructura se calcula al cargar el PDF (`cargar_sedes.py`), así que cuando
el clasificador aprende a leer un nombre que antes no leía —«Cap.» es
Montevideo—, la tabla cargada no se entera hasta la próxima carga. Esto es el
puente: se corre una vez, después de desplegar el cambio, y la próxima carga
del PDF lo calcula sola.

Lo que hace, y lo que no:
- **Solo las estructuras que hizo posibles** (`NUEVAS`);
- **Solo llena estructuras vacías.** Una que ya estaba no se toca, aunque el
  clasificador de hoy diga otra: cambiarla movería a qué sede empareja un
  nombre que hoy ya se encuentra, y eso es otra decisión;
- **Solo si la estructura nueva es de una sola sede de la tabla**, que es la
  misma regla de la carga (ante la duda, nada) con una diferencia que se
  escribe: la carga cuenta sobre TODO el PDF, incluidas las filas sin dirección
  usable, y esto cuenta sobre la tabla. Verificado para: las filas de paz
  departamental de la capital y de conciliación del PDF están todas cargadas.

Sin `--aplicar` no escribe: dice qué haría.
"""

import argparse
import collections
import os
import sys

import psycopg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sedes as mod_sedes  # noqa: E402


# Solo las estructuras que el cambio hizo posibles. La primera corrida en
# seco en producción quería llenar además 19 de paz de sección:
# esas estaban vacías A PROPÓSITO, porque en el PDF su estructura la comparte
# una fila que no se cargó, y la tabla sola no lo ve. Por eso el puente no es
# general: llena lo que el clasificador de antes no sabía leer, y nada más.
NUEVAS = ("paz departamental|MONTEVIDEO|", "letrado|CONCILIACION|")


def cambios(filas):
    """[(clave, estructura nueva)] para las filas sin estructura cuya estructura
    de hoy es de una sola sede. `filas` es [(clave, nombre, estructura)]."""
    nuevas = {clave: mod_sedes.clave_estructura(nombre) for clave, nombre, _ in filas}
    cuenta = collections.Counter(e for e in nuevas.values() if e)
    usadas = {e for _, _, e in filas if e}
    return [(clave, nuevas[clave]) for clave, _, actual in filas
            if actual is None and nuevas[clave] and cuenta[nuevas[clave]] == 1
            and nuevas[clave] not in usadas and nuevas[clave].startswith(NUEVAS)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args(argv)
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        filas = conn.execute("select clave, nombre, estructura from sedes").fetchall()
        lista = cambios(filas)
        print(f"sedes: {len(filas)} · sin estructura: "
              f"{sum(1 for f in filas if f[2] is None)} · se llenarían: {len(lista)}")
        for e, n in sorted(collections.Counter(e.split('|')[0] for _, e in lista).items()):
            print(f"  {e}: {n}")
        if not args.aplicar:
            print("en seco: no se escribió nada (--aplicar para escribir)")
            return 0
        with conn.transaction():
            for clave, estructura in lista:
                conn.execute("update sedes set estructura = %s "
                             "where clave = %s and estructura is null", (estructura, clave))
        print(f"aplicado: {len(lista)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

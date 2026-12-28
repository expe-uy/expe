#!/usr/bin/env python3
"""Guarda como históricas las repeticiones que ya pasaron, para que el worker no avise movimientos viejos. Se corre antes de
desplegar, con el código nuevo y el worker parado. Consulta una vez por expediente e imprime solo alias, cantidades y fechas.
  python3 -m scripts.repeticiones_pasadas [--aplicar]
"""

import argparse
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import psycopg
import psycopg.rows

from scripts import consulta_expedientes as pj
from worker import chequeo, reglas


def repeticiones(datos):
    """Las filas con ocurrencia mayor que 1 de una respuesta del web service."""
    return [f for f in reglas.filas_de(datos.get("movimientos") or [])
            if f[6] > 1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    chequeo.identificar_user_agent()
    session = pj.requests.Session()
    total, consultas = 0, 0
    with psycopg.connect(dsn, row_factory=psycopg.rows.dict_row) as conn:
        expedientes = conn.execute(
            "select id, iue from expedientes order by id").fetchall()
        for exp in expedientes:
            try:
                datos = pj.consultar_iue(session, pj.EP_IUE, exp["iue"])
            except Exception as e:
                print(f"  expediente {exp['id']}: no se pudo consultar "
                      f"({type(e).__name__})")
                continue
            finally:
                consultas += 1
            filas = repeticiones(datos)
            fechas = sorted({f[0].isoformat() for f in filas})
            print(f"  expediente {exp['id']}: {len(filas)} repeticiones"
                  + (f" ({', '.join(fechas)})" if fechas else ""))
            total += len(filas)
            if not args.aplicar or not filas:
                continue
            with conn.transaction():
                for fila in filas:
                    conn.execute(
                        """
                        insert into movimientos
                               (expediente_id, fecha, tipo, decreto, sede, hash,
                                posicion, ocurrencia, historico)
                        values (%s, %s, %s, %s, %s, %s, %s, %s, true)
                        on conflict (expediente_id, hash) do nothing
                        """,
                        (exp["id"], *fila))
    print(f"{total} repeticiones en {len(expedientes)} expedientes, "
          f"{consultas} consultas al Poder Judicial")
    print("guardadas como históricas" if args.aplicar
          else "nada escrito: falta --aplicar")
    return 0


if __name__ == "__main__":
    sys.exit(main())

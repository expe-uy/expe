#!/usr/bin/env python3
"""
Las repeticiones que ya pasaron entran como históricas.

Si no se corre esto, la primera corrida del worker con el código nuevo avisa
movimientos viejos. La segunda pasada por la misma oficina el mismo día nunca
se guardó —se perdía contra el unique— así que con la ocurrencia en
el hash entra como nueva, y lo nuevo se encola: alguien recibiría un aviso de
una Mesa De Giro de hace meses. Es el bug de los 44 movimientos, otra vez y por
otra puerta.

**Se corre antes de desplegar**, con el código nuevo ya en el disco y el
worker parado. Guarda las repeticiones con `historico = true`, que es la misma
marca que usa el alta: significa «esto ya había pasado, no lo avises».

Consulta al poder judicial una vez por expediente, con el cliente de siempre y
su User-Agent: la repetición solo se puede saber mirando la respuesta, porque
justamente lo que falta es la fila que no guardamos. Con el tope de tres
expedientes por persona y la deduplicación por IUE son pocas consultas, y el
reporte dice cuántas hizo.

No imprime ninguna IUE ni ningún dato de nadie: solo el alias interno del
expediente, cuántas filas entraron y de qué fechas.

    python3 -m scripts.repeticiones_pasadas # dice qué haría
    python3 -m scripts.repeticiones_pasadas --aplicar # las guarda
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

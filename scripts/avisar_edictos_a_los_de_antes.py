#!/usr/bin/env python3
"""El mensaje, una sola vez, a quien ya seguía un expediente cuando edictos se prendió y tiene el interruptor en `true` sin que
nadie se lo dijera. Lo corre una persona.
  DATABASE_URL=... python3 scripts/avisar_edictos_a_los_de_antes.py            # dice qué haría
  DATABASE_URL=... python3 scripts/avisar_edictos_a_los_de_antes.py --aplicar
Es idempotente porque mira `envios`. Uno por persona, colgado de la suscripción más vieja y sin nombrarla (R1). No prende ni
apaga nada.
"""

import argparse
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import textos                                              # noqa: E402

# A QUIÉN: toda persona con al menos una suscripción activa con los edictos
# prendidos, un destino verificado y sin bloquear, **y sin ninguna fila de este
# motivo**. El `not exists` es la idempotencia.
A_QUIEN = """
select min(s.id) as suscripcion_id, min(d.id) as destino_id
  from suscripciones s
  join destinos d on d.usuario_id = s.usuario_id
 where s.activa
   and s.edictos_avisar
   and d.verificado_at is not null
   and d.bloqueado_at is null
   and not exists (select 1 from envios e
                    join suscripciones s2 on s2.id = e.suscripcion_id
                   where s2.usuario_id = s.usuario_id
                     and e.motivo = %s)
 group by s.usuario_id
 order by 1
"""


def pendientes(conn):
    return conn.execute(A_QUIEN, (textos.EDICTOS_YA_ESTABAS,)).fetchall()


def main():
    import psycopg

    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    args = ap.parse_args()

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1

    with psycopg.connect(dsn) as conn:
        filas = pendientes(conn)
        print(f"{len(filas)} persona(s) sin el aviso de edictos")
        if not args.aplicar:
            print("nada escrito: falta --aplicar")
            return 0
        hoy = date.today()
        encolados = 0
        with conn.transaction():
            for suscripcion_id, destino_id in filas:
                cur = conn.execute(
                    "insert into envios (suscripcion_id, destino_id, fecha_lote,"
                    " motivo) values (%s, %s, %s, %s)",
                    (suscripcion_id, destino_id, hoy, textos.EDICTOS_YA_ESTABAS))
                encolados += cur.rowcount
        print(f"encolados: {encolados}. Los manda el sender, como cualquier aviso.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

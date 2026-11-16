#!/usr/bin/env python3
"""
El mensaje a quien ya estaba suscripto cuando edictos se prendió.

    DATABASE_URL=... python3 scripts/avisar_edictos_a_los_de_antes.py # dice qué haría
    DATABASE_URL=... python3 scripts/avisar_edictos_a_los_de_antes.py --aplicar

La decisión: quien ya tenía un
expediente tiene el interruptor de edictos en `true` por el default de la 019 y
**nadie se lo dijo**. El alta lo anuncia de ahora en adelante; para los que ya
estaban, un mensaje con la salida, una sola vez.

Es un paso que alguien ejecuta a propósito, no un timer. Le escribe a gente que
no pidió nada hoy, así que la decisión de mandarlo es de quien lo corre, igual
que prender edictos o llenar el archivo.

La idempotencia sale del histórico de `envios`, sin ninguna marca nueva: si esa
persona ya tiene una fila con este motivo, no se encola otra. Es la misma forma
que el aviso de un rastreo, que ES la marca de que se hizo (una
columna «ya se avisó» sería el mismo hecho en dos lugares).

Uno por persona y no por expediente, aunque `envios` cuelgue de una suscripción:
lo que cambió es el producto, no un expediente. Se cuelga de la suscripción más
vieja, que es la que la persona reconoce, y el texto no la nombra (R1).

Qué no hace: no prende ni apaga nada. El interruptor ya está en `true`; esto
solo avisa, y el mensaje dice cómo apagarlo.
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

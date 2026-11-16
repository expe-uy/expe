#!/usr/bin/env python3
"""
Avisa a todas las cuentas activas que expe cierra.

Por qué existe. La FAQ promete que, si expe se apaga, la gente se entera por el
mismo canal donde recibía los avisos, y este es el script que la cumple.

Se corre a mano, nunca desde un timer, y el texto lo aprueba quien opera expe al
usarlo: se pasa con `--texto-archivo`, no está escrito acá, porque lo que se le
dice a todos los usuarios de una vez es lo último que se decide de antemano.

QUIÉN RECIBE: cada destino de Telegram verificado y no bloqueado cuya cuenta
tenga al menos una suscripción activa, o un seguimiento de edictos que no sea
una búsqueda suelta. Una cuenta dada de baja —sin nada activo— no recibe
nada: avisarle a quien ya se fue es escribirle sin que lo haya pedido.

`--en-seco` cuenta los destinatarios y no manda ni una línea. Es el modo
por defecto: hay que pedir `--enviar` a propósito.

Lo que queda en el registro son conteos: cuántos salieron, cuántos fallaron
y cuántos destinos se bloquearon. Nunca un chat, un texto ni un nombre.

Uso:
    DATABASE_URL=... python3 scripts/avisar_cierre.py --texto-archivo aviso.txt
    DATABASE_URL=... TELEGRAM_TOKEN=... python3 scripts/avisar_cierre.py \\
        --texto-archivo aviso.txt --enviar
"""
import argparse
import logging
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import politicas  # noqa: E402

log = logging.getLogger("avisar_cierre")

_DESTINATARIOS = """
select d.id, d.valor
  from destinos d
 where d.tipo = 'telegram'
   and d.verificado_at is not null
   and d.bloqueado_at is null
   and (exists (select 1 from suscripciones s
                 where s.usuario_id = d.usuario_id and s.activa)
        or exists (select 1 from edictos_seguimientos e
                    where e.usuario_id = d.usuario_id and not e.solo_busqueda))
 order by d.id
"""


def destinatarios(conn):
    """[(destino_id, chat_id)] de las cuentas activas, en orden estable."""
    return [(r[0], r[1]) for r in conn.execute(_DESTINATARIOS).fetchall()]


def avisar(conn, transporte, texto, en_seco=True, dormir=time.sleep,
           pausa=None):
    """Manda `texto` a cada destinatario y devuelve los conteos.

    `pausa` son los segundos entre mensajes: por defecto, el mínimo del canal
    (`politicas.SEGUNDOS_ENTRE_MENSAJES`), que es el tope por segundo de
    Telegram. En seco no manda ni duerme.
    """
    if pausa is None:
        pausa = politicas.SEGUNDOS_ENTRE_MENSAJES.get("telegram", 1.0)
    quienes = destinatarios(conn)
    conteo = {"destinatarios": len(quienes), "enviados": 0, "fallidos": 0,
              "bloqueados": 0, "en_seco": en_seco}
    if en_seco:
        return conteo
    for i, (destino_id, chat_id) in enumerate(quienes):
        if i:
            dormir(pausa)
        r = transporte.enviar((chat_id, texto, None))
        if r.ok:
            conteo["enviados"] += 1
            continue
        conteo["fallidos"] += 1
        if getattr(r, "bloquea", False):
            conn.execute("update destinos set bloqueado_at = now() where id = %s",
                         (destino_id,))
            conteo["bloqueados"] += 1
    conn.commit()
    return conteo


def main(argv=None):
    ap = argparse.ArgumentParser(description="Avisa a todas las cuentas que expe cierra.")
    ap.add_argument("--texto-archivo", required=True,
                    help="el texto del aviso, aprobado por el responsable")
    ap.add_argument("--enviar", action="store_true",
                    help="manda de verdad; sin esto cuenta y no manda")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if not os.environ.get("DATABASE_URL"):
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    texto = Path(args.texto_archivo).read_text(encoding="utf-8").strip()
    if not texto:
        print("El texto del aviso está vacío", file=sys.stderr)
        return 1
    if args.enviar and not os.environ.get("TELEGRAM_TOKEN"):
        print("Falta TELEGRAM_TOKEN para enviar", file=sys.stderr)
        return 1

    import psycopg
    from sender import transporte as mod_transporte
    transporte = None
    if args.enviar:
        transporte = mod_transporte.TransporteTelegram(token=os.environ["TELEGRAM_TOKEN"])
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conteo = avisar(conn, transporte, texto, en_seco=not args.enviar)
    log.info("avisar_cierre: %s", conteo)
    print(conteo)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
El despacho de los avisos de edictos, solo, para la prueba del flow (BACKLOG).

Por qué no se usa el sender entero. `sender/envio.py` despacha primero los avisos
pendientes de expedientes y después los de edictos. Contra una base con destinos
reales y el token de un bot de prueba, Telegram contesta 403 a chats que nunca le
hablaron a ese bot, y el sender marca `destinos.bloqueado_at` en destinos reales.
Este script corre solo `sender.edictos.correr`.

Y se niega a correr, antes de conectarse a nada, si:
- La base no es de prueba (`bases.es_base_de_prueba`, el mismo criterio del test
  de integración y de la ventana reducida);
- El token es el del bot de producción: un bot local con ese token le roba los
  mensajes al de producción.

Uso, con DATABASE_URL, TELEGRAM_TOKEN (el del bot de prueba) y BASE_URL:
.venv/bin/python -m scripts.despacho_edictos_prueba
"""

import argparse
import logging
import os
import sys

import bases
import politicas
from sender import edictos as sender_edictos
from sender import transporte

log = logging.getLogger("despacho_edictos_prueba")

# El usuario del bot de producción, en minúsculas.
BOT_PRODUCCION = "expeuybot"


def main(argv=None, entorno=os.environ, api=None, conectar=None):
    ap = argparse.ArgumentParser(description="Despacho de avisos de edictos, solo, para la prueba.")
    ap.add_argument("--limite", type=int, default=politicas.MAX_ENVIOS_POR_CORRIDA)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    dsn = entorno.get("DATABASE_URL", "")
    if not bases.es_base_de_prueba(dsn):
        print("Solo corre contra una base de prueba (su nombre termina en _test, "
              "_integracion o _prueba).", file=sys.stderr)
        return 2
    faltan = [v for v in ("TELEGRAM_TOKEN", "BASE_URL") if not entorno.get(v)]
    if faltan:
        print(f"Faltan variables: {', '.join(faltan)}", file=sys.stderr)
        return 1
    if api is None:
        from telegram.api import API
        api = API(entorno["TELEGRAM_TOKEN"])
    if (api.verificar().get("username") or "").lower() == BOT_PRODUCCION:
        print("Ese token es el del bot de producción: la prueba va con el bot de prueba.",
              file=sys.stderr)
        return 2

    canal = transporte.TransporteTelegram(api=api)
    if conectar is None:
        import psycopg
        conectar = lambda: psycopg.connect(dsn, autocommit=True)  # noqa: E731
    with conectar() as conn:
        total = sender_edictos.correr(conn, canal, entorno["BASE_URL"], args.limite)
    log.info("avisos de edictos: %s", total or "nada en la cola")
    return 0


if __name__ == "__main__":
    sys.exit(main())

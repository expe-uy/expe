"""El latido externo de cada timer: avisa a Healthchecks.io que corrió, y si terminó bien o mal.

POR QUÉ. Hay un hueco que ninguna alarma interna cierra: `OnFailure` avisa cuando un servicio termina con error, pero un timer parado, deshabilitado o con el calendario
mal puesto no falla: simplemente no corre, y nadie se entera. Y el vigía, que sería quien compare, corre en el mismo servidor que vigila: nadie vigila al vigía. Un latido AFUERA
invierte la pregunta: el servicio externo espera un pedido cada tanto y avisa cuando NO llega (cron y tiempo de gracia se definen en el servicio).

CÓMO. Cada unit con timer termina con `ExecStopPost=-/opt/expe/.venv/bin/python -m latido %n`. Systemd le pasa `SERVICE_RESULT` (`success` o la causa del fallo): éxito pega a
`https://hc-ping.com/<clave>/<nombre-de-la-unit>` y cualquier otra cosa a `.../fail`. El nombre del chequeo en Healthchecks.io es el de la unit (`expe-worker`, `expe-vigia`…), así que no hay
nada que mapear. Con UNA clave de proyecto alcanza para todos.

La clave es una credencial: vive en `/etc/expe/env` (`HEALTHCHECKS_PING_KEY`) y NUNCA en el repo, un log ni un informe. Este módulo no la imprime ni la deja en ningún mensaje: ni el de un
error de red (que la lleva dentro de la URL) se registra, solo la clase de la excepción.

Nunca frena al proceso: sale 0 siempre, con un tiempo máximo de 5 segundos, y el `-` delante del comando en la unit hace que ni un fallo de este módulo cambie el resultado de la unit.
SIN CLAVE no hace nada y lo dice UNA vez por día en el log (si lo dijera en cada corrida, `expe-edictos-pedidas` lo repetiría 1440 veces por día).
"""
import datetime
import json
import logging
import os
import pathlib
import re
import sys

BASE = "https://hc-ping.com"
VARIABLE = "HEALTHCHECKS_PING_KEY"
TIMEOUT = 5
ESTADO_POR_OMISION = "/var/lib/expe/latido.json"

log = logging.getLogger("latido")


def nombre_de(unidad):
    """`expe-worker.service` -> `expe-worker`. Cualquier otra cosa -> None (no se arma una URL con lo que no se reconoce)."""
    m = re.fullmatch(r"(expe-[a-z0-9]+(?:-[a-z0-9]+)*)(?:\.service)?", unidad or "")
    return m.group(1) if m else None


def url_de(nombre, resultado, clave):
    base = f"{BASE}/{clave}/{nombre}"
    return base if resultado == "success" else base + "/fail"


def _decir_una_vez_por_dia(ahora, estado):
    """True si hoy todavía no se dijo que falta la clave (y lo anota)."""
    hoy = ahora.date().isoformat()
    ruta = pathlib.Path(estado)
    try:
        if json.loads(ruta.read_text()).get("sin_clave") == hoy:
            return False
    except (OSError, ValueError):
        pass
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({"sin_clave": hoy}))
    except OSError:
        pass
    return True


def pingear(unidad, resultado, entorno=None, http=None, ahora=None, estado=None):
    """Hace UN pedido y devuelve qué pasó, en una palabra: `ok`, `sin-clave`, `unidad-invalida` o `error-de-red`. Nunca levanta una excepción."""
    entorno = os.environ if entorno is None else entorno
    nombre = nombre_de(unidad)
    if nombre is None:
        log.warning("latido: nombre de unit no reconocido, no se pingea")
        return "unidad-invalida"
    clave = (entorno.get(VARIABLE) or "").strip()
    if not clave:
        ahora = ahora or datetime.datetime.now()
        if _decir_una_vez_por_dia(ahora, estado or entorno.get("LATIDO_ESTADO") or ESTADO_POR_OMISION):
            log.warning("latido: falta %s en el entorno; los latidos externos no salen (se avisa una vez por día)", VARIABLE)
        return "sin-clave"
    if http is None:
        import requests
        http = requests.get
    try:
        http(url_de(nombre, resultado, clave), timeout=TIMEOUT)
    except Exception as e:                                  # noqa: BLE001 - el mensaje de una excepción de red lleva la URL, y la URL lleva la clave
        log.warning("latido: no salió el pedido de %s (%s)", nombre, type(e).__name__)
        return "error-de-red"
    return "ok"


def main(argv=None):
    argv = sys.argv if argv is None else argv
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    unidad = argv[1] if len(argv) > 1 else ""
    resultado = os.environ.get("SERVICE_RESULT", "success")
    try:
        pingear(unidad, resultado)
    except Exception as e:                                  # noqa: BLE001 - un latido roto no puede cambiar el resultado de nadie
        log.warning("latido: falló (%s)", type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())

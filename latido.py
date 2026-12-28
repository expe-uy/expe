"""El latido externo de cada timer: avisa a Healthchecks.io que corrió, y si bien o mal. Un timer parado no dispara `OnFailure` y
el vigía corre en el mismo servidor, así que el servicio de afuera avisa cuando el pedido no llega.
Cada unit con timer termina con `ExecStopPost=-/opt/expe/.venv/bin/python -m latido %n`; el chequeo se llama como la unit. La
clave (`HEALTHCHECKS_PING_KEY` en `/etc/expe/env`) es una credencial: nunca en el repo ni en un log. Sale siempre 0 en 5
segundos como mucho; sin clave no hace nada y lo dice una vez por día.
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

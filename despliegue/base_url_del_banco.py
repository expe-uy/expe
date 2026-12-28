#!/usr/bin/env python3
"""`BASE_URL` del banco: siempre `http://127.0.0.1` con el puerto del web de prueba, que no escucha en la red porque su base puede
tener expedientes reales (R6). Desde el teléfono se llega con un túnel ssh.
Si ya es así no se toca; si es otra cosa se reescribe conservando el puerto, con respaldo y diciendo qué cambió; si falta, se
dice. Nunca toca `.env`, que es producción.
Uso: python3 despliegue/base_url_del_banco.py local/prueba.env
"""

import pathlib
import re
import sys
from urllib.parse import urlsplit

LINEA = re.compile(r"^BASE_URL=(.*)$", re.M)
# El único archivo que este script puede tocar. No es una lista de lo que se
# prohíbe: es la lista de lo que pasa.
PERMITIDO = "prueba.env"
HOST = "127.0.0.1"
PUERTO = 5001


def revisar(texto):
    """(texto nuevo o None, qué decir). `None` es «no se toca»."""
    m = LINEA.search(texto)
    if not m:
        return None, "prueba.env no tiene BASE_URL: no hay nada que revisar."
    valor = m[1].strip()
    try:
        partes = urlsplit(valor)
        host, puerto = partes.hostname, partes.port
    except ValueError:
        return None, f"no pude leer BASE_URL ({valor!r}): lo dejo como está."
    if partes.scheme == "http" and host == HOST and puerto:
        return None, ""
    nueva = f"http://{HOST}:{puerto or PUERTO}"
    return (LINEA.sub(f"BASE_URL={nueva}", texto, count=1),
            f"BASE_URL del banco: {valor} no es {HOST}, la pasé a {nueva}. El web del banco"
            f" escucha solo en {HOST}; desde el teléfono se entra con un túnel ssh.")


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    archivo = pathlib.Path(argv[1])
    if archivo.name != PERMITIDO:
        print(f"este script solo toca {PERMITIDO}, no {archivo.name}", file=sys.stderr)
        return 2
    if not archivo.exists():
        print(f"no existe {archivo}: no hay nada que revisar.")
        return 0
    texto = archivo.read_text(encoding="utf-8")
    nuevo, decir = revisar(texto)
    if nuevo is not None:
        # Se valida todo y se escribe una vez, con respaldo.
        archivo.with_suffix(archivo.suffix + ".bak").write_text(texto, encoding="utf-8")
        archivo.write_text(nuevo, encoding="utf-8")
    if decir:
        print(decir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

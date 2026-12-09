#!/usr/bin/env python3
"""
`BASE_URL` del banco: siempre `http://127.0.0.1`, con el puerto del web de prueba.

EL PORQUÉ. El web del banco escucha solo en 127.0.0.1. Abierto a la red, lo abre
cualquiera en la misma Wi-Fi o en la red privada de la máquina, y la base de prueba
puede tener expedientes reales (R6). Con el web cerrado, un enlace a la IP de la red o
al nombre `.local` no abre: nadie escucha ahí. Y un enlace que no abre empuja a abrir el
puerto otra vez, que es justo lo que no se hace.

Desde el teléfono se llega con un túnel ssh hacia 127.0.0.1 y el mismo puerto. Con el
túnel, los mismos enlaces del bot de prueba abren también en el teléfono.

Las reglas, en orden:

  1. **Si ya es `http://127.0.0.1` con puerto, no se toca y no se dice nada.**
  2. **Si es otra cosa, se reescribe** a `http://127.0.0.1`, conservando el puerto
     (5001 si no tenía), con respaldo, y **se dice qué cambió**, con las dos a la vista.
  3. **Si no hay `BASE_URL` o no se puede leer, no se toca** y se dice.

Y nunca toca `.env`: esa es la configuración de producción, y un script que se
equivoca de archivo reescribe el `BASE_URL` de los avisos reales. Lo sostiene un
test.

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

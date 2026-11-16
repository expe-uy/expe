#!/usr/bin/env python3
"""
`BASE_URL` del banco: que se derive, no que se recuerde.

EL PROBLEMA: escrita a mano queda clavada a la IP del día, se vence cada vez que la máquina
del banco cambia de red, y **nada lo avisa hasta que algo se recarga**: los procesos viejos
siguen corriendo porque ya pasaron el guardia, y al recargarlos el banco queda caído.

Por qué se deriva acá y no con un `ipconfig`: `enlaces.direcciones_de_esta_maquina`
ya existe y ya es lo que usa el guardia de arranque para decidir si una IP es de
esta máquina. Una segunda forma de averiguar lo mismo serían dos ideas de «las
direcciones de esta máquina».

Las tres reglas, en orden:

  1. **Si lo escrito sigue siendo una dirección de esta máquina, no se toca y no
     se dice nada.** Lo puso una persona, puede ser Wi-Fi o Ethernet a propósito,
     y un script que reescribe una configuración que funciona es peor que el
     problema que arregla.
  2. **Si se venció y hay UNA sola IPv4 no loopback, se reescribe** conservando
     el puerto, y **se dice qué cambió**, con la dirección a la vista.
  3. **Si hay cero o más de una, NO se elige**: se dice cuáles son y se sale sin
     tocar nada. Con dos interfaces conectadas, adivinar produce una web que no
     abre y que alguien tiene que descubrir; nombrarlas deja corregirlo en una
     línea. Es el mismo criterio que con dos IUE en un mensaje: elegir sería
     suponer. Y con cero —la máquina sin red— escribir `127.0.0.1` haría
     arrancar los procesos con enlaces que solo abren en ella, o sea cambiar un
     error visible por uno silencioso.

Y nunca toca `.env`: esa es la configuración de producción, y un script que se
equivoca de archivo reescribe el `BASE_URL` de los avisos reales. Lo sostiene un
test.

Uso: python3 despliegue/base_url_del_banco.py local/prueba.env
"""

import ipaddress
import pathlib
import re
import sys
from urllib.parse import urlsplit

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import enlaces  # noqa: E402  (después de poner la raíz en el path)

LINEA = re.compile(r"^BASE_URL=(.*)$", re.M)
# El único archivo que este script puede tocar. No es una lista de lo que se
# prohíbe: es la lista de lo que pasa.
PERMITIDO = "prueba.env"


def candidatas(direcciones):
    """Las IPv4 que sirven para que un teléfono abra la página del banco."""
    salida = set()
    for d in direcciones:
        try:
            ip = ipaddress.ip_address(d)
        except ValueError:
            continue
        if ip.version == 4 and not ip.is_loopback and not ip.is_link_local:
            salida.add(d)
    return salida


def revisar(texto, direcciones):
    """(texto nuevo o None, qué decir). `None` es «no se toca»."""
    m = LINEA.search(texto)
    if not m:
        return None, "prueba.env no tiene BASE_URL: no hay nada que derivar."
    valor = m[1].strip()
    try:
        partes = urlsplit(valor)
        host, puerto = partes.hostname, partes.port
    except ValueError:
        return None, f"no pude leer BASE_URL ({valor!r}): lo dejo como está."
    if not direcciones:
        return None, ("no pude averiguar las direcciones de esta máquina, así que"
                      " dejo BASE_URL como está.")
    if host in direcciones:
        return None, ""  # Regla 1: sirve, no se dice nada
    opciones = candidatas(direcciones)
    if len(opciones) != 1:
        return None, (
            f"OJO: BASE_URL del banco apunta a {host}, que ya no es de esta"
            f" máquina, y hay {len(opciones)} direcciones candidatas"
            f" ({', '.join(sorted(opciones)) or 'ninguna'}): no elijo por vos."
            " Corregila en local/prueba.env y volvé a correr la recarga.")
    nueva = f"http://{opciones.pop()}:{puerto}" if puerto else f"http://{opciones.pop()}"
    return (LINEA.sub(f"BASE_URL={nueva}", texto, count=1),
            f"BASE_URL del banco: {valor} ya no es de esta máquina, la pasé a {nueva}")


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    archivo = pathlib.Path(argv[1])
    if archivo.name != PERMITIDO:
        print(f"este script solo toca {PERMITIDO}, no {archivo.name}", file=sys.stderr)
        return 2
    if not archivo.exists():
        print(f"no existe {archivo}: no hay nada que derivar.")
        return 0
    texto = archivo.read_text(encoding="utf-8")
    nuevo, decir = revisar(texto, enlaces.direcciones_de_esta_maquina())
    if nuevo is not None:
        # Se valida todo y se escribe una vez, con respaldo.
        archivo.with_suffix(archivo.suffix + ".bak").write_text(texto, encoding="utf-8")
        archivo.write_text(nuevo, encoding="utf-8")
    if decir:
        print(decir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

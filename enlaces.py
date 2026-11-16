"""La dirección base de los enlaces que mandamos: pública, o no arranca.

POR QUÉ. En una máquina de desarrollo un enlace a `localhost:5001` es lo correcto, porque la
página se abre ahí; en producción no puede pasar, y no alcanza con exigir que `BASE_URL`
EXISTA: hay que mirar QUÉ DICE. Con un
`BASE_URL` local en `/etc/expe/env`, cada aviso a una persona real llevaría un enlace que no
abre, y nada fallaría.

LA REGLA: contra una base que NO es de prueba (`bases.es_base_de_prueba`), la
dirección es https, sin puerto, y con un nombre que no sea local ni una IP
privada. Contra una base de prueba vale cualquier cosa. La llaman al arrancar
los tres procesos que arman enlaces para personas —el bot, el despacho y la
web—, en el mismo lugar donde ya muere toda falla de configuración.

Y contra una base de prueba hay una sola condición:
si la dirección es una IP privada, **tiene que ser una de esta máquina**. El
banco corre en una máquina de la red de casa y su `BASE_URL` es la IP que le da el router:
el día que cambia, **cada enlace que el bot manda apunta a otra máquina y no abre**, y no
falla nada. Es lo mismo que el modo degradado del párrafo de
arriba, del lado del banco, y se arregla igual: muere al arrancar.

Lo que no cubre: que el nombre público sea EL NUESTRO. Un dominio ajeno bien
escrito pasa. Eso lo ve el resumen diario, que no depende de esto. Ni que el
servidor del banco esté levantado: esto mira la dirección, no si contesta.
"""
import ipaddress
import os
from urllib.parse import urlsplit

import bases

LOCALES = ("localhost", "localhost.localdomain")


def direcciones_de_esta_maquina():
    """Las IP que tiene esta máquina ahora, como cadenas.

    `getaddrinfo` sobre el nombre de la máquina, que es lo que hay sin
    dependencias. Si no se puede averiguar devuelve un conjunto vacío, y quien
    llama decide: acá eso significa no frenar, porque un chequeo que no puede
    mirar no puede acusar.
    """
    import socket
    salida = set()
    for nombre in (socket.gethostname(), f"{socket.gethostname()}.local"):
        try:
            for familia, *_, sock in socket.getaddrinfo(nombre, None):
                salida.add(sock[0])
        except OSError:
            continue
    return salida


def revisar_base_url(entorno=None):
    """None si la dirección sirve para mandarle a una persona; si no, el motivo."""
    entorno = os.environ if entorno is None else entorno
    valor = entorno.get("BASE_URL", "")
    if bases.es_base_de_prueba(entorno.get("DATABASE_URL", "")):
        return _motivo_en_el_banco(valor)
    motivo = _motivo(valor)
    if motivo:
        return (f"BASE_URL no sirve para mandar enlaces a personas ({motivo}): "
                f"{valor!r}. Contra una base que no es de prueba tiene que ser "
                f"https, sin puerto y con un nombre público.")
    return None


def _motivo_en_el_banco(valor):
    """El banco acepta cualquier cosa MENOS una IP privada que no es de acá.

    Una IP ajena no es un gusto, es un enlace muerto: el bot lo manda igual, la
    persona lo toca y no abre, y del lado del sistema no pasa nada.

    `localhost`, un nombre `.local` o un dominio no se tocan: los primeros dos
    siguen a la máquina sola, y un dominio es decisión de quien lo puso.
    """
    try:
        host = (urlsplit(valor).hostname or "").lower()
    except ValueError:
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if ip.is_loopback or not ip.is_private:
        return None
    mias = direcciones_de_esta_maquina()
    if not mias or host in mias:
        return None
    return (f"BASE_URL del banco apunta a {host}, que no es una dirección de "
            f"esta máquina ({', '.join(sorted(mias))}): los enlaces que mande "
            f"el bot no van a abrir. Es la IP de la red, y la cambia el router.")


def _motivo(valor):
    if not valor:
        return "está vacía"
    try:
        u = urlsplit(valor)
        puerto = u.port
    except ValueError:
        return "no se puede leer"
    if u.scheme != "https":
        return "no es https"
    host = (u.hostname or "").lower()
    if not host:
        return "no tiene nombre"
    if puerto is not None:
        return "tiene puerto"
    if host in LOCALES or host.endswith(".local"):
        return "es local"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified:
        return "es una IP local o privada"
    return None

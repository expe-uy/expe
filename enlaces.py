"""La dirección base de los enlaces que mandamos: pública, o no arranca.
Con una base que no es de prueba, `BASE_URL` tiene que ser https, sin puerto, con un nombre que no sea local ni una IP privada.
Con base de prueba vale cualquier cosa salvo una IP privada que no sea de esta máquina. Lo comprueban al arrancar el bot, el
despacho y la web. No verifica que el dominio sea el nuestro ni que el servidor responda.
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
    """El banco acepta cualquier cosa menos una IP privada que no es de acá, que sería un enlace muerto."""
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

"""Avisos antes de que se acabe algo: certificado, disco y memoria.

Los tres se terminan sin hacer ruido: un certificado vencido tira el sitio de un
día para otro, y un disco lleno rompe la base. Una vez por día se miran y, si
alguno pasó su umbral, se avisa por `alertas.avisar` (Telegram y correo).

El vencimiento del DOMINIO no se puede leer (el WHOIS de `.uy` no lo publica):
es un paso a mano de quien opera expe.

Nada de nadie en los mensajes (R1/R8): porcentajes, días y el nombre del sitio.
"""

import logging
import shutil
import socket
import ssl
import sys
from datetime import datetime, timezone

import alertas

log = logging.getLogger("expe.vigilancia_recursos")

SITIO = "expe.com.uy"
DIAS_CERTIFICADO = 21
PORCENTAJE_DISCO = 80
PORCENTAJE_MEMORIA_LIBRE = 10


def vence_el_certificado(sitio=SITIO, timeout=10):
    """El `notAfter` del certificado que presenta `sitio`, tal como lo da `ssl`."""
    ctx = ssl.create_default_context()
    with socket.create_connection((sitio, 443), timeout=timeout) as s:
        with ctx.wrap_socket(s, server_hostname=sitio) as t:
            return t.getpeercert()["notAfter"]


def dias_de_certificado(not_after, ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    vence = datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), timezone.utc)
    return (vence - ahora).days


def porcentaje_disco(ruta="/"):
    u = shutil.disk_usage(ruta)
    return round(100 * u.used / u.total)


def porcentaje_memoria_libre(ruta="/proc/meminfo"):
    """None si no hay /proc (macOS): sin dato no se avisa, y se dice en el log."""
    try:
        datos = {}
        with open(ruta) as f:
            for linea in f:
                k, _, v = linea.partition(":")
                datos[k] = int(v.split()[0])
        return round(100 * datos["MemAvailable"] / datos["MemTotal"])
    except (OSError, KeyError, ValueError):
        return None


def mensajes(dias_cert, disco, mem_libre):
    """Los avisos que corresponden. Un valor None (no se pudo medir) no avisa por sí mismo."""
    salida = []
    if dias_cert is not None and dias_cert < DIAS_CERTIFICADO:
        salida.append(f"El certificado de {SITIO} vence en {dias_cert} días.")
    if disco is not None and disco > PORCENTAJE_DISCO:
        salida.append(f"El disco del servidor está al {disco} %.")
    if mem_libre is not None and mem_libre < PORCENTAJE_MEMORIA_LIBRE:
        salida.append(f"Al servidor le queda el {mem_libre} % de la memoria disponible.")
    return salida


def main(argv=None, medir_cert=vence_el_certificado, avisar=alertas.avisar):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        dias = dias_de_certificado(medir_cert())
    except Exception as e:
        # No poder leer el certificado es un aviso en sí: puede ser que ya esté roto.
        log.error("vigilancia_recursos: no se pudo leer el certificado (%s)", type(e).__name__)
        dias = None
    avisos = mensajes(dias, porcentaje_disco(), porcentaje_memoria_libre())
    if dias is None:
        avisos.insert(0, f"No se pudo leer el certificado de {SITIO}: puede ser la red o que ya esté roto.")
    ok = True
    for m in avisos:
        ok = bool(avisar(m)) and ok
    log.info("vigilancia_recursos: %d aviso(s)", len(avisos))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""¿El web service del Poder Judicial responde desde fuera de Uruguay? Es lo que decide dónde se puede alojar: si bloquea IPs
extranjeras, el síntoma sería «no hay movimientos».
Se copia este archivo a una máquina de al menos dos regiones (una cercana y una lejana) y se corre; solo necesita `requests`:
  pip install requests
  export IUE_PRUEBA='999-99999/2099'   # inventada: reemplazala por una IUE que exista
  python3 prueba_pj_remota.py
No imprime carátula, nombres ni texto de decretos, solo si respondió, el estado y cuántos movimientos. La IUE no se escribe en
ningún archivo.
"""

import os
import socket
import ssl
import sys
import time
from urllib.parse import urlparse

try:
    import requests
except ImportError:
    print("Falta requests:  pip install requests", file=sys.stderr)
    raise SystemExit(2)

TIMEOUT = 30

WSDL = "https://expedientes.poderjudicial.gub.uy/wsConsultaIUE.php?wsdl"
ENDPOINT = "https://expedientes.poderjudicial.gub.uy/wsConsultaIUE.php"
ACTION = "urn:consultaIUEwsdl#consultaIUE"

# El SOAPAction tiene que ser el URN COMPLETO. Con solo el nombre de la
# operación falla, y fue el primer bug del proyecto: si alguien copia este
# script y lo "simplifica", va a ver un fallo que no es del PJ.
SOBRE = """<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xmlns:xsd="http://www.w3.org/2001/XMLSchema"
 xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
 xmlns:urn="urn:consultaIUEwsdl">
 <soapenv:Header/>
 <soapenv:Body>
  <urn:consultaIUE soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
   <iue xsi:type="xsd:string">{iue}</iue>
  </urn:consultaIUE>
 </soapenv:Body>
</soapenv:Envelope>"""

# Controles para separar «me bloquean a mí» de «está caído»: la web del PJ (mismo host que el WS), otro sitio del Estado y un
# sitio cualquiera (si falla, la máquina no tiene internet).
CONTROLES = [
    ("web del PJ", "https://expedientes.poderjudicial.gub.uy/"),
    ("otro sitio .gub.uy", "https://www.gub.uy/"),
    ("internet en general", "https://example.com/"),
]


def _linea(etiqueta, veredicto, detalle=""):
    print(f"  {etiqueta:<26} {veredicto:<22} {detalle}")


def clasificar(e):
    """Qué significa esta excepción. Es el corazón de la prueba.

    Cada forma de fallar quiere decir una cosa distinta, y confundirlas es
    lo que hace que alguien contrate el VPS equivocado.
    """
    if isinstance(e, requests.exceptions.SSLError):
        return "TLS RECHAZADO", ("algo se mete en el medio: proxy del "
                                 "proveedor o inspección de tráfico")
    if isinstance(e, requests.exceptions.ConnectTimeout):
        return "SIN RESPUESTA", ("el paquete se descarta en silencio: es la "
                                 "forma típica de un bloqueo por IP")
    if isinstance(e, requests.exceptions.ReadTimeout):
        return "CONECTÓ Y NO CONTESTÓ", ("conectó pero no respondió a tiempo: "
                                         "servicio lento o caído, no bloqueo")
    if isinstance(e, requests.exceptions.ConnectionError):
        causa = str(e.__cause__ or "")
        if "Name or service not known" in causa or "nodename nor servname" in causa:
            return "DNS NO RESUELVE", "problema de la máquina, no del PJ"
        if "Connection refused" in causa:
            return "CONEXIÓN RECHAZADA", ("el puerto está cerrado: servicio "
                                          "caído, no bloqueo por IP")
        return "CONEXIÓN CORTADA", ("cortada a mitad: puede ser bloqueo o "
                                    "firewall del proveedor")
    return type(e).__name__, str(e)[:60]


def probar(nombre, url, metodo="get", **kw):
    inicio = time.time()
    try:
        r = requests.request(metodo, url, timeout=TIMEOUT, **kw)
    except Exception as e:
        veredicto, detalle = clasificar(e)
        _linea(nombre, veredicto, detalle)
        return None
    ms = round((time.time() - inicio) * 1000)
    if r.status_code in (403, 451):
        _linea(nombre, f"BLOQUEO EXPLÍCITO {r.status_code}",
               "el servidor contesta y niega: bloqueo declarado")
        return r
    if r.status_code >= 500:
        _linea(nombre, f"ERROR DEL SERVIDOR {r.status_code}",
               "llega y falla del otro lado: no es bloqueo")
        return r
    _linea(nombre, f"OK {r.status_code}", f"{ms} ms, {len(r.content)} bytes")
    return r


def resumen_soap(texto):
    """Qué vino, sin imprimir NADA del expediente.

    Ni carátula, ni partes, ni decretos: esta salida queda en una máquina
    alquilada. Solo el estado y cuántos movimientos.
    """
    import re
    estado = re.search(r"<estado[^>]*>(.*?)</estado>", texto, re.S)
    movs = len(re.findall(r"<item[ >]", texto))
    fault = "<SOAP-ENV:Fault" in texto or "<soap:Fault" in texto
    return (estado.group(1).strip() if estado else
            ("SOAP FAULT" if fault else "sin estado")), movs


def main():
    iue = os.environ.get("IUE_PRUEBA", "").strip()
    host = urlparse(ENDPOINT).hostname

    print("PRUEBA DEL WS DEL PODER JUDICIAL DESDE ESTA MÁQUINA")
    print(f"  fecha    {time.strftime('%Y-%m-%d %H:%M:%S %z')}")
    try:
        print(f"  salida   {requests.get('https://api.ipify.org', timeout=10).text}")
    except Exception:
        print("  salida   (no se pudo averiguar la IP pública)")
    print()

    print("CONTROLES")
    for nombre, url in CONTROLES:
        probar(nombre, url)
    print()

    print("RESOLUCIÓN Y PUERTO")
    try:
        ip = socket.gethostbyname(host)
        _linea("DNS", "OK", f"{host} -> {ip}")
    except OSError as e:
        _linea("DNS", "NO RESUELVE", str(e)[:60])
        ip = None
    if ip:
        s = socket.socket()
        s.settimeout(TIMEOUT)
        try:
            s.connect((ip, 443))
            _linea("TCP 443", "OK", "el puerto acepta conexiones")
        except socket.timeout:
            _linea("TCP 443", "SIN RESPUESTA",
                   "descartado en silencio: firma de bloqueo por IP")
        except OSError as e:
            _linea("TCP 443", "RECHAZADO", str(e)[:60])
        finally:
            s.close()
        try:
            # El mismo almacén de certificados que `requests`, o esta línea
            # contradice a la de abajo. Con el almacén del sistema daba
            # CERTIFICATE_VERIFY_FAILED mientras la consulta real devolvía
            # 200: una falsa alarma en el lugar donde alguien va a estar
            # decidiendo si el PJ lo bloquea.
            try:
                import certifi
                ctx = ssl.create_default_context(cafile=certifi.where())
            except ImportError:
                ctx = ssl.create_default_context()
            with ctx.wrap_socket(socket.create_connection((ip, 443), TIMEOUT),
                                 server_hostname=host) as t:
                _linea("TLS", "OK", t.version())
        except ssl.SSLCertVerificationError:
            _linea("TLS", "CERTIFICADO NO VÁLIDO",
                   "si la consulta de abajo anda, es este chequeo y no el PJ")
        except Exception as e:
            _linea("TLS", "FALLA", str(e)[:60])
    print()

    print("EL WEB SERVICE")
    # Ojo con esta línea: medido desde Uruguay, el WSDL devuelve lo mismo que
    # la portada del sitio, así que un 200 acá NO prueba que el web service
    # esté vivo. La prueba real es el POST de abajo.
    probar("WSDL (no concluyente)", WSDL)
    if not iue:
        print()
        print("  SIN CONSULTA REAL: falta IUE_PRUEBA.")
        print("  El WSDL puede servirse por caché y no probar el back end.")
        print("  Exportá una IUE que exista y volvé a correr.")
        return 1

    r = probar("consulta por IUE", ENDPOINT, metodo="post",
               data=SOBRE.format(iue=iue).encode("utf-8"),
               headers={"Content-Type": 'text/xml; charset="utf-8"',
                        "SOAPAction": ACTION,
                        "User-Agent": "ExpeUY/0.1 (+https://expe.com.uy; contacto@expe.com.uy; prueba de conectividad)"})
    if r is not None and r.status_code < 400:
        estado, movs = resumen_soap(r.text)
        _linea("respuesta", estado[:22], f"{movs} movimientos")
    print()

    print("CÓMO LEER ESTO")
    print("  Controles OK + WS sin respuesta ....... bloqueo por IP probable")
    print("  Web del PJ OK + WS sin respuesta ...... no es la IP: es el")
    print("                                          servicio o esa ruta")
    print("  Todo sin respuesta .................... la máquina o el")
    print("                                          proveedor, no el PJ")
    print("  Consulta OK con movimientos ........... anda desde acá")
    print()
    print("  Y COMPARÁ CON LA OTRA REGIÓN: una sola máquina no distingue")
    print("  geografía de cualquier otra cosa.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

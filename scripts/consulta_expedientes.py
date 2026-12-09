#!/usr/bin/env python3
"""
Consulta de expedientes del Poder Judicial (ROU) vía SOAP.

Basado en "Consulta Web de Expedientes - Manual Técnico para el uso de Web
Services", actualizado al 05/11/2025.

Servicios usados (sistema SGJWeb):
  - consultaIUE -> datos + movimientos del expediente
  - consultaDecreto -> texto de un decreto puntual

WSConsultaSGT (sistema SGT) quedó deprecado a partir del 05/11/2025, así que
NO se implementa. Consecuencia práctica: un expediente que solo exista en SGT
puede devolver "no se encuentra el expediente en el sistema".

Uso:
    python3 consulta_expedientes.py "2-123/2010" "0024-12/2014"
    python3 consulta_expedientes.py --json "2-123/2010" "2-174/2010" > out.json
    python3 consulta_expedientes.py --decretos "2-174/2010"

Requiere: requests
"""

import argparse
import json
import os
import re
import time
import xml.etree.ElementTree as ET

import requests

# Endpoints y SOAPAction verificados contra el WSDL (nuSOAP, rpc/encoded).
WSDL_IUE = "https://expedientes.poderjudicial.gub.uy/wsConsultaIUE.php?wsdl"

EP_IUE = "https://expedientes.poderjudicial.gub.uy/wsConsultaIUE.php"
EP_DECRETO = "https://expedientes.poderjudicial.gub.uy/wsConsultaDecreto.php"

# OJO: nuSOAP exige el SOAPAction completo, no el nombre de la operación.
ACTION_IUE = "urn:consultaIUEwsdl#consultaIUE"
ACTION_DECRETO = "urn:consultaDecretowsdl#consultaDecreto"

TIMEOUT = 30
PAUSA = 1.0  # Segundos entre requests; no martillar el servicio
HEADERS_BASE = {
    "Content-Type": 'text/xml; charset="utf-8"',
    "User-Agent": "consulta-expedientes/1.0",
}

SOAP_IUE = """<?xml version="1.0" encoding="UTF-8"?>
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

SOAP_DECRETO = """<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xmlns:xsd="http://www.w3.org/2001/XMLSchema"
 xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
 xmlns:urn="urn:consultaDecretowsdl">
 <soapenv:Header/>
 <soapenv:Body>
  <urn:consultaDecreto soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
   <iue xsi:type="xsd:string">{iue}</iue>
   <nro_decreto xsi:type="xsd:string">{decreto}</nro_decreto>
  </urn:consultaDecreto>
 </soapenv:Body>
</soapenv:Envelope>"""


def escape(texto):
    return (texto.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def endpoint_desde_wsdl(wsdl_url, session=None):
    """Endpoint del servicio. Ya verificado contra el WSDL, no hace falta
    ir a buscarlo en cada corrida (una request menos contra el PJ)."""
    return EP_DECRETO if "Decreto" in wsdl_url else EP_IUE


def variantes_iue(iue):
    """El PJ mezcla formatos de sede: '2-123/2010' vs '0024-000012/2014'.
    Devuelve la IUE tal cual y, si tiene ceros a la izquierda, sin ellos."""
    out = [iue]
    if "-" in iue:
        sede, resto = iue.split("-", 1)
        sede_limpia = sede.lstrip("0") or "0"
        if sede_limpia != sede:
            out.append(f"{sede_limpia}-{resto}")
    return out


class Mantenimiento(Exception):
    """El servicio contestó con la página de mantenimiento."""


# El texto que muestra la consulta pública. Si el web service dice otra cosa, esto
# no lo reconoce y la caída se clasifica como error: se corrige con lo medido, no con lo supuesto.
MARCA_MANTENIMIENTO = re.compile(r"temporalmente\s+no\s+disponible|tareas\s+de\s+actualizaci", re.I)


def post_soap(session, url, cuerpo, soap_action, timeout=None):
    if os.environ.get("EXPE_PJ_INVENTADO") == "1":
        # El Poder Judicial inventado del banco (`pj_inventado.py`). Solo con la variable se importa, y fuera del banco se niega
        # (`pj_inventado.exigir`): no contesta nada, ni inventado ni real.
        import pj_inventado
        return pj_inventado.responder(url, cuerpo, soap_action)
    headers = dict(HEADERS_BASE)
    headers["SOAPAction"] = f'"{soap_action}"'
    r = session.post(url, data=cuerpo.encode("utf-8"), headers=headers,
                     timeout=timeout or TIMEOUT)
    cuerpo_resp = r.content.decode("utf-8", "ignore")
    # Una respuesta SOAP de verdad trae su `Envelope`, y un decreto puede decir cualquier cosa:
    # la marca vale solo para lo que no es una respuesta del servicio.
    if "Envelope" not in cuerpo_resp and MARCA_MANTENIMIENTO.search(cuerpo_resp):
        raise Mantenimiento("el servicio está en mantenimiento")
    r.raise_for_status()
    return ET.fromstring(r.content)


def texto(nodo, nombre):
    """Busca el primer descendiente cuyo tag local sea `nombre`."""
    for el in nodo.iter():
        if el.tag.split("}")[-1] == nombre:
            return (el.text or "").strip()
    return ""


def parsear_iue(root):
    """Devuelve dict con estado, cabezal y movimientos."""
    fault = next((e for e in root.iter() if e.tag.split("}")[-1] == "Fault"), None)
    if fault is not None:
        return {"estado": "SOAP FAULT",
                "detalle": texto(fault, "faultstring") or ET.tostring(fault, encoding="unicode")}

    resultado = next((e for e in root.iter()
                      if e.tag.split("}")[-1] == "resultado"), root)

    datos = {
        "estado": texto(resultado, "estado"),
        "origen": texto(resultado, "origen"),
        "expediente": texto(resultado, "expediente"),
        "caratula": texto(resultado, "caratula"),
        "abogado_actor": texto(resultado, "abogado_actor"),
        "abogado_demandante": texto(resultado, "abogado_demandante"),
        "movimientos": [],
    }

    for item in resultado.iter():
        if item.tag.split("}")[-1] != "item":
            continue
        mov = {}
        for hijo in item:
            mov[hijo.tag.split("}")[-1]] = (hijo.text or "").strip()
        datos["movimientos"].append(mov)

    return datos


class RespuestaSinResultado(Exception):
    """El servicio contestó, pero sin nada que se pueda leer como respuesta."""


def consultar_iue(session, url, iue, timeout=None):
    """Consulta una IUE. Si no aparece, reintenta con la sede normalizada.

    `timeout` lo pasa quien no puede esperar los 30 segundos por defecto: el
    bot, cuando la consulta la disparó una persona que está mirando la
    pantalla. Treinta segundos ahí no son paciencia, son un bot colgado.
    """
    # `Pedidos` cuenta cada POST, variantes incluidas: es lo que el PJ recibe.
    # Si falla, viaja en la excepción para que quien llamó igual lo cuente.
    ultimo, pedidos = None, 0
    for variante in variantes_iue(iue):
        pedidos += 1
        try:
            root = post_soap(session, url, SOAP_IUE.format(iue=escape(variante)),
                             ACTION_IUE, timeout=timeout)
        except Exception as e:
            e.pedidos = pedidos
            raise
        datos = parsear_iue(root)
        # Una respuesta sin estado ni movimientos no es una respuesta. Un cuerpo bien formado que no trae el resultado —una
        # página de mantenimiento en XHTML, un cuerpo vacío— salía como estado
        # desconocido, y el worker sellaba «última consulta» y ponía `fallos` en 0
        # sobre una consulta que no consultó nada. Ahora es un fallo: lo
        # cuenta el worker y no toca la marca que ve la persona. El caso «el
        # expediente no existe» SÍ trae estado, así que no pasa por acá.
        if not datos.get("estado") and not datos.get("movimientos"):
            err = RespuestaSinResultado("el servicio contestó sin estado ni movimientos")
            err.pedidos = pedidos
            raise err
        datos["iue_consultada"] = variante
        datos["pedidos"] = pedidos
        if datos.get("estado") != "NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA":
            return datos
        ultimo = datos
        time.sleep(PAUSA)
    return ultimo


def consultar_decreto(session, url, iue, nro_decreto, timeout=None):
    cuerpo = SOAP_DECRETO.format(iue=escape(iue), decreto=escape(nro_decreto))
    root = post_soap(session, url, cuerpo, ACTION_DECRETO, timeout=timeout)
    return texto(root, "texto_decreto")


def imprimir(iue, datos):
    print("=" * 78)
    print(f"IUE consultada: {iue}")
    estado = datos.get("estado", "")
    print(f"Estado: {estado or '(vacío)'}")

    if estado != "DATOS DEL EXPEDIENTE":
        if datos.get("detalle"):
            print(f"Detalle: {datos['detalle']}")
        print()
        return

    print(f"Expediente: {datos['expediente']}")
    print(f"Carátula:   {datos['caratula']}")
    print(f"Origen:     {datos['origen']}")
    movs = datos["movimientos"]
    print(f"Movimientos: {len(movs)}")
    for m in movs:
        linea = f"  {m.get('fecha',''):<12} {m.get('tipo','')}"
        if m.get("decreto"):
            linea += f"  [decreto {m['decreto']}]"
        if m.get("vencimiento"):
            linea += f"  (vto {m['vencimiento']})"
        print(linea)
        if m.get("sede"):
            print(f"               sede: {m['sede']}")
        if m.get("texto_decreto"):
            print(f"               decreto: {m['texto_decreto']}")
    print()


def main():
    ap = argparse.ArgumentParser(description="Consulta expedientes del Poder Judicial (UY).")
    ap.add_argument("iues", nargs="+", help='IUEs, formato "Sede-NroRegistro/Año", ej: 2-123/2010')
    ap.add_argument("--decreto", metavar="NRO/AÑO",
                    help="consulta el texto de UN decreto de la primera IUE y sale")
    ap.add_argument("--decretos", action="store_true",
                    help="además trae el texto de cada decreto referenciado en los movimientos")
    ap.add_argument("--json", action="store_true", help="salida JSON en vez de texto")
    args = ap.parse_args()

    session = requests.Session()

    if args.decreto:
        texto_dec = consultar_decreto(session, EP_DECRETO, args.iues[0], args.decreto)
        print(texto_dec or "(vacío — decreto inexistente o reservado)")
        return

    url_iue = EP_IUE
    url_dec = EP_DECRETO

    salida = {}
    for i, iue in enumerate(args.iues):
        if i:
            time.sleep(PAUSA)
        try:
            datos = consultar_iue(session, url_iue, iue)
        except Exception as e:
            datos = {"estado": "ERROR", "detalle": f"{type(e).__name__}: {e}"}

        if args.decretos and datos.get("estado") == "DATOS DEL EXPEDIENTE":
            vistos = {}
            for m in datos["movimientos"]:
                nro = m.get("decreto")
                if not nro:
                    continue
                if nro not in vistos:
                    time.sleep(PAUSA)
                    try:
                        vistos[nro] = consultar_decreto(session, url_dec, iue, nro)
                    except Exception as e:
                        vistos[nro] = f"[error: {type(e).__name__}: {e}]"
                m["texto_decreto"] = vistos[nro]

        salida[iue] = datos
        if not args.json:
            imprimir(iue, datos)

    if args.json:
        print(json.dumps(salida, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

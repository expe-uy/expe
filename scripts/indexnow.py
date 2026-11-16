#!/usr/bin/env python3
"""Avisa a los buscadores (IndexNow) las páginas públicas del sitio.

.venv/bin/python scripts/indexnow.py --base https://expe.com.uy

QUÉ MANDA: las direcciones del `sitemap.xml` del propio sitio —que sale de `INDEXABLES`, así que no hay una segunda
lista— junto con la clave pública de `politicas.INDEXNOW_CLAVE`. Nada de nadie: ni una IUE, ni un nombre, ni
un token; solo las direcciones de las páginas públicas.

Lo llama `despliegue/desplegar.sh` una vez, al terminar un despliegue sano, y **su falla no frena el despliegue**: el
código de salida distinto de cero solo hace que el despliegue imprima un aviso. IndexNow responde 200 o 202 cuando
acepta el envío; cualquier otra cosa es una falla.

Lo que no hace: garantizar que el buscador indexe. Avisa que hay páginas nuevas o cambiadas, nada más.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import politicas  # noqa: E402

ENDPOINT = "https://api.indexnow.org/IndexNow"
USER_AGENT = "ExpeUY/0.1 (+https://expe.com.uy; contacto@expe.com.uy)"
ACEPTADO = (200, 202)


def urls_del_sitemap(base, sesion):
    """Las direcciones del `sitemap.xml` del sitio. Falla (lanza) si no se puede leer: sin lista no se avisa."""
    r = sesion.get(f"{base}/sitemap.xml", headers={"User-Agent": USER_AGENT}, timeout=15)
    r.raise_for_status()
    urls = re.findall(r"<loc>([^<]+)</loc>", r.text)
    if not urls:
        raise ValueError("el sitemap no trae ninguna dirección")
    return urls


def cuerpo(base, urls):
    """El pedido de IndexNow: el host, la clave y dónde se sirve, y las direcciones."""
    return {"host": urlparse(base).netloc, "key": politicas.INDEXNOW_CLAVE,
            "keyLocation": f"{base}/{politicas.INDEXNOW_CLAVE}.txt", "urlList": urls}


def avisar(base, sesion):
    """(aceptado, código). Una sola vez por llamada: la reintenta quien la llame."""
    urls = urls_del_sitemap(base, sesion)
    r = sesion.post(ENDPOINT, data=json.dumps(cuerpo(base, urls)), timeout=15,
                    headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": USER_AGENT})
    return r.status_code in ACEPTADO, r.status_code


def main(argv=None, sesion=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="la dirección del sitio, sin barra final")
    args = ap.parse_args(argv)
    base = args.base.rstrip("/")
    if sesion is None:
        import requests
        sesion = requests.Session()
    try:
        ok, codigo = avisar(base, sesion)
    except Exception as e:                       # noqa: BLE001
        print(f"indexnow: no se pudo avisar ({type(e).__name__})", file=sys.stderr)
        return 1
    print(f"indexnow: {'avisado' if ok else 'rechazado'} ({codigo})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

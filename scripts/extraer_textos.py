#!/usr/bin/env python3
"""Extrae el texto de las publicaciones que ya están en el archivo.

La bajada ya lo guarda: esto es para las que se bajaron antes. Corre una vez,
no le pide nada al Poder Judicial y no toca la base.

    python3 scripts/extraer_textos.py # dice qué falta
    python3 scripts/extraer_textos.py --aplicar # lo escribe

Imprime cantidades y tiempos, nunca una línea de una publicación.
"""
import argparse
import sys
import time
from datetime import date
from pathlib import Path

import archivo_edictos as archivo


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--carpeta", default=None)
    args = ap.parse_args(argv)
    carpeta = Path(args.carpeta or archivo.directorio())
    pdfs = sorted(carpeta.glob("*.pdf"))
    faltan = [p for p in pdfs
              if not archivo.ruta_texto(carpeta, date.fromisoformat(p.stem)).exists()]
    print(f"{len(pdfs)} publicaciones | con texto {len(pdfs) - len(faltan)} | faltan {len(faltan)}")
    if not args.aplicar or not faltan:
        if faltan:
            print("para escribirlos: --aplicar")
        return 0
    a, hechos, fallados = time.time(), 0, 0
    for p in faltan:
        fecha = date.fromisoformat(p.stem)
        if archivo.guardar_texto(carpeta, fecha, p.read_bytes()):
            hechos += 1
        else:
            fallados += 1
    print(f"escritos {hechos} | no se pudo con {fallados} | {time.time() - a:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

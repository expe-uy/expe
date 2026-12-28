#!/usr/bin/env python3
"""Que los derivados del archivo de edictos se lean, no solo que estén: un precomputado ilegible da «no encontramos tu nombre». Lee
todas las publicaciones e imprime solo cantidades, y de una falla la fecha y la clase del error.
  EDICTOS_ARCHIVO=/var/lib/expe/edictos python3 scripts/verificar_derivados.py
"""

import os
import pathlib
import sys
import time

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import archivo_edictos as archivo  # noqa: E402
import edictos  # noqa: E402


def revisar(carpeta):
    """(cuántas se leyeron, cuántas entradas, [(fecha, qué pasó)])."""
    carpeta = pathlib.Path(carpeta)
    leidas, entradas, rotas = 0, 0, []
    for pre in sorted(carpeta.glob("*.pre")):
        try:
            with archivo.lineas_de(pre) as lineas:
                n = sum(1 for _ in edictos.leer_precomputado(lineas))
        except Exception as e:
            # Solo la clase y el mensaje del formato: un error de parseo trae
            # cuántos campos tenía la línea, no la línea.
            rotas.append((pre.stem, f"{type(e).__name__}: {e}"[:120]))
            continue
        # Una publicación sin ninguna entrada también es una rotura: el archivo
        # está, se parsea, y no tiene nada adentro. Es la forma (leer y
        # no encontrar) que del lado de la persona se ve igual que no haber. Y
        # no cuenta como leída: si contara, el número que el despliegue imprime
        # diría que se leyeron todas y abajo diría que una está rota.
        if n == 0:
            rotas.append((pre.stem, "se leyó y no tiene ninguna entrada"))
            continue
        leidas += 1
        entradas += n
    return leidas, entradas, rotas


def main():
    carpeta = pathlib.Path(os.environ.get("EDICTOS_ARCHIVO", "local/edictos"))
    if not carpeta.exists():
        print(f"no existe {carpeta}: no hay archivo que revisar")
        return 0
    t0 = time.perf_counter()
    leidas, entradas, rotas = revisar(carpeta)
    print(f"derivados legibles: {leidas} publicaciones, {entradas} entradas, "
          f"{time.perf_counter() - t0:.1f} s")
    if rotas:
        print(f"NO: {len(rotas)} publicación(es) con su derivado ilegible. "
              f"La búsqueda se corta a propósito antes que entregar un resultado "
              f"parcial como «no encontramos».", file=sys.stderr)
        for fecha, que in rotas[:10]:
            print(f"   {fecha}: {que}", file=sys.stderr)
        if len(rotas) > 10:
            print(f"   … y {len(rotas) - 10} más", file=sys.stderr)
        print("   Se regeneran con: scripts/precomputar_edictos.py --forzar",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

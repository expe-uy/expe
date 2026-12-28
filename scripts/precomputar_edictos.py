#!/usr/bin/env python3
"""La corrida única que genera el `.pre` y el `.iue` de las publicaciones ya en disco, para que el lector no necesite un camino de
respaldo. Lee el `.txt` y no el PDF. Idempotente (`--forzar` regenera todo) y al final verifica que no falte ninguno.
  EDICTOS_ARCHIVO=/var/lib/expe/edictos python3 scripts/precomputar_edictos.py
"""

import argparse
import os
import pathlib
import shutil
import sys
import time
from datetime import date, datetime

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import archivo_edictos  # noqa: E402
import edictos  # noqa: E402


# Los dos derivados que se generan del texto: el precomputado y el índice por
# IUE. Van juntos y no en dos scripts porque salen de la misma lectura:
# dos corridas leerían el mismo `.txt` dos veces, y una podría quedar corrida
# de la otra, que es justo lo que el índice no puede.
DERIVADOS = ("pre", "iue")


def respaldar(carpeta, stems, ahora):
    """Copia con fecha, fuera de la carpeta del archivo, de los derivados que se van a pisar. Devuelve (dónde, cuántos, bytes). Si
    no se puede guardar, lanza y no se pisa nada; por eso el `mkdir` va sin `exist_ok`.
    """
    destino = carpeta.parent / f"{carpeta.name}-antes-{ahora:%Y-%m-%dT%H-%M-%S}"
    destino.mkdir(parents=True)
    archivos = pesan = 0
    for stem in stems:
        for ext in (".pre", ".iue"):
            origen = carpeta / f"{stem}{ext}"
            if origen.exists():
                shutil.copy2(origen, destino / origen.name)
                archivos += 1
                pesan += origen.stat().st_size
    return destino, archivos, pesan


def faltan(carpeta):
    """Las fechas que tienen texto y les falta alguno de sus derivados."""
    return sorted(p.stem for p in carpeta.glob("*.txt")
                  if not all((carpeta / f"{p.stem}.{e}").exists() for e in DERIVADOS))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    # `--Forzar` existe y no es comodidad. Los derivados
    # los escriben DOS caminos (la bajada diaria, de las páginas en memoria, y
    # esta corrida, que lee el `.txt`) y hasta el arreglo producían **formatos
    # distintos para la misma publicación**: medido, 124 de 248 `.pre` con `\r`
    # crudo y 124 sin. Con el escritor normalizando los dos coinciden, y
    # regenerar es lo que pone a las 248 en un solo formato: medido, 20 en 3 s,
    # o sea unos 40 s el archivo entero.
    ap.add_argument("--forzar", action="store_true",
                    help="regenerar también las que ya tienen sus derivados")
    args = ap.parse_args(argv)
    carpeta = pathlib.Path(os.environ.get("EDICTOS_ARCHIVO", "local/edictos"))
    if not carpeta.exists():
        print(f"no existe {carpeta}: no hay nada que precomputar")
        return 0
    pendientes = (sorted(p.stem for p in carpeta.glob("*.txt")) if args.forzar
                  else faltan(carpeta))
    print(f"publicaciones con texto: {len(list(carpeta.glob('*.txt')))}"
          f" | {'a regenerar' if args.forzar else 'sin precomputado'}:"
          f" {len(pendientes)}")
    # Lo que se va a pisar se guarda antes. Va acá y no
    # adentro del bucle: una copia por archivo dejaría medio respaldo
    # si la corrida se corta en la mitad.
    if pendientes:
        donde, cuantos, pesan = respaldar(carpeta, pendientes, datetime.now())
        print(f"respaldo de lo que se va a pisar: {cuantos} archivos,"
              f" {pesan / 1e6:.1f} MB en {donde}")
        print("SE BORRA A MANO cuando lo nuevo esté verificado")
    t0 = time.perf_counter()
    for stem in pendientes:
        texto = (carpeta / f"{stem}.txt").read_text(encoding="utf-8", errors="ignore")
        # Por el único escritor que hay. Esto escribía los
        # dos archivos por su cuenta, y eso es lo que dejó el archivo de
        # producción en dos formatos: acá la lectura en modo texto ya había
        # traducido los `\r` y en la bajada diaria no. Con una sola función,
        # las dos puntas no pueden divergir.
        archivo_edictos.escribir_derivados(carpeta, date.fromisoformat(stem),
                                           edictos.paginas_de_texto(texto))
    if pendientes:
        print(f"generados {len(pendientes)} en {time.perf_counter() - t0:.0f} s")

    # La verificación, que es la mitad que importa: sin esto la corrida podría
    # saltear una en silencio y el lector reventaría después, lejos de acá.
    quedan = faltan(carpeta)
    if quedan:
        print(f"NO: quedaron {len(quedan)} publicaciones sin sus derivados: "
              f"{', '.join(quedan[:5])}{' ...' if len(quedan) > 5 else ''}",
              file=sys.stderr)
        return 1
    print(f"listo: las {len(list(carpeta.glob('*.pre')))} publicaciones tienen"
          f" su precomputado y su índice por IUE")
    # Regenerar el `.pre` invalida las líneas guardadas de los avisos.
    # Lo dice acá porque es donde está quien acaba de regenerarlo, y porque del
    # otro lado NADA FALLA: la página descarta la línea por la huella y lee por
    # página, más lento, y lo único que lo delata es un contador del resumen
    #. Es el mismo motivo por el que la huella existe.
    if pendientes:
        print("\nLAS LÍNEAS GUARDADAS DE LOS AVISOS QUEDARON VIEJAS (B307):")
        print("  corré  python3 scripts/rellenar_lineas_edictos.py --aplicar --forzar")
        print("  Si no, la página las descarta por la huella y lee por página:")
        print("  nada falla, y lo cuenta «líneas guardadas que ya no eran su")
        print("  entrada» en el resumen diario.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

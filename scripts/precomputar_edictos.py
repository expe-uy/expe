#!/usr/bin/env python3
"""
La corrida única que le da sus derivados —el `.pre` y el `.iue`— a las
publicaciones que ya están en disco.

Por qué una corrida única y no generarlo al vuelo: **generarlo al vuelo habría
sido un lector con dos caminos, uno de ellos lento y mudo** —volver a los 73
segundos sin que nada lo diga—, que es 14.7 con otra cara: la garantía que,
cuando se rompe, se ve igual que cuando funciona.

Con esto, **toda publicación en disco tiene sus cuatro archivos siempre**, que es
la regla que la rotación ya sostiene hacia adelante, y el lector puede no tener
camino de respaldo: un `.pre` que falta es un error ruidoso.

Se paga una vez, y son segundos para el archivo entero.

Lee el `.txt` y no el PDF: el texto guardado trae las páginas separadas y las
marcas de tipo, así que las páginas de cada entrada salen de ahí sin
volver a abrir un PDF de 2 mb.

Es idempotente: saltea las que ya lo tienen, así que volver a correrla no hace
nada. Con `--forzar` las regenera todas, que es lo que pone el archivo entero en
un solo formato. Y al terminar verifica que la cuenta de `.pre` iguale la de publicaciones;
si no, sale con error y dice cuáles faltan.

Uso: EDICTOS_ARCHIVO=/var/lib/expe/edictos python3 scripts/precomputar_edictos.py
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
    """Los derivados que se van a pisar, a una copia con fecha y FUERA de la
    carpeta que lee el sistema. Devuelve (dónde, cuántos, bytes).

    Salió de un caso: la regeneración pisó los 248 `.pre` de
    producción sin guardar nada, y la pregunta «qué tenían esas 25 entradas»
    dejó de poder contestarse. **Costó 40 segundos regenerar y habría costado lo
    mismo guardar.**

    Afuera y no en una subcarpeta: adentro la copia es un archivo más para todo
    lo que recorre el archivo de publicaciones —la rotación la podría borrar, y
    el tamaño del archivo dejaría de ser el del archivo—.

    Si no se puede guardar, revienta y no se pisa nada, que es la parte de la
    regla que de verdad protege: una operación que no puede conservar el estado
    anterior no es una regeneración, es un reemplazo a ciegas. Por eso el
    `mkdir` va SIN `exist_ok`: una carpeta que ya está es otra corrida del mismo
    segundo, y pisarla sería pisar el respaldo.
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
    # los escriben DOS caminos —la bajada diaria, de las páginas en memoria, y
    # esta corrida, que lee el `.txt`— y hasta el arreglo producían **formatos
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

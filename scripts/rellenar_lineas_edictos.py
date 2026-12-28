#!/usr/bin/env python3
"""Pone línea y huella a los avisos de edictos anteriores a la migración 024, leyendo el archivo, sin pedir nada al Poder Judicial.
Solo avisos por IUE (por nombre no se guarda la línea, R8). Idempotente; `--forzar` después de regenerar el precomputado. Si una
publicación ya rotó, el aviso queda sin líneas (las dos columnas o ninguna).
  EDICTOS_ARCHIVO=/var/lib/expe/edictos python3 scripts/rellenar_lineas_edictos.py [--aplicar]
"""

import argparse
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import os  # noqa: E402

import psycopg  # noqa: E402

import archivo_edictos  # noqa: E402
# Las dos piezas salen de la tanda: cómo se arma una
# coincidencia y cómo se escriben las columnas del aviso tienen que ser UNA
# sola definición. Con una copia acá, el relleno escribiría filas con otra
# forma que las que escribe la tanda, y nadie lo vería.
import tanda_edictos  # noqa: E402


def avisos_por_iue_sql():
    """Los avisos del camino por IUE, con la IUE de su expediente y lo que ya
    tienen guardado. De la más nueva a la más vieja."""
    return ("select a.id, e.iue, a.publicaciones, a.fechas, a.lineas"
            " from edictos_avisos a join suscripciones s on s.id = a.suscripcion_id"
            " join expedientes e on e.id = s.expediente_id"
            " where a.suscripcion_id is not null and a.publicaciones <> '{}'"
            " order by a.id desc")


def lineas_del_aviso(carpeta, iue, publicaciones, fechas):
    """(números, fechas, páginas desde, páginas hasta, líneas, huellas) del
    aviso, una posición por coincidencia, o None si alguna publicación no se
    puede leer.

    None y no media fila: el `check` de la 024 no admite una sola columna, y una
    posición sin línea obliga a adivinar a cuál corresponde.
    """
    coincidencias, dias = [], {}
    for numero, fecha in sorted(set(zip(publicaciones, fechas)), key=lambda p: p[1]):
        cruce = tanda_edictos.cruzar_iues_del_archivo(carpeta, fecha, [iue])
        if cruce is None:
            return None
        halladas = cruce.get(iue) or []
        if not halladas:
            # La publicación está y la IUE no aparece: el aviso dice que
            # coincidió, así que el archivo cambió. No se inventa nada.
            return None
        dias[fecha] = {"numero": numero}
        coincidencias += [tanda_edictos._coincidencia(fecha, e) for e in halladas]
    if not coincidencias:
        return None
    return tanda_edictos._columnas(coincidencias, dias)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--aplicar", action="store_true", help="escribe; sin esto solo informa")
    p.add_argument("--forzar", action="store_true",
                   help="también los que ya tienen línea (después de regenerar el .pre)")
    args = p.parse_args()

    carpeta = archivo_edictos.directorio()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        filas = conn.execute(avisos_por_iue_sql()).fetchall()
        rellenados = saltados = sin_archivo = 0
        for aviso_id, iue, publicaciones, fechas, lineas in filas:
            if lineas and not args.forzar:
                saltados += 1
                continue
            columnas = lineas_del_aviso(carpeta, iue, publicaciones, fechas)
            if columnas is None:
                sin_archivo += 1
                continue
            nums, fechas_, desde, hasta, lin, huellas = columnas
            if args.aplicar:
                conn.execute(
                    "update edictos_avisos set publicaciones = %s, fechas = %s,"
                    " paginas_desde = %s, paginas_hasta = %s, lineas = %s, huellas = %s"
                    " where id = %s",
                    (nums, fechas_, desde, hasta, lin, huellas, aviso_id))
            rellenados += 1
        print(f"avisos por IUE: {len(filas)}")
        print(f"  rellenados: {rellenados}{'' if args.aplicar else ' (sin aplicar)'}")
        print(f"  ya tenían línea: {saltados}")
        print(f"  sin archivo para rellenar: {sin_archivo}")
        if not args.aplicar:
            print("\nNada se escribió. Con --aplicar.")


if __name__ == "__main__":
    main()

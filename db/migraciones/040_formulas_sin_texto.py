#!/usr/bin/env python3
"""
Deja en nulo el `texto` de `lenguaje_formulas` (B1012, decisión de Fede del 01/12/2026, opción b).

Hasta B1012 el código guardaba la oración de una fórmula de movimientos al llegar a 5 expedientes distintos. Un nombre que fuera palabra del vocabulario y no
estuviera en `excluidas.txt` podía pasar. Desde B1012 el código no escribe `texto` nunca; esta migración borra lo que había. La columna ya admite nulo (no hace falta
aflojarla), y se queda para que el código anterior, si se vuelve atrás, no falle.

NO GUARDA LO QUE BORRA, y es la decisión (como la 036): copiarlo a otra tabla o a un archivo lo conservaría. El respaldo de cada despliegue, que `desplegar.sh` hace antes
de tocar el código, lo tiene hasta su vencimiento de 15 días. Por eso no tiene `REVERTIR`.

Es idempotente: la segunda vez no encuentra nada. Su salida dice CUÁNTAS filas cambió y nunca imprime un texto.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/040_formulas_sin_texto.py
"""

import os
import sys

DATOS_IDEMPOTENTE = True
SIN_VERIFICACION = ("es una migración de datos: pone en nulo el contenido de una columna que ya existe y no deja "
                    "ninguna columna, tabla ni `check` que se pueda consultar")


def aplicar(conn):
    """Pone `texto` en nulo y devuelve CUÁNTAS filas cambió (nunca un texto)."""
    return conn.execute("update lenguaje_formulas set texto = null where texto is not null").rowcount


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            cambiadas = aplicar(conn)
    print(f"listo: {cambiadas} fila(s) de lenguaje_formulas con el texto borrado")
    return 0


if __name__ == "__main__":
    sys.exit(main())

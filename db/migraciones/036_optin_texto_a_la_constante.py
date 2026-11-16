#!/usr/bin/env python3
"""
Reemplaza por la constante el `optin_texto` de Telegram que es lo que la persona escribió (B607 punto 1, 31/10/2026; decisión del chat de decisiones, bandeja de las 21:30).

Hasta B607 el primer mensaje que escribía una cuenta nueva del bot se guardaba en `destinos.optin_texto`: una cédula, un nombre, lo que fuera. El conteo de
producción del 31/10 (OPERADOR-B607) dio UNA fila así. Esta migración la pone en `textos.OPTIN_TELEGRAM_PRIMER_MENSAJE`, que es lo que el código nuevo guarda.

NO GUARDA LO QUE REEMPLAZA, y es la decisión: el texto viejo es justo el dato que B607 deja de tener, y copiarlo a otra tabla o a un archivo lo conserva. (Las
copias previas de `desplegar.sh` y las instantáneas de Lightsail lo tienen hasta que venzan; esta migración no suma ninguna copia propia, y el respaldo de cada despliegue —que `desplegar.sh` hace
antes de tocar el código— lo conserva hasta su vencimiento de 15 días (`podar_respaldos.sh`). Es la regla «lo que se reemplaza se guarda antes» de la sección 16, con esta
excepción por privacidad, escrita y decidida.) Por eso tampoco tiene `REVERTIR`.

Solo toca `tipo = 'telegram'` con `optin_texto` NO nulo y distinto de los valores que el código acepta; los nulos no guardan ningún dato. Es idempotente: la
segunda vez no encuentra nada. Su salida dice CUÁNTAS filas cambió y nunca imprime un texto.

Uso:
    DATABASE_URL=postgresql:///expe python3 db/migraciones/036_optin_texto_a_la_constante.py
"""

import os
import sys

# Los valores que el código acepta (`/start` con cada origen de `politicas.ORIGENES_START`, `otro`, y la constante del primer mensaje). Una migración no importa
# el código de la aplicación; `tests/test_b607_operador.py` cruza esta lista con las constantes reales (14.4).
ACEPTADOS = ("/start", "/start edictos", "/start expediente", "/start portada", "/start otro", "primer mensaje al bot")
CONSTANTE = "primer mensaje al bot"

# B612: la 036 se puede correr las veces que haga falta (la segunda no encuentra nada); `desplegar.sh --migrar` solo aplica una migración de datos
# que lo declara.
DATOS_IDEMPOTENTE = True
SIN_VERIFICACION = ("es una migración de datos: reemplaza el contenido de una columna que ya existe y no deja "
                    "ninguna columna, tabla ni `check` que se pueda consultar")


def aplicar(conn):
    """Reemplaza y devuelve CUÁNTAS filas cambió (nunca un texto)."""
    return conn.execute(
        "update destinos set optin_texto = %s "
        "where tipo = 'telegram' and optin_texto is not null and optin_texto <> all(%s)",
        (CONSTANTE, list(ACEPTADOS))).rowcount


def main():
    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    with psycopg.connect(dsn) as conn:
        with conn.transaction():
            cambiadas = aplicar(conn)
    print(f"listo: {cambiadas} fila(s) de destinos.optin_texto reemplazadas por la constante")
    return 0


if __name__ == "__main__":
    sys.exit(main())

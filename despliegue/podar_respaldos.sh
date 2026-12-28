#!/bin/sh
# Borra las copias de la base de más de N días: `sh despliegue/podar_respaldos.sh DIRECTORIO [DIAS]` (15 por defecto). Lo corren
# `expe-podar.timer` y `desplegar.sh`.
# Garantías: nunca borra la más nueva (por fecha); antes de borrar lee la más nueva y, si no tiene `MIN_TABLAS` (16) `CREATE
# TABLE`, no borra ninguna; solo toca `*.sql` y `*.dump` de ese directorio. Imprime conteos y nombres, nunca contenido (R6).
set -eu
DIR=${1:?falta el directorio}
# SIN BARRAS FINALES: `ls` y `find` escriben distinto la ruta de un mismo archivo si el
# directorio termina en `/`. En Linux `find` y `ls` no coinciden y en macOS sí, así que la guarda
# de la más nueva compara además los nombres de archivo.
while [ "${DIR%/}" != "$DIR" ] && [ "$DIR" != "/" ]; do DIR=${DIR%/}; done
DIAS=${2:-15}
MIN_TABLAS=${MIN_TABLAS_RESPALDO:-16}

[ -d "$DIR" ] || { echo "podar: no existe $DIR, nada que podar"; exit 0; }
# LA MÁS NUEVA ES LA DE FECHA MÁS NUEVA, NO LA DE NOMBRE MÁS GRANDE. Con nombres de dos familias
# (`expe-20261023-134512.sql` del despliegue y `expe-antes-…-20260921-134449.sql` de una copia hecha a mano)
# ordenar por nombre da por más nueva la de septiembre (`a` > `2`) y deja sin proteger la verdadera.
nuevo=$(ls -1t "$DIR"/expe-*.sql 2>/dev/null | head -n 1 || true)
if [ -z "$nuevo" ]; then
    echo "podar: no hay copias en $DIR"; exit 0
fi
tablas=$(grep -c '^CREATE TABLE' "$nuevo" || true)
if [ "${tablas:-0}" -lt "$MIN_TABLAS" ]; then
    echo "NO: la copia más nueva ($nuevo) no se lee bien (${tablas:-0} CREATE TABLE, se esperan $MIN_TABLAS o más). No borré ninguna." >&2
    exit 1
fi
# Lo que NO se poda, se nombra aparte y no se toca: un archivo vacío (un respaldo que no sirve y que
# nadie debería tomar por bueno) o de otro dueño (un `rm` como este usuario fallaría, y con `set -e` cortaría la poda).
# Solo se lista; moverlo es un paso a mano del documento del despliegue.
# «de otro dueño» es otro que el DUEÑO DEL DIRECTORIO, no otro que quien corre el script. Las copias las
# escribe `postgres` (`sudo -u postgres pg_dump`) y `desplegar.sh` corre como root: con `id -un` todas quedarían «aparte»
# y la regla de los 15 días dejaría de cumplirse sin que nada fallara. `ls -ld` y no `stat -c`: macOS y Linux no coinciden.
# PODA_DUENO existe para probarlo sin ser root.
DUENO=${PODA_DUENO:-$(ls -ld "$DIR" | awk '{print $3}')}
for f in $(find "$DIR" -maxdepth 1 -type f \( -name '*.sql' -o -name '*.dump' \) \( -size 0 -o ! -user "$DUENO" \) | sort); do
    echo "podar: aparte, sin tocar: $(basename "$f") (vacío o de otro dueño)"
done
borradas=0
for f in $(find "$DIR" -maxdepth 1 -type f \( -name '*.sql' -o -name '*.dump' \) -size +0 -user "$DUENO" -mtime +"$DIAS" | sort); do
    [ "$(basename "$f")" = "$(basename "$nuevo")" ] && continue
    rm -f -- "$f"
    borradas=$((borradas + 1))
done
echo "podar: $borradas copia(s) de más de $DIAS días borradas; queda(n) $(find "$DIR" -maxdepth 1 -type f \( -name '*.sql' -o -name '*.dump' \) | wc -l | tr -d ' ') (la más nueva: $(basename "$nuevo"))"

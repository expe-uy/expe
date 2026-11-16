#!/bin/sh
# Borra las copias de la base de más de N días.
#
# sh despliegue/podar_respaldos.sh DIRECTORIO [DIAS] (DIAS por defecto: 15)
#
# LAS COPIAS SON LOS `expe-<sello>.sql` QUE DEJA CADA DESPLIEGUE antes de tocar
# nada. Lo corre `desplegar.sh` al terminar un despliegue sano.
#
# TRES GARANTÍAS, que son lo que hace seguro un script que borra:
# 1. NUNCA BORRA LA MÁS NUEVA (por FECHA del archivo, no por nombre), así que nunca borra la única que hay.
# 2. ANTES DE BORRAR NADA LEE LA MÁS NUEVA: si no tiene `MIN_TABLAS` (16) o más
# `CREATE TABLE`, no borra ninguna. Un respaldo que no se lee no es un respaldo
# (el mismo criterio de `desplegar.sh`), y no se tira lo viejo detrás de una
# copia nueva que no sirve. Es una LECTURA, no una restauración de prueba: la
# restauración real contra una base vacía se prueba aparte.
# 3. SOLO TOCA `expe-*.sql` DE ESE DIRECTORIO: nada de `find` sobre rutas ajenas.
#
# Imprime solo conteos y nombres de archivo, nunca contenido (R6).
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
# —`expe-20261023-134512.sql` del despliegue y `expe-antes-…-20260921-134449.sql` de una copia hecha a mano—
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
for f in $(find "$DIR" -maxdepth 1 -type f -name 'expe-*.sql' \( -size 0 -o ! -user "$DUENO" \) | sort); do
    echo "podar: aparte, sin tocar: $(basename "$f") (vacío o de otro dueño)"
done
borradas=0
for f in $(find "$DIR" -maxdepth 1 -type f -name 'expe-*.sql' -size +0 -user "$DUENO" -mtime +"$DIAS" | sort); do
    [ "$(basename "$f")" = "$(basename "$nuevo")" ] && continue
    rm -f -- "$f"
    borradas=$((borradas + 1))
done
echo "podar: $borradas copia(s) de más de $DIAS días borradas; queda(n) $(ls -1 "$DIR"/expe-*.sql | wc -l | tr -d ' ') (la más nueva: $(basename "$nuevo"))"

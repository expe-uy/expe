#!/bin/sh
# Copia diaria de la base de producción FUERA de la máquina.
#
# sh scripts/volcado_diario.sh
#
# Corre en el servidor, como `expe`, desde la unit `expe-dump` (timer diario). Hace `pg_dump -Fc` de la base, lo sube cifrado con
# `rclone` (remoto `crypt`, el mismo tipo que usa el respaldo de la máquina de trabajo) y borra del remoto lo que tiene más de 15 días (D1 del
# borrador de privacidad). Sale distinto de 0 si el volcado, la subida, la verificación del tamaño o el borrado fallan: la unit
# lleva `OnFailure=expe-caido@%n.service`, y el éxito lo pega `latido` al chequeo `expe-dump` de Healthchecks.io.
#
# LA CREDENCIAL DEL REMOTO NO ESTÁ EN EL REPO: vive en `RCLONE_CONFIG` (por defecto `/etc/expe/rclone.conf`, de `expe`, modo 600),
# puesta a mano. LA BASE ES LA DE `DATABASE_URL` (de `/etc/expe/env`); este script no la imprime.
# QUÉ SE ESCRIBE EN EL LOG: solo el nombre del archivo (`expe-AAAAMMDD-HHMMSS.dump`, una fecha), tamaños y conteos. Nunca el
# contenido ni la cadena de conexión (R6).
#
# Variables, para los tests: VOLCADO_REMOTO (expe-cifrado:), VOLCADO_CARPETA (volcados-servidor), VOLCADO_DIAS (15),
# VOLCADO_AHORA (AAAAMMDD-HHMMSS, para fijar la hora), VOLCADO_TMP (carpeta de trabajo), VOLCADO_PG_DUMP (pg_dump),
# VOLCADO_RCLONE_MIN (la versión mínima de rclone, 1.75).
#
# DOS COSAS QUE LA PRIMERA PRUEBA REAL MOSTRÓ.
# 1. Con la `rclone` de `apt` (1.60.1) el servidor listaba pero ESCRIBÍA con `403 Forbidden`, y el journal decía solo «la subida falló»: sin el código
# ni la clase del error no había forma de saber si era la credencial, el reloj o la versión. Ahora se escribe la CAUSA, y solo eso.
# 2. La versión que anduvo es la 1.75 (la del `.deb` oficial). Una menor sale con 2 y un mensaje claro ANTES de tocar la base o el remoto.
# LA CAUSA NO LLEVA NOMBRES: del último renglón de `rclone.err` salen el código HTTP y UNA clase de una lista cerrada (`causa`). Un nombre de archivo, una
# ruta o una clave del mensaje original no pasan, porque lo que no está en la lista no se copia (R6).
causa() {
    ultima=$(grep -v '^[[:space:]]*$' "$1" 2>/dev/null | tail -n 1)
    codigo=$(printf '%s' "$ultima" | grep -oiE '(status ?code|http)[: ]*[0-9]{3}' | grep -oE '[0-9]{3}' | head -n 1)
    clase=$(printf '%s' "$ultima" | grep -oE 'AccessDenied|Forbidden|SignatureDoesNotMatch|InvalidAccessKeyId|NoSuchBucket|NoSuchKey|RequestTimeTooSkewed|Unauthorized|SlowDown|ServiceUnavailable|InternalError|connection refused|no such host|certificate|is it obscured|[Tt]imeout' | head -n 1)
    echo "volcado: causa: código ${codigo:-?}, clase ${clase:-desconocida}"
}

main() {
REMOTO=${VOLCADO_REMOTO:-expe-cifrado:}
CARPETA=${VOLCADO_CARPETA:-volcados-servidor}
DIAS=${VOLCADO_DIAS:-15}
PG_DUMP=${VOLCADO_PG_DUMP:-pg_dump}
RCLONE_CONFIG=${RCLONE_CONFIG:-/etc/expe/rclone.conf}
export RCLONE_CONFIG
AHORA=${VOLCADO_AHORA:-$(date +%Y%m%d-%H%M%S)}
[ -n "$DATABASE_URL" ] || { echo "volcado: falta DATABASE_URL (EnvironmentFile=/etc/expe/env)"; return 2; }
command -v rclone >/dev/null 2>&1 || { echo "volcado: rclone no está instalado"; return 2; }
RCLONE_MIN=${VOLCADO_RCLONE_MIN:-1.75}
RCLONE_VERSION=$(rclone version 2>/dev/null | head -n 1 | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -n 1)
python3 - "$RCLONE_VERSION" "$RCLONE_MIN" <<'PY' || { echo "volcado: rclone ${RCLONE_VERSION:-sin versión legible} no sirve: hace falta la $RCLONE_MIN o una más nueva (la de apt, 1.60, lista pero da 403 al escribir). Instalá la del .deb oficial"; return 2; }
import sys
def v(x):
    return tuple(int(p) for p in x.split(".")) if x else None
actual, minima = v(sys.argv[1]), v(sys.argv[2])
sys.exit(0 if actual and actual[:len(minima)] >= minima else 1)
PY
[ -r "$RCLONE_CONFIG" ] || { echo "volcado: no se puede leer la configuración de rclone"; return 2; }

TMP=$(mktemp -d "${VOLCADO_TMP:-${TMPDIR:-/var/tmp}}/volcado.XXXXXX") || { echo "volcado: no pude crear la carpeta de trabajo"; return 1; }
trap 'rm -rf "$TMP"' EXIT INT TERM
NOMBRE="expe-$AHORA.dump"
ARCHIVO="$TMP/$NOMBRE"

"$PG_DUMP" -Fc --no-owner --dbname "$DATABASE_URL" -f "$ARCHIVO" 2>"$TMP/pg_dump.err" || {
    echo "volcado: pg_dump falló (código $?)"; return 1; }
[ -s "$ARCHIVO" ] || { echo "volcado: pg_dump no produjo un archivo"; return 1; }
LOCAL=$(wc -c < "$ARCHIVO" | tr -d ' ')

rclone copyto "$ARCHIVO" "$REMOTO$CARPETA/$NOMBRE" >/dev/null 2>"$TMP/rclone.err" || {
    echo "volcado: la subida falló"; causa "$TMP/rclone.err"; return 1; }
# Subir sin leer lo subido es la forma de no enterarse: se compara el tamaño del remoto con el local.
REMOTO_TAM=$(rclone size --json "$REMOTO$CARPETA/$NOMBRE" 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["bytes"])' 2>/dev/null)
[ "$REMOTO_TAM" = "$LOCAL" ] || {
    # Con crypt el tamaño que informa rclone es el descifrado; si difiere, no se da por subido
    echo "volcado: el tamaño subido ($REMOTO_TAM) no coincide con el local ($LOCAL)"; return 1; }
echo "volcado: subido $NOMBRE ($LOCAL bytes)"

# Retención: se borra lo de más de DIAS días POR EL NOMBRE (la fecha que lleva), no por la fecha de modificación del remoto.
CORTE=$(python3 - "$AHORA" "$DIAS" <<'PY'
import datetime, sys
ahora = datetime.datetime.strptime(sys.argv[1], "%Y%m%d-%H%M%S")
print((ahora - datetime.timedelta(days=int(sys.argv[2]))).strftime("%Y%m%d-%H%M%S"))
PY
) || { echo "volcado: no pude calcular la fecha de corte"; return 1; }
LISTA=$(rclone lsf "$REMOTO$CARPETA/" 2>/dev/null) || { echo "volcado: no pude listar el remoto para la retención"; return 1; }
borrados=0; fallos=0
for f in $LISTA; do
    case "$f" in
        expe-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9].dump) ;;
        *) continue ;;   # solo se borra lo que este script nombró así: nada más
    esac
    marca=${f#expe-}; marca=${marca%.dump}
    if [ "$marca" \< "$CORTE" ]; then
        if rclone deletefile "$REMOTO$CARPETA/$f" >/dev/null 2>&1; then borrados=$((borrados + 1)); else fallos=$((fallos + 1)); fi
    fi
done
echo "volcado: retención de $DIAS días, borrados $borrados, fallos $fallos"
[ "$fallos" -eq 0 ] || return 1
return 0
}
main "$@"; exit $?

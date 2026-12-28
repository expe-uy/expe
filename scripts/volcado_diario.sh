#!/bin/sh
# Copia diaria de la base fuera de la máquina: `sh scripts/volcado_diario.sh`, como `expe` desde la unit `expe-dump`. Hace
# `pg_dump -Fc`, lo sube cifrado con `rclone` (remoto `crypt`), borra lo de más de 15 días y sale distinto de 0 si algo falla.
# La credencial vive en `RCLONE_CONFIG` (`/etc/expe/rclone.conf`, 600) y la base en `DATABASE_URL`; nada de eso se imprime. El
# log lleva nombres de archivo, tamaños y, de un error, el código HTTP y una clase de lista cerrada (R6). Necesita rclone 1.75 o
# mayor (la de apt da 403).
# Variables para tests: VOLCADO_REMOTO, VOLCADO_CARPETA, VOLCADO_DIAS, VOLCADO_AHORA, VOLCADO_TMP, VOLCADO_PG_DUMP,
# VOLCADO_RCLONE_MIN.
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

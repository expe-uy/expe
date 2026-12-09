#!/bin/sh
# Vuelve el código al commit que desplegar.sh anotó como anterior.
#
# sudo sh /opt/expe/despliegue/volver.sh
#
# SOLO EL CÓDIGO. Si entre los dos commits hay migraciones, frena: volver el
# código con la base adelante es lo que despliegue/MIGRACIONES.md dice
# cuándo se puede y cuándo no (la 001 no se puede volver nunca, la 007 pide
# deshacer el check). Esa decisión es de una persona, no de este script.
#
# Deja anotado a dónde volver para deshacer la vuelta: desplegar.sh lo hace
# solo, porque el commit de adelante sigue en origin/main.
set -eu
REPO=/opt/expe
# SE COPIA Y SIGUE DESDE LA COPIA: este archivo vive en el mismo repo que
# cambia, y `sh` lo lee de a partes. Sin la copia, el merge o el reset le
# cambian el script por debajo y se ejecuta media versión de cada uno.
#
# LA COPIA NO VA A /tmp: sería una falla de seguridad. Esto corre como ROOT: con la copia en `/tmp` —que
# cualquiera puede escribir— entre el `cp` y el `exec` hay una ventana para
# cambiarle el contenido, y un nombre fijo se puede dejar preparado de
# antemano. O sea escalada a root para cualquier usuario local, incluido
# `expe`, que es la cuenta que tendría quien entre por la web.
#
# `/run` es de root y nada más (755 root:root) y es un tmpfs, así que la copia
# no se acumula entre arranques. `mktemp` da un nombre que no se puede
# adivinar y falla si no puede crearlo, que con `set -e` corta acá.
#
# `EXPE_COPIA_DIR` existe SOLO para los tests: en macOS no hay `/run`.
case "$0" in
    "$REPO"/*)
        COPIA=$(mktemp "${EXPE_COPIA_DIR:-/run}/expe-volver.XXXXXX")
        cp "$0" "$COPIA"
        EXPE_COPIA_PROPIA=$COPIA
        export EXPE_COPIA_PROPIA
        exec sh "$COPIA" "$@" ;;
esac
# LA COPIA SE BORRA AL SALIR: `/run` es un tmpfs que solo se limpia al reiniciar y, sin el `trap`, cada
# volver.sh dejaría la suya ahí. El `trap` va en el proceso que
# corre LA COPIA y no en el que la hizo (el `exec` reemplaza al primero), así que la ruta viaja por el
# entorno y se LEE Y SE BORRA de él ni bien arranca: si la heredara un guion hijo que también sigue
# desde su copia, borraría la del padre mientras el padre corre.
# COPIA-LIMPIEZA-INICIO
COPIA_PROPIA=${EXPE_COPIA_PROPIA:-}
unset EXPE_COPIA_PROPIA
trap '[ -z "$COPIA_PROPIA" ] || rm -f "$COPIA_PROPIA"' EXIT
# COPIA-LIMPIEZA-FIN
ANTERIOR=/var/lib/expe/desplegado-anterior
g() { sudo -u expe git -C "$REPO" -c safe.directory="$REPO" "$@"; }
UNITS_DIR=${EXPE_SYSTEMD_DIR:-/etc/systemd/system}
# UNITS-INICIO
# Las units que el despliegue que se deshace AGREGÓ y el commit de destino no tiene. Si se quedaran en
# /etc/systemd/system, el timer seguiría corriendo código que ya no existe en el disco.
sacar_units() {
    for u in "$@"; do
        [ -e "$UNITS_DIR/$u" ] || continue
        systemctl disable --now "$u" || true
        rm -f "$UNITS_DIR/$u"
    done
    systemctl daemon-reload
}
# Las units que el despliegue MODIFICÓ vuelven a su versión del commit de
# destino, que después del reset es la que está en el disco. Sin esto, deshacer dejaría las units endurecidas
# corriendo el código viejo. Copiar y recargar, nada más: web y telegram los reinicia la vuelta más abajo.
restaurar_units() {
    for u in "$@"; do
        [ -e "$REPO/despliegue/systemd/$u" ] || continue
        cp "$REPO/despliegue/systemd/$u" "$UNITS_DIR/$u"
    done
    systemctl daemon-reload
}
# UNITS-FIN

[ -s "$ANTERIOR" ] || { echo "NO: no hay un despliegue anterior anotado en $ANTERIOR" >&2; exit 2; }
destino=$(cat "$ANTERIOR")
actual=$(g rev-parse HEAD)
if [ "$destino" = "$actual" ]; then
    echo "nada que volver: ya está en $(g rev-parse --short HEAD)"
    exit 0
fi
# MIGRACIONES-INICIO
# Sin esto la vuelta atrás no andaría el día de más riesgo: el freno mira los ARCHIVOS de migraciones
# (no la base), así que con migraciones nuevas entre los dos commits frenaría siempre, borren tablas o no. Las migraciones
# que solo AGREGAN (el código viejo no las nombra: ver despliegue/MIGRACIONES.md) se aceptan si la persona las NOMBRA:
# sudo sh /opt/expe/despliegue/volver.sh --migraciones-aditivas 032 033 034
# Acepta solo si TODO cambio de `db/migraciones` entre los dos commits es un archivo AGREGADO cuyo número está en la lista:
# una migración modificada o borrada, o una que no nombraste, sigue frenando. Las tablas quedan; el código viejo no las toca.
migraciones_solo_aditivas() {
    desde=$1; hasta=$2; shift 2
    cambios=$(g diff --name-status "$desde" "$hasta" -- db/migraciones)
    [ -n "$cambios" ] || return 0
    printf '%s\n' "$cambios" | while read -r estado archivo; do
        [ "$estado" = A ] || exit 1
        numero=$(basename "$archivo" | cut -c1-3)
        ok=no
        for n in "$@"; do [ "$n" = "$numero" ] && ok=si; done
        [ "$ok" = si ] || exit 1
    done
}
# MIGRACIONES-FIN
aditivas=
if [ "${1:-}" = "--migraciones-aditivas" ]; then
    shift
    aditivas=$*
    [ -n "$aditivas" ] || { echo "NO: --migraciones-aditivas necesita los números de las migraciones (por ejemplo 032 033 034)" >&2; exit 2; }
fi
if ! g diff --quiet "$destino" "$actual" -- db/migraciones db/schema.sql; then
    if [ -n "$aditivas" ] && migraciones_solo_aditivas "$destino" "$actual" $aditivas; then
        echo "migraciones aditivas aceptadas ($aditivas): las tablas quedan, el código viejo no las nombra"
    else
        echo "NO: entre $destino y el actual hay migraciones. Ver despliegue/MIGRACIONES.md." >&2
        exit 3
    fi
fi

agregadas=$(g diff --name-only --diff-filter=A "$destino" "$actual" -- despliegue/systemd | sed 's#.*/##')
modificadas=$(g diff --name-only --diff-filter=M "$destino" "$actual" -- despliegue/systemd | sed 's#.*/##')
g reset -q --hard "$destino"
if [ -n "$agregadas" ]; then
    sacar_units $agregadas
fi
if [ -n "$modificadas" ]; then
    echo "units modificadas, restauradas: $(printf '%s' "$modificadas" | tr '\n' ' ')"
    restaurar_units $modificadas
fi
systemctl restart expe-web expe-telegram
sleep 4
# Con `set -e`, un `is-active` suelto cortaría el guion sin decir nada: el
# servicio caído tiene que llegar a la línea «sano: NO» y a cómo seguir.
activos=sí
# De a uno (B1131): `is-active` con dos units sale con 0 si CUALQUIERA está activa.
systemctl is-active --quiet expe-web || activos=NO
systemctl is-active --quiet expe-telegram || activos=NO
# La misma puerta que `desplegar.sh`: más de un worker con el commit al que se
# volvió. Un commit anterior a la puerta no la tiene en el disco, y ahí queda el
# 200 de `/salud`. En los dos casos la línea dice «sí» o «NO», y con «NO» sale 1.
if [ "$activos" = NO ]; then
    sano=NO
elif [ -f "$REPO/despliegue/puerta_salud.py" ]; then
    if "$REPO/.venv/bin/python" "$REPO/despliegue/puerta_salud.py" --commit "$(g rev-parse --short HEAD)"; then sano=sí; else sano=NO; fi
else
    codigo=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:5000/salud || true)
    if [ "$codigo" = 200 ]; then sano=sí; else sano=NO; fi
fi
echo "vuelto: $(g rev-parse --short "$actual") -> $(g rev-parse --short HEAD), sano: $sano"
# Si el commit al que se volvió es anterior a estos scripts, desplegar.sh no
# está en el disco: se arranca desde origin/main, que es lo que este aviso deja escrito.
[ -f "$REPO/despliegue/desplegar.sh" ] || echo "para volver a adelantar: D=\$(sudo mktemp /run/expe-d.XXXXXX) && sudo -u expe git -C $REPO show origin/main:despliegue/desplegar.sh | sudo tee \"\$D\" >/dev/null && sudo sh \"\$D\"; sudo rm -f \"\$D\""
[ "$sano" = sí ] || { echo "NO: el servicio no quedó sano después de volver (expe-web y expe-telegram activos: $activos); mirá journalctl -u expe-web -u expe-telegram." >&2; exit 1; }

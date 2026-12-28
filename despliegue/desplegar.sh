#!/bin/sh
# Despliega en el servidor lo que está en origin/main.
#   sudo sh /opt/expe/despliegue/desplegar.sh [--con-textos] [--con-units] [--migraciones-aplicadas]
#   [--dependencias-instaladas] [--migrar] [--comprobar] [--riesgo-bajo]
# Se corre en el servidor con sudo. Frena antes de tocar nada si falta EXPE_CLAVE_FIRMAS, si llegan migraciones (salvo
# --migrar), units (salvo --con-units; una borrada o renombrada frena siempre) o textos de usuario (salvo --con-textos).
# --comprobar evalúa solo el freno.
# Anota el commit anterior para volver.sh y termina mirando /salud: sin 200 no terminó.
set -eu
REPO=/opt/expe
ENV_EXPE=${EXPE_ENV:-/etc/expe/env}
# Se copia y sigue desde la copia, porque el merge cambia este archivo mientras `sh` lo lee.
# La copia no va a /tmp: esto corre como root y cualquiera podría cambiarla antes del `exec`. Va a `/run` (solo root, tmpfs) con
# `mktemp`. `EXPE_COPIA_DIR` existe solo para los tests.
case "$0" in
    "$REPO"/*)
        COPIA=$(mktemp "${EXPE_COPIA_DIR:-/run}/expe-desplegar.XXXXXX")
        cp "$0" "$COPIA"
        EXPE_COPIA_PROPIA=$COPIA
        export EXPE_COPIA_PROPIA
        exec sh "$COPIA" "$@" ;;
esac
# LA COPIA SE BORRA AL SALIR: `/run` es un tmpfs que solo se limpia al reiniciar, y
# cada despliegue dejaría la suya. El `trap` va en el proceso que
# corre LA COPIA y no en el que la hizo (el `exec` reemplaza al primero), así que la ruta viaja por el
# entorno y se LEE Y SE BORRA de él ni bien arranca: si la heredara un guion hijo que también sigue
# desde su copia, borraría la del padre mientras el padre corre.
# COPIA-LIMPIEZA-INICIO
COPIA_PROPIA=${EXPE_COPIA_PROPIA:-}
unset EXPE_COPIA_PROPIA
limpiar_al_salir() {
    [ -z "$COPIA_PROPIA" ] || rm -f "$COPIA_PROPIA"
    # Y los directorios temporales de este guion.
    [ -z "${TMPMIG:-}" ] || rm -rf "$TMPMIG"
    [ -z "${MIG:-}" ] || rm -rf "$MIG"
}
trap limpiar_al_salir EXIT
# COPIA-LIMPIEZA-FIN
ANTERIOR=/var/lib/expe/desplegado-anterior
g() { sudo -u expe git -C "$REPO" -c safe.directory="$REPO" "$@"; }
py_expe() { sudo -u expe "$REPO/.venv/bin/python" "$@"; }

# Se re-ejecuta con su versión nueva: el del servidor es el del despliegue anterior y no conoce opciones nuevas. Si difiere del
# de `origin/main`, corre ese desde `/run`, una sola vez (`EXPE_DESPLEGAR_REEJECUTADO`), antes de leer las opciones.
# REEJECUCION-INICIO
if [ -z "${EXPE_DESPLEGAR_REEJECUTADO:-}" ]; then
    g fetch -q --prune origin   # Sin --prune el clon conserva ramas que el remoto ya borró
    nueva=$(mktemp "${EXPE_COPIA_DIR:-/run}/expe-desplegar-nuevo.XXXXXX")
    if g show origin/main:despliegue/desplegar.sh > "$nueva" 2>/dev/null && [ -s "$nueva" ] \
       && ! cmp -s "$nueva" "$0"; then
        EXPE_DESPLEGAR_REEJECUTADO=si
        EXPE_COPIA_PROPIA=$nueva
        export EXPE_DESPLEGAR_REEJECUTADO EXPE_COPIA_PROPIA
        # La copia vieja ya cumplió: el `exec` no corre el `trap`, así que se borra acá
        [ -z "${COPIA_PROPIA:-}" ] || rm -f "$COPIA_PROPIA"
        exec sh "$nueva" "$@"
    fi
    rm -f "$nueva"
fi
# REEJECUCION-FIN

UNITS_DIR=${EXPE_SYSTEMD_DIR:-/etc/systemd/system}
# UNITS-INICIO
# Las units que el commit que viene AGREGA a despliegue/systemd, una por línea. Sale 1 si alguna se modifica,
# se borra o se renombra (cualquier estado que no sea A), y 2 si git no contesta.
units_agregadas() {
    estado=$(g diff --name-status HEAD origin/main -- despliegue/systemd) || return 2
    [ -z "$estado" ] && return 0
    if printf '%s\n' "$estado" | grep -qv '^A'; then
        return 1
    fi
    printf '%s\n' "$estado" | cut -f2- | sed 's#.*/##'
}
# `--con-units` TAMBIÉN REINSTALA LAS MODIFICADAS: cambiar una unit que ya corre es copiarla y hacer un daemon-reload, que el
# script sabe hacer. La decisión de cambiar lo que ya corre sigue siendo de una persona: la toma al escribir `--con-units`
# después de leer el documento del despliegue, que lista cuáles cambian. Una unit BORRADA frena: sacar algo que corre se
# hace a mano. Devuelve `nombre\testado` (A o M) por línea; 1 si hay una borrada o renombrada.
units_cambiadas() {
    estado=$(g diff --name-status HEAD origin/main -- despliegue/systemd) || return 2
    [ -z "$estado" ] && return 0
    if printf '%s\n' "$estado" | grep -qvE '^[AM]'; then
        return 1
    fi
    printf '%s\n' "$estado" | awk -F'\t' '{ n=$2; sub(".*/", "", n); print n "\t" $1 }'
}
# Copia esas units a systemd, recarga y prende SOLO los timers (un.service suelto no se habilita: lo dispara
# su timer). Imprime cuándo corre cada timer, que es lo que quien opera mira.
# La llaman con `|| fallo_tras_el_merge`, y dentro de un `f || x` `set -e` NO corta: cada paso lleva su `|| return 1`.
instalar_units() {
    for u in "$@"; do
        cp "$REPO/despliegue/systemd/$u" "$UNITS_DIR/$u" || return 1
    done
    systemctl daemon-reload || return 1
    for u in "$@"; do
        case "$u" in
            *.timer)
                # Una unit nueva con `# expe: no-habilitar` en su encabezado se instala y no se prende: es la que
                # necesita algo que no trae el despliegue (`expe-dump.timer` necesita la credencial del remoto).
                if grep -q '^# expe: no-habilitar' "$REPO/despliegue/systemd/$u"; then
                    echo "   instalada sin habilitar: $u (la habilita una persona cuando el documento del despliegue lo dice)"
                else
                    systemctl enable --now "$u" || return 1
                    systemctl list-timers "$u" --no-pager || return 1
                fi ;;
        esac
    done
}
# Las MODIFICADAS: copiar y recargar, y NADA MÁS. Un `.service` de continuo (web, telegram) lo reinicia el
# propio despliegue más abajo, y uno disparado por timer toma la unit nueva en su próxima corrida; reiniciarlo acá
# sería CORRERLO. Un `.timer` modificado se reinicia SOLO SI CAMBIÓ SU `OnCalendar`, porque reiniciar un timer con una corrida perdida la dispara
# (todos llevan `Persistent=true`), y dejar el calendario viejo cargado se traga la corrida del sábado. Uno que cambió otra cosa se avisa y no se toca.
# LO QUE SYSTEMD TIENE CARGADO, no lo que dice un archivo. Comparar el `OnCalendar` del archivo viejo contra el nuevo se equivoca si el
# archivo del disco ya no es lo que systemd cargó. `TimersCalendar` es lo que el timer tiene: se lee ANTES de copiar y DESPUÉS del `daemon-reload`, y se reinicia si cambió
# (o si cambió el archivo). LÍMITE: si alguien ya copió Y recargó a mano, las dos lecturas coinciden y no se reinicia.
calendario_cargado() {
    systemctl show -p TimersCalendar --value "$1" 2>/dev/null | grep -o 'OnCalendar=[^;]*' | sed 's/ *$//' | sort || true
}
reinstalar_units() {
    previo=$(mktemp -d) || return 1
    for u in "$@"; do
        case "$u" in
            *.timer)
                if [ -f "$UNITS_DIR/$u" ]; then
                    calendario_cargado "$u" > "$previo/$u.cargado"
                    grep '^OnCalendar' "$UNITS_DIR/$u" > "$previo/$u.archivo" || true
                else
                    : > "$previo/$u.noestaba"
                fi ;;
        esac
        cp "$REPO/despliegue/systemd/$u" "$UNITS_DIR/$u" || { rm -rf "$previo"; return 1; }
    done
    systemctl daemon-reload || { rm -rf "$previo"; return 1; }
    for u in "$@"; do
        case "$u" in
            *.timer)
                if [ -f "$previo/$u.noestaba" ]; then
                    echo "   $u no estaba instalado: se copió, pero no se arrancó ni se habilitó (una unit nueva se instala con --con-units)"
                    continue
                fi
                cambio=no
                [ "$(cat "$previo/$u.cargado")" != "$(calendario_cargado "$u")" ] && cambio=si
                [ "$(cat "$previo/$u.archivo")" != "$(grep '^OnCalendar' "$REPO/despliegue/systemd/$u" || true)" ] && cambio=si
                if [ "$cambio" = si ]; then
                    # `try-restart` y no `restart`: un timer marcado `# expe: no-habilitar` que no está activo se queda como está.
                    systemctl try-restart "$u" || { rm -rf "$previo"; return 1; }
                    echo "   $u: cambió su calendario y se reinició si estaba activo"
                else
                    echo "   $u cambió (no su calendario): no se reinicia"
                fi ;;
        esac
    done
    rm -rf "$previo"
}
# UNITS-FIN

con_textos=no
migraciones_aplicadas=no
dependencias_instaladas=no
migrar=no
comprobar=no
riesgo_bajo=no
con_units=no
units_nuevas=
units_modificadas=
respaldo_hecho=no
datos_aplicados=no
for arg in "$@"; do
    case "$arg" in
        --con-textos) con_textos=si ;;
        # Instala las units nuevas Y las modificadas del commit que viene (`units_cambiadas`, abajo). Una unit
        # borrada o renombrada frena: sacar algo que corre se hace a mano.
        --con-units) con_units=si ;;
        # Para quien ya aplicó las migraciones, a mano o con un guion que migra y
        # despliega seguido: el freno de abajo mira el diff y no si la migración
        # está aplicada. No es una afirmación: el script la cruza contra la base
        # y sale con 3 si la base dice que no.
        --migraciones-aplicadas) migraciones_aplicadas=si ;;
        # Lo mismo para las dependencias: el freno de abajo mira el diff, así que
        # instalarlas no lo apaga (el diff sigue distinto hasta el merge, que está
        # después del freno), y sin esta bandera el despliegue no tendría salida.
        --dependencias-instaladas) dependencias_instaladas=si ;;
        # Aplica las migraciones que faltan, con respaldo antes, y sigue: así un
        # despliegue sin `sudo` interactivo puede aplicar las aditivas, que tienen
        # respaldo probado y vuelta atrás. No saltea el chequeo contra la base:
        # después de aplicar, el freno de abajo le vuelve a preguntar. Sin esta
        # bandera, el freno (salida 3).
        --migrar) migrar=si ;;
        # Solo mira el freno: no despliega ni toca nada.
        --comprobar) comprobar=si ;;
        # Además del CI, la lista de lo que no es de riesgo bajo (abajo, «RIESGO-BAJO»).
        --riesgo-bajo) riesgo_bajo=si ;;
        *) echo "NO: opción desconocida: $arg" >&2; exit 2 ;;
    esac
done

g fetch -q --prune origin   # Ídem (ver arriba)
antes=$(g rev-parse HEAD)
nuevo=$(g rev-parse origin/main)
# El freno es el CI: se despliega lo que el CI pasó en verde (`origin/ci-verde`), salvo documentos de `informes/`. Las
# mutaciones corren semanalmente y no frenan. Siguen el respaldo, `volver.sh` y la negativa a desplegar con el PJ inventado.
# RIESGO-BAJO-INICIO
# `--riesgo-bajo`: lo que no toca `despliegue/riesgo_alto.txt` (base, despliegue, dependencias, llaves y topes, firmas, datos de
# personas, credenciales) sale con el CI en verde. Lo decide `scripts/riesgo_bajo.py` con la lista de la versión que corre.
riesgo_bajo_frena() {
    if ! g cat-file -e "$1:scripts/riesgo_bajo.py" 2>/dev/null; then
        echo "NO: la versión que corre no tiene scripts/riesgo_bajo.py; este despliegue va sin --riesgo-bajo." >&2
        return 1
    fi
    if ! py_expe "$REPO/scripts/riesgo_bajo.py" "$1" "$2" >&2; then
        echo "NO: no es de riesgo bajo (arriba, qué toca); va sin --riesgo-bajo." >&2
        return 1
    fi
    ci_frena "$2"
}
# El freno de todo despliegue: el CI pasó en verde sobre lo que se despliega.
ci_frena() {
    if ! g rev-parse -q --verify refs/remotes/origin/ci-verde >/dev/null; then
        echo "NO: el CI no publicó ningún verde todavía (no existe origin/ci-verde)." >&2
        return 1
    fi
    if ! g merge-base --is-ancestor origin/ci-verde "$1"; then
        echo "NO: origin/ci-verde no es ancestro de lo que se despliega." >&2
        return 1
    fi
    sin_ci=$(g diff --name-only origin/ci-verde "$1" | grep -v '^informes/' || true)
    if [ -n "$sin_ci" ]; then
        echo "NO: el CI todavía no pasó sobre lo que se despliega (sigue corriendo, o falló):" >&2
        echo "$sin_ci" | sed 's/^/   /' >&2
        return 1
    fi
}
# RIESGO-BAJO-FIN
# El freno de este despliegue: el del CI, o con `--riesgo-bajo` además la lista de lo que no es de riesgo bajo.
freno_del_despliegue() {
    if [ "$riesgo_bajo" = si ]; then
        riesgo_bajo_frena "$antes" "$nuevo"
    else
        ci_frena "$nuevo"
    fi
}
# `--comprobar` EVALÚA SOLO EL FRENO y sale: sirve para ver, sin
# desplegar nada, si el freno deja pasar lo que hay en origin/main.
if [ "$comprobar" = si ]; then
    if freno_del_despliegue; then
        if [ "$riesgo_bajo" = si ]; then
            echo "el freno de riesgo bajo deja pasar $(g rev-parse --short origin/main)"
        else
            echo "el freno del CI deja pasar $(g rev-parse --short origin/main)"
        fi
        exit 0
    fi
    exit 9
fi
if [ "$antes" = "$nuevo" ]; then
    echo "nada que desplegar: ya está en $(g rev-parse --short HEAD)"
    exit 0
fi
freno_del_despliegue || exit 9

# CLAVE-INICIO
# SIN `EXPE_CLAVE_FIRMAS` LA WEB NO ARRANCA (`firmas.py`): se cae de forma segura, pero se cae. Por eso se mira ACÁ, antes del
# respaldo y de tocar el código, y no después de reiniciar. Se LEE la línea sin ejecutar el archivo (igual que `leer_database_url`)
# y el valor no se imprime nunca: solo se cuenta su largo.
leer_clave_firmas() {
    sed -n 's/^EXPE_CLAVE_FIRMAS=//p' "$1" 2>/dev/null | tail -n 1 | sed -e "s/^[\"']//" -e "s/[\"']\$//"
}
comprobar_clave_firmas() {
    clave_firmas=$(leer_clave_firmas "$ENV_EXPE")
    if [ "${#clave_firmas}" -lt 64 ]; then
        clave_firmas=""
        echo "NO: falta EXPE_CLAVE_FIRMAS en $ENV_EXPE; generala como dice despliegue/README.md, «Variables» (64 caracteres o más)." >&2
        return 1
    fi
    clave_firmas=""
}
# CLAVE-FIN
comprobar_clave_firmas || exit 10
# PJ-INVENTADO-INICIO
# EL PODER JUDICIAL INVENTADO NUNCA EN PRODUCCIÓN: `EXPE_PJ_INVENTADO` en el `.env` haría que el worker consulte
# expedientes que no existen y avise de movimientos falsos. El código ya se niega con una base que no es de prueba; esto
# frena antes de tocar nada. Se busca la clave, sin imprimir el archivo.
if grep -q '^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}EXPE_PJ_INVENTADO' "$ENV_EXPE" 2>/dev/null; then
    echo "NO: $ENV_EXPE tiene EXPE_PJ_INVENTADO; en producción no va. Sacala y volvé a correr." >&2
    exit 11
fi
# PJ-INVENTADO-FIN
# --migrar: EL RESPALDO y las migraciones que faltan, en un solo lugar.
# Las migraciones salen de `origin/main` extraído aparte y corren como `postgres`. Antes de tocar la base se verifica que todas
# tengan vuelta atrás (`APLICADA` y `REVERTIR`); el respaldo (`pg_dump`, `umask 077`) se lee antes de seguir. Si una falla, no
# sigue con el código y dice dónde quedó el respaldo (despliegue/MIGRACIONES.md).
RESPALDOS=${EXPE_RESPALDOS:-/var/lib/postgresql/respaldos}
BASE_MIGRAR=${EXPE_BASE:-expe}
# ROOT NO EJECUTA EL ARCHIVO DE ENTORNO. `. "$ENV_EXPE"` lo correría como código
# con el usuario de este script (root): el archivo es de root con permisos 600,
# y si alguna vez quedara escribible por otro, eso sería una escalada a root en
# el próximo despliegue. Se LEE la línea y nada más: ni expansiones ni comandos.
leer_database_url() {
    sed -n 's/^DATABASE_URL=//p' "$1" 2>/dev/null | tail -n 1 | sed -e "s/^[\"']//" -e "s/[\"']\$//"
}
MIN_TABLAS_RESPALDO=16
# LA COPIA DE LA BASE, UNA FUNCIÓN QUE USAN LAS DOS. TODO despliegue, con o sin migraciones, hace la suya antes de tocar
# el código (más abajo, antes del `merge`), y la de `--migrar` es esta misma: la base que estaba en producción justo
# antes del `merge` queda guardada. Se LEE antes de seguir (16 `CREATE TABLE` o más): un
# respaldo que no se lee no es un respaldo. Deja `respaldo` con la ruta; devuelve 1 si no se pudo.
# RESPALDO-INICIO
respaldar_base() {
    sello=$(date +%Y%m%d-%H%M%S)
    respaldo="$RESPALDOS/expe-$sello.sql"
    # La ruta, la base y el sello van como argumentos del `sh -c` y no pegados al guion: corre como postgres.
    if ! sudo -u postgres sh -c 'umask 077 && mkdir -p "$1" && pg_dump "$2" > "$1/expe-$3.sql"' sh "$RESPALDOS" "$BASE_MIGRAR" "$sello"; then
        echo "NO: el respaldo falló ($respaldo, puede haber quedado a medias)." >&2
        return 1
    fi
    tablas=$(sudo -u postgres grep -c '^CREATE TABLE' "$respaldo" || true)
    if [ "${tablas:-0}" -lt "$MIN_TABLAS_RESPALDO" ]; then
        echo "NO: el respaldo $respaldo no se lee bien (${tablas:-0} CREATE TABLE, se esperan $MIN_TABLAS_RESPALDO o más)." >&2
        return 1
    fi
    echo "respaldo: $respaldo ($tablas tablas)"
    respaldo_hecho=si
}
# RESPALDO-FIN
# Suma 2: UNA MIGRACIÓN DE DATOS NO SE SALTA EN SILENCIO. `esquema.faltan_en` solo ve las que dejan algo en el
# esquema que consultar (`APLICADA`), y una que reemplaza el contenido de una columna declara `SIN_VERIFICACION`, así que un
# despliegue podría dejarla sin correr sin que nadie se enterara. Son las migraciones AÑADIDAS por este despliegue que declaran `SIN_VERIFICACION`: se
# aplican con `--migrar` si además declaran `DATOS_IDEMPOTENTE = True` (correrlas dos veces no cambia nada, que es lo que permite no tener
# una tabla de «ya corrió»: la marca es que este despliegue las añade), y si no, el script frena y las nombra.
migraciones_de_datos() {
    # AÑADIDAS O MODIFICADAS (`AM`). Con solo `A`, una migración de datos que el despliegue MODIFICA no se vería y
    # el script diría «nada que aplicar» sin haberlo medido. Si `git diff` o `git show` fallan no se devuelve una lista vacía (que se lee como «no hay»):
    # se devuelve 2 y quien llama frena.
    lista=$(g diff --name-only --diff-filter=AM HEAD origin/main -- db/migraciones) || {
        echo "NO: no se pudo comparar db/migraciones contra origin/main (git diff falló): no sé si hay migraciones de datos." >&2
        return 2
    }
    # El `grep` solo deja los archivos DIRECTAMENTE en `db/migraciones/`: lo de `espera/` queda afuera sin repetir el `pathspec` del freno (que tiene que estar una sola vez).
    lista=$(printf '%s\n' "$lista" | grep -E '^db/migraciones/[0-9]+_[^/]*\.py$' || true)
    for f in $lista; do
        contenido=$(g show "origin/main:$f") || {
            echo "NO: no se pudo leer $f de origin/main (git show falló): no sé si es una migración de datos." >&2
            return 2
        }
        if printf '%s\n' "$contenido" | grep -q '^SIN_VERIFICACION'; then basename "$f" .py; fi
    done
}
# ARBOL-INICIO
# LO QUE VIENE, SIN LO QUE NO ES CÓDIGO. Con el árbol entero, un despliegue paró a mitad de un `tar` con «No space left on device»:
# `git archive origin/main` pesaba 284 MB, casi todo `informes/`, y `/tmp` en el servidor es un tmpfs de 222 MB. Se saca `informes/`,
# `docs/` y `tests/`, que ninguna migración importa. `scripts/` NO se saca: la 001 importa `worker.reglas`, que importa
# `scripts.movimientos` (lo sostiene `test_el_chequeo_corre_con_SOLO_lo_que_el_guion_extrae`). El filtro se escribe UNA vez, acá.
archivo_lo_que_viene() {
    g archive origin/main -- . ':(exclude)informes' ':(exclude)docs' ':(exclude)tests'
}
# EN DISCO Y NO EN `/tmp`: `/var/tmp` no es un tmpfs. `mktemp -d` lo crea 700 y de root, igual que antes en `/tmp`, y el `chmod` de quien
# llama lo deja legible por `expe`. `EXPE_ARBOL_DIR` existe solo para los tests.
dir_lo_que_viene() {
    mktemp -d "${EXPE_ARBOL_DIR:-/var/tmp}/expe-desplegar-arbol.XXXXXX"
}
# FALLA ANTES DE EXTRAER si el destino no tiene el doble de lo que pesa el archivo, con un mensaje que dice cuánto falta, y no a mitad
# de un `tar`. Un archivo tar vacío pesa 10240 bytes: menos que eso es que `git archive` no devolvió nada.
extraer_lo_que_viene() {
    tamano=$(archivo_lo_que_viene | wc -c | tr -d ' ')
    if [ -z "$tamano" ] || [ "$tamano" -lt 10240 ]; then
        echo "NO: git archive de origin/main no devolvió nada (${tamano:-0} bytes). El código no se desplegó." >&2
        return 1
    fi
    libre=$(df -Pk "$1" | awk 'NR == 2 { print $4 }')
    if [ -z "$libre" ] || [ $((libre * 1024)) -lt $((tamano * 2)) ]; then
        echo "NO: no hay lugar en $1 para extraer lo que viene: pesa $((tamano / 1048576)) MB, hace falta el doble y hay $((${libre:-0} / 1024)) MB libres. El código no se desplegó." >&2
        return 1
    fi
    archivo_lo_que_viene | tar -x -C "$1"
}
# ARBOL-FIN
migrar_pendientes() {
    MIG=$(dir_lo_que_viene)
    extraer_lo_que_viene "$MIG" || { rm -rf "$MIG"; exit 3; }
    chmod -R a+rX "$MIG"
    set +e
    faltan=$(sudo -u expe env "DATABASE_URL=$(leer_database_url "$ENV_EXPE")" \
         "$REPO/.venv/bin/python" -c "import sys; sys.path.insert(0, sys.argv[1]); import esquema; print(' '.join(esquema.faltan_en(sys.argv[2])))" \
         "$MIG" "$MIG/db/migraciones")
    pregunto=$?
    set -e
    if [ "$pregunto" != 0 ]; then
        echo "NO: no se pudo preguntarle a la base qué migraciones faltan (salió $pregunto). No toqué nada." >&2
        rm -rf "$MIG"; exit 3
    fi
    datos=$(migraciones_de_datos) || { rm -rf "$MIG"; exit 3; }
    if [ -z "$faltan" ] && [ -z "$datos" ]; then
        echo "a la base no le falta ninguna migración del esquema y este despliegue no añade ni modifica ninguna de datos: nada que aplicar"
        rm -rf "$MIG"; return 0
    fi
    for m in $datos; do
        if ! grep -q '^DATOS_IDEMPOTENTE = True' "$MIG/db/migraciones/$m.py"; then
            echo "NO: la migración de DATOS $m no declara DATOS_IDEMPOTENTE = True: el script no la aplica solo ni la deja pasar. No toqué nada." >&2
            echo "   Aplicala a mano con su documento del despliegue y declarala, o hacela idempotente." >&2
            rm -rf "$MIG"; exit 3
        fi
    done
    for m in $faltan; do
        f="$MIG/db/migraciones/$m.py"
        if [ ! -f "$f" ] || ! grep -q '^APLICADA' "$f" || ! grep -q '^REVERTIR' "$f"; then
            echo "NO: la migración $m no declara APLICADA y REVERTIR (o no es un .py): no la aplico solo. No toqué nada." >&2
            rm -rf "$MIG"; exit 3
        fi
    done
    if ! respaldar_base; then
        echo "   No apliqué nada." >&2
        rm -rf "$MIG"; exit 3
    fi
    for m in $faltan; do
        echo "aplicando $m como postgres..."
        if ! sudo -u postgres env DATABASE_URL="postgresql:///$BASE_MIGRAR" \
                "$REPO/.venv/bin/python" "$MIG/db/migraciones/$m.py"; then
            echo "NO: la migración $m falló. El código NO se desplegó. Respaldo: $respaldo." >&2
            echo "   Su vuelta atrás es el REVERTIR de $m; la decide una persona (README)." >&2
            rm -rf "$MIG"; exit 3
        fi
    done
    for m in $datos; do
        echo "aplicando $m (de datos, idempotente) como postgres..."
        if ! sudo -u postgres env DATABASE_URL="postgresql:///$BASE_MIGRAR" \
                "$REPO/.venv/bin/python" "$MIG/db/migraciones/$m.py"; then
            echo "NO: la migración de datos $m falló. El código NO se desplegó. Respaldo: $respaldo." >&2
            rm -rf "$MIG"; exit 3
        fi
    done
    datos_aplicados=si
    rm -rf "$MIG"
}
# `espera/` no cuenta, la misma regla que el guardia del esquema: `esquema.nombres`
# sale de un `glob` no recursivo, así que una migración en `db/migraciones/espera/`
# está escrita y esperando una decisión, y no existe para el sistema. Si el freno
# la contara, habría que saltarlo a mano con `--migraciones-aplicadas`.
if ! g diff --quiet HEAD origin/main -- db/migraciones db/schema.sql \
        ':(exclude)db/migraciones/espera/*'; then
    # Con --migrar, las que faltan se aplican acá (respaldo antes) y sigue el chequeo contra la base.
    if [ "$migrar" = si ] && [ "$migraciones_aplicadas" = no ]; then
        migrar_pendientes
        migraciones_aplicadas=si
    fi
    # Se mira si ESTA corrida las aplicó (`datos_aplicados`), no si se pasó `--migrar`: con `--migrar --migraciones-aplicadas` la aplicación se saltea y las de datos
    # quedarían sin aplicar y sin aviso.
    datos_pendientes=$(migraciones_de_datos) || exit 3
    if [ "$datos_aplicados" = no ] && [ -n "$datos_pendientes" ]; then
        echo "NO: trae migraciones de DATOS ($(printf '%s' "$datos_pendientes" | tr '\n' ' ')): no dejan nada en el esquema que verificar, así que --migraciones-aplicadas no las cubre." >&2
        if [ "$migrar" = si ]; then
            echo "   Pasaste --migrar junto con --migraciones-aplicadas, y esa combinación saltea su aplicación. Sacá --migraciones-aplicadas." >&2
        else
            echo "   Usá --migrar." >&2
        fi
        exit 3
    fi
    if [ "$migraciones_aplicadas" = no ]; then
        echo "NO: trae migraciones. Se aplican antes, a mano (despliegue/README.md)." >&2
        echo "   Con respaldo y desde acá: --migrar. Si YA las aplicaste: --migraciones-aplicadas, y el script le" >&2
        echo "   pregunta a la BASE si es cierto antes de seguir." >&2
        exit 3
    fi
    # La bandera no alcanza: se le pregunta a la base. Cada migración declara la consulta que prueba que está aplicada y
    # `esquema.py` la corre contra el código que viene, extraído aparte. Si no, `--migraciones-aplicadas` sería una promesa sin
    # comprobar.
    echo "verificando contra la base que las migraciones estén aplicadas..."
    TMPMIG=$(dir_lo_que_viene)
    # (La limpieza de $TMPMIG la hace `limpiar_al_salir`: un segundo `trap ... EXIT` pisaría al primero.)
    # Se extrae el árbol entero de lo que viene, porque `esquema` importa las migraciones y ellas importan otros módulos; salvo
    # `informes/`, `docs/` y `tests/` (`archivo_lo_que_viene`).
    extraer_lo_que_viene "$TMPMIG" || exit 3
    # LEGIBLE POR `expe`, QUE ES QUIEN PREGUNTA. `mktemp -d` crea
    # el directorio con permisos 700 y dueño root, y el chequeo corre como
    # `sudo -u expe`: sin esto no puede entrar, y `import esquema` falla. Un test que corre todo
    # como un solo usuario no lo ve.
    chmod -R a+rX "$TMPMIG"
    # Y "LA BASE DICE QUE NO" SE SEPARA DE "NO PUDE PREGUNTARLE": con la misma
    # salida, un error de permisos se leería como migraciones faltantes.
    # Faltantes sale con 3;
    # cualquier otra salida distinta de 0 es que la pregunta no se pudo hacer.
    set +e
    sudo -u expe env DATABASE_URL="$(leer_database_url "$ENV_EXPE")" \
         "$REPO/.venv/bin/python" -c '
import sys
sys.path.insert(0, sys.argv[1])
import esquema
faltan = esquema.faltan_en(sys.argv[2])
if faltan:
    print("FALTAN en la base: " + ", ".join(faltan), file=sys.stderr)
    sys.exit(3)
print("la base tiene todas las migraciones del commit que viene")
' "$TMPMIG" "$TMPMIG/db/migraciones"
    verificado=$?
    set -e
    if [ "$verificado" = 3 ]; then
        echo "NO: dijiste --migraciones-aplicadas y la base dice que no." >&2
        echo "   Aplicalas y volvé a correr esto (despliegue/README.md)." >&2
        exit 3
    elif [ "$verificado" != 0 ]; then
        echo "NO: no se pudo preguntarle a la base si las migraciones están" >&2
        echo "   (salió $verificado): el error está arriba. NO quiere decir que" >&2
        echo "   falten; no se sabe, y por eso no sigo." >&2
        exit 3
    fi
fi
units_nuevas=""
if ! g diff --quiet HEAD origin/main -- despliegue/systemd; then
    if [ "$con_units" = no ]; then
        echo "NO: trae units de systemd. Si SOLO son nuevas: --con-units. Si no, a mano (despliegue/README.md)." >&2
        exit 3
    fi
    if ! cambios_units=$(units_cambiadas); then
        echo "NO: --con-units instala units nuevas y reinstala modificadas, y este commit BORRA o renombra alguna de despliegue/systemd." >&2
        echo "   Eso se hace a mano (despliegue/README.md)." >&2
        exit 3
    fi
    units_nuevas=$(printf '%s\n' "$cambios_units" | awk -F'\t' '$2 == "A" { print $1 }')
    units_modificadas=$(printf '%s\n' "$cambios_units" | awk -F'\t' '$2 == "M" { print $1 }')
fi
if [ "$con_textos" = no ] && ! g diff --quiet HEAD origin/main -- textos.py web/plantillas; then
    echo "NO: toca textos de usuario. Si ya se revisaron: --con-textos" >&2
    exit 4
fi
# SI TRAE DEPENDENCIAS, SE INSTALAN ANTES. Sin esto un despliegue no falla:
# con una dependencia nueva sin instalar (como `pypdfium2`), producción lee
# cada publicación de edictos sin encontrar nada, que del lado de la
# persona se ve igual que un día sin edictos suyos. Frena, como con las
# migraciones y las units: instalarlas solo es un cambio de la máquina y eso se
# hace.
if ! g diff --quiet HEAD origin/main -- requirements.txt \
     && [ "$dependencias_instaladas" = no ]; then
    echo "NO: trae dependencias nuevas. Instalalas antes:" >&2
    echo "   sudo -u expe git -C $REPO show origin/main:requirements.txt | sudo -u expe $REPO/.venv/bin/pip install -r /dev/stdin" >&2
    echo "   y después volvé con --dependencias-instaladas" >&2
    exit 6
fi

# Si alguna publicación no tiene su `.pre`, frena: la búsqueda por nombre no tiene camino de respaldo, así que el archivo tiene
# que estar completo antes de servir búsquedas. Le pregunta al disco y corre siempre.
ARCHIVO_EDICTOS=${EDICTOS_ARCHIVO:-/var/lib/expe/edictos}
if [ -d "$ARCHIVO_EDICTOS" ]; then
    con_texto=$(find "$ARCHIVO_EDICTOS" -name '*.txt' | wc -l | tr -d ' ')
    con_pre=$(find "$ARCHIVO_EDICTOS" -name '*.pre' | wc -l | tr -d ' ')
    con_iue=$(find "$ARCHIVO_EDICTOS" -name '*.iue' | wc -l | tr -d ' ')
    if [ "$con_texto" -ne "$con_pre" ] || [ "$con_texto" -ne "$con_iue" ]; then
        echo "NO: $con_texto publicaciones con texto, $con_pre con precomputado y $con_iue con índice por IUE." >&2
        echo "   La búsqueda lee el precomputado y no tiene respaldo. Corré una vez:" >&2
        echo "   sudo -u expe env EDICTOS_ARCHIVO=$ARCHIVO_EDICTOS \\" >&2
        echo "        $REPO/.venv/bin/python $REPO/scripts/precomputar_edictos.py" >&2
        echo "   Es idempotente y tarda unos 20 s." >&2
        exit 7
    fi
    # Y QUE SE LEAN, NO SOLO QUE ESTÉN. Lo de arriba cuenta archivos, y un precomputado
    # puede estar entero y ser ilegible: la búsqueda por nombre vería una fracción de las entradas
    # sin que nada falle.
    #
    # SE LEEN TODAS Y NO UNA MUESTRA: recorrerlas enteras lleva unos segundos, y
    # las dos puntas alcanzan para una rotura sistémica pero no para una
    # publicación rota en el medio.
    if ! sudo -u expe env EDICTOS_ARCHIVO="$ARCHIVO_EDICTOS" \
            "$REPO/.venv/bin/python" "$REPO/scripts/verificar_derivados.py"; then
        echo "   El archivo está y no se puede leer: la búsqueda se corta" >&2
        echo "   a propósito antes que decirle a alguien «no encontramos»." >&2
        exit 8
    fi
fi

# LA COPIA DE ESTE DESPLIEGUE, ANTES DE TOCAR EL CÓDIGO. Si `--migrar` ya la hizo en esta corrida no se repite.
if [ "$respaldo_hecho" = no ]; then
    if ! respaldar_base; then
        echo "   No desplegué nada: sin una copia legible de la base no se toca el código." >&2
        exit 3
    fi
fi
g merge -q --ff-only origin/main
echo "$antes" | tee "$ANTERIOR" >/dev/null
# Las units nuevas, ya con el código que las usa en el disco (con el viejo habrían fallado).
# Con `set -e`, un `systemctl` que falla cortaría el script DESPUÉS del `merge` sin decir cómo volver: cada paso se captura y sale con 5
# y el mensaje, como la puerta de salud.
fallo_tras_el_merge() {
    echo "NO: falló $1 DESPUÉS del merge: el código nuevo ya está en el disco." >&2
    echo "Volvé atrás: sudo sh $REPO/despliegue/volver.sh" >&2
    exit 5
}
if [ -n "$units_nuevas" ]; then
    instalar_units $units_nuevas || fallo_tras_el_merge "la instalación de las units nuevas"
fi
if [ -n "$units_modificadas" ]; then
    echo "units modificadas, reinstaladas: $(printf '%s' "$units_modificadas" | tr '\n' ' ')"
    reinstalar_units $units_modificadas || fallo_tras_el_merge "la reinstalación de las units modificadas"
fi
systemctl restart expe-web expe-telegram || fallo_tras_el_merge "el reinicio de expe-web y expe-telegram"
sleep 4
# DE A UNO: `is-active` con dos units sale con 0 si CUALQUIERA está activa, y con la web arriba un bot caído pasaba por sano.
systemctl is-active --quiet expe-web || fallo_tras_el_merge "el chequeo de que expe-web quedara activo"
systemctl is-active --quiet expe-telegram || fallo_tras_el_merge "el chequeo de que expe-telegram (el bot) quedara activo"
# Un 200 no alcanza: gunicorn corre con 2 workers. La puerta (`puerta_salud.py`) espera ver el commit nuevo en dos pids
# distintos, con tope de 5 minutos. Exigir todos los pids del cgroup (`salud_workers.py`) daría por malos despliegues sanos.
if ! "$REPO/.venv/bin/python" "$REPO/despliegue/puerta_salud.py" \
        --commit "$(g rev-parse --short HEAD)"; then
    echo "Volvé atrás: sudo sh $REPO/despliegue/volver.sh" >&2
    exit 5
fi
# `salud_workers.py` corre al lado como registro y no decide: deja pid, hora y
# código de cada intento. Su código de salida se ignora (`|| true`).
"$REPO/.venv/bin/python" "$REPO/despliegue/salud_workers.py" \
    --commit "$(g rev-parse --short HEAD)" || true
# LAS COPIAS DE LA BASE SE GUARDAN 15 DÍAS. Después de un despliegue
# sano, no antes: si el despliegue falla, no se tira nada. Un fallo de la poda se
# ve pero no deshace el despliegue (es limpieza, no parte de él).
sh "$REPO/despliegue/podar_respaldos.sh" "$RESPALDOS" 15 \
    || echo "AVISO: la poda de copias falló; no borró nada. Mirá arriba." >&2
# AVISAR A LOS BUSCADORES (IndexNow) UNA VEZ, después de un despliegue SANO (la puerta de salud
# ya pasó), con la dirección del sitio del archivo de entorno. NO FRENA NADA: una falla solo imprime un aviso, porque
# el despliegue ya salió bien y esto es un extra. Sin `BASE_URL` no se avisa y se dice.
# INDEXNOW-INICIO
avisar_indexnow() {
    base=$(sudo grep '^BASE_URL=' "$ENV_EXPE" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '"')
    if [ -z "$base" ]; then
        echo "AVISO: sin BASE_URL en $ENV_EXPE: no se avisó a los buscadores (IndexNow)." >&2
        return 0
    fi
    sudo -u expe "$REPO/.venv/bin/python" "$REPO/scripts/indexnow.py" --base "$base" \
        || echo "AVISO: IndexNow no aceptó el aviso; el despliegue sigue sano." >&2
}
# INDEXNOW-FIN
avisar_indexnow || true
# EL LOG ENMASCARADO DE NGINX SE INSTALA SOLO, después de un despliegue sano: es el archivo que evita que los tokens de las
# direcciones queden anotados, y una ruta nueva con token lo cambia. Solo ese: `expe.conf` lo reescribe certbot y no se toca.
# Si `nginx -t` no lo acepta vuelve el anterior. NO FRENA NADA: el código ya está sano, se avisa y se sigue.
# NGINX-LOG-INICIO
instalar_log_nginx() {
    destino=${EXPE_NGINX_LOG:-/etc/nginx/conf.d/expe-log.conf}
    nuevo_log="$REPO/despliegue/nginx/expe-log.conf"
    [ -f "$destino" ] && [ -f "$nuevo_log" ] || return 0
    cmp -s "$nuevo_log" "$destino" && return 0
    anterior_log=$(mktemp) || return 1
    cp "$destino" "$anterior_log" || return 1
    if cp "$nuevo_log" "$destino" && nginx -t >/dev/null 2>&1 && systemctl reload nginx; then
        echo "nginx: instalado el expe-log.conf nuevo (los tokens de las direcciones no se anotan)"
        rm -f "$anterior_log"
    else
        cp "$anterior_log" "$destino"; rm -f "$anterior_log"
        echo "AVISO: nginx no aceptó el expe-log.conf nuevo; quedó el anterior. El despliegue sigue sano." >&2
    fi
}
# NGINX-LOG-FIN
instalar_log_nginx || echo "AVISO: no se pudo instalar expe-log.conf; el despliegue sigue sano." >&2
echo "desplegado: $(g rev-parse --short "$antes") -> $(g rev-parse --short HEAD)"

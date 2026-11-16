#!/bin/sh
# AUDITORÍA DE LO QUE CORRE PROGRAMADO EN EL SERVIDOR, DE SOLO LECTURA.
#
#   ssh -i ~/.ssh/<LLAVE>.pem admin@<IP-DEL-SERVIDOR> 'sudo sh -s' < <REPO>/despliegue/auditoria_programados.sh > auditoria-servidor.txt
#
# NO SE INSTALA EN EL SERVIDOR: viaja por ssh y se lee por la entrada estándar. SOLO LEE: ningún comando de este archivo escribe un
# archivo, instala, reinicia ni cambia nada.
# NO IMPRIME SECRETOS NI CONTENIDO DE NADIE: del journal salen CONTEOS y fechas, nunca líneas; del estado del vigía, tamaño y fecha. No usa `read`.
#
# QUÉ CONTESTA, por cada unit `expe-*`: ¿está cargada?, ¿cuándo corrió por última vez y con qué resultado?, ¿cuándo corre la próxima?, ¿tiene `OnFailure`?
# y ¿cuántas veces avisó `expe-caido@` en 7 días? Lo que NO puede contestar un script de lectura —si una corrida «buena» hizo su trabajo— se anota
# como hueco en el informe de quien lo corre, no se adivina.

titulo() { echo; echo "== $1"; }

echo "auditoría de lo programado (solo lectura), $(date -u +%Y-%m-%dT%H:%M:%SZ), como $(id -un), hora del servidor $(date +%H:%M) $(date +%Z)"

titulo "1. timers de expe: cuándo corrió la última vez y cuándo corre la próxima (hora del servidor)"
systemctl list-timers --all --no-pager 'expe-*' 2>&1 | head -30

titulo "2. cada unit de expe: estado, resultado de la última corrida, código de salida, última activación, OnFailure"
for u in $(systemctl list-unit-files --no-legend 'expe-*.service' 2>/dev/null | awk '{print $1}'); do
    echo "-- $u"
    systemctl show "$u" -p ActiveState -p SubState -p Result -p ExecMainStatus -p ExecMainExitTimestamp -p ActiveEnterTimestamp -p OnFailure -p NRestarts 2>&1 | tr '\n' ' '
    echo
done

titulo "3. timers: qué calendario tienen y si Persistent recupera una corrida perdida"
for t in $(systemctl list-unit-files --no-legend 'expe-*.timer' 2>/dev/null | awk '{print $1}'); do
    echo "-- $t"
    systemctl show "$t" -p ActiveState -p Persistent -p TimersCalendar -p LastTriggerUSec -p NextElapseUSecRealtime 2>&1 | tr '\n' ' '
    echo
done

titulo "4. lo que no corrió o terminó mal en los últimos 7 días: cuántas veces avisó expe-caido@ (conteo, no líneas)"
echo "arranques de expe-caido@: $(journalctl --since '7 days ago' --no-pager -o cat -u 'expe-caido@*' 2>/dev/null | grep -c 'bot de prueba\|--caido')"
for u in $(systemctl list-unit-files --no-legend 'expe-*.service' 2>/dev/null | awk '{print $1}'); do
    n=$(journalctl --since '7 days ago' --no-pager -u "$u" -p err -o cat 2>/dev/null | grep -c .)
    fallos=$(journalctl --since '7 days ago' --no-pager -u "$u" 2>/dev/null | grep -c 'Failed with result')
    echo "$u: líneas de error en 7 días=$n, 'Failed with result'=$fallos"
done

titulo "5. el vigía: el estado que guarda (tamaño y fecha, no el contenido) y su última corrida"
stat -c '%n %s bytes, modificado %y' /var/lib/expe/vigia.json 2>&1
systemctl show expe-vigia.service -p Result -p ExecMainStatus -p ExecMainExitTimestamp 2>&1 | tr '\n' ' '
echo
echo "corridas del vigía en la última hora: $(journalctl --since '1 hour ago' --no-pager -u expe-vigia.service -o cat 2>/dev/null | grep -c .) líneas"

titulo "6. la salud de la web, desde adentro (no escribe nada)"
systemctl is-active expe-web.service expe-telegram.service 2>&1

titulo "7. cron y at del sistema (¿hay algo programado fuera de systemd?)"
for f in /etc/cron.d/* /etc/cron.daily/* /etc/cron.hourly/*; do [ -f "$f" ] && echo "$f"; done
crontab -l -u expe 2>&1 | head -5
atq 2>&1 | head -5

titulo "8. espacio y journal: lo que haría callar a un servicio sin que lo diga"
df -h / /var 2>&1 | head -4
journalctl --disk-usage 2>&1

echo
echo "fin de la auditoría"

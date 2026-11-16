#!/bin/sh
# EL DIAGNÓSTICO DEL SERVIDOR, DE SOLO LECTURA.
#
#   ssh -i ~/.ssh/<LLAVE>.pem admin@<IP-DEL-SERVIDOR> 'sudo sh -s' \
#       < <REPO>/despliegue/diagnostico_servidor.sh > servidor-AAAAMMDD.txt
#
# NO SE INSTALA EN EL SERVIDOR: viaja por ssh y se lee por la entrada estándar. SOLO LEE: ningún comando de este archivo escribe un archivo,
# instala, reinicia, cambia un permiso ni toca la base más que con `SHOW` y `SELECT` de configuración. **NUNCA IMPRIME SECRETOS**: de `/etc/expe/env` salen los NOMBRES de las variables y nunca sus valores; de los respaldos, nombres,
# tamaños y permisos; de `authorized_keys`, la huella y el comentario de cada clave y nunca la clave; de la base, configuración y roles, ningún dato.
# Un comando que falla (porque algo no está instalado) no corta el diagnóstico: se dice y sigue. NO usa `read` ni nada que consuma la entrada,
# porque el propio script viaja por ella.
#
# Lo que sale se analiza después, sin tocar el servidor.

titulo() { echo; echo "== $1"; }
existe() { command -v "$1" || echo "(no está instalado: $1)"; }

echo "diagnóstico del servidor (solo lectura), $(date -u +%Y-%m-%dT%H:%M:%SZ), como $(id -un)"

titulo "1. sistema"
head -3 /etc/os-release
uname -srm
uptime
free -m
df -h /
if [ -f /var/run/reboot-required ]; then echo "PIDE REINICIO"; else echo "no pide reinicio"; fi
echo "actualizaciones pendientes (primeras 40):"; apt list --upgradable 2>&1 | head -40
echo "unattended-upgrades: instalado=$(dpkg -s unattended-upgrades 2>&1 | grep -c '^Status: install ok') activo=$(systemctl is-active unattended-upgrades) habilitado=$(systemctl is-enabled unattended-upgrades)"

titulo "2. puertos que escuchan y firewall local"
ss -tulpn
echo "-- ufw:"; existe ufw; ufw status verbose 2>&1 | head -30
echo "-- nftables:"; existe nft; nft list ruleset 2>&1 | head -60

titulo "3. ssh (configuración efectiva)"
sshd -T 2>&1 | grep -E '^(permitrootlogin|passwordauthentication|pubkeyauthentication|x11forwarding|maxauthtries|permitemptypasswords|allowusers|allowgroups|port|logingracetime|clientaliveinterval|kbdinteractiveauthentication) '

titulo "4. usuarios con shell, quién tiene sudo y las claves autorizadas (huella, no la clave)"
getent passwd | awk -F: '$7 !~ /(nologin|false|sync)$/ {print $1 ", home " $6 ", shell " $7}'
echo "-- grupo sudo:"; getent group sudo
echo "-- sudoers (sin comentarios):"; for f in /etc/sudoers /etc/sudoers.d/*; do [ -f "$f" ] && { echo "[$f]"; grep -vE '^[[:space:]]*(#|$)' "$f"; }; done
echo "-- sudo -l -U expe:"; sudo -l -U expe 2>&1 | head -10
for f in /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys; do
    [ -f "$f" ] || continue
    echo "[$f] claves: $(grep -cvE '^[[:space:]]*(#|$)' "$f"), dueño y permisos: $(stat -c '%U:%G %a' "$f")"
    ssh-keygen -lf "$f" 2>&1 | head -10
done

titulo "5. nginx (TLS y cabeceras; solo las directivas que importan)"
nginx -v 2>&1
nginx -T 2>&1 | grep -E 'ssl_protocols|ssl_ciphers|ssl_prefer_server_ciphers|add_header|server_tokens|ssl_stapling|limit_req|limit_conn|client_max_body_size|proxy_pass|listen |server_name'
echo "-- ¿el log enmascarado instalado es el del repo?"
git -C /opt/expe -c safe.directory=/opt/expe show origin/main:despliegue/nginx/expe-log.conf | diff - /etc/nginx/conf.d/expe-log.conf && echo "IGUAL"
echo "-- ¿el sitio de nginx instalado pisa X-Real-IP como el del repo? (certbot le agrega el TLS, así que se comparan solo las líneas proxy_set_header)"
SITIO_REPO=$(git -C /opt/expe -c safe.directory=/opt/expe show origin/main:despliegue/nginx/expe.conf | grep -E '^[[:space:]]*proxy_set_header' | sed 's/[[:space:]][[:space:]]*/ /g')
SITIO_INSTALADO=$(grep -hE '^[[:space:]]*proxy_set_header' ${SITIO_NGINX:-/etc/nginx/sites-available/expe.conf} | sed 's/[[:space:]][[:space:]]*/ /g')
[ "$SITIO_REPO" = "$SITIO_INSTALADO" ] && echo "IGUAL" || echo "DISTINTO"
echo "-- líneas proxy_set_header X-Real-IP en el instalado (tiene que dar 1):"
grep -cE '^[[:space:]]*proxy_set_header[[:space:]]+X-Real-IP[[:space:]]+\$remote_addr;' ${SITIO_NGINX:-/etc/nginx/sites-available/expe.conf}
echo "-- ¿quién escucha el puerto de la aplicación?"; ss -ltnp | grep -E ':5000|gunicorn'

titulo "6. Postgres (configuración y roles; ningún dato)"
psql --version
runuser -u postgres -- psql -Atc "select version()"
runuser -u postgres -- psql -Atc "show listen_addresses"
runuser -u postgres -- psql -Atc "show ssl"
runuser -u postgres -- psql -Atc "show password_encryption"
runuser -u postgres -- psql -Atc "show log_connections"
runuser -u postgres -- psql -Atc "show max_connections"
echo "-- pg_hba (sin contraseñas: la vista no las tiene):"
runuser -u postgres -- psql -Atc "select type, database, user_name, address, auth_method from pg_hba_file_rules"
echo "-- roles:"
runuser -u postgres -- psql -Atc "select rolname, rolsuper, rolcreaterole, rolcreatedb, rolcanlogin from pg_roles where rolname !~ '^pg_'"
echo "-- el rol que usa la aplicación (solo el nombre, de DATABASE_URL):"
sed -n 's/^DATABASE_URL=[a-z+]*:\/\/\([^:@\/]*\).*/\1/p' /etc/expe/env

titulo "7. versiones"
python3 --version
/opt/expe/.venv/bin/python --version
echo "-- paquetes de la aplicación (nombre==versión):"; /opt/expe/.venv/bin/python -m pip list --format=freeze 2>&1 | head -80

titulo "8. permisos de lo que importa"
stat -c '%U:%G %a %n' /opt/expe /opt/expe/despliegue/desplegar.sh /opt/expe/despliegue/volver.sh /etc/expe/env /var/lib/expe /var/lib/postgresql/respaldos /var/log/nginx
echo "-- lo que root ejecuta desde /opt/expe/despliegue (dueño y permisos):"; find /opt/expe/despliegue -maxdepth 1 -type f -name '*.sh' -printf '%u:%g %m %p\n'
echo "-- escribible por todos dentro de /opt/expe (tiene que estar vacío):"; find /opt/expe -xdev -perm -0002 -not -type l | head -20
echo "-- los NOMBRES de las variables de /etc/expe/env (nunca los valores):"; sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' /etc/expe/env
echo "-- respaldos (nombre, tamaño y permisos):"; ls -l /var/lib/postgresql/respaldos | tail -12
echo "-- binarios con setuid:"; find / -xdev -perm -4000 -type f | head -40

titulo "9. units, timers y su endurecimiento"
systemctl list-units 'expe-*' --no-pager
systemctl list-timers --no-pager
# Todas las units de servicio de expe que systemd conoce, y no una lista a mano que se queda corta. La instancia
# `expe-caido@expe-web.service` va aparte: es una plantilla y puede no estar cargada.
{ systemctl list-units 'expe-*' --all --type=service --plain --no-legend --no-pager | cut -d' ' -f1; echo expe-caido@expe-web.service; } | sort -u | while read -r u; do
    echo "$u: $(systemctl show "$u" -p NoNewPrivileges -p PrivateTmp -p ProtectHome -p ProtectSystem -p User | tr '\n' ' ')"
done

echo "-- versiones de los paquetes que importan:"
dpkg-query -W -f='${Package} ${Version}\n' nginx postgresql libssl3 python3 openssh-server 2>&1
echo "-- ¿arrancan solos después de un reinicio? (is-enabled):"
for u in expe-web expe-telegram nginx postgresql ufw; do echo "$u: $(systemctl is-enabled $u 2>&1)"; done
systemctl list-unit-files 'expe-*.timer' --no-pager
echo "-- ¿hay un reinicio pendiente? (los paquetes que lo piden):"
cat /var/run/reboot-required.pkgs 2>&1
echo "-- dueño y permisos de /etc/expe y del env de solo lectura:"
stat -c '%U:%G %a %n' /etc/expe /etc/expe/lectura.env 2>&1
echo "-- ¿escucha el puerto 5355 (LLMNR)? (tiene que estar vacío):"
ss -tulpn | grep 5355

titulo "10. cron"
ls -l /etc/cron.d /var/spool/cron/crontabs
for u in root expe admin; do echo "[crontab de $u]"; crontab -l -u "$u" 2>&1 | grep -vE '^[[:space:]]*(#|$)'; done

titulo "11. fail2ban o similar"
existe fail2ban-client
systemctl is-active fail2ban
fail2ban-client status 2>&1 | head -10

titulo "12. journal (retención)"
journalctl --disk-usage
grep -hE '^(Storage|SystemMaxUse|MaxRetentionSec|RuntimeMaxUse)' /etc/systemd/journald.conf /etc/systemd/journald.conf.d/*

echo; echo "fin del diagnóstico"

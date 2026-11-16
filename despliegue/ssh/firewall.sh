#!/bin/sh
# EL FIREWALL DE LA MÁQUINA. Idempotente: correrlo de más no cuesta nada.
#
#   sudo sh despliegue/ssh/firewall.sh
#
# Sin esto la máquina no tiene firewall propio: `iptables` con política ACCEPT
# en INPUT y `ufw` sin instalar, y el `5355` de systemd-resolved contesta desde
# afuera.
#
# EL FIREWALL DEL PROVEEDOR ES OTRA COSA Y VIVE AFUERA DE LA MÁQUINA. Este no depende de
# aquel: son dos capas y la de acá es la que podemos ver y versionar.
#
# EL 22 SE ABRE ANTES DE PRENDER, y no es un detalle de orden: al revés uno
# queda afuera de su propio servidor y la única salida es la consola web.
set -eu

[ "$(id -u)" = 0 ] || { echo "va con sudo" >&2; exit 1; }

command -v ufw > /dev/null || {
    echo "instalando ufw"
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ufw > /dev/null
}

ufw default deny incoming > /dev/null
ufw default allow outgoing > /dev/null
ufw allow 22/tcp  > /dev/null      # ssh: PRIMERO
ufw allow 80/tcp  > /dev/null      # certbot valida por HTTP-01 y el redirect
ufw allow 443/tcp > /dev/null
ufw --force enable > /dev/null
systemctl enable -q ufw 2>/dev/null || true

# LA VERIFICACIÓN NO ES `ufw status`, igual que la del log no es `nginx -t`: eso
# dice qué reglas hay cargadas. Lo que importa es que una conexión nueva entre y
# que lo que no se abrió esté cerrado, y eso se prueba DESDE AFUERA:
#
#   ssh -i <llave> admin@<ip> 'echo entro'
#   nc -z -w 3 <ip> 5355 && echo abierto || echo cerrado

echo "--- reglas:"
ufw status verbose | sed 's/^/  /'
echo "--- lo que escucha hacia afuera (todo lo que no sea 22/80/443 queda tapado"
echo "    por el firewall, pero conviene ver qué hay):"
ss -tlnH | awk '$4 !~ /127.0.0.1|\[::1\]/ {print "  " $4}' | sort -u

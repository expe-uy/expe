# nginx y TLS

Config versionada acá, igual que las units: **configurar a mano en
el servidor es cómo se pierde todo esto al cambiar de máquina.**

## Los dos archivos, y por qué son dos

| archivo | va a | qué hace |
|---|---|---|
| `expe-log.conf` | `/etc/nginx/conf.d/` | el log enmascarado, para TODO el servidor |
| `expe.conf` | `/etc/nginx/sites-available/` | el sitio, solo HTTP: certbot le agrega el TLS |

**Están separados porque certbot reescribe el del sitio:** `certbot --nginx`
agrega un server de puerto 80 para el redirect, y un enmascarado escrito adentro
de `expe.conf` no lo alcanzaría.

Lo que un bloque hereda del nivel http (`expe-log.conf`) es el `access_log off;`:
un pedido al puerto 80 (el del redirect y el del `return 404`) no queda
registrado en ningún archivo de `/var/log`, así que un token en una dirección
`http://` no llega al log. El bloque del 443 registra **porque declara el suyo
propio**, con el formato enmascarado. De ahí salen dos cosas:

- un bloque nuevo que declare su propio `access_log` **sin** el formato
  `sin_token` no queda protegido por nada de `conf.d`;
- y si alguien saca el `access_log` del bloque del 443 por parecer repetido, ese
  bloque pasa a heredar y **el sitio deja de registrar accesos**, sin que nada
  falle.

## La instalación

`desplegar.sh` reinstala `expe-log.conf` cuando cambia (con `nginx -t` y vuelta al anterior si falla). Lo de abajo es para
una máquina nueva.

    sudo cp expe-log.conf /etc/nginx/conf.d/
    sudo cp expe.conf /etc/nginx/sites-available/
    sudo ln -sf /etc/nginx/sites-available/expe.conf /etc/nginx/sites-enabled/
    sudo rm -f /etc/nginx/sites-enabled/default
    sudo nginx -t && sudo systemctl reload nginx

    # recién con el DNS resolviendo: certbot valida por HTTP-01
    sudo certbot --nginx -d expe.com.uy -d www.expe.com.uy \
        --non-interactive --agree-tos -m <contacto> --redirect

Después de certbot, `sites-available/expe.conf` **queda modificado en el
servidor** y ya no coincide con este archivo. Es esperado: lo de acá es el
punto de partida, no el estado final. La renovación la hace `certbot.timer`
solo.

## La verificación que hay que hacer, y no es `nginx -t`

`nginx -t` dice que la config parsea. Lo que importa es que el token no quede
escrito, y eso se comprueba pidiendo una URL con un token falso y buscándolo
después en `/var/log` entero:

    M="ZZ$(date +%s)ZZ"
    curl -s -o /dev/null "https://expe.com.uy/v/$M"
    curl -s -o /dev/null "http://expe.com.uy/v/$M" # el redirect también
    F=$(mktemp)
    printf '%s\n' "$M" > "$F"
    sudo grep -rlF -f "$F" /var/log/; rm -f "$F"

Tiene que no devolver nada. **Y se hace una marca por cada familia de ruta con
token: salen del código** (`/v/`, `/b/`, `/s/`, `/e/`, `/borrar/`,
`/alta/verificar/`, `/edictos/alta/verificar/`: son 7 familias). Se hace por HTTP y por HTTPS: ningún archivo de `/var/log` las tiene que contener.

**La marca va por archivo y no como argumento**:
`sudo` registra los comandos que ejecuta, así que `sudo grep <marca>` escribe
la marca en el journal y el chequeo se autoensucia.

Dos cosas que solo esta prueba muestra y que leyendo la config no se ven:

- Los `access_log` del mismo nivel en nginx son **aditivos, no
  sustitutivos**. Declarar el enmascarado no reemplaza al de `nginx.conf`:
  escriben los dos. Por eso `expe-log.conf` hace `access_log off;` primero.
- El bloque de redirect que agrega certbot no tiene log propio.

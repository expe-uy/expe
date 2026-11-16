# Restaurar expe

**Estado: NO ensayado.** El ensayo se hace en una sesión atendida, sobre una copia y nunca sobre producción; el tiempo que tarde (RTO) se anota abajo cuando exista. Hasta entonces, **los tiempos de este documento no existen**: no se prometen.

Hay dos caminos y sirven para cosas distintas:
- **A. Desde una instantánea del proveedor de la máquina:** se pierde la máquina entera (disco roto, servidor inalcanzable). Trae TODO: código, base, `/etc/expe/env`, units.
- **B. Desde la copia diaria de la base:** la máquina anda pero la base se dañó o se perdió. Trae SOLO la base.

## Qué puede salir mal con una copia (leer antes de A)
**Una instancia restaurada desde una instantánea arranca como una segunda producción:** trae el token del bot, las credenciales de SES y las units habilitadas. Dos procesos con el mismo token de Telegram se roban los mensajes (el bot recibe errores `409`). Lo frena la guarda por instancia (`maquina.exigir_instancia()`): `INSTANCIA_QUE_MANDA` en `/etc/expe/env` declara el `instance-id` de producción, y las siete units que hablan hacia afuera (`expe-telegram`, `expe-sender`, `expe-worker`, `expe-edictos`, `expe-edictos-noche`, `expe-edictos-pedidas`, `expe-resumen`) salen con código 3 si el `instance-id` de la máquina no coincide. **`expe-web` no se frena**: nadie llega a una copia mientras el DNS no apunte a ella.

## A. Levantar expe desde una instantánea
1. **En la consola de tu proveedor:** la instancia → sus instantáneas → la última → crear una instancia nueva a partir de ella. Elegir la misma zona y el mismo plan. **Anotar la hora de inicio** (para el RTO) y la IP pública nueva.
   *Tiene que dar:* una instancia nueva en estado «Running».
2. **Entrar a la copia** con la misma llave y la IP nueva:
   `ssh -i ~/.ssh/<LLAVE>.pem admin@<IP-NUEVA>`
3. **Comprobar que la guarda frena** (solo si la instalación declaró `INSTANCIA_QUE_MANDA`; si no, **apagá las siete units que hablan hacia afuera antes de seguir**: `sudo systemctl disable --now expe-sender.timer expe-worker.timer expe-resumen.timer expe-edictos.timer expe-edictos-noche.timer expe-edictos-pedidas.timer expe-telegram`) (si es una prueba, tiene que frenar; si es el reemplazo real, ver el paso 6):
   `sudo systemctl status expe-telegram --no-pager` → *tiene que dar* `failed` o `inactive`, con «no se manda nada» en el journal (`sudo journalctl -u expe-telegram -n 5 --no-pager`).
4. **Comprobar la base y el código:**
   `sudo -u postgres psql -Atc "select count(*) from information_schema.tables where table_schema = 'public'"` → *el mismo número que producción*.
   `sudo -u expe git -C /opt/expe -c safe.directory=/opt/expe log -1 --format=%h` → *el commit de la instantánea*.
5. **Traer lo que cambió desde la instantánea:** `sudo sh /opt/expe/despliegue/desplegar.sh` (ver `despliegue/README.md`, «Desplegar»). *Tiene que decir* «desplegado: … -> …» o «nada que desplegar».
6. **SOLO si esta copia reemplaza a producción de verdad:** declarar la instancia nueva. Leer el id de la máquina (`TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 60")` y después `curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/instance-id`), ponerlo como `INSTANCIA_QUE_MANDA` en `/etc/expe/env` (a mano, sin pegar el archivo en ningún chat) y volver a prender las siete units que el paso 3 apagó o frenó: `sudo systemctl enable --now expe-sender.timer expe-worker.timer expe-resumen.timer expe-edictos.timer expe-edictos-noche.timer expe-edictos-pedidas.timer expe-telegram` y `sudo systemctl restart expe-telegram expe-sender expe-worker`. **Con la producción vieja apagada**: dos producciones a la vez repiten avisos.
   *Tiene que dar:* `systemctl is-active expe-sender.timer expe-worker.timer expe-resumen.timer expe-edictos.timer expe-edictos-noche.timer expe-edictos-pedidas.timer expe-telegram` → `active` en los siete renglones.
7. **Apuntar el DNS:** en el panel de tu registrador de dominios, cambiar el registro A de `<tu-dominio>` y de `www` a la IP nueva. **Anotar el TTL que tenía el registro ANTES de cambiarlo:** es lo que tarda el cambio en verse, y es la parte del RTO que no controlamos.
8. **Probar desde afuera:** `curl -s https://<tu-dominio>/salud` → *tiene que dar* `"al_dia":true` y el commit esperado. Si el certificado no es válido en la IP nueva, hay que sacarlo de nuevo con certbot (ver `despliegue/nginx/README.md`).

## B. Levantar la base desde la copia diaria
1. **Bajar el último volcado a una máquina tuya** (el destino cifrado es el que configuraste para `expe-dump.timer`, con `rclone`; su configuración vive en `/etc/expe/rclone.conf` del servidor y tiene que estar también guardada fuera de él):
   `rclone copyto "expe-cifrado:volcados-servidor/$(rclone lsf expe-cifrado:volcados-servidor/ | sort | tail -n 1)" /tmp/expe-restaurar.dump`
2. **Comprobar que se lee:** `pg_restore --list /tmp/expe-restaurar.dump | grep -c 'TABLE DATA'` → *tiene que dar* el número de tablas del esquema (el mismo que `grep -ci '^create table' db/schema.sql`).
3. **Subirlo al servidor y restaurarlo en una base NUEVA, nunca encima de la que anda:**
   `sudo -u postgres createdb expe_restaurada`
   `sudo -u postgres pg_restore --no-owner -d expe_restaurada /tmp/expe-restaurar.dump`
   *Tiene que dar:* nada (sin errores). El volcado se hizo con `--no-owner`, así que no depende de los roles de producción.
4. **Comprobar:** `sudo -u postgres psql -d expe_restaurada -Atc "select count(*) from information_schema.tables where table_schema = 'public'"` → *el mismo número que el paso 2*.
5. **Reemplazar la base de producción** (solo si la de producción está perdida; es lo único irreversible de este documento): parar los procesos que la usan, renombrar la base dañada (nunca borrarla) y la restaurada pasa a ser la de producción, y volver a levantar. Los comandos exactos los decide quien lo hace mirando el estado real; **no se escriben acá porque dependen de qué falló**.
6. **Borrar el volcado local** (`rm /tmp/expe-restaurar.dump`): tiene datos reales.

## RTO medido
*(Se completa después del ensayo.)* Instantánea → instancia nueva «Running»: ___. Instancia lista → `/salud` bueno con la IP nueva: ___. TTL del DNS: ___. Total: ___.

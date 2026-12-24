# Restaurar expe

**Estado: la parte A se ensayó una vez, sin IP fija, sin abrir el 443 y sin tocar el DNS; la parte B no se ensayó.** Los ensayos se hacen en una sesión atendida, sobre una copia y nunca sobre producción. Lo medido está abajo, en «RTO medido»; lo que no está medido **no se promete**.

Hay dos caminos y sirven para cosas distintas:
- **A. Desde una instantánea del proveedor de la máquina:** se pierde la máquina entera (disco roto, servidor inalcanzable). Trae TODO: código, base, `/etc/expe/env`, units.
- **B. Desde la copia diaria de la base:** la máquina anda pero la base se dañó o se perdió. Trae SOLO la base.

## Qué puede salir mal con una copia (leer antes de A)
**Una instancia restaurada desde una instantánea arranca como una segunda producción:** trae el token del bot, las credenciales de SES y las units habilitadas. Dos procesos con el mismo token de Telegram se roban los mensajes (el bot recibe errores `409`). Lo frena la guarda por instancia (`maquina.exigir_instancia()`): `INSTANCIA_QUE_MANDA` en `/etc/expe/env` declara el `instance-id` de producción, y las siete units que hablan hacia afuera (`expe-telegram`, `expe-sender`, `expe-worker`, `expe-edictos`, `expe-edictos-noche`, `expe-edictos-pedidas`, `expe-resumen`) salen con código 3 si el `instance-id` de la máquina no coincide. **`expe-web` no se frena**: nadie llega a una copia mientras el DNS no apunte a ella.

## A. Levantar expe desde una instantánea
1. **En la consola de tu proveedor:** la instancia → sus instantáneas → la última → crear una instancia nueva a partir de ella. Elegir la misma zona y el mismo plan. **Anotar la hora de inicio** (para el RTO) y la IP pública nueva.
   *Tiene que dar:* una instancia nueva en estado «Running». Al arrancar, las units ya corren solas: la guarda frena las siete que hablan hacia afuera (paso 4) y cada una que falla dispara su `OnFailure=` (paso 3).
2. **Entrar a la copia** con la misma llave y la IP nueva:
   `ssh -i ~/.ssh/<LLAVE>.pem admin@<IP-NUEVA>`
   *Sin la llave a mano* (anduvo en el ensayo): desde CloudShell de la misma región, `aws lightsail get-instance-access-details --instance-name <NOMBRE> --protocol ssh` da una llave temporal y el certificado para entrar. Borrar esas credenciales al terminar.
3. **Apagar los timers antes de mirar nada:**
   `sudo systemctl stop 'expe-*.timer'`
   *Tiene que dar:* `systemctl list-timers 'expe-*' --no-pager` → `0 timers listed.`
   Por qué: una instantánea trae los timers activos. Cada disparo de una unit frenada por la guarda falla y su `OnFailure=` corre `expe-caido@`, que manda «terminó con error» **por el bot de alertas, sin pasar por la guarda**: en una copia es ruido que se confunde con una caída de producción. Además, `expe-vigia.timer` (cada 5 minutos) avisaría que el bot no recibe, y `expe-dump.timer` subiría un volcado de la copia a `volcados-servidor/` con fecha más nueva que el de producción, y el paso 1 de B tomaría ese. Este paso no evita los avisos del arranque (paso 1): esos salen antes de que se pueda entrar, y hay que contar con ellos al mirar el bot de alertas.
4. **Comprobar que la guarda frena** (solo si la instalación declaró `INSTANCIA_QUE_MANDA`; si no, **apagá las siete units que hablan hacia afuera antes de seguir**: `sudo systemctl disable --now expe-sender.timer expe-worker.timer expe-resumen.timer expe-edictos.timer expe-edictos-noche.timer expe-edictos-pedidas.timer expe-telegram`) (si es una prueba, tiene que frenar; si es el reemplazo real, ver el paso 9):
   `sudo systemctl status expe-telegram --no-pager` → *tiene que dar* `failed` o `inactive`, y en el journal (`sudo journalctl -u expe-telegram -n 5 --no-pager`) la línea de la guarda: «Esta instancia es '…' y INSTANCIA_QUE_MANDA declara '…': no corre. Si es una copia restaurada, así tiene que ser; …».
5. **Comprobar la base y el código:**
   `sudo -u postgres psql -d expe -Atc "select count(*) from information_schema.tables where table_schema = 'public'"` → *el mismo número que producción* (39 en el ensayo). **Con `-d expe`**: sin eso `psql` consulta la base `postgres` y da 0, un falso rojo.
   `sudo -u expe git -C /opt/expe -c safe.directory=/opt/expe log -1 --format=%h` → *el commit de la instantánea*.
   `curl -s http://127.0.0.1:5000/salud` (desde adentro de la copia, directo a la app) → *tiene que dar* `"al_dia":true`.
6. **Traer lo que cambió desde la instantánea:** `sudo sh /opt/expe/despliegue/desplegar.sh` (ver `despliegue/README.md`, «Desplegar»). *Tiene que decir* «desplegado: … -> …» o «nada que desplegar».
7. **SOLO si esta copia reemplaza a producción de verdad: abrir el 443.** Una instancia nueva desde una instantánea trae el firewall con solo el 22 y el 80 abiertos, así que desde afuera el sitio no contesta por https. En la consola: la instancia → «Networking» → «IPv4 Firewall» → agregar HTTPS (TCP 443). O por CLI:
   `aws lightsail open-instance-public-ports --instance-name <NOMBRE> --port-info fromPort=443,toPort=443,protocol=TCP --region <REGION>`
   *Tiene que dar:* `aws lightsail get-instance-port-states --instance-name <NOMBRE> --region <REGION>` lista el 443 como `open`. En un ensayo **no se abre**: la copia tiene datos reales.
8. **SOLO si reemplaza a producción: pasarle la IP fija.** Con la producción vieja apagada, en la consola: «Networking» → la IP estática → desasignarla de la instancia vieja y asignarla a la nueva. O por CLI:
   `aws lightsail detach-static-ip --static-ip-name <IP-FIJA> --region <REGION>` y después `aws lightsail attach-static-ip --static-ip-name <IP-FIJA> --instance-name <NOMBRE> --region <REGION>`
   *Tiene que dar:* `aws lightsail get-static-ip --static-ip-name <IP-FIJA> --region <REGION>` con `"attachedTo": "<NOMBRE>"`. Con la IP fija en la nueva, el registro A no cambia y el paso 10 no hace falta. En un ensayo **no se asigna**.
9. **SOLO si reemplaza a producción: declarar la instancia nueva.** Leer el id de la máquina (`TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 60")` y después `curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/instance-id`), ponerlo como `INSTANCIA_QUE_MANDA` en `/etc/expe/env` (a mano, sin pegar el archivo en ningún chat) y volver a prender lo que los pasos 3 y 4 apagaron o frenaron: `sudo systemctl enable --now expe-sender.timer expe-worker.timer expe-resumen.timer expe-edictos.timer expe-edictos-noche.timer expe-edictos-pedidas.timer expe-telegram`, `sudo systemctl start $(systemctl list-unit-files 'expe-*.timer' --state=enabled --no-legend | awk '{print $1}')` y `sudo systemctl restart expe-telegram expe-sender expe-worker`. **Con la producción vieja apagada**: dos producciones a la vez repiten avisos.
   *Tiene que dar:* `systemctl is-active expe-sender.timer expe-worker.timer expe-resumen.timer expe-edictos.timer expe-edictos-noche.timer expe-edictos-pedidas.timer expe-telegram` → `active` en los siete renglones, y `systemctl list-timers 'expe-*' --no-pager` con los mismos timers que producción.
10. **Apuntar el DNS (solo si no se pudo pasar la IP fija en el paso 8):** en el panel de tu registrador de dominios, cambiar el registro A de `<tu-dominio>` y de `www` a la IP nueva. **Anotar el TTL que tenía el registro ANTES de cambiarlo:** es lo que tarda el cambio en verse, y es la parte del RTO que no controlamos.
11. **Probar desde afuera:** `curl -s https://<tu-dominio>/salud` → *tiene que dar* `"al_dia":true` y el commit esperado. Si el certificado no es válido en la IP nueva, hay que sacarlo de nuevo con certbot (ver `despliegue/nginx/README.md`).

**Al terminar un ensayo:** borrar la instancia de prueba y comprobar en la lista de instancias que quedó solo la de producción.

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
**Parte A, ensayo** (instantánea automática de esa madrugada, mismo plan, sin IP fija; hora de Uruguay): clic en crear la instancia ~18:56:30; «Running» 18:57; units arrancadas y la guarda disparada 18:58:00; primer `/salud` bueno desde adentro de la copia 19:01:23 (`al_dia:true`, `atraso_minutos:0.0`). **De la instantánea a servicios arriba: unos 2 minutos.** La guarda frenó `expe-telegram`, `expe-sender` y `expe-worker` sin mandar nada; la base dio 39 tablas, igual que el respaldo. Pérdida máxima de datos por este camino: hasta un día (una instantánea por noche).

**Falta medir, y hasta entonces no hay RTO completo:** abrir el 443 y pasar la IP fija (pasos 7 y 8), el TTL del registro A (paso 10), `/salud` desde afuera (paso 11) y la parte B entera.

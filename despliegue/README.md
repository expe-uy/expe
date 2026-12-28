# Cómo se despliega, se vuelve atrás y se restaura

Esta carpeta tiene todo lo que hace falta para poner expe en un servidor Linux, actualizarlo, volver atrás y levantarlo de nuevo. Este documento es la guía; los detalles de cada guion están en su encabezado.

| para… | mirá |
|---|---|
| desplegar una versión nueva | «Desplegar» y `desplegar.sh` |
| volver atrás | «Volver atrás» y `volver.sh` |
| decidir si una migración se puede deshacer | `MIGRACIONES.md` |
| levantar el servidor desde cero o desde una copia | `RESTAURAR.md` |
| operar a mano | «Operar el servidor» |

**Palabras que se usan en esta guía.** *Units* y *timers*: archivos de systemd (`systemd/`); un timer arranca su unit de cero en cada corrida. *Workers*: los dos procesos de `gunicorn` de la web (no los timers). *La tanda*: la corrida de los edictos (`expe-edictos-noche.timer`). *El archivo* o *la ventana* de edictos: las publicaciones diarias del Poder Judicial que se guardan en disco, y los meses que cubren. *El vigía*: el timer que consulta `/salud` y avisa si algo cae. *La prueba de trabajo* y *la suma*: filtros contra los programas automáticos en dos formularios, cuyas fichas firma `firmas.py`. *R8*: la regla del proyecto de no construir un índice de nombres de personas (ver `ARQUITECTURA.md`). *El freno del CI*: ver «Desplegar».

## Primera instalación

Una instalación desde cero, en un servidor Debian 13, en este orden. Los nombres de usuario y de rol son los que esperan las units y los guiones.

1. **Paquetes:** `sudo apt install postgresql nginx certbot python3-certbot-nginx git python3-venv`.
2. **Usuario y carpetas:** un usuario de sistema `expe` (sin shell de login) dueño de `/opt/expe` y de `/var/lib/expe` (con `/var/lib/expe/edictos` para el archivo de edictos y `/var/lib/expe/ssh` para la llave de despliegue); `/etc/expe/` de root, para el archivo de entorno.
3. **El código:** una *deploy key* de solo lectura del repositorio, en `/var/lib/expe/ssh/`; `sudo -u expe git clone <url-del-repositorio> /opt/expe` usándola (`core.sshCommand` en el repositorio apunta a la llave). Después, `desplegar.sh` solo hace `fetch` y `merge --ff-only` sobre ese clon.
4. **El entorno de Python:** `sudo -u expe python3 -m venv /opt/expe/.venv && sudo -u expe /opt/expe/.venv/bin/pip install -r /opt/expe/requirements.txt`.
5. **La base de datos**, como `postgres` (el rol de sistema, que es también quien corre las migraciones y queda dueño de las tablas). Los roles de conexión van **con login** y sin contraseña: Postgres autentica por el socket con `peer`, o sea por el usuario del sistema del mismo nombre, así que un rol `nologin` no puede conectarse. La aplicación comprueba al arrancar que tiene permiso sobre todas las tablas, y sin ellos no arranca:

```sql
create role expe login nosuperuser nocreatedb nocreaterole;
create role expe_lectura login nosuperuser nocreatedb nocreaterole;
create database expe;
\c expe
grant connect on database expe to expe, expe_lectura;
grant usage on schema public to expe, expe_lectura;
alter default privileges for role postgres in schema public grant select, insert, update, delete on tables to expe;
alter default privileges for role postgres in schema public grant usage, select on sequences to expe;
alter default privileges for role postgres in schema public grant select on tables to expe_lectura;
```

   Después se carga el esquema como `postgres` (`psql -d expe -f db/schema.sql`), que ya incluye todas las migraciones (`desplegar.sh` comprueba contra la base cuáles faltan), y se dan los permisos sobre lo que ya existe: `grant select, insert, update, delete on all tables in schema public to expe; grant usage, select on all sequences in schema public to expe; grant select on all tables in schema public to expe_lectura;`. En la instalación de referencia las tablas son del rol `admin` (sin login), y por eso los volcados de esa base lo nombran: `admin` hace falta para restaurar uno de esos volcados (y la suite lo crea igual que el CI); en una instalación nueva el dueño de lo que carga el esquema es `postgres`. El socket de Postgres y el usuario de sistema `expe_lectura` (para `systemd-run --uid=expe_lectura`, ver «Operar») también se crean aparte.
6. **El entorno de producción:** `/etc/expe/env` (ver «Variables»), con `DATABASE_URL` por el socket (`postgresql:///expe`), `BASE_URL`, `TELEGRAM_TOKEN`, `REMITENTE`, `EDICTOS_ARCHIVO=/var/lib/expe/edictos` y `EXPE_CLAVE_FIRMAS`; permisos `600` y dueño `root` (systemd lo lee como root, y un archivo que `expe` pueda escribir sería una escalada a root en el próximo despliegue).
7. **nginx y el certificado:** ver `nginx/README.md` (dos archivos, y `certbot --nginx` cuando el DNS ya resuelva).
8. **Las units:** copiar `systemd/expe-*` a `/etc/systemd/system/`, `systemctl daemon-reload` y habilitar `expe-web`, `expe-telegram` y los timers que lista `systemd/README.md`, que es la única lista; **los timers de edictos no se habilitan hasta que se decide prender edictos** (ver «Edictos»), y `expe-dump.timer` y `expe-recursos.timer` se habilitan aparte.
9. **La guarda de copias** (opcional, solo en un proveedor que dé un identificador de instancia en su metadata, como AWS): ver «Una copia no puede mandar». Sin ella, una copia restaurada arranca como una segunda producción y hay que apagar sus timers a mano antes de encenderla.
10. **Comprobar:** `curl -s http://127.0.0.1:5000/salud` da 200 con el commit instalado, y `systemctl list-timers 'expe-*'` muestra la próxima corrida en la hora de Montevideo.

A partir de acá, cada actualización es `desplegar.sh`.

## Qué hay en el servidor

| | |
|---|---|
| sistema | Debian 13, con Postgres 17 y systemd 257 del propio sistema (`apt`, sin repositorios de terceros) |
| código | `/opt/expe`, de `expe:expe`, con su propio `.venv`; llega por `git` (ver «Desplegar») |
| entorno | `/etc/expe/env`, permisos `600`, fuera del repositorio; es un archivo de líneas `CLAVE=valor` que **no se ejecuta como script** |
| web | `expe-web` (gunicorn con dos workers) detrás de nginx (`nginx/`) |
| bot | `expe-telegram` |
| procesos periódicos | timers de systemd en `systemd/`: `worker`, `sender`, `inactividad`, `resumen`, `mantenimiento`, `recursos`, `edictos`, `edictos-noche`, `edictos-pedidas`, `vigia`, `reintento-pj` y `dump` |
| avisos de falla | `OnFailure=expe-caido@%n.service` en cada unit |

Los timers llevan la zona horaria pegada al `OnCalendar` y exigen systemd 252 o más: en uno más viejo la zona se ignora **en silencio** y los timers disparan en la hora del servidor. Para comprobar un servidor nuevo:

```bash
cat /etc/os-release; psql --version; systemctl --version | head -1
```

### Variables de `/etc/expe/env`

Siempre hacen falta `DATABASE_URL`, `BASE_URL` (la dirección pública, con `https`), `REMITENTE` (quien firma los correos), `TELEGRAM_TOKEN` (el del bot de producción: sin él el bot no anda) y `EXPE_CLAVE_FIRMAS`; también las credenciales del servicio de correo (Amazon SES) en el entorno de las units que mandan. El resto depende de lo que se prenda; el ejemplo comentado está en `.env.example`.

**`EXPE_CLAVE_FIRMAS`** firma las fichas de la prueba de trabajo de la búsqueda de edictos y de la suma del formulario de contacto (`firmas.py`). **La web no arranca sin ella**, y `desplegar.sh` lo comprueba antes del respaldo y de tocar el código: si falta la línea o tiene menos de 64 caracteres, sale con `NO: falta EXPE_CLAVE_FIRMAS` y no cambia nada (el valor no se imprime nunca). Se genera **una sola vez**, sin mostrarla:

```bash
openssl rand -hex 32 | sed 's/^/EXPE_CLAVE_FIRMAS=/' | sudo tee -a /etc/expe/env >/dev/null && sudo chmod 600 /etc/expe/env && sudo chown root:root /etc/expe/env
```

Para comprobar que quedó: `sudo grep -c '^EXPE_CLAVE_FIRMAS=' /etc/expe/env` da `1`. Cambiarla invalida las fichas en vuelo y es inofensivo (la persona vuelve a enviar el formulario). Los dos workers leen la misma clave.

Otras variables que se usan:

- `ALERTAS_TELEGRAM_TOKEN` y `ALERTAS_CHAT_ID`: el bot y el chat por donde avisa el vigía. Sin ellas el vigía muere al arrancar. El token no pasa por ninguna conversación ni se imprime.
- `EDICTOS_ACTIVO_PRODUCCION=AAAA-MM-DD`: prende el seguimiento de edictos desde esa fecha (ver «Edictos»). El proceso no arranca si la fecha no se lee, si es futura o si convive con `EDICTOS_ACTIVO_PRUEBA`. Se apaga borrando la línea y reiniciando.
- `EDICTOS_ARCHIVO`: la carpeta del archivo de publicaciones de edictos; sin ella el código usa `local/edictos` dentro de `/opt/expe`, que **no** es donde mira el freno de los derivados de `desplegar.sh` (`/var/lib/expe/edictos`). Se declara siempre.
- `MAQUINA_QUE_MANDA` e `INSTANCIA_QUE_MANDA`: ver «Una copia no puede mandar».
- `ADMIN_EMAIL`, `VIGIA_URL`, `SES_SNS_TOPIC_ARN`, `HEALTHCHECKS_PING_KEY`: según se use el resumen diario, el vigía, los rebotes de correo y el latido externo de los timers (`systemd/README.md`).
- `/etc/expe/lectura.env`: el archivo de entorno del rol de solo lectura; lleva solo el `DATABASE_URL` del socket para `expe_lectura`.
- `ATAQUES_CLAVE_PUBLICA_ARCHIVO` (por omisión `/etc/expe/ataques.pub`): la clave pública con que se cifra el registro de ataques. Sin ella no se guarda nada.

## El orden: la base va primero

Una migración que agrega algo que el código nuevo lee tiene que estar aplicada **antes** de desplegar ese código. Por ejemplo, el resumen diario lee las tablas de edictos sin preguntar si el seguimiento está prendido: contra una base sin ellas falla con `relation "..." does not exist`, y como el resumen es el único canal de alertas, el despliegue apagaría justo lo que avisa si algo salió mal.

Eso **no se arregla con una guarda defensiva** en el resumen: escondería un despliegue a medias, que es lo que hay que ver. El correo que no llega es la señal.

## Desplegar

```bash
sudo sh /opt/expe/despliegue/desplegar.sh
```

Lo corre una persona con `sudo`, en el servidor. Hace, en este orden:

1. **Los frenos**, todos antes de tocar nada: el catálogo de mutaciones (abajo), `EXPE_CLAVE_FIRMAS`, las migraciones que llegan (frena y pide `--migrar` o aplicarlas antes), las units, los textos de usuario (`--con-textos`), las dependencias (`--dependencias-instaladas`) y los derivados del archivo de edictos de cada publicación. Todo contra el diff crudo de `origin/main`.
2. **Una copia legible de la base** (`pg_dump` como `postgres`, con `umask 077`, leída antes de seguir: 16 `CREATE TABLE` o más) en `/var/lib/postgresql/respaldos/`; con `--migrar`, antes de aplicar.
3. `git fetch` y `git merge --ff-only origin/main` en `/opt/expe`, con la deploy key de solo lectura, como `expe`.
4. Instala las units (con `--con-units`) y reinicia `expe-web` y `expe-telegram`.
5. Termina mirando `/salud`, que tiene que dar 200 con el commit nuevo **en los dos workers**, y avisa a los buscadores de que hay contenido nuevo (IndexNow). Sin el 200 no terminó.

**Códigos de salida:** `2` opción desconocida; `3` algo se hace a mano (migraciones, una unit borrada, el respaldo falló, la base desmiente `--migraciones-aplicadas`); `4` textos sin `--con-textos`; `5` falló algo después del merge o la puerta de salud (**volver atrás**); `6` dependencias sin `--dependencias-instaladas`; `7` falta algún derivado de una publicación; `8` los derivados no se pueden leer; `9` el catálogo no se sostuvo; `10` falta `EXPE_CLAVE_FIRMAS`.

El guion se **re-ejecuta con la versión que trae `origin/main`**: después del `fetch`, si su `desplegar.sh` difiere del que corre, copia ese a `/run` y lo corre con los mismos argumentos, una sola vez. Una opción nueva sirve en el mismo despliegue que la trae.

**Banderas.** Ninguna saltea un freno sin que el script lo compruebe:

| bandera | para qué |
|---|---|
| `--migrar` | aplica las migraciones que faltan, con el respaldo hecho y leído antes, como `postgres`, desde `origin/main` extraído aparte; solo las que declaran `APLICADA` y `REVERTIR`. Si una falla, el código no se despliega y el mensaje dice dónde quedó el respaldo |
| `--migraciones-aplicadas` | declara que las migraciones ya se aplicaron a mano; **no es una afirmación**: el script la cruza contra la base y sale con 3 si la base dice que no |
| `--con-textos` | deja pasar cambios de `textos.py` y de las plantillas |
| `--con-units` | instala las units nuevas y reinstala las modificadas después del `merge` (con el código que las usa ya en el disco), recarga systemd y reinicia los timers cuyo calendario cambió. Una unit **borrada o renombrada** frena siempre y se cambia a mano |
| `--dependencias-instaladas` | declara que `requirements.txt` ya se instaló en el `.venv` |
| `--comprobar` | evalúa solo el freno del CI y sale |

Una migración que declara `SIN_VERIFICACION` (porque reescribe datos) solo se aplica con `--migrar` si además declara `DATOS_IDEMPOTENTE = True`; si no, el script frena y la nombra.

**El freno del CI.** Lo que se despliega tiene que ser lo que el CI ya pasó en verde: `origin/ci-verde`, que el CI publica al pasar sobre `main`, tiene que ser ancestro de `origin/main` y no diferir de él salvo en `informes/`. Si no, sale con 9. Las pruebas de mutación corren una vez por semana sobre lo grave y no frenan un despliegue. Además, si el `.env` de producción tiene `EXPE_PJ_INVENTADO`, sale con 11 antes de tocar nada.

**El freno de riesgo bajo.** Con `--riesgo-bajo`, el despliegue suma al freno del CI otro: se niega si el diff entre lo que corre y lo que sube toca una ruta de `despliegue/riesgo_alto.txt` o cambia una línea de código o de plantilla con uno de sus patrones (la base, el despliegue, las dependencias, las llaves y los topes, las firmas, los datos de personas, las credenciales), y si el CI no pasó sobre ese commit. El CI publica el último commit de `main` en el que pasó como la rama `ci-verde` de `origin`; los documentos de `informes/` no lo corren y no cuentan. Lo decide `scripts/riesgo_bajo.py` de la versión que está corriendo, con la lista de esa versión, así que un cambio en la lista va sin `--riesgo-bajo`.

**Si desplegás un fork, además, cambiá la identidad de expe,** que se hereda sin aviso: la variable `PJ_USER_AGENT` (el User-Agent con que se identifica el sistema ante el Poder Judicial; por omisión es el de expe, con su dominio y su contacto), el `server_name` de `nginx/expe.conf` y el dominio de `certbot` en `nginx/README.md`, las direcciones de contacto de `direcciones.py`, y la clave de IndexNow de `politicas.py` (cada despliegue avisa a los buscadores con ella; si no la usás, sacá ese aviso).

**Si el servidor despliega un fork** (sin las ramas del proyecto), el freno sigue entero pero la verificación es de quien despliega. Antes de **cada** despliegue, desde una copia de trabajo del fork:

```bash
# 1. la suite entera, sobre el commit que se va a desplegar
python -m pytest -q
# 2. si pasa, se declara verificado ESE commit (la rama se mueve con cada despliegue)
git push --force origin <commit>:refs/heads/catalogo-verde
git push origin <commit>:refs/heads/main      # o el merge normal a main
```

El commit tiene que ser `origin/main` o un ancestro suyo, y no puede haber código (`.py` o `.html`) que haya cambiado entre `catalogo-verde` y `origin/main`: si se empuja `main` más adelante, se vuelve a declarar. `origin` puede ser cualquier remoto de git que el servidor pueda leer (no hace falta un servicio público: un repositorio `--bare` en otra máquina alcanza). Las ramas `catalogo-verde` y `catalogo-rojo` las publica el catálogo del proyecto, que no forma parte de la copia pública.

### Si cambian las dependencias

`desplegar.sh` frena si cambia `requirements.txt` (aunque sea un comentario). Se instalan a mano antes, desde el `requirements.txt` de `origin/main` (el de `/opt/expe` todavía es el viejo, porque el merge no corrió): `sudo -u expe git -C /opt/expe show origin/main:requirements.txt | sudo -u expe /opt/expe/.venv/bin/pip install -r /dev/stdin`, el mismo comando que imprime el guion al frenar. Después se despliega con `--dependencias-instaladas`.

## Volver atrás

```bash
sudo sh /opt/expe/despliegue/volver.sh
```

Vuelve el código al commit que `desplegar.sh` anotó en `/var/lib/expe/desplegado-anterior`, saca de `/etc/systemd/system` las units que el despliegue deshecho había agregado y mira `/salud`. **Frena si entre los dos commits hay migraciones**: esa vuelta la decide una persona con `MIGRACIONES.md`. **Salvo** que todas las migraciones del tramo sean archivos nuevos que solo agregan (el código viejo no las nombra): entonces se nombran, `sudo sh /opt/expe/despliegue/volver.sh --migraciones-aditivas 032 033 034`, y las tablas quedan. Una migración modificada, borrada o no nombrada sigue frenando. Para deshacer la vuelta, `desplegar.sh` otra vez. No pasa por el freno del CI.

Si se volvió a un commit anterior a estos guiones, el script no está en el disco y se arranca desde `origin/main`. La copia va a `/run`, que es de root, con un nombre que `mktemp` no deja adivinar: en `/tmp` cualquier usuario podría cambiarla antes de que corra como root.

```bash
D=$(sudo mktemp /run/expe-d.XXXXXX) && sudo -u expe git -C /opt/expe show origin/main:despliegue/desplegar.sh | sudo tee "$D" >/dev/null && sudo sh "$D"; sudo rm -f "$D"
```

**Si algo sale mal en medio de una secuencia larga**, el criterio es `volver.sh` y frenar ahí, con el informe de qué falló. No se arregla sobre producción de madrugada: un arreglo apurado sobre el sistema que le manda avisos a alguien es justo lo que hay que evitar.

## Migraciones

Cada archivo de `db/migraciones/` declara cómo comprobar que está aplicada y, si se puede, cómo deshacerla. **`MIGRACIONES.md` dice, para cada una, si hace falta deshacerla, en qué orden y qué se pierde.** La regla es que el código se revierte y una migración aplicada no: lo que obliga a actuar es lo que el código viejo rompe (un `check` que rechaza filas nuevas, o datos reescritos).

**Quién es dueño de qué:** las tablas son de un rol que no es el de la aplicación (`admin` en la instalación de referencia, `postgres` en una nueva), y la aplicación corre como el rol `expe`, que no puede alterarlas. Por eso las migraciones corren como `postgres` (superusuario del sistema): una tabla creada por otro rol no le da permisos al servicio, y los `alter default privileges` de `postgres` en favor de `expe` y `expe_lectura` hacen que las tablas nuevas nazcan con permiso. (`admin` es también el usuario con que se entra por SSH: son cosas distintas.)

## Edictos

El seguimiento de edictos está detrás de `EDICTOS_ACTIVO_PRODUCCION`. **No se prende antes de que el archivo de publicaciones esté lleno:** la ventana completa tiene que estar leída, con la misma función que usa el sistema (`archivo_edictos.ventana_cubierta`).

Para prenderlo, en este orden: comprobar que la ventana del archivo esté completa; cargar el timer de la noche (`sudo systemctl enable --now expe-edictos-noche.timer`); desplegar con `desplegar.sh --migrar --con-textos`, que aplica las migraciones que falten y trae las preguntas frecuentes de edictos (para que la página no ofrezca algo que el bot no hace); y recién entonces escribir en `/etc/expe/env` `EDICTOS_ACTIVO_PRODUCCION=` con la fecha del día (`AAAA-MM-DD`) y reiniciar `expe-web` y `expe-telegram`.

- `expe-edictos-noche.timer` corre la tanda todas las noches a las 20:00; `expe-edictos.timer` baja las publicaciones.
- `expe-edictos-pedidas.timer` corre cada minuto `tanda_edictos --solo-rastreos`: resuelve las búsquedas hacia atrás pedidas, sin esperar a las 20:00, y **no le pide nada al Poder Judicial** (lee el archivo en disco).
- **El llenado inicial del archivo** (`python -m archivo_edictos llenar`) lo ejecuta una persona, fuera del horario judicial, en tandas separadas de unos 45 minutos (el espaciado es parte de la regla de tráfico hacia el Poder Judicial). Es idempotente: saltea los días que ya tienen estado. **Se corre desde un worktree en el commit nuevo, sin desplegar nada**, porque la ventana del archivo del código desplegado es la vieja:

```bash
sudo install -d -o expe -g expe /opt/expe-relleno
sudo -u expe git -C /opt/expe worktree add --detach /opt/expe-relleno <commit-nuevo>   # el commit que se va a desplegar
sudo systemd-run --uid=expe --working-directory=/opt/expe-relleno \
  --property=EnvironmentFile=/etc/expe/env --unit=relleno-1 --collect \
  /opt/expe/.venv/bin/python -m archivo_edictos llenar
```

Se verifica que la ventana quede sin huecos antes de subir el código (`archivo_edictos.ventana_cubierta` dice si falta algún día) y, al terminar, se quita el worktree (`git worktree remove /opt/expe-relleno`): una segunda copia del código en el servidor es un riesgo. Los derivados del archivo (texto, entradas partidas, índice por IUE) se generan con `scripts/precomputar_edictos.py`, que es idempotente y sale con error si queda alguna publicación sin sus derivados; el despliegue frena si falta alguno.

## Units y vigilancia

`desplegar.sh --con-units` instala las units nuevas y reinstala las modificadas; una borrada o renombrada frena y se cambia a mano. A mano:

```bash
sudo cp /opt/expe/despliegue/systemd/expe-<nombre>.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now expe-<nombre>.timer
systemctl list-timers expe-<nombre>.timer
```

**El vigía** (`expe-vigia.timer`, cada cinco minutos) consulta `/salud` y avisa al segundo fallo seguido, una vez por episodio, y avisa cuando vuelve. `expe-reintento-pj.timer` (cada veinte minutos) reintenta lo que falló durante una caída del Poder Judicial y, sin fuente caída, no hace ningún pedido. Los avisos salen por **un bot aparte del de producción**: un mensaje de sistema no se mezcla con lo que recibe la gente. Para probarlo, que llegue un mensaje:

```bash
sudo systemctl start "expe-caido@prueba-del-vigia.service"
```

**Parar todo lo que manda mensajes**, con los nombres escritos porque quien lo lea va a estar apurado:

```bash
sudo systemctl disable --now expe-sender.timer expe-worker.timer \
    expe-inactividad.timer expe-resumen.timer expe-mantenimiento.timer
sudo systemctl stop expe-web expe-telegram
```

Los dos últimos son los procesos vivos; los de timer arrancan de cero en cada corrida, así que alcanza con deshabilitar el timer. Para reiniciar los procesos vivos sin apagarlos: `sudo systemctl restart expe-web expe-telegram`.

## Operar el servidor

- **Adentro se usa `sudo`:** las bases se consultan como `postgres` y los procesos corren como `expe`, con `/etc/expe/env`.
- **Para correr algo a mano como el servicio, `systemd-run` y no `env`:** el archivo de entorno tiene valores con espacios (el User-Agent hacia el Poder Judicial es uno) y `env $(...)` los parte, o identifica a expe con un User-Agent cortado sin fallar.

```bash
sudo systemd-run --uid=expe --working-directory=/opt/expe \
  --property=EnvironmentFile=/etc/expe/env --unit=<nombre> --collect \
  /opt/expe/.venv/bin/python -m <modulo> <accion>
```

  Para dejarlo agendado, `--on-active=45min`, que sobrevive a que se cierre la sesión.
- **Para esperar a un proceso, por su PID** (`while kill -0 <pid> 2>/dev/null; do sleep 5; done`) y nunca con `pgrep -f`, que encuentra al propio esperador y no termina nunca.
- **Para medir, contar o verificar, el rol de solo lectura** (`expe_lectura`), nunca el de la aplicación ni `postgres`: tiene `select` sobre las tablas y nada más, sin clave (Postgres no escucha en TCP y `pg_hba` usa `peer`), y las tablas futuras también se leen por los `alter default privileges`. Lo que se quiere **probar** (un trigger, una restricción) va en una copia restaurada en el banco, no en producción: medir no es probar.

```bash
sudo systemd-run --uid=expe_lectura \
  --property=EnvironmentFile=/etc/expe/lectura.env \
  --unit=medir-<que> --collect --wait --pipe \
  /opt/expe/.venv/bin/python - < <script>.py
```

El script entra por la entrada estándar (`--pipe` la pasa) y no por un archivo de `/tmp`, que cualquier usuario podría cambiar antes de que corra.

- **Entrar al servidor** es por SSH, con el usuario administrador y su llave, que quien lo mantiene guarda fuera del repositorio. El repositorio no trae ninguna llave ni dirección. Si la llave no está, se genera una nueva (`ssh-keygen -t ed25519`), se agrega su parte pública al `authorized_keys` desde la consola del proveedor y no se borra la vieja hasta probar la nueva. `ssh/` trae el endurecimiento de `sshd` y el firewall de la máquina; el del proveedor es otra capa y vive afuera.
- `diagnostico_servidor.sh` y `auditoria_programados.sh` son **de solo lectura**: describen el servidor (paquetes, puertos, lo que corre programado) para que otra persona lo analice sin tocarlo.
- `podar_respaldos.sh DIRECTORIO [DIAS]` borra las copias de la base de más de N días (15 por omisión); lo corren `expe-podar.timer` todos los días y `desplegar.sh` al terminar un despliegue sano.

## Una copia no puede mandar

**Una copia restaurada desde una instantánea trae adentro el token del bot, las credenciales de correo y las units habilitadas:** arranca como una segunda producción, y dos procesos con el mismo token de Telegram se roban los mensajes. `maquina.exigir_instancia()` lo frena: compara `INSTANCIA_QUE_MANDA` de `/etc/expe/env` contra el identificador de instancia de la metadata del proveedor, que **no viaja con el disco**, y las unidades que hablan hacia afuera salen con código 3 si no coincide (`tests/test_maquina.py` clasifica cada unidad con su motivo).

**Sin la variable no frena nada** (el banco no la declara): desplegar el código no activa la guarda, la activa declarar la variable. Es una sesión atendida: leer el identificador de la máquina desde su metadata, agregar `INSTANCIA_QUE_MANDA=<id>` a `/etc/expe/env` y reiniciar las unidades una por una verificando cada una. Si una restauración tiene que **reemplazar** a producción, se cambia `INSTANCIA_QUE_MANDA` a mano en la nueva (ver `RESTAURAR.md`).

## El banco de pruebas

Se prueba contra una base propia con datos inventados, nunca contra datos reales: cómo levantarla está en «Correrlo en local», en el [README](../README.md) de la raíz. No hace falta para desplegar en un servidor; `base_url_del_banco.py` y `menu_del_banco.py` explican en su encabezado lo que hacen en ese entorno.

## Qué hace cada guion

| guion | qué hace |
|---|---|
| `desplegar.sh`, `volver.sh` | desplegar y volver atrás (arriba) |
| `puerta_salud.py` | decide si un despliegue quedó bien: pide `/salud` varias veces en paralelo hasta ver el commit nuevo en más de un worker |
| `salud_workers.py` | corre al lado de la puerta como registro y no decide: deja el pid, la hora y el código de cada intento |
| `diagnostico_servidor.sh`, `auditoria_programados.sh` | describen el servidor, de solo lectura |
| `podar_respaldos.sh` | borra copias viejas de la base |
| `prueba_pj_remota.py` | mide si el servicio del Poder Judicial responde desde fuera de Uruguay |
| `aws/` | un guion de reinicio automático desde afuera, para el proveedor que se use |

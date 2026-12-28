# Las units de systemd

Estas units son la configuración del servidor (Debian con systemd 252 o más), con sus cadencias.
Se instalan así (`desplegar.sh --con-units` instala las nuevas solas; ver `despliegue/README.md`):

    sudo cp expe-*.service expe-*.timer /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable --now expe-worker.timer expe-sender.timer \
        expe-inactividad.timer expe-resumen.timer expe-mantenimiento.timer \
        expe-vigia.timer expe-reintento-pj.timer expe-podar.timer
    systemctl list-timers 'expe-*'

Los tres de edictos (`expe-edictos`, `expe-edictos-noche`, `expe-edictos-pedidas`) se habilitan al prender edictos, y `expe-recursos.timer` aparte (abajo). `expe-dump.timer` (la copia diaria de la base, 03:30) NO se habilita en este paso: se habilita aparte (`sudo systemctl enable --now expe-dump.timer`), después de poner la credencial del destino de la copia en `/etc/expe/rclone.conf`.

Lo que no es opcional:

- **`ProtectSystem=strict` y `ReadWritePaths=/var/lib/expe` en todas las units.** Cada servicio ve el sistema de archivos de solo lectura, salvo esa carpeta y su `/tmp` propio. Lo que un servicio escriba en otro lado falla con «Read-only file system».
- **`Persistent=true`** en todos los timers. Si el
  servidor estuvo caído a la hora del disparo, systemd lo corre al arrancar.
  Sin eso, una caída de una hora se traga una corrida y nadie se entera.
- **`OnCalendar` lleva la zona explícita** (`America/Montevideo`). Un VPS en
  São Paulo o en UTC dispararía la ventana de otro país, y el horario de las
  oficinas judiciales es lo único que le da sentido.
- **`EnvironmentFile`** apunta a un `.env` fuera del repo, con permisos 600.
  Las variables no van en la unit: la
  unit se versiona y el token no.
- **`MAQUINA_QUE_MANDA` va en ese archivo, con el hostname del servidor**,
  junto con `INSTANCIA_QUE_MANDA` (el identificador de instancia del proveedor). Es lo que distingue esta máquina de una instantánea restaurada,
  porque el disco es el mismo: el sender y el bot lo comparan al arrancar y **se
  niegan a mandar si no coincide**. Se declara SOLO acá: en una máquina de desarrollo y en las
  pruebas no existe, y ahí no frena nada porque no hay a quién proteger. Si una
  copia pasa a reemplazar a la de producción, se cambia a mano.

**Al montar un servidor nuevo,** lo primero es `systemd-analyze verify expe-*.timer` y
`systemctl list-timers`, mirando que la próxima corrida caiga en la hora de Montevideo:
una verificación que valida la forma no valida que el timer exista.


## El latido externo de los timers

Las units con timer terminan con `ExecStopPost=-/opt/expe/.venv/bin/python -m latido %n`: `latido.py` le avisa a Healthchecks.io que la unit corrió (`.../<nombre>`) o que salió mal (`.../<nombre>/fail`),
según el `SERVICE_RESULT` que systemd le pasa. Lo que `OnFailure=` no ve (un timer parado o deshabilitado, o el propio vigía caído) lo ve el servicio de afuera, que avisa cuando un pedido NO llega a tiempo.
La clave del proyecto es una credencial y vive solo en `/etc/expe/env` (`HEALTHCHECKS_PING_KEY`); sin ella el latido no hace nada. Healthchecks.io es un servicio de terceros; se puede sustituir por otro que acepte pedidos HTTP.

`expe-recursos.timer` (módulo `vigilancia_recursos`) (certificado, disco y memoria, 08:15) se habilita aparte (`sudo systemctl enable --now expe-recursos.timer`).

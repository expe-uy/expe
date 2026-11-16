# ssh y firewall del servidor

Versionado acá por lo mismo que nginx y las units: **configurar a
mano en el servidor es cómo se pierde todo esto al cambiar de máquina.**

## El drop-in de ssh

`10-expe.conf` va a `/etc/ssh/sshd_config.d/`:

    sudo cp 10-expe.conf /etc/ssh/sshd_config.d/
    sudo sshd -t && sudo systemctl reload ssh

**Un drop-in y no una edición de `sshd_config`**: lo que trae la imagen de
Lightsail queda intacto, y lo nuestro se lee de un archivo solo. En Debian el
`Include /etc/ssh/sshd_config.d/*.conf` está arriba del archivo principal, y en
ssh **el primer valor gana**, así que el drop-in manda.

**`reload` y no `restart`**: `reload` no corta las sesiones abiertas, y una de
esas es la de quien está aplicando el cambio.

## LA VERIFICACIÓN QUE HAY QUE HACER, Y NO ES `sshd -t`

`sshd -t` dice que la config parsea. Lo que importa son dos cosas, y las dos se
prueban **abriendo conexiones nuevas desde afuera**, antes de cerrar la que uno
tiene:

    ssh -i <llave> admin@<ip> 'whoami; sudo -n true && echo "sudo ok"'
    ssh -i <llave> root@<ip>  'echo ENTRO'     # tiene que dar Permission denied

Con esto `admin` entra con `sudo`, `root` con la misma llave da
`Permission denied (publickey)`. Con `PermitRootLogin without-password` y **la llave del proveedor también en
`/root/.ssh/authorized_keys`**, la misma llave entraría directo como root.

**La llave de root está vacía; el archivo no se borra.** Un `authorized_keys` que
falta lo recrea cualquier `ssh-copy-id` sin que nadie lo note; uno vacío de 0
bytes y en 600 se ve a propósito. Copia con fecha en
`/var/backups/expe-ssh-<fecha>/`.

## El firewall

`ufw`: la máquina llega con un `iptables` con
política `ACCEPT` en INPUT y sin `ufw` instalado.

    sudo apt-get install -y ufw
    sudo ufw default deny incoming
    sudo ufw default allow outgoing
    sudo ufw allow 22/tcp          # ssh PRIMERO, antes de prender
    sudo ufw allow 80/tcp
    sudo ufw allow 443/tcp
    sudo ufw --force enable
    sudo systemctl enable ufw

**El 22 se abre antes de prenderlo**, porque al revés uno se queda afuera de su
propio servidor.

**Y la verificación tampoco es `ufw status`:** es abrir una conexión nueva con
el firewall puesto y comprobar que lo que no se abrió está cerrado.
Un ejemplo: el `5355` de `systemd-resolved` escucha en `0.0.0.0`; sin firewall
responde desde afuera, y con él, no.

    ssh -i <llave> admin@<ip> 'echo entro'      # sigue entrando
    nc -z -w 3 <ip> 5355 && echo abierto || echo cerrado

**El firewall del proveedor es otra cosa y está afuera de la máquina.** Este es el de la
máquina, y no depende de poder leer aquel.

## La guarda de instancia

`/etc/expe/env` declara `INSTANCIA_QUE_MANDA=<instance-id>` y `maquina.py` lo
compara al arrancar. Se declara en producción.

**Antes de declararla hay que verificar que IMDSv2 contesta**, porque
`instancia_de_la_metadata()` usa IMDSv2 —un PUT que da un token y un GET con
él— y **si no contesta, la guarda trata eso como «no es la instancia» y no
corre nada de lo que manda**. O sea que declarar la variable con la metadata
muda apaga el bot, el sender y la tanda. Se verifica llamando a la función real,
en la máquina, con el id real:

    sudo -u expe sh -c 'cd /opt/expe && ./.venv/bin/python -c "
    import maquina
    print(maquina.instancia_de_la_metadata())
    print(maquina.revisar_instancia({\"INSTANCIA_QUE_MANDA\": \"<el id>\"}))"'

La vuelta atrás es una línea: `sudo sed -i /INSTANCIA_QUE_MANDA/d /etc/expe/env`.

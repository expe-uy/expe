# Retención de los registros del servidor: 30 días

`expe.conf` va a `/etc/systemd/journald.conf.d/expe.conf` y journald se reinicia.
**No lo aplica ningún guion** (un guion de despliegue no edita `/etc/systemd/journald.conf`),
así que se hace a mano:

    ssh -i ~/.ssh/<LLAVE>.pem admin@<IP-DEL-SERVIDOR> "sudo mkdir -p /etc/systemd/journald.conf.d && sudo cp /opt/expe/despliegue/journald/expe.conf /etc/systemd/journald.conf.d/expe.conf && sudo systemctl restart systemd-journald && sudo journalctl --disk-usage"

Verificación: `systemd-analyze cat-config systemd/journald.conf | grep MaxRetentionSec`
debe decir `MaxRetentionSec=30day`.

**Lo que no hace:** no borra de golpe lo que ya está escrito; las entradas de más
de 30 días se van en la siguiente rotación de journald.

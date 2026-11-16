"""B554 (28/10/2026): la limpieza del servidor de riesgo bajo, versionada en `despliegue/` y con su prueba.

Cubre: las nueve directivas del drop-in de ssh, el `resolved` sin LLMNR ni mDNS, la poda que NOMBRA y no toca un respaldo
vacío, y las secciones nuevas del diagnóstico (que siguen siendo de solo lectura: lo dice el test de B529).
LO QUE NO CUBRE: que sshd acepte el archivo en el servidor (para eso el paso hace `sshd -t` antes de recargar), ni que
`resolved` lo tome; eso lo miden las pruebas del documento del despliegue.
"""
from tests.taller_marca import solo_en_el_taller
import os
import pathlib
import subprocess
import time

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SSH = RAIZ / "despliegue" / "ssh" / "10-expe.conf"
RESOLVED = RAIZ / "despliegue" / "resolved" / "expe.conf"
PODAR = RAIZ / "despliegue" / "podar_respaldos.sh"
DIAG = RAIZ / "despliegue" / "diagnostico_servidor.sh"


def _directivas(ruta):
    return [l.strip() for l in ruta.read_text(encoding="utf-8").splitlines() if l.strip() and not l.lstrip().startswith("#")]


@solo_en_el_taller
def test_el_drop_in_de_ssh_tiene_las_nueve_directivas():
    assert sorted(_directivas(SSH)) == sorted([
        "PermitRootLogin no", "PasswordAuthentication no", "KbdInteractiveAuthentication no",
        "PubkeyAuthentication yes", "PermitEmptyPasswords no",
        "X11Forwarding no", "MaxAuthTries 3", "LoginGraceTime 30", "AllowUsers admin"])


def test_resolved_apaga_llmnr_y_mdns():
    assert _directivas(RESOLVED) == ["[Resolve]", "LLMNR=no", "MulticastDNS=no"]


def _copia(carpeta, nombre, dias, contenido):
    f = carpeta / nombre
    f.write_text(contenido)
    t = time.time() - dias * 86400 - 3600
    os.utime(f, (t, t))
    return f


def test_la_poda_nombra_un_respaldo_vacio_y_no_lo_toca(tmp_path):
    sana = "\n".join(f"CREATE TABLE t{i} ();" for i in range(20)) + "\n"
    _copia(tmp_path, "expe-20261021-100000.sql", 0, sana)
    vacio = _copia(tmp_path, "expe-20261001-100000.sql", 30, "")
    vieja = _copia(tmp_path, "expe-20261002-100000.sql", 30, sana)
    r = subprocess.run(["sh", str(PODAR), str(tmp_path), "15"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert vacio.exists(), "el vacío no se borra: se mueve a mano"
    assert not vieja.exists()
    assert "aparte, sin tocar: expe-20261001-100000.sql" in r.stdout


@solo_en_el_taller
def test_el_diagnostico_suma_las_secciones_de_b554():
    t = DIAG.read_text(encoding="utf-8")
    for pedazo in ("dpkg-query -W", "nginx postgresql libssl3 python3 openssh-server", "systemctl is-enabled",
                   "reboot-required.pkgs", "/etc/expe/lectura.env", "grep 5355",
                   "expe-caido@expe-web.service", "list-units 'expe-*' --all --type=service"):
        assert pedazo in t, pedazo

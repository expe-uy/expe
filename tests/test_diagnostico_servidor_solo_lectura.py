"""B529 (26/10/2026): `despliegue/diagnostico_servidor.sh` SOLO LEE. Corre como root en producción, así que lo que lo sostiene es este test.

Qué se exige (sobre el script sin sus comentarios):
  - ninguna redirección a un archivo (`>` o `>>`; `2>&1` está permitida), ni `tee`, `rm`, `mv`, `cp`, `chmod`, `chown`, `ln`, `kill`, `dd`, `mkfs`;
  - `systemctl` solo con subcomandos de lectura; `apt` solo `list`; `find` sin `-delete` ni `-exec`; `sed` sin `-i`; nada de `curl`/`wget`/`pip install`;
  - toda consulta `psql` es un `SHOW` o un `SELECT`;
  - NUNCA se hace `cat`, `head`, `tail`, `grep` ni `sed` que imprima el contenido de un archivo de secretos (`/etc/expe/env`, `shadow`, `*.pem`, `.env`,
    `authorized_keys`): del env salen solo los NOMBRES (el `sed -n` con la sustitución que se queda con el nombre), y de las claves, su huella.
  - el script tiene sintaxis válida (`sh -n`) y cubre los ocho puntos de `99-cierre.md`.
LO QUE NO CUBRE: que un comando de lectura tenga un efecto lateral propio (un `nginx -T` valida la configuración, un `ss` abre un socket de netlink): se leyó uno por uno.
"""
import pathlib
import re
import subprocess

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "despliegue" / "diagnostico_servidor.sh"


def _lineas_activas():
    return [l for l in SCRIPT.read_text(encoding="utf-8").splitlines() if l.strip() and not l.lstrip().startswith("#")]


def _sin_textos(linea):
    return re.sub(r'"[^"]*"|\'[^\']*\'', '""', linea)


def test_sintaxis_valida():
    assert subprocess.run(["sh", "-n", str(SCRIPT)], capture_output=True).returncode == 0


def test_ningun_comando_escribe():
    prohibidos = [r"(?<![&\d>])>>?(?!&)", r"\btee\b", r"\brm\b", r"\bmv\b", r"\bcp\b", r"\bchmod\b", r"\bchown\b", r"\bln\b", r"\bkill\b",
                  r"\bdd\b", r"\bmkfs", r"\bsed\s+(-\w*i|--in-place)", r"\bfind\b.*(-delete|-exec)", r"\bcurl\b", r"\bwget\b",
                  r"\bpip\s+install\b", r"\bapt(-get)?\s+(install|upgrade|remove|purge|update|full-upgrade|dist-upgrade|autoremove)\b",
                  r"\bsystemctl\s+(start|stop|restart|reload|enable|disable|mask|unmask|daemon-reload|kill|edit|set-property)\b",
                  r"\bufw\s+(allow|deny|enable|disable|delete|reset|insert)\b", r"\buseradd\b", r"(?<!getent )\bpasswd\b", r"\bsudo\s+-u\s+\w+\s+(sh|bash)\b"]
    for linea in _lineas_activas():
        sin = _sin_textos(linea)
        for patron in prohibidos:
            assert not re.search(patron, sin), f"{patron!r} en: {linea}"


def test_toda_consulta_a_la_base_es_un_show_o_un_select():
    consultas = re.findall(r'psql\b[^\n]*?-\w*c\s+"([^"]*)"', "\n".join(_lineas_activas()))
    assert len(consultas) >= 7, "tiene que haber consultas de configuración y de roles"
    for q in consultas:
        assert re.match(r"\s*(show|select)\b", q, re.I), q
        assert not re.search(r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy)\b", q, re.I), q


def test_nunca_imprime_el_contenido_de_un_secreto():
    secretos = ("/etc/expe/env", "/etc/shadow", ".pem", "/.env", "authorized_keys", "pg_hba.conf", "id_rsa", "id_ed25519")
    for linea in _lineas_activas():
        if re.search(r"\b(cat|head|tail|less|more|strings|xxd|base64|grep|awk)\b", _sin_textos(linea)):
            # `grep -c` cuenta líneas y `grep -v ... | ` filtra la salida de otro comando: lo único que lee un archivo de secretos con
            # grep es una línea que nombra el archivo
            for s in secretos:
                if s in linea and not re.search(r"grep\s+-c", linea):
                    raise AssertionError(f"lee un secreto ({s}): {linea}")
    # del env, SOLO los nombres: el `sed -n` tiene que quedarse con el nombre y no con el valor
    for linea in _lineas_activas():
        if "/etc/expe/env" in linea and not linea.lstrip().startswith("stat -c"):
            assert "sed -n" in linea and r"\1/p" in linea, linea
            assert "=.*/\\1/p" in linea or "DATABASE_URL" in linea, linea
    # de las claves, la huella (`ssh-keygen -lf`)
    assert "ssh-keygen -lf" in SCRIPT.read_text(encoding="utf-8")


def test_cubre_los_ocho_puntos_y_lo_que_pidio_la_fila():
    t = SCRIPT.read_text(encoding="utf-8")
    for pieza in ("sudo -l -U expe", "desplegar.sh", "volver.sh", "rolsuper", "respaldos", "NoNewPrivileges", "expe-log.conf", ":5000",
                  "ss -tulpn", "ufw", "sshd -T", "authorized_keys", "nginx -T", "listen_addresses", "pg_hba_file_rules", "pip list",
                  "crontab", "fail2ban", "journalctl --disk-usage", "unattended-upgrades", "apt list --upgradable", "reboot-required"):
        assert pieza in t, pieza

"""Qué versión del código corre este proceso. `systemd` no reinicia al cambiar el código y las plantillas sí se leen del disco, así
que un proceso viejo da 404 y 500 raros.
No se reinicia solo: avisa una vez en el log (WARNING) y `/salud` devuelve 503 (lo consulta `desplegar.sh`). El bot solo tiene
el log y el resumen no lo reporta.
Se mira el `mtime` más nuevo de `.py` y plantillas, para ver también lo editado sin commit.
"""

import logging
import os
import subprocess
import time
from pathlib import Path

log = logging.getLogger("version")

RAIZ = Path(__file__).resolve().parent

# Dónde mirar. `local/` queda afuera: ahí van logs y volcados, que cambian
# todo el tiempo y no son código.
PATRONES = ("*.py", "*/*.py", "*/*/*.py", "web/plantillas/*.html")
EXCLUIR = ("local", ".venv", "__pycache__", "tests", ".git")

# Cuánto puede tener de atraso antes de avisar. Un margen chico evita el ruido
# de un archivo que se guarda mientras el proceso arranca.
TOLERANCIA_SEGUNDOS = 5


def _archivos():
    for patron in PATRONES:
        for ruta in RAIZ.glob(patron):
            if any(p in ruta.parts for p in EXCLUIR):
                continue
            yield ruta


def mtime_del_disco():
    """El archivo de código más nuevo, en segundos desde epoch."""
    return max((r.stat().st_mtime for r in _archivos()), default=0.0)


def commit_del_disco():
    """El commit del disco al arrancar, o "" si no se pudo leer. Complementa al mtime: dice qué está corriendo y se compara desde
    afuera. El despliegue falla si `/salud` lo informa vacío.
    """
    try:
        r = subprocess.run(["git", "-C", str(RAIZ), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


class Version:
    """Sella el estado del disco al arrancar y después lo compara.

    Se construye una vez, al arrancar el proceso, y **antes** de ponerse a
    servir: lo que sella es lo que este proceso efectivamente cargó.
    """

    def __init__(self):
        self.arranque = mtime_del_disco()
        self.pid = os.getpid()
        self.commit = commit_del_disco()

    def atraso(self):
        """Segundos de atraso contra el disco, o 0 si está al día."""
        ahora = mtime_del_disco()
        return max(0.0, ahora - self.arranque)

    def viejo(self):
        return self.atraso() > TOLERANCIA_SEGUNDOS

    def avisar(self, nombre):
        """Loggea si el proceso quedó atrás. Devuelve si estaba viejo."""
        if not self.viejo():
            return False
        minutos = self.atraso() / 60
        log.warning(
            "%s (pid %d) CORRE CÓDIGO VIEJO: el disco cambió hace %.0f "
            "minutos. Reiniciá el servicio (systemctl restart)",
            nombre, self.pid, minutos)
        return True


def esperar_y_avisar(nombre, cada=60, version=None):
    """Bucle para un hilo de fondo: revisa cada tanto y avisa una sola vez.

    Una sola vez y no cada minuto: un WARNING repetido cada sesenta segundos
    se convierte en ruido y deja de leerse, que es lo contrario de lo que
    buscamos.
    """
    v = version or Version()
    avisado = False
    while True:
        time.sleep(cada)
        if not avisado:
            avisado = v.avisar(nombre)

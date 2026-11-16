"""
Qué versión del código está corriendo este proceso.

Por qué existe. `systemd` (`Restart=always`) mantiene el proceso vivo pero no lo reinicia
cuando cambia el código, y las plantillas Jinja SÍ se leen del disco. Un
proceso vivo termina sirviendo plantillas nuevas con código viejo, y eso no se
ve como "hay que reiniciar": se ve como 404 en unas rutas, 500 en otras, o un
dato que el código nuevo ya no muestra y el viejo sigue mostrando.

`desplegar.sh` reinicia los servicios. Esto es para cuando un proceso quedó atrás
igual: el proceso compara al arrancar contra el disco, y después vigila.
No se reinicia solo —matarse a sí mismo mientras alguien está leyendo una
resolución es peor que servir código de hace diez minutos— pero **deja de ser
invisible**. Dos lugares, y ninguno más:

- **El log**, en WARNING, una sola vez. Repetido cada minuto se vuelve ruido.
- **`/salud`** en la web, que devuelve 503 cuando quedó atrás. Lo consulta
  `desplegar.sh` al terminar, así que desplegar no es un acto de fe.

El bot no tiene endpoint, así que ahí solo está el log. **Y el resumen diario
NO lo reporta**: correría en otro proceso y tendría que preguntarle a estos
dos, que es infraestructura que hoy no vale la pena. Se anota para que nadie
lo dé por hecho leyendo esto.

Qué se mira. El `mtime` más nuevo de los `.py` y de las plantillas. No un
hash: importa que algo cambió, no qué. Y no `git`, porque un archivo editado
sin commitear también cambia lo que el proceso debería estar corriendo.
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
    """El commit que hay en el disco al arrancar, o "" si no se pudo leer.

    **No reemplaza al mtime y no lo contradice**. El mtime
    contesta «este proceso quedó atrás del disco», que es para lo que existe
    este módulo y por lo que dice «y no `git`»: un archivo editado sin commitear
    cambia lo que el proceso debería estar corriendo y no mueve el commit. El
    commit contesta otra cosa —**qué** está corriendo— y es lo único de las dos
    que **se puede leer desde afuera** y comparar contra lo que se desplegó.
    Son dos hechos distintos y van en dos campos.

    DEVUELVE "" en vez de reventar, y quien lo use tiene que decirlo: el
    despliegue falla si `/salud` informa un commit vacío, así que la falta no
    pasa en silencio. El servicio corre como `expe`, que es el dueño de `/opt/expe` y de su `.git`, así que
    `git rev-parse` ahí no choca con el *dubious ownership* que sí frena a
    `admin`.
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

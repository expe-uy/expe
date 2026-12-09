"""Si un cambio es de riesgo bajo, leído de `despliegue/riesgo_alto.txt` (la única copia de la lista).

.venv/bin/python scripts/riesgo_bajo.py [desde] [hasta]

Sin argumentos mira lo que está en el índice contra HEAD, que es lo que va a cerrar `cerrar.py`; con dos commits,
el diff entre ellos, que es lo que mira `desplegar.sh --riesgo-bajo`. Sale con 0 si es de riesgo bajo y con 1 si
no, y dice por qué. Mira lo mismo que el freno del despliegue: las rutas, y las líneas agregadas o sacadas de un
`.py` o un `.html`, en minúscula.
"""

import pathlib
import re
import subprocess
import sys

RAIZ = pathlib.Path(__file__).resolve().parent.parent
LISTA = "despliegue/riesgo_alto.txt"


def leer_lista(texto):
    """(rutas, líneas, archivos sin líneas) de la lista. Una lista sin rutas o sin líneas no sirve: se niega."""
    rutas, lineas, sin_lineas = [], [], []
    for crudo in texto.splitlines():
        if crudo.startswith("ruta "):
            rutas.append(re.compile(crudo[5:]))
        elif crudo.startswith("linea "):
            lineas.append(re.compile(crudo[6:]))
        elif crudo.startswith("sin_lineas "):
            sin_lineas.append(re.compile(crudo[11:]))
    if not rutas or not lineas:
        raise ValueError(f"{LISTA} no trae patrones de ruta y de línea")
    return rutas, lineas, sin_lineas


def lineas_cambiadas(diff):
    """(archivo, línea) de cada línea agregada o sacada de un `.py` o un `.html` en un `git diff -U0`."""
    # El archivo sale de la línea `diff --git`, y las de `---` y `+++` se saltean solo en la cabecera: una línea
    # sacada que empieza con «-- » no es el nombre de otro archivo.
    archivo, cabecera = None, False
    for linea in diff.splitlines():
        m = re.match(r"diff --git a/(.*) b/(.*)$", linea)
        if m:
            archivo, cabecera = m.group(2), True
        elif linea.startswith("@@"):
            cabecera = False
        elif not cabecera and linea[:1] in ("+", "-") and archivo and archivo.endswith((".py", ".html")):
            yield archivo, linea[1:]


def motivos(nombres, diff, lista_texto):
    """Por qué NO es de riesgo bajo; vacío si lo es."""
    rutas, lineas, sin_lineas = leer_lista(lista_texto)
    salida = [f"{n}: es una ruta de la lista" for n in nombres if any(p.search(n) for p in rutas)]
    vistos = set()
    for archivo, linea in lineas_cambiadas(diff):
        if any(s.search(archivo) for s in sin_lineas):
            continue
        for p in lineas:
            if p.search(linea.lower()) and (archivo, p.pattern) not in vistos:
                vistos.add((archivo, p.pattern))
                salida.append(f"{archivo}: cambia una línea con «{p.pattern}»")
    return salida


def _git(*args, raiz=RAIZ):
    return subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True, check=True).stdout


def del_indice(raiz=RAIZ):
    """Los motivos para lo que está en el índice contra HEAD, con la lista del árbol."""
    nombres = _git("diff", "--cached", "--name-only", raiz=raiz).split()
    diff = _git("diff", "--cached", "-U0", raiz=raiz)
    return motivos(nombres, diff, (pathlib.Path(raiz) / LISTA).read_text(encoding="utf-8"))


def entre(desde, hasta, raiz=RAIZ):
    """Los motivos para el diff entre dos commits, con la lista de `desde` (la que está corriendo)."""
    nombres = _git("diff", "--name-only", desde, hasta, raiz=raiz).split()
    diff = _git("diff", "-U0", desde, hasta, raiz=raiz)
    return motivos(nombres, diff, _git("show", f"{desde}:{LISTA}", raiz=raiz))


if __name__ == "__main__":
    m = entre(*sys.argv[1:3]) if len(sys.argv) == 3 else del_indice()
    for linea in m:
        print("no es de riesgo bajo:", linea)
    if not m:
        print("riesgo bajo")
    sys.exit(1 if m else 0)

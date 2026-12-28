"""Lo instalado que arrastra `requirements.txt`, listo para `pip-audit`. Auditar `requirements.txt` resuelve las versiones más
nuevas y puede dar verde sobre un árbol que no es el del servidor. Se recorta al cierre de `requirements.txt` para dejar afuera
las herramientas de desarrollo.
"""

import re
from importlib import metadata

_NOMBRE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def normalizar(nombre):
    """Los nombres de paquete se comparan en minúsculas y con `-` (PEP 503)."""
    return re.sub(r"[-_.]+", "-", nombre).lower()


def nombres_de_requirements(texto):
    """Los paquetes que nombra `requirements.txt`, sin versión ni extras."""
    nombres = []
    for linea in texto.splitlines():
        linea = linea.split("#", 1)[0]
        m = _NOMBRE.match(linea)
        if m:
            nombres.append(normalizar(m.group(1)))
    return nombres


def _requiere(dist):
    """Nombres de las dependencias de `dist` que aplican a este entorno.

    Un `Requires-Dist` con `extra ==...` no cuenta: es opcional y `pip` no lo
    trae si nadie lo pidió. Los marcadores de plataforma sí se evalúan.
    """
    from packaging.requirements import Requirement
    salida = []
    for r in dist.requires or []:
        req = Requirement(r)
        if req.marker is not None and not req.marker.evaluate({"extra": ""}):
            continue
        salida.append(normalizar(req.name))
    return salida


def cierre_instalado(nombres):
    """{nombre: versión} de lo instalado que `nombres` arrastra, recursivamente."""
    pendientes = list(nombres)
    vistos = {}
    while pendientes:
        n = pendientes.pop()
        if n in vistos:
            continue
        try:
            dist = metadata.distribution(n)
        except metadata.PackageNotFoundError:
            continue
        vistos[n] = dist.version
        pendientes.extend(_requiere(dist))
    return vistos


def freeze(texto_requirements):
    """El texto `nombre==versión` de lo instalado que arrastra `requirements.txt`."""
    cierre = cierre_instalado(nombres_de_requirements(texto_requirements))
    return "".join(f"{n}=={v}\n" for n, v in sorted(cierre.items()))

"""Lo que está INSTALADO y lo arrastra `requirements.txt`, listo para `pip-audit`.

`pip-audit -r requirements.txt` resuelve un árbol
nuevo cada vez: arma las transitivas con las versiones más nuevas que permiten
los pisos de las bibliotecas, que NO son las que hay en el servidor. Con versiones
viejas instaladas y avisos de seguridad sobre ellas, la auditoría de `requirements.txt`
puede dar verde: mide un árbol que no está desplegado, y ese verde se parece
al de un árbol sano.

Por eso se audita además lo instalado, con `--no-deps` sobre un freeze. Y se
recorta al CIERRE de `requirements.txt`: el `.venv` de desarrollo trae
herramientas (pytest, pip-audit y lo que arrastran) que producción no instala,
y un aviso sobre ellas no es un aviso sobre lo que corre.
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

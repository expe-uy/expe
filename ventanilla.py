"""
La consulta de ubicación por IUE de la Ventanilla Única del Poder Judicial.

Da el teléfono del juzgado donde está HOY el expediente de un edicto encontrado
por nombre (R8, extensión). El nombre del juzgado que escribió el edicto contesta
dónde estaba; esta consulta contesta dónde está. Si no trae la sede, entra el
emparejamiento por nombre, y después el texto sin teléfono.

De la respuesta se toman cuatro campos y ninguno más: la sede actual, su
dirección, su ciudad y su teléfono. La fila trae además los autos (la carátula),
la fiscalía, el número de denuncia, la marca de la Ley 19.580 y la de reserva.
Nada de eso se lee, se devuelve ni se loggea (R1, R7). Se accede a la fila por
el nombre de cada uno de los cuatro campos: el resto no se toca.

La IUE no va al log. Es la de un edicto encontrado por nombre, y en el log
quedaría atada a un nombre declarado (R8, extensión).

NUNCA LANZA. Tres estados, que la página muestra distinto: la encontró, el
número no existe, o no pudimos consultar.

La sede
que devuelve coincide por estructura con la del último movimiento y no con el
origen, así que es la actual. Con una IUE inexistente devuelve un texto de error
en lugar de la lista. **Qué devuelve un expediente en reserva no está
verificado**: no hay uno propio en ese estado, y no se busca uno ajeno.
"""

import json
import logging
import re
from dataclasses import dataclass

import genexus
from scripts import consulta_expedientes as pj

log = logging.getLogger("ventanilla")

URL = "https://cevu.poderjudicial.gub.uy/cevu/servlet/com.consultaexpventanilla.wwconsultaubicacion"
EVENTO = "E'BUSCAR'."
RESPUESTA = "W0043vWSRESPUESTA"
CAMPOS = ("SedeActual", "OfiDirSede", "OfiCiudadSede", "TelSede")

OK, NO_EXISTE, NO_DISPONIBLE = "ok", "no_existe", "no_disponible"

# La IUE va en tres campos del formulario: sede, número y año.
_IUE = re.compile(r"(\d{1,4})-(\d{1,6})/(\d{4})")
_NO_EXISTE = re.compile(r"\bno\s+existe\b", re.I)


@dataclass(frozen=True)
class Ubicacion:
    estado: str
    sede: str = ""
    direccion: str = ""
    ciudad: str = ""
    telefono: str = ""


def campos_de(fila):
    """Los cuatro campos de la sede, leídos por nombre. Nada más de la fila."""
    salida = {}
    for clave in CAMPOS:
        valor = fila.get(clave)
        salida[clave] = valor.strip() if isinstance(valor, str) else ""
    return salida


# Compartido con la consulta de edictos por IUE (`genexus.py`).
_formulario = genexus.formulario


def interpretar(crudo):
    """La respuesta de la búsqueda. Un texto que no es la lista y dice que no
    existe es `NO_EXISTE`; cualquier otra cosa que no se reconozca es
    `NO_DISPONIBLE`, y su contenido no se loggea."""
    if isinstance(crudo, str):
        try:
            datos = json.loads(crudo)
        except ValueError:
            if _NO_EXISTE.search(crudo):
                return Ubicacion(NO_EXISTE)
            log.warning("ventanilla: respuesta no reconocida")
            return Ubicacion(NO_DISPONIBLE)
    else:
        datos = crudo
    if not isinstance(datos, list) or not datos or not isinstance(datos[0], dict):
        log.warning("ventanilla: respuesta sin la forma esperada")
        return Ubicacion(NO_DISPONIBLE)
    c = campos_de(datos[0])
    if not c["SedeActual"]:
        return Ubicacion(NO_DISPONIBLE)
    return Ubicacion(OK, c["SedeActual"], c["OfiDirSede"], c["OfiCiudadSede"], c["TelSede"])


def consultar(session, iue, timeout=None):
    """Dos pedidos: la página y el evento de búsqueda. Nunca lanza."""
    m = _IUE.fullmatch((iue or "").strip())
    if not m:
        log.warning("ventanilla: número de expediente con forma no reconocida")
        return Ubicacion(NO_DISPONIBLE)
    encabezados = {"User-Agent": pj.HEADERS_BASE["User-Agent"]}
    try:
        pagina = session.get(URL, headers=encabezados, timeout=timeout)
        estado = genexus.estado_de(pagina.text)
        if estado is None:
            log.warning("ventanilla: la página no trajo estado")
            return Ubicacion(NO_DISPONIBLE)
        datos = _formulario(pagina.text)
        datos["vIUE1"], datos["vIUE2"], datos["vIUE3"] = m.groups()
        estado = dict(estado, _EventName=EVENTO, _EventGridId="", _EventRowId="")
        datos["GXState"] = json.dumps(estado, separators=(",", ":"))
        respuesta = session.post(URL, data=datos, timeout=timeout,
                                 headers=dict(encabezados, Referer=URL))
        return interpretar((genexus.estado_de(respuesta.text) or {}).get(RESPUESTA))
    except Exception as e:
        # Solo la clase: el mensaje de una excepción de red puede traer lo pedido.
        log.warning("ventanilla no disponible: %s", type(e).__name__)
        return Ubicacion(NO_DISPONIBLE)

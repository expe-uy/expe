"""Los abogados que devuelve la consulta por IUE (`wsConsultaIUE`), en la misma respuesta que la carátula.
El nombre del campo está dado vuelta respecto de la pantalla: `abogado_actor` es el del actor y `abogado_demandante` el del
demandado; no existe `abogado_demandado`. El mapeo no está confirmado (en algún expediente los roles aparecen invertidos), así
que quien muestra (`bot.sesion.lineas_abogados`) junta las dos tuplas sin rótulo.
Cada campo trae varios nombres con el prefijo `Dr/Dra.`, separados por coma. Se parte por el prefijo, y por coma solo si no
está: un `APELLIDO, Nombre` no tiene que leerse como dos personas. Lo escrito todo en mayúsculas pasa a inicial mayúscula; lo
que ya viene mezclado no se toca.
No se guardan: son nombres de terceros, se traen en vivo (R2; `tests/test_garantias.py` los tiene en `DESCARTADOS`).
"""

import re

# Los dos campos del cabezal, con el lado que creemos que les corresponde (no está confirmado: ver arriba).
CAMPO_ACTOR = "abogado_actor"
CAMPO_DEMANDADO = "abogado_demandante"

# El prefijo medido. Se busca sin distinguir mayúsculas y con el punto opcional:
# lo que importa es que sea la marca de dónde empieza cada nombre.
_PREFIJO = re.compile(r"\bdr\s*/\s*dra\.?\s*", re.I)

# Minúscula cuando no abren el nombre. Sin tildes: el PJ escribe sin ellas.
_PARTICULAS = {"de", "del", "la", "las", "los", "y", "da", "di", "van", "von"}


def _palabra(texto, primera):
    """Una palabra normalizada. Lo mezclado no se toca."""
    if not texto.isupper():
        return texto
    bajo = texto.lower()
    if not primera and bajo in _PARTICULAS:
        return bajo
    # `capitalize` sobre una sola palabra: "LINARES" -> "Linares". No se usa
    # `title`, que además parte en cada apóstrofo y en cada guion.
    return bajo[:1].upper() + bajo[1:]


def _normalizar(nombre):
    palabras = nombre.split()
    return " ".join(_palabra(p, i == 0) for i, p in enumerate(palabras))


def leer(campo):
    """Los nombres de un campo, ya normalizados. Tupla vacía si no hay nada."""
    if not campo or not campo.strip():
        return ()
    if _PREFIJO.search(campo):
        partes = _PREFIJO.split(campo)
    else:
        partes = campo.split(",")
    nombres = []
    for parte in partes:
        # La coma final cuelga de cada nombre cuando se partió por el prefijo.
        limpio = _normalizar(parte.strip().strip(",").strip())
        if limpio:
            nombres.append(limpio)
    return tuple(nombres)


def de(datos):
    """(los del actor, los del demandado) de una respuesta del web service.

    Devuelve dos tuplas, y cada una puede venir vacía: un lado sin abogado no
    lleva línea, como el teléfono del juzgado que no tenemos. Nada de "no
    disponible", que es una línea que ocupa lugar para no decir nada.
    """
    datos = datos or {}
    return leer(datos.get(CAMPO_ACTOR)), leer(datos.get(CAMPO_DEMANDADO))

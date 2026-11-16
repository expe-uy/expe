"""Las PARTES de un edicto: los tramos que el propio texto delimita.

**Una coincidencia es una persona, no dos palabras cercanas.** Lo que decide si
las palabras buscadas —los apellidos y el primer nombre— son una misma persona
es que caigan dentro de una misma parte, y una parte la delimita el texto, no
una suposición nuestra sobre cuál palabra es nombre y cuál apellido. La
convención de caja («nombres capitalizados, apellidos en MAYÚSCULAS») no sirve:
en la carátula no existe: casi dos de cada tres van enteras en mayúsculas.

Vive acá y no en `scripts/medir_personas.py`: la
medición y el producto usan LA MISMA definición de parte, y un script no
es un lugar del que producción pueda importar.

Este módulo no importa `edictos` (lo importa `edictos`).
"""
import re

_TOKEN = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ'’]+|[0-9]+|[;,./]|-")
# Lo que corta un grupo del cuerpo: el punto y coma, el punto, «padrón» y
# «autos». Un número también (se ve en `grupos_del_cuerpo`). Evitan juntar el
# apellido de un grupo de padrón con el nombre del siguiente, y van normalizadas porque el texto del PJ viene sin tildes y en
# cualquier caja.
BARRERAS = {";", ".", "PADRON", "AUTOS", "PADRÓN"}
# Los separadores de parte de una carátula, medidos y no supuestos.
# **la coma no está**: dentro de una parte es `APELLIDO(S), Nombre(s)`, la forma
# normal de la carátula, y partir por ella separaría el apellido de su nombre.
SEPARADORES = (" c/ ", " C/ ", " y ", " Y ", " - ", ";")
# De seis palabras en adelante una parte de la carátula puede contener dos personas
# (menos de una de cada diez de las de carátula): la contención sola no alcanza para afirmar «una
# persona», y la coincidencia queda débil. El corte es una decisión de producto. **El cuerpo no lo usa**: ahí manda la distancia,
# `politicas.PALABRAS_ENTRE_PARTES_EDICTOS`, dentro del grupo (`edictos._es_fuerte`).
MAX_PALABRAS_DE_UNA_PERSONA = 5

_COMA = ","


def tokens(texto):
    return _TOKEN.findall(texto or "")


def palabras_alfa(tramo):
    return [t for t in tokens(tramo) if t.isalpha() and len(t) >= 2]


def partes(caratula):
    """Los tramos de una carátula, uno por parte nombrada.

    Los espacios y los saltos de línea se normalizan antes de cortar: el
    Poder Judicial rompe la carátula en renglones donde quiere, y los
    separadores llevan espacios alrededor (« y », « - », « c/ »), así que
    sin normalizar «ALFA TORRES y⏎BETA MONTES» se leería como una sola persona."""
    tramos = [" ".join((caratula or "").split())]
    for sep in SEPARADORES:
        tramos = [p for t in tramos for p in t.split(sep)]
    return [t.strip() for t in tramos if t.strip()]


def clasificar_parte(tramo):
    """"coma", "orden", "una_palabra" o "varias_comas"."""
    pal = palabras_alfa(tramo)
    if len(pal) < 2:
        return "una_palabra"
    comas = tramo.count(_COMA)
    if comas == 0:
        return "orden"
    if comas == 1:
        antes, _, despues = tramo.partition(_COMA)
        if palabras_alfa(antes) and palabras_alfa(despues):
            return "coma"
        return "varias_comas"
    return "varias_comas"


def grupos_del_cuerpo(texto):
    """Los tramos del cuerpo entre barreras: `;`, `.`, «padrón», «autos» y los
    números.

    La coma no parte acá, y es la diferencia con la carátula: en el cuerpo la
    coma separa HERMANOS —«Nombre1, Nombre2 y Nombre3 APELLIDO»— así que partir
    por ella rompería justo el grupo que se quiere leer.
    """
    tramos, actual = [], []
    for t in tokens(texto or ""):
        if t.upper() in BARRERAS or t.isdigit():
            if actual:
                tramos.append(" ".join(actual))
            actual = []
        else:
            actual.append(t)
    if actual:
        tramos.append(" ".join(actual))
    return tramos


def puede_ser_una_persona(parte):
    """Solo para las partes de la carátula y el tramo del juzgado (el cuerpo se
    juzga por distancia). Si lo que cae dentro de esta parte puede
    afirmarse como UNA persona: no
    más de `MAX_PALABRAS_DE_UNA_PERSONA` palabras y no dos o más comas, que es
    una lista de nombres. Se cuentan las comas y no se usa `clasificar_parte`:
    una coma final —«a ANA INVENTADO, quien aceptó…» corta el tramo ahí— es una
    sola, y esa clasificación la llama «varias_comas» porque le falta el otro
    lado, que es una pregunta distinta (la de la medición)."""
    return (len(palabras_alfa(parte)) <= MAX_PALABRAS_DE_UNA_PERSONA
            and parte.count(_COMA) < 2)

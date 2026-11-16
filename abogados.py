"""Los abogados que devuelve la consulta por IUE.

QUÉ SON. `wsConsultaIUE` trae dos campos de cabezal con los abogados de cada
lado, en la misma respuesta que la carátula: no cuestan un pedido aparte.

El nombre del campo está dado vuelta respecto del rótulo de la pantalla, y es
lo primero que hay que saber para no mostrar al abogado de la contraparte como
propio. Lo muestra un expediente con UN abogado del lado del actor y DOS del
lado del demandado, contados sin leer un solo nombre:

    abogado_actor -> un tratamiento -> es el del ACTOR
    abogado_demandante -> dos tratamientos -> es el del DEMANDADO

No existe ningún `abogado_demandado`.

**El mapeo no está confirmado, y por eso el bot no dice de qué lado es cada
abogado.** Otros expedientes no lo contradicen pero tampoco lo prueban (son
cantidades, no una fuente que diga de qué parte es cada nombre), y en alguno los
roles aparecen invertidos. `de` devuelve las dos tuplas por campo; quien
muestra (`bot.sesion.lineas_abogados`) las junta sin rótulo.

Son un solo campo de texto con varios nombres. La forma medida es cada nombre
con el prefijo `Dr/Dra.`, separados por coma y con una coma final colgando.

    "Dr/Dra. <uno>, Dr/Dra. <otro>,"

Se parte por el prefijo cuando está, y por coma cuando no. Partir siempre por
coma fallaría con un nombre en la forma
`APELLIDO, Nombre`: una sola fila se leería como dos abogados. No sabemos si el
Poder Judicial la usa acá —en el único campo medido no aparece— así que el
prefijo, que es la marca que sí separa de verdad, manda cuando está, y el corte
por coma queda de respaldo para un campo sin prefijo.

Las mayúsculas se normalizan, y solo las que son todas mayúsculas. El Poder
Judicial escribe el mismo campo de tres formas distintas ("Ana inventada",
"beto ejemplo", "Carla Ficticia"), y un apellido gritado se lee como un
error nuestro. Una palabra escrita entera en mayúsculas pasa a inicial
mayúscula; **una palabra que ya viene mezclada no se toca**, porque ahí el
juzgado eligió cómo escribirla y nosotros no sabemos más que él. Las partículas
("de", "la", "del", "y") quedan en minúscula cuando no abren el nombre.

Lo que no hace: no les pone tratamiento. El prefijo repetido en cada nombre no
agrega nada.

No se guardan. Son nombres de terceros que no son usuarios del sistema: se
traen en vivo y se muestran, como el texto del decreto (R2), y
`tests/test_garantias.py` los tiene en `DESCARTADOS` con ese motivo.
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

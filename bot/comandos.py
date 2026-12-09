"""
Parser de comandos del bot.

Sin conversación libre y sin interpretación. Comandos exactos, y cualquier
otra cosa contesta la ayuda.

El motivo: si el bot conversa, la gente le va a preguntar
qué hacer con su caso. Ahí no hay respuesta buena. Contestar es asesoramiento
legal sin habilitación, dado a alguien que no tiene abogado y que va a hacer
lo que le digan. Y esquivar con una respuesta genérica es peor, porque suena a
que el sistema entendió y no quiso ayudar.

La única flexibilidad es de tipeo, nunca de significado. Mayúsculas,
minúsculas, tildes y espacios de más dan lo mismo: "baja", "BAJA" y "Baja" son
el mismo comando. "quiero darme de baja" no es un comando, es la ayuda.

NO AGREGAR: coincidencia difusa, distancia de edición, sinónimos, detección de
intención, ni una llamada a un modelo para entender qué quiso decir. Todo eso
convierte esto en un bot que conversa, que es exactamente lo que no puede ser.
"""

import re
from dataclasses import dataclass

import politicas
import textos
from worker.reglas import normalizar

# Nombres de comando
AYUDA = "AYUDA"
LISTA = "LISTA"
IUE = "IUE"
IUE_INVALIDA = "IUE_INVALIDA"
IUE_AMBIGUA = "IUE_AMBIGUA"
SI = "SI"
NO = "NO"
# El alias del expediente. Se llama `alias` y no `nombre` porque `/borrar_nombre`
# ya existe y «nombre» sería ambiguo: uno es el alias del expediente y el otro el
# nombre que se busca en los edictos. Un test se pone rojo si «nombre» aparece
# como comando del alias.
ALIAS = "ALIAS"
MAS = "MAS"
MENOS = "MENOS"
BAJA = "BAJA"
SEGUIR = "SEGUIR"
BORRAR = "BORRAR"
CONSULTA = "CONSULTA"
DECRETOS = "DECRETOS"
# `/alta` a secas, sin número: se le pide el número.
ALTA = "ALTA"
QUE_ES = "QUE_ES"
# `/privacidad` lleva a la página de privacidad, igual que `/preguntas` a las preguntas frecuentes.
PRIVACIDAD = "PRIVACIDAD"
# `/terminos` lleva a la página de términos de uso, como `/privacidad`.
TERMINOS = "TERMINOS"
ULTIMOS = "ULTIMOS"
JUZGADO = "JUZGADO"
# Las audiencias que los decretos convocan, de todos los expedientes de la persona.
AUDIENCIAS = "AUDIENCIAS"
# El seguimiento de edictos (R8). `/edictos` a secas, y desde los botones
# `/edictos cambiar` y `/edictos apagar`.
EDICTOS = "EDICTOS"
# La búsqueda hacia atrás, que es su propio comando: así quien quiere mirar una
# sola vez no queda suscripto sin querer.
BUSCAR_EDICTOS = "BUSCAR_EDICTOS"
# El seguimiento continuo de un nombre: `/vigilar`. En el menú de Telegram queda
# al lado de `/buscar_edictos`, y los dos nombres dicen la diferencia entre una vez
# y para siempre. *Vigilar* es el verbo de lo que queda prendido; *aviso* es lo que
# mandamos, nunca una acción de la persona. No tiene alias: un comando es un
# identificador, y un nombre que no está acá se rechaza.
VIGILAR = "VIGILAR"
# Borrar solo el nombre de edictos: sin tocar los
# expedientes, que es lo que /borrar_todo no permite.
BORRAR_NOMBRE = "BORRAR_NOMBRE"
# Seguir un expediente incluye sus edictos, así que no hay interruptor. El comando
# lo mandan botones de chats anteriores, y lleva a la
# lista (`bot.sesion._atender_edictos_expediente`).
EDICTOS_EXPEDIENTE = "EDICTOS_EXPEDIENTE"
# La ficha de un expediente: la pantalla de uno solo, con
# sus acciones. La manda el botón de la lista, con su suscripción.
VER_EXPEDIENTE = "VER_EXPEDIENTE"
# La ficha de un nombre vigilado: la manda el botón de la lista de
# nombres, con la fila en el argumento. **no viaja como `VER_NOMBRE:7`**: el
# adaptador lee `<COMANDO>:<id>` como una suscripción y la valida contra las del
# dueño del chat, y una fila de nombre no es una suscripción.
VER_NOMBRE = "VER_NOMBRE"
DESCONOCIDO = "DESCONOCIDO"

# El alias viaja en el asunto y el cuerpo de los avisos: corto y sin sorpresas.
MAX_ALIAS = politicas.MAX_ALIAS

# Comandos que actúan SOBRE un expediente y aceptan cuál: el número de la
# lista o el nombre. Todos se comportan igual, y esa uniformidad es parte de
# lo que hace aprendible el bot: quien entendió `DECRETOS 2` ya sabe
# `MENOS 2`.
CON_OBJETIVO = {"DECRETOS": DECRETOS, "ULTIMOS": ULTIMOS, "JUZGADO": JUZGADO,
                "MAS": MAS, "MENOS": MENOS, "CONSULTA": CONSULTA}

# "Sede-NroRegistro/Año". Se toleran espacios alrededor de los separadores
# porque el PJ mismo los escribe así: el manual del web service pone espacios
# a los dos lados del guion y de la barra.
RE_IUE = re.compile(r"^(\d{1,4})\s*-\s*(\d{1,6})\s*/\s*(\d{4})$")

# La misma forma, pero suelta dentro de un texto. Sirve para el copiado y
# pegado desde un PDF o desde la web del PJ, que viene con texto alrededor.
# Los \b evitan matchear pedazos: un número más largo no se lee como una IUE
# más corta metida adentro.
RE_IUE_EN_TEXTO = re.compile(r"\b(\d{1,4})\s*-\s*(\d{1,6})\s*/\s*(\d{4})\b")

# Un intento fallido de IUE: tiene dígitos y algún separador, pero no matchea.
# Se distingue de un texto cualquiera para poder mostrar el formato con un
# ejemplo en vez de "no entendí".
RE_PARECE_IUE = re.compile(r"^[\d\s\-/]+$")


@dataclass(frozen=True)
class Comando:
    nombre: str
    argumento: str = ""  # Crudo, tal como lo escribió la persona
    posicion: int | None = None  # BAJA <n>, DECRETOS <n>, ULTIMOS <n>


def canonizar_iue(texto):
    """'02 - 88888 / 2088' -> '02-88888/2088'. None si no es una IUE."""
    m = RE_IUE.match((texto or "").strip())
    return f"{m.group(1)}-{m.group(2)}/{m.group(3)}" if m else None


def iues_en(texto):
    """Todas las IUEs bien formadas que aparecen en el texto, sin repetir.

    Encontrar una cadena con forma exacta NO es interpretar: es lo mismo que
    tolerar espacios de más. No se adivina qué quiso decir la persona, se
    reconoce algo que tiene una forma definida y no admite dos lecturas.
    """
    vistas = []
    for m in RE_IUE_EN_TEXTO.finditer(texto or ""):
        canonica = f"{m.group(1)}-{m.group(2)}/{m.group(3)}"
        if canonica not in vistas:
            vistas.append(canonica)
    return vistas


def contiene_iue(texto):
    """Para el alias, que viaja en el cuerpo del aviso: no puede llevar una
    IUE ni siquiera en el medio de otra cosa."""
    return bool(iues_en(texto)) or parece_iue(texto)


def parece_posicion(texto):
    """Solo dígitos: choca con `DECRETOS <n>` y `ULTIMOS <n>`.

    Se rechaza como alias por el mismo motivo que la IUE, que es la regla de
    la frontera: si "2" pudiera ser un nombre, `DECRETOS 2` tendría dos
    lecturas y elegir una sería suponer.
    """
    return (texto or "").strip().isdigit()


def parece_iue(texto):
    """Para no dejar poner una IUE como alias: el alias viaja en el cuerpo del
    mail y la IUE no puede viajar nunca."""
    limpio = (texto or "").strip()
    return bool(canonizar_iue(limpio) or
                (RE_PARECE_IUE.match(limpio) and any(c.isdigit() for c in limpio)))


def parsear(texto):
    """Devuelve el Comando. Nunca lanza: lo que no se reconoce es DESCONOCIDO,
    y el que llama contesta la ayuda."""
    crudo = (texto or "").strip()
    if not crudo:
        return Comando(DESCONOCIDO)

    # La puntuación del final no cambia un sí ni un no. Un «Sí.» dictado
    # o un «Sí!!» que cayera en DESCONOCIDO cancelaría la pregunta abierta
    # (`INTENTOS_PREGUNTA`) y obligaría a volver a pedir el expediente. Es tolerancia de
    # FORMA, como aceptar «?» o «SÍ» con tilde: una cadena que no admite dos
    # lecturas. Solo para SI y NO, y solo cuando es la palabra sola.
    if normalizar(crudo.strip(" .!¡")) in ("SI", "NO"):
        return Comando(SI if normalizar(crudo.strip(" .!¡")) == "SI" else NO)

    partes = crudo.split()
    norm = [normalizar(p) for p in partes]

    # --- Dos palabras exactas ---
    # `MIS EXPEDIENTES` se acepta además de `EXPEDIENTES`, que es el único que
    # nombra la ayuda: es una forma que alguien puede haber aprendido.
    if norm[:2] == ["MIS", "EXPEDIENTES"] and len(norm) == 2:
        return Comando(LISTA)
    if norm[:2] == ["BORRAR", "TODO"] and len(norm) == 2:
        return Comando(BORRAR)
    if norm[:2] == ["BORRAR", "NOMBRE"] and len(norm) == 2:
        return Comando(BORRAR_NOMBRE)
    # `QUE ES`, y también `QUÉ ES`: `normalizar` saca la tilde, así que las
    # dos formas llegan igual. Se aceptan las dos palabras y la sola por si
    # alguien escribe una: es forma exacta en los dos casos.
    if norm[:2] == ["QUE", "ES"] and len(norm) == 2:
        return Comando(QUE_ES)
    # `/preguntas_frecuentes` llega así, con el guion bajo traducido a espacio.
    if norm[:2] == ["PREGUNTAS", "FRECUENTES"] and len(norm) == 2:
        return Comando(QUE_ES)

    # --- Una palabra exacta ---
    if len(norm) == 1:
        # "?" es AYUDA. Es tolerancia de FORMA: una cadena exacta que no
        # admite dos lecturas, igual que aceptar "SÍ" y "si". No es deducir
        # que alguien "parece perdido".
        unico = {"AYUDA": AYUDA, "?": AYUDA, "¿?": AYUDA, "¿": AYUDA,
                 "EXPEDIENTES": LISTA,
                 "SI": SI, "NO": NO, "MAS": MAS,
                 "MENOS": MENOS, "BAJA": BAJA, "CONSULTA": CONSULTA,
                 "DECRETOS": DECRETOS, "ULTIMOS": ULTIMOS, "JUZGADO": JUZGADO,
                 "AUDIENCIAS": AUDIENCIAS,
                 "QUEES": QUE_ES,
                 "PRIVACIDAD": PRIVACIDAD, "TERMINOS": TERMINOS,
                 # /Preguntas es el nombre, igual que en
                 # la web ("Preguntas frecuentes"). QUE ES y /que_es también
                 # valen.
                 "PREGUNTAS": QUE_ES,
                 # /preguntas_frecuentes es el nombre que publica la ayuda; los otros
                 # también andan.
                 "PREGUNTAS_FRECUENTES": QUE_ES,
                 # Sin barra también, porque la ayuda dice "con barra o sin
                 # ella", y el adaptador traduce el guion bajo solo cuando
                 # viene la barra.
                 "BORRAR_TODO": BORRAR, "BORRAR_NOMBRE": BORRAR_NOMBRE,
                 "QUE_ES": QUE_ES}.get(norm[0])
        if unico:
            return Comando(unico)

    # `/buscar_edictos` llega como dos palabras: el adaptador traduce el guion
    # bajo a un espacio. Va ANTES que `EDICTOS` porque comparte la segunda
    # palabra, y sin esto `BUSCAR EDICTOS` no matchearía ninguna de las dos
    # reglas y sería "no entendí".
    if norm[:2] == ["BUSCAR", "EDICTOS"] and len(norm) == 2:
        return Comando(BUSCAR_EDICTOS)
    # Sin barra también, por lo mismo que `borrar_todo` (más arriba): la ayuda
    # dice que los comandos andan con barra o sin ella, y el guion bajo solo lo
    # traduce el adaptador cuando viene la barra.
    if norm == ["BUSCAR_EDICTOS"]:
        return Comando(BUSCAR_EDICTOS)
    # Los botones de los intentos: «Sí» y «probar otro nombre», con el
    # número del intento al que contestan, porque un botón es un mensaje
    # congelado en el tiempo.
    if (norm[0] == "BUSCAR_EDICTOS" and len(norm) == 3
            and norm[1] in ("ENCONTRADO", "OTRO") and norm[2].isdigit()):
        return Comando(BUSCAR_EDICTOS, argumento=f"{norm[1]} {norm[2]}")
    # Volver a mandar el enlace de un resultado que ya se entregó: es un
    # botón y no un comando escrito, porque solo tiene sentido si hay un
    # resultado, y eso lo sabe la pantalla que lo ofrece. No lleva número: el
    # aviso lo elige el núcleo, que es el que sabe cuál fue el último.
    if norm[:2] == ["BUSCAR_EDICTOS", "REENVIAR"] and len(norm) == 2:
        return Comando(BUSCAR_EDICTOS, argumento="REENVIAR")

    # El otro del par es una sola palabra, `VIGILAR`, con su argumento opcional
    # (`CAMBIAR`, `APAGAR`). No hay forma de dos palabras ni alias.
    # Las acciones de la ficha traen la fila, separada por un espacio y no por
    # dos puntos: `VIGILAR CAMBIAR 7`. Se lee como el argumento
    # `CAMBIAR:7`, que es como lo atiende el núcleo. Con dos puntos en el botón,
    # el adaptador creería que el 7 es una suscripción.
    if norm[0] == "VIGILAR" and len(norm) == 3 and norm[2].isdigit():
        return Comando(VIGILAR, argumento=f"{norm[1]}:{norm[2]}")
    if norm[0] == "VIGILAR" and len(norm) <= 2:
        return Comando(VIGILAR, argumento=norm[1] if len(norm) == 2 else "")

    # La ficha de un expediente. Llega SOLO de un botón de la lista, con
    # su suscripción en el `callback_data`; no hay forma escrita, porque escribir
    # el alias es lo que ya hacen `/ultimos` y los demás.
    if norm[0] == "VER_EXPEDIENTE":
        return Comando(VER_EXPEDIENTE)
    if norm[0] == "VER_NOMBRE":
        return Comando(VER_NOMBRE, argumento=norm[1] if len(norm) == 2 else "")
    # Los botones de los edictos de un expediente, de chats anteriores: no hay
    # interruptor, y llevan a la lista. Van antes
    # que `EDICTOS <algo>`, el del seguimiento por nombre, que comparte la
    # primera palabra: sin esto `EDICTOS EXPEDIENTE` caería ahí con «EXPEDIENTE»
    # de argumento y apagaría el nombre. Llegan como una sola palabra (el guion
    # bajo solo se traduce cuando el texto empieza con barra) o en tres.
    if norm[0] in ("EDICTOS_EXPEDIENTE_DESACTIVAR", "EDICTOS_EXPEDIENTE_ACTIVAR"):
        return Comando(EDICTOS_EXPEDIENTE, argumento=norm[0].rsplit("_", 1)[1])
    if norm[:3] in (["EDICTOS", "EXPEDIENTE", "DESACTIVAR"],
                    ["EDICTOS", "EXPEDIENTE", "ACTIVAR"]) and len(norm) == 3:
        return Comando(EDICTOS_EXPEDIENTE, argumento=norm[2])
    if norm[:2] == ["EDICTOS", "EXPEDIENTE"] or norm[0] == "EDICTOS_EXPEDIENTE":
        corte = 2 if norm[:2] == ["EDICTOS", "EXPEDIENTE"] else 1
        resto_norm = " ".join(norm[corte:])
        if not resto_norm:
            return Comando(EDICTOS_EXPEDIENTE)
        if resto_norm.isdigit():
            return Comando(EDICTOS_EXPEDIENTE, posicion=int(resto_norm))
        # Del texto ORIGINAL: el alias conserva tildes y mayúsculas.
        return Comando(EDICTOS_EXPEDIENTE,
                       argumento=" ".join(partes[corte:]).strip())

    # `EDICTOS CAMBIAR` y `EDICTOS apagar` valen, y no es cortesía:
    # los manda un botón, y un botón es un mensaje congelado en el tiempo.
    # El que está en la pantalla de alguien tiene que seguir haciendo lo que dice.
    if norm[0] == "EDICTOS" and len(norm) == 2:
        return Comando(VIGILAR, argumento=norm[1])

    # Y a secas, `/edictos` no es el seguimiento: pregunta cuál de los dos. La persona que lo escribe puede querer cualquiera de las dos
    # cosas, y elegir por ella es justo lo que el bot no hace.
    if norm == ["EDICTOS"]:
        return Comando(EDICTOS)

    # `ALTA` es el número con nombre de comando, para que se escriba como los
    # demás: `/alta 999-99999/2099` hace exactamente lo mismo que el número
    # solo. Lo que viene después se parsea como si se hubiera escrito suelto,
    # así que un número mal escrito da el mismo error de formato.
    if norm == ["ALTA"]:
        return Comando(ALTA)
    if norm[0] == "ALTA" and len(partes) > 1:
        resto = parsear(" ".join(partes[1:]))
        if resto.nombre == IUE:
            return resto
        # Lo que viene después de /alta y no es un número sigue siendo /alta: la persona escribió el
        # comando con el argumento mal escrito, y ahí corresponde explicar el formato. `IUE_INVALIDA`
        # quiere decir «un número suelto», que fuera del alta no se asume que sea nada.
        return Comando(ALTA, argumento=" ".join(partes[1:]))

    # --- Comando con argumento ---
    if norm[0] == "BAJA" and len(norm) == 2 and norm[1].isdigit():
        return Comando(BAJA, posicion=int(norm[1]))

    # DECRETOS y ULTIMOS aceptan el número de la lista O el nombre. Las dos
    # son formas exactas: el número es una posición y el nombre es una cadena
    # que la persona eligió y puede leer en MIS EXPEDIENTES. No hay
    # interpretación, y por eso el nombre no puede ser solo dígitos: ahí sí
    # habría dos lecturas para la misma cadena (ver `parece_posicion`).
    if norm[0] in CON_OBJETIVO and len(partes) > 1:
        cual = CON_OBJETIVO[norm[0]]
        resto_norm = " ".join(norm[1:])
        if resto_norm.isdigit():
            return Comando(cual, posicion=int(resto_norm))
        # Del texto ORIGINAL: el alias conserva tildes y mayúsculas.
        return Comando(cual, argumento=" ".join(partes[1:]).strip())

    # `ALIAS` a secas: es el comando, le falta el argumento. Se distingue de
    # un texto cualquiera para poder preguntar qué nombre poner, en vez de
    # contestar "no entendí" a alguien que escribió exactamente lo que la
    # ayuda le enseñó. Mismo criterio que `BAJA` sin número.
    if norm == ["ALIAS"]:
        return Comando(ALIAS)

    if norm[0] == "ALIAS" and len(partes) > 1:
        # El argumento sale del texto ORIGINAL: el alias conserva tildes y
        # mayúsculas tal como la persona lo escribió.
        return Comando(ALIAS, argumento=" ".join(partes[1:])[:MAX_ALIAS].strip())

    if norm[0] == "SEGUIR" and len(partes) > 1:
        return Comando(SEGUIR, argumento=" ".join(partes[1:]).strip())

    # --- Número de expediente ---
    canonica = canonizar_iue(crudo)
    if canonica:
        return Comando(IUE, argumento=canonica)

    # Copiado y pegado con texto alrededor: "IUE: 999-99999/2099". La
    # condición para que sea seguro es que haya UNA sola. Con dos o más no se
    # adivina cuál: se pide una.
    encontradas = iues_en(crudo)
    if len(encontradas) == 1:
        return Comando(IUE, argumento=encontradas[0])
    if len(encontradas) > 1:
        return Comando(IUE_AMBIGUA)

    if parece_iue(crudo):
        return Comando(IUE_INVALIDA)

    # Cualquier otra cosa. No se adivina: contesta la ayuda.
    return Comando(DESCONOCIDO)


# Qué usa el núcleo y qué usan los adaptadores, medido.
# `contiene_iue`, `parece_iue`, `parece_posicion` y `normalizar` hoy solo las
# usa el núcleo: ningún adaptador las llama. Se quedan públicas porque son la
# definición de qué forma tiene una IUE y qué es tolerancia de forma,
# y ahí es donde un adaptador nuevo las va a buscar.
# Se anota en vez de dejarlo implícito: una función pública sin usuarios
# externos parece parte del contrato y puede no estar ejercida desde afuera
# por ninguno. Las cuatro tienen test propio, así que la ausencia de
# llamadores no las deja sin cubrir.


def enlace_pj(iue):
    """El buscador del PJ para esa IUE, o None si la IUE no tiene la forma.

    NO es un enlace directo: el buscador del PJ es POST y no se puede enlazar.
    Lo que se manda es la portada, y la persona escribe el
    número. Es un paso más, y es el único que hay.

    Lo usa solo telegram: la web usa un formulario que POSTEA al buscador del
    PJ y aterriza en el expediente, que es mejor que la portada.

    **La decisión de cuándo ofrecer el camino al PJ es del núcleo y no del
    canal**, y un canal sin capacidad de postear formularios, como un SMS, va a
    necesitar exactamente esto.

    Que el bot mande a la portada y la web al expediente es del canal: un
    mensaje de chat no puede llevar un POST.
    """
    if not RE_IUE.match((iue or "").strip()):
        return None
    return textos.PJ_BUSCADOR

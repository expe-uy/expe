"""
Glosario estático de términos jurídicos.

Explica qué significa una palabra del castellano jurídico, no qué pasa en el
caso concreto. Cero llamadas a un modelo, cero datos saliendo.

El riesgo está en el matching, no en el diccionario. El texto del decreto trae
nombres propios de terceros que nunca dieron consentimiento, y un término que
matchea un apellido termina resaltando el nombre de una persona y colgándole
una definición jurídica. Por eso:

  - Palabra completa, nunca subcadena. "vista" no matchea dentro de "revista".
  - Sensible a mayúsculas. Los términos van en minúscula y solo matchean en
    minúscula, así que "VISTA" o "Vista", que es como aparecen los apellidos
    en estos documentos, no matchean.

Por qué funciona y hasta dónde. Hoy los decretos escriben los nombres en
mayúsculas y los términos jurídicos en minúscula, así que la sensibilidad a
mayúsculas separa bien las dos cosas. Eso NO está garantizado: un decreto
puede abrir una frase con "Vista" o escribir un apellido en Title Case. En
esos casos el término no se resalta, y está bien.

La decisión es aceptar falsos negativos. El costo de no explicar una palabra
es que la persona no la entiende, que es exactamente donde ya estaba. El costo
de resaltar un apellido es tratar el nombre de un tercero como si fuera
vocabulario jurídico, y ese tercero nunca dio consentimiento para nada.

NO AGREGAR `re.IGNORECASE`. Parece un arreglo, porque resalta más términos, y
es justamente la regresión: con IGNORECASE, `VISTA` adentro de un nombre
propio vuelve a matchear.

Las definiciones son borradores para validar con un abogado, igual que las de
`scripts/movimientos.py`. Están redactadas como información, no como
asesoramiento: ninguna dice qué hacer.

Agregar un término es agregar una línea a TERMINOS.
"""

import re
from dataclasses import dataclass

# Cada vocal, con y sin tilde, apunta a la clase que las acepta a las dos. El
# mapa tiene que tener las DOS formas como clave: si solo tuviera la vocal
# pelada, un término escrito con tilde en el diccionario seguiría sin
# encontrar el texto sin tilde, que es justo como escribe el PJ.
#
# SOLO MINÚSCULAS: es lo que hace que tolerar la tilde no toque la protección
# de los nombres propios.
VOCALES = {}
for _grupo in ("aá", "eé", "ií", "oó", "uúü"):
    for _c in _grupo:
        VOCALES[_c] = _grupo


def tolerar_tildes(patron):
    """Hace que `téngase` matchee también `tengase`, y al revés.

    La protección de los nombres propios es la sensibilidad a mayúsculas, no
    la tilde. Un apellido en estos documentos aparece como `VISTA` o `Vista`,
    y con estas clases de caracteres, que son todas minúsculas, sigue sin
    matchear. Por eso esto no es la puerta de atrás del `IGNORECASE` que el
    encabezado prohíbe: es ortogonal.

    Hace falta porque el PJ escribe sin tildes: un decreto dice "Tengase
    presente" y el término del glosario es "téngase presente". Sin esto no
    falla nada: la página sale igual, con un término menos resaltado, y nadie
    tiene cómo notarlo.

    La `ñ` queda afuera a propósito: fundir `ñ` con `n` haría que `ano` y
    `año` sean lo mismo, y no vale la pena por un caso que todavía no vimos.
    """
    salida = []
    for c in patron:
        salida.append(f"[{VOCALES[c]}]" if c in VOCALES else c)
    return "".join(salida)


def _inicial_con_mayuscula(frase):
    """Clase de caracteres para la primera letra, con las dos cajas.

    Se usa SOLO en frases de varias palabras: ver `Termino.regex`.
    """
    c = frase[0].lower()
    variantes = VOCALES.get(c, c)
    return f"[{variantes}{variantes.upper()}]"


@dataclass(frozen=True)
class Termino:
    frase: str
    definicion: str
    # Solo para los que no son una frase literal, como la abreviatura de fojas.
    patron: str = ""

    def es_frase(self):
        """Más de una palabra. Es lo que habilita la mayúscula inicial."""
        return len(self.frase.split()) > 1

    def regex(self):
        if self.patron:
            return re.compile(rf"\b{self.patron}\b")
        cuerpo = tolerar_tildes(re.escape(self.frase))
        if self.es_frase():
            # Mayúscula inicial, solo en frases de varias palabras.
            # El argumento es verificable y por eso se acepta: un apellido es
            # UNA palabra. `VISTA` y `Vista` pueden ser el nombre de un
            # tercero; "vista personal a la defensa" no puede serlo ninguna
            # frase de cuatro palabras. Entonces permitir la mayúscula inicial
            # acá no expone a nadie.
            # Hace falta porque los decretos abren la frase con el término
            # ("Tengase presente" al principio de la oración), y con la regla
            # estricta no se resaltaría.
            # Los términos de UNA palabra siguen con la regla estricta, que es
            # donde está el riesgo entero.
            cuerpo = _inicial_con_mayuscula(self.frase) + cuerpo[len(
                tolerar_tildes(re.escape(self.frase[0]))):]
        # Sin IGNORECASE, a propósito: ver el encabezado del módulo
        return re.compile(rf"\b{cuerpo}\b")


# Los términos que se marcan en el texto de una resolución, con su explicación.
TERMINOS = [
    Termino(
        "téngase presente",
        "El juzgado deja constancia de que recibió algo que se presentó. No "
        "resuelve todavía sobre el fondo del asunto.",
    ),
    Termino(
        "vista personal a la defensa",
        "El juzgado le pasa el expediente a la defensa para que lo lea y diga "
        "lo suyo antes de que se resuelva.",
    ),
    Termino(
        "intervención jurisdiccional",
        "Que en el asunto intervenga un juez, y no solamente una oficina "
        "administrativa.",
    ),
    Termino(
        "fs.",
        "Abreviatura de «fojas». Es el número de hoja del expediente donde "
        "está lo que se menciona.",
        patron=r"fs\.\s*\d+",
    ),
    # Ninguna definición dice qué hacer: explican qué es, no aconsejan. Ninguna
    # está validada todavía por un abogado. Los de UNA palabra siguen la regla
    # estricta de minúscula (los apellidos no se tocan); `vista` sola se detecta solo en minúscula.
    Termino(
        "córrase traslado",
        "El juez ordena dar traslado: pasarle a una parte lo que presentó la otra para que lo conozca y conteste.",
    ),
    Termino(
        "traslado",
        "El juzgado le da a una parte lo que presentó la otra para que lo conozca y conteste. Por lo general el plazo es de seis días, "
        "salvo que la ley o el juez fijen otro.",
    ),
    Termino(
        "vista",
        "Parecida al traslado: el juzgado le muestra a una parte lo que se presentó para que opine. Por lo general el plazo es de tres días.",
    ),
    Termino(
        "notifíquese",
        "El juez ordena comunicar la resolución a las partes. Se puede hacer en la oficina del juzgado, en el domicilio, con un cedulón o por edicto, "
        "según el caso.",
    ),
    Termino(
        "agréguese",
        "El juez ordena agregar al expediente lo que se presentó.",
    ),
    Termino(
        "cúmplase",
        "El juez ordena cumplir lo que ya se resolvió.",
    ),
    Termino(
        "ofíciese",
        "El juez ordena mandar un oficio: una comunicación formal del juzgado a otra autoridad o institución, como otro juzgado, la policía o un banco.",
    ),
    Termino(
        "intímese",
        "El juez ordena intimar a alguien: pedirle de manera formal que haga algo dentro de un plazo.",
    ),
    Termino(
        "intimación",
        "Pedido formal del juzgado para que alguien haga algo dentro de un plazo.",
    ),
    Termino(
        "emplácese",
        "El juez ordena emplazar: llamar a quien fue demandado para que se presente al juicio dentro de un plazo.",
    ),
    Termino(
        "emplazamiento",
        "El llamado del juzgado a quien fue demandado para que se presente al juicio dentro de un plazo. Si no se presenta, el juicio sigue sin esa persona.",
    ),
    Termino(
        "apercibimiento",
        "El aviso de lo que pasa si no se cumple lo que el juzgado pidió; por ejemplo, que el juicio siga sin esa persona.",
    ),
    Termino(
        "providencia",
        "Una resolución del juez, por lo general de trámite: ordena el siguiente paso del juicio sin resolver el fondo.",
    ),
    Termino(
        "estese a lo dispuesto",
        "El juzgado remite a lo que ya resolvió antes sobre el mismo tema.",
    ),
    Termino(
        "a sus antecedentes",
        "Lo presentado se agrega al expediente para tenerlo presente cuando se resuelva.",
    ),
    Termino(
        "téngase por presentado",
        "El juzgado deja constancia de que se presentó algo. Todavía no decide lo que se pidió.",
    ),
    Termino(
        "al despacho",
        "El expediente está en el despacho del juez, a la espera de que lo mire y resuelva.",
    ),
]


def encontrar(texto):
    """Ubica los términos en el texto. Devuelve [(inicio, fin, Termino)].

    Los solapamientos se resuelven a favor del match más largo: si el texto
    dice "vista personal a la defensa", se explica la frase entera y no
    "vista" por su cuenta.
    """
    hallazgos = []
    for termino in TERMINOS:
        for m in termino.regex().finditer(texto):
            hallazgos.append((m.start(), m.end(), termino))

    hallazgos.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    sin_solapar, tope = [], -1
    for inicio, fin, termino in hallazgos:
        if inicio >= tope:
            sin_solapar.append((inicio, fin, termino))
            tope = fin
    return sin_solapar


def _ancla(termino):
    return "def-" + re.sub(r"[^a-z0-9]+", "-", termino.frase.lower()).strip("-")


def resaltar(texto):
    """Devuelve (html, terminos_encontrados).

    El texto se escapa ANTES de insertar markup: es texto de terceros y va
    literal a la página. Los términos se buscan sobre el texto ya escapado,
    así los offsets corresponden a lo que se emite.

    El resaltado es un ancla a la definición de más abajo, no un tooltip: en
    un teléfono no hay hover, y `title` no se puede tocar.
    """
    from html import escape

    escapado = escape(texto)
    partes, ultimo, encontrados = [], 0, []
    for inicio, fin, termino in encontrar(escapado):
        partes.append(escapado[ultimo:inicio])
        partes.append(
            f'<a class="termino" href="#{_ancla(termino)}">{escapado[inicio:fin]}</a>'
        )
        ultimo = fin
        if termino not in encontrados:
            encontrados.append(termino)
    partes.append(escapado[ultimo:])
    return "".join(partes), [(_ancla(t), t) for t in encontrados]

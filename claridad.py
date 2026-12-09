"""Los marcadores de claridad que usa algo más que la auditoría de textos: la definición de oración y su tope.

Viven acá y no en `tests/test_claridad.py` porque `llano_ia.verificar` los usa en producción, y una regla que se
aplica en dos lados tiene una sola definición `tests/test_claridad.py` los importa de acá.
"""
import re

# Oración larga. La tesis pide "oraciones breves"; el número es nuestro. 30 y
# no 25 porque la única que queda entre esos dos valores es la advertencia del
# límite estructural, que es condicional ("si te cita... eso está en...") y
# parte la frase le saca el vínculo entre la condición y la consecuencia, que
# es justamente lo que hay que entender.
MAX_PALABRAS = 30


def bloques(texto):
    return [b for b in re.split(r"\n\s*\n", texto) if b.strip()]


def oraciones(bloque):
    """Las oraciones de un bloque, o ninguna si el bloque no es prosa.

    Un bloque sin punto ni signo de cierre es una lista —la ayuda del bot es
    `COMANDO` y abajo su línea— y ahí contar oraciones da el bloque entero
    como una sola de noventa palabras. No se puede medir el largo de las
    oraciones de algo que no tiene oraciones.
    """
    # UN RENGLÓN QUE EMPIEZA CON "/" ES UN ÍTEM DE LISTA: la ayuda
    # compacta tiene un comando por renglón. No es una oración de un párrafo,
    # así que no suma a MAX_ORACIONES; su largo se mide aparte, en
    # `test_oraciones_breves`, con el mismo tope de palabras.
    bloque = "\n".join(l for l in bloque.splitlines()
                       if not l.strip().startswith("/"))
    bloque = re.sub(r"\{[^}]*\}", "X", bloque)
    if not re.search(r"[.!?]", bloque):
        return []
    return [o.strip() for o in
            # Un «?» suelto, rodeado de espacios («Con /ayuda o ? ves…»), es el comando y no cierra una oración.
            re.split(r"(?<=\S[.!?])\s+", bloque.replace("\n", " ")) if o.strip()]


def oraciones_largas(texto):
    """Cuántas oraciones del texto pasan de `MAX_PALABRAS`. Un texto sin signo de cierre cuenta como una sola."""
    ors = [o for b in bloques(texto) for o in oraciones(b)] or [texto]
    return sum(len(o.split()) > MAX_PALABRAS for o in ors)


# Los tres chequeos que siguen son motivo de descarte en `llano_ia.verificar`: un resumen bien escrito no los
# dispara. Los umbrales son nuestros.
# Futuro del subjuntivo: «-are(n)», «-iere(n)», «fuere(n)» y «-jere(n)». Lo que la expresión agarra y no es,
# uno por uno: el presente de los verbos que diptongan («quiere», «prefiere», «sugiere», «hiere») y el presente del
# subjuntivo de los verbos en «-arar» («compare», «declare»), que se separa del futuro por el largo: el futuro de un
# verbo en «-ar» de siete letras o más tiene nueve o más («declarare»), y con menos de ocho no se cuenta («pagare» se
# pierde, a cambio de no marcar «prepare»).
FUTURO_SUBJUNTIVO = re.compile(r"\b(?:[a-záéíóúñ]{5,}aren?|[a-záéíóúñ]+ieren?|fueren?|[a-záéíóúñ]+jeren?)\b", re.I)
FUTURO_FALSOS = re.compile(r"(?:quier|fier|gier|^hier)en?$", re.I)

# Gerundio: «-ando», «-iendo», «-yendo». Las que terminan así y no son gerundio, una por una.
GERUNDIO = re.compile(r"\b[a-záéíóúñ]+(?:ando|iendo|yendo)\b", re.I)
GERUNDIO_FALSOS = {"cuando", "mando", "comando", "bando", "blando", "demando", "ando", "entiendo", "atiendo",
                   "extiendo", "tiendo", "defiendo", "remiendo"}

# Las palabras de juzgado que un resumen no puede dejar solas, con sus formas. «Sin traducir»: la oración que la trae no tiene un
# paréntesis ni «es decir», «quiere decir», «o sea» o «significa». Es lo que se puede ver sin leer; si la traducción
# está en la oración de al lado, cuenta igual (sobra, no falta).
PALABRAS_DE_JUZGADO = re.compile(
    r"\b(?:autos|traslados?|vista|emplaz\w*|apercib\w*|cedul[oó]n|est[eé]se)\b", re.I)
TRADUCCION = re.compile(r"\(|\bes decir\b|\bquiere decir\b|\bo sea\b|\bsignifica", re.I)


def futuro_subjuntivo(texto):
    """Cuántas formas del futuro del subjuntivo («compareciere», «hubiere») trae el texto."""
    return sum(not FUTURO_FALSOS.search(m.group(0)) for m in FUTURO_SUBJUNTIVO.finditer(texto or ""))


def gerundios(oracion):
    """Cuántos gerundios trae una oración."""
    return sum(m.group(0).lower() not in GERUNDIO_FALSOS for m in GERUNDIO.finditer(oracion))


def _oraciones_de(texto):
    return [o for b in bloques(texto) for o in oraciones(b)] or [texto]


def gerundio_doble(texto):
    """Si alguna oración del texto trae dos gerundios o más."""
    return any(gerundios(o) >= 2 for o in _oraciones_de(texto or ""))


def palabra_de_juzgado_sin_traducir(texto):
    """Si alguna oración trae una palabra de juzgado sin un paréntesis, «es decir», «o sea»… en la misma oración."""
    return any(PALABRAS_DE_JUZGADO.search(o) and not TRADUCCION.search(o) for o in _oraciones_de(texto or ""))

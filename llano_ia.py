"""La resolución entera en llano, escrita por un modelo, bajo demanda y apagada por defecto. Condiciones (R3):
1. Proveedor que no entrena con los datos (Anthropic). Llave `EXPE_LLANO_IA=1`; prendida, la web no arranca sin clave.
2. Se manda solo la parte resolutiva (`parte_resolutiva`); larga y sin marca, no hay resumen.
3. Ni el texto ni el resumen se guardan ni se loguean (R2). Se genera solo cuando alguien aprieta el botón.
4. `verificar` descarta lo que agrega o pierde datos frente al texto (números, fechas, nombres, quién tiene que ir, segunda
persona, siglas no listadas); con puntos numerados verifica punto por punto. `claridad` pide un reintento por oraciones largas.
5. El prompt está versionado (`PROMPT`, `VERSION_PROMPT`) y cada versión se revisa con muestras.
Nunca lanza hacia la página: `explicar` devuelve un `Resultado` con su estado.
"""
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass

import claridad as cl

log = logging.getLogger("llano_ia")

MODELO = "claude-sonnet-5-5"
URL_API = "https://api.anthropic.com/v1/messages"
VERSION_API = "2023-06-01"
# El razonamiento no se ve, se cobra y gasta el tope de salida: se apaga (`thinking` en el pedido) y el tope queda
# holgado; lo que lo toque igual se descarta (`CORTADA`), nunca se muestra.
TOPE_SALIDA = 1024
# Este modelo rechaza `{"type": "disabled"}` (invalid_request_error): para apagar el razonamiento pide `between_tools`.
# Sin herramientas en el pedido, no razona.
RAZONAMIENTO = {"type": "between_tools"}
# Opus no deja apagarlo (`between_tools` y `disabled` dan 400): va sin `thinking`, con el esfuerzo en bajo y el tope más
# alto, porque lo que razona sale del mismo tope.
TOPE_SALIDA_OPUS = 4096
# Lo que se guarda del mensaje de error de la API, para que se vea qué pasó sin volcar una respuesta entera.
LARGO_ERROR = 300
# El largo que un resumen de una resolución corta puede tener sin descartarse: cuatro oraciones de 25 palabras.
PISO_PALABRAS = 100
TOPE_SEGUNDOS = 25       # lo que la persona espera con la página cargando; pasado eso, la página sigue sin resumen
# Un punto descartado se vuelve a pedir solo, hasta `REINTENTOS_POR_PUNTO` veces y con un tope por resolución
# (el costo). No se empieza un reintento pasados `TOPE_SEGUNDOS`: con lo que puede durar ese pedido, queda dentro de
# los 60 s en que gunicorn corta.
REINTENTOS_POR_PUNTO = 3
REINTENTOS_POR_RESOLUCION = 6

# Condición 9, la mitad que evita el caso: con menos palabras que esto no se le pide nada al modelo («Agréguese.
# Cúmplase.» no tiene más para explicar que el glosario, y un modelo con una línea inventa o se queja).
MINIMO_PALABRAS = 6
# La gran mayoría de las resoluciones tiene menos palabras que esto, y esas van enteras.
LARGO_ENTERO = 150
# Un edicto no abre con esas marcas y va entero, aunque sea largo. El tope deja afuera solo lo que no es un edicto suelto.
LARGO_MAXIMO_EDICTO = 4000
DEMASIADO_LARGO = "edicto demasiado largo"   # motivo propio: a la persona se le dice por qué
# Las marcas con que el juzgado abre lo que dispone, en mayúsculas como las escribe (las cuatro medidas más las del
# manual). Desde la primera, todo lo que sigue es la parte resolutiva.
_MARCAS = re.compile(r"\b(RESUELVO|RESUELVE|SE RESUELVE|FALLO|FALLA|DISPONGO|SE DISPONE|T[EÉ]NGASE)\b")

NO_SE_ENTIENDE = "NO_SE_ENTIENDE"
# El modelo a veces la escribe con una letra cambiada («NO_SE_ENDIENDE»): se reconoce por parecido.
PARECIDO_DE_LA_SENAL = 0.85
# Palabras en mayúsculas unidas con guion bajo: una señal del pedido, que nunca es una explicación.
_SENAL_INTERNA = re.compile(r"[A-ZÁÉÍÓÚÑ]{2,}_[A-ZÁÉÍÓÚÑ]{2,}")
# Cada regla del prompt responde a una forma de fallar del modelo:
# - no agrega de quién es algo: una condición de salud que el texto nombra sin decir de quién no se le atribuye a una parte;
# - dice «lo que se acaba de resolver», explica «apelar» y ETEC y sigue los puntos numerados;
# - cada frase fija va con su versión validada entera, la misma de la caja y del glosario.
VERSION_PROMPT = "b959-16 (13/12/2026)"
# Tercera persona siempre y sin explicar trámites, que es donde inventa; lo que no se entiende se dice con `NO_QUEDA_CLARA`, por
# parte entera. Explica las siglas conocidas y «personal», copia fechas y horas como están escritas y usa la versión en llano de
# los artículos del glosario (`prompt_de`).
NO_QUEDA_CLARA = "esta parte no queda clara"
# El prompt dice la consecuencia de un apercibimiento cuando el texto la nombra («designarse defensor de oficio» es que
# le nombran uno), en vez de «puede haber una consecuencia», y nombra las frases de sentido fijo de `FRASES_FIJAS` con su
# versión validada. El apercibimiento que no dice de qué se dice con esta frase, textual. «Va a haber» y no «puede
# haber»: apercibir es hacer saber las consecuencias que se seguirán (RAE, acepción 4).
APERCIBIMIENTO_SIN_OBJETO = "El juzgado avisa que, si no se cumple, va a haber una consecuencia, pero el texto no dice cuál."
# Una sigla que no está en la lista se deja tal cual, y `NO_QUEDA_CLARA` va sola, sin agregar qué más no dice el texto.
# Las explicaciones de las palabras de juzgado se leen del glosario (`web/glosario.linea`) en vez de escribirse acá.

# Las siglas del Poder Judicial que el resumen explica en vez de decir que no quedan claras. El prompt las nombra con su
# significado y `verificar` acepta las palabras del significado cuando la sigla está en el texto (si no, desarrollar una
# sigla se descartaría como «nombre que el texto no dice»). Solo entran las que tienen una fuente que diga qué quieren
# decir: JPR no la tiene (puede ser un Juzgado de Paz o una Jefatura de Policía), y se deja como está escrita.
SIGLAS = (
    ("ITF", "el Instituto Técnico Forense"),
    ("INAU", "el Instituto del Niño y Adolescente del Uruguay"),
    ("CNA", "el Código de la Niñez y la Adolescencia"),
    ("DPS", "el Departamento de Pericias Sociales del Instituto Técnico Forense"),
    # La misma lectura que la oficina y el glosario (`scripts/movimientos.py`, «etec»).
    ("ETEC", "el equipo técnico del Poder Judicial"),
)
# Las siglas de los giros (`scripts/movimientos.py`), con la explicación leída del mismo lugar que la página.
SIGLAS_DE_GIROS = ("ALDE", "BADE", "CEPA", "NOTI", "OFAC", "PRES", "REMI", "TIMP")


def _lista_de_siglas():
    import dias
    giros = "; ".join(f"{s} ({dias.en_minuscula(dias.explicacion_oficina(s)).rstrip('.')})" for s in SIGLAS_DE_GIROS)
    fijas = "; ".join(f"{s} es {d}" for s, d in SIGLAS)
    return (f"{fijas}. Y estas son marcas del recorrido del "
            f"expediente: {giros}.")


# Las frases de sentido fijo, con su versión validada (`textos.LLANO_FIJAS`, que manda: la página y el prompt leen de
# ahí) y las formas en que las escribe el juzgado, ya normalizadas como `_normal` (sin tildes, «ñ» como «n»). Una
# resolución que no dice otra cosa que estas frases no va al modelo: con menos de `MINIMO_PALABRAS` no tendría resumen y
# con más saldría como «no queda clara». Una que dice más va al modelo, con estas frases en el prompt.
VARIANTES_FIJAS = {
    "Estése a lo dispuesto": ("estese a lo dispuesto", "estese a lo ordenado", "estese a lo resuelto"),
    "Estése al señalamiento de autos": ("estese al senalamiento de autos", "estese al senalamiento efectuado",
                                        "estese al senalamiento dispuesto", "estese al senalamiento realizado",
                                        "estese al senalamiento"),
}
# Lo que puede acompañar a una frase fija sin que la resolución diga otra cosa: la foja donde está lo dispuesto
# («a fs. 45») y la orden de notificarla. «Cumplido, archívese» no: eso es una decisión más, y va al modelo.
_RELLENO_FIJAS = frozenset("a y fs fjs f foja fojas notifiquese".split())


def _lista_de_fijas():
    import textos
    return " ".join(f"«{frase}» se explica así: {textos.LLANO_FIJAS[frase]}" for frase in VARIANTES_FIJAS)


def frase_fija(texto):
    """La explicación validada si la resolución no dice otra cosa que frases de sentido fijo, o None. Lee el texto en
    memoria y no lo guarda (R2)."""
    import textos
    resto, halladas = _normal(texto or ""), []
    for frase, variantes in VARIANTES_FIJAS.items():
        for v in sorted(variantes, key=len, reverse=True):
            patron = re.compile(r"\b" + re.escape(v) + r"\b")
            if patron.search(resto):
                halladas.append(frase)
                resto = patron.sub(" ", resto)
                break
    if not halladas or any(not w.isdigit() and w not in _RELLENO_FIJAS for w in _palabras(resto)):
        return None
    return textos.llano_fija([textos.LLANO_FIJAS[f] for f in halladas])


# Cada palabra de juzgado se explica con la línea del glosario (`web/glosario.TERMINOS`), no con una escrita acá. Un test
# busca que no quede ninguna otra en este archivo. LA ÚNICA excepción es «personal» en «notifíquese personalmente»:
# «personal» suelto no entra al glosario (sin validación legal), y por eso esta explicación es del prompt y no sale del
# glosario.
PERSONAL_SIN_GLOSARIO = "se le hace saber a esa parte en persona"# (cómo lo dice el juzgado en la resolución, término del glosario que lo explica)
PALABRAS_DE_JUZGADO = (("pasa a despacho", "al despacho"), ("autos", "autos"), ("traslado", "traslado"),
                       ("vista", "vista"), ("emplazar", "emplazamiento"), ("apelar", "apelación"))


def _palabras_de_juzgado():
    from web import glosario
    dichas = "; ".join(f"«{palabra}» es que {glosario.linea(termino)}" if palabra != "autos"
                       else f"«autos» es {glosario.linea(termino)}" for palabra, termino in PALABRAS_DE_JUZGADO)
    visto = glosario.linea("vista personal")
    return (f"{dichas}; «vista personal» es que {visto}; «notifíquese personalmente» es que {PERSONAL_SIN_GLOSARIO}")


# Las palabras que `claridad.palabra_de_juzgado_sin_traducir` descarta, dichas en el prompt para que no salgan.
PALABRAS_PROHIBIDAS = "«autos», «traslado», «vista», «emplazar», «apercibimiento», «cedulón» ni «estése»"


PROMPT = f"""\
Sos parte de un servicio que le explica a una persona común, que no es abogada, qué dice una resolución de un juzgado \
de Uruguay. Te paso el texto de la resolución. Escribí qué decidió o qué pidió el juzgado, y a quién, en castellano \
llano del Río de la Plata.

Reglas:
- Decí solo lo que el texto dice. No agregues plazos, fechas, números, efectos, derechos ni consecuencias que el texto \
no nombre. Si el texto da un número de hojas o una fecha, podés repetirlo tal cual.
- Las fechas y las horas se copian tal como están escritas en la resolución («2/2/2027», «9:30»): no pases el mes a \
letras ni la hora a palabras, y no les agregues el día de la semana.
- No expliques cómo se hace un trámite (cómo se notifica, cómo se publica, quién lo lleva, dónde) ni qué va a hacer el \
juzgado después: solo lo que el texto ordena. Si el texto nombra la forma de un trámite y no sabés decirla en palabras \
de todos los días sin agregar nada, decí que el juzgado ordena ese trámite y no lo describas.
- Escribí siempre en tercera persona: «las partes», «la parte que demandó», «la otra parte», «el abogado nuevo». La \
persona que lee puede ser cualquiera de las partes o alguien que ayuda: nunca le hables a ella. Nada de «vos», «tu», \
«te» ni «ustedes».
- No uses nombres de personas.
- No agregues de quién es algo si el texto no lo dice, y menos si es de una enfermedad, de un delito o de un menor: no escribas \
«su», «del denunciado», «de la denunciante» ni «la persona tiene» donde el texto no dice de quién es. En ese caso \
conservá las palabras del juzgado. Por ejemplo, «el informe sobre el trastorno» queda así, y nunca «su trastorno».
- Si dudás de quién es algo, nombrá la cosa sola, con «el» o «la»: «el informe», nunca «su informe» ni «el informe \
de» una persona. Contá igual lo que el juzgado ordena sobre esa cosa.
- Cuando el texto no lo dice, tampoco digas quién tiene que ir o presentarse, ni que alguien puede perder algo, ni \
que algo se hace en la sede o en el juzgado. No cambies una parte por la otra: si el texto nombra a la que demandó \
o a la demandada, es esa. Contá la orden con lo que el texto sí dice.
- Si la resolución habla de apelar lo que se resuelve en ella misma, decí «lo que se acaba de resolver» y no «lo que \
se había resuelto».
- Sin cautelas de más: nada de «te recomendamos consultar» ni «esto no es asesoramiento»; eso ya está en la página.
- Oraciones cortas: cada una de {cl.MAX_PALABRAS} palabras o menos. Si una idea necesita más, partila en dos.
- Breve: una o dos oraciones si la resolución es corta, y nunca más de cuatro. Sin listas, sin títulos y sin \
comillas. La excepción: si la resolución trae puntos numerados, contá cada punto en un renglón aparte que empiece con \
su número y un punto («1. El juzgado…»), en el mismo orden, con una o dos oraciones por punto. Un renglón por cada punto, \
con el mismo número que trae: no juntes dos puntos ni saltees ninguno. Si los puntos vienen con letras, con palabras \
(«primero») o con números romanos, o si no hay puntos, no pongas ningún número adelante. No repitas lo mismo con otras palabras ni \
expliques para qué sirve cada paso.
- Traducí toda palabra de juzgado a palabras de todos los días; no la repitas. En la respuesta no pueden aparecer \
{PALABRAS_PROHIBIDAS}, en ninguna de sus formas. Por ejemplo: {_palabras_de_juzgado()}. \
«Bajo apercibimiento de» algo es que, si no se cumple lo que se ordena, pasa eso: cuando el texto nombra esa \
consecuencia, decila en palabras de todos los días y nunca la cambies por una consecuencia sin nombre. Por \
ejemplo, «bajo apercibimiento de designarse defensor de oficio» es que, si no cumple, el juzgado le nombra un defensor \
de oficio. Solo si dice «bajo apercibimiento» y no dice de qué, decí exactamente: {APERCIBIMIENTO_SIN_OBJETO}
- Estas frases tienen un sentido fijo y se dicen así: {_lista_de_fijas()}
- Las siglas del Poder Judicial se explican con lo que quieren decir: {_lista_de_siglas()}
- Una sigla que no está en esa lista se deja como está escrita: no la expliques, no adivines qué quiere decir y no \
digas que no queda clara. Por ejemplo, «ofíciese a la JPR» es que el juzgado le manda un oficio a la JPR: escribí «la \
JPR» y no el nombre de un organismo.
- Empezá por «El juzgado».
- Lo que no entiendas, no lo adivines. Si una parte entera del texto no se entiende, explicá el resto y, para esa \
parte, decí de qué habla con palabras del texto y que {NO_QUEDA_CLARA}. Por ejemplo: Lo que dice sobre el escrito \
anterior: {NO_QUEDA_CLARA}. Decilo así y nada más: no agregues qué otra cosa no dice el texto. Nunca lo digas por \
una palabra suelta o una sigla que podés explicar: explicala.
- Si no se entiende nada del texto, contestá exactamente {NO_SE_ENTIENDE} y nada más.
- No hables de vos, del texto que te pasaron ni de este pedido.

Dos ejemplos de cómo suena:
El juzgado toma nota de lo que se le informó y deja que las partes lo vean en persona. Además, sacó las hojas 103 y \
104, que estaban en este expediente por error, y las pasó al expediente que corresponde.
El juzgado acepta el cambio de abogado: el nuevo reemplaza al anterior, y al anterior se le avisa en su domicilio. \
También anota el nuevo domicilio electrónico para las notificaciones, que reemplaza al que había.

"""
_COLA_DEL_PROMPT = "La resolución:\n"
PROMPT = PROMPT + _COLA_DEL_PROMPT
_AVISO_EDICTO = ("Esta vez no es una resolución: es un edicto, un aviso que un juzgado publica para llamar a alguien o para "
                 "que se entere cualquier interesado. Decí en pocas oraciones qué comunica, a quién llama y qué plazo da, "
                 "si lo dice.\n\n")
_COLA_EDICTO = "El edicto:\n"

# Los artículos del CGP que una resolución nombra como fórmula («la representación del 44 del CGP») y no
# explica. El prompt prohíbe agregar efectos que el texto no nombre, así que sin esto el modelo no tiene qué decir; con
# esto explica desde la versión en llano aprobada del glosario, no desde lo que recuerda. Entra al prompt solo el artículo
# que la resolución nombra, y solo si lo nombra junto al CGP: «art. 44» suelto puede ser de otra ley (el CNA tiene uno).
ARCHIVO_ARTICULOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datos", "lenguaje", "articulos_cgp.txt")
# «art.», «arts.», «artículo(s)», o «del»/«el» pegado al número. Una entrada sin numeral («[44]») cuenta sin numeral o
# con el 1 («44.1»): su versión en llano es la del numeral 1. Una entrada con numeral («[44.4]») cuenta solo con ese
# numeral. Así «44.4» trae la del 44.4 y nunca la del 44, que dice otra cosa.
_ART_ANTES = r"(?:\barts?\b\.?|\barticulos?\b|\bdel\b|\bel\b|\by\b|,)\s*"
_DEL_CGP = r"(?:\s*(?:y|,)\s*\d+(?:\.\d+)?)*\s*(?:\bdel\b|\bdel codigo\b|,)?\s*(?:c\.?\s?g\.?\s?p\b\.?|codigo general del proceso)"


def articulos_del_glosario(ruta=None):
    """{número: versión en llano} del glosario de artículos. Un archivo que falta o una entrada sin «llano:» no
    agregan nada: el prompt queda como sin glosario, que es lo de antes."""
    entradas, actual = {}, None
    try:
        with open(ruta or ARCHIVO_ARTICULOS, encoding="utf-8") as f:
            renglones = f.read().splitlines()
    except FileNotFoundError:
        log.warning("llano: no está el glosario de artículos")
        return {}
    for r in renglones:
        r = r.strip()
        m = re.fullmatch(r"\[(\d+(?:\.\d+)?)\]", r)
        if m:
            actual = m.group(1)
        elif actual and r.startswith("llano:"):
            entradas[actual] = r[len("llano:"):].strip()
    return entradas


def _orden_articulo(numero):
    """«44» antes que «44.4», y «44.4» antes que «45»."""
    return tuple(int(parte) for parte in numero.split("."))


def articulos_citados(texto, glosario=None):
    """[(número, versión en llano)] de los artículos del glosario que el texto nombra junto al CGP, en orden de número.
    Una entrada sin numeral cuenta sin numeral o con el numeral 1; con otro numeral («44.4») cuenta solo la entrada de
    ese numeral, si está. Lee el texto en memoria y no lo guarda (R2)."""
    glosario = articulos_del_glosario() if glosario is None else glosario
    n = _normal(texto or "")
    citados = []
    for numero in sorted(glosario, key=_orden_articulo):
        # El número, con lo que lo nombra antes, y el CGP después (pasando por otros números de la misma lista:
        # «arts. 43 y 44 del CGP»).
        cual = re.escape(numero) if "." in numero else numero + r"(?:\.1)?"
        if re.search(_ART_ANTES + r"(?:\d+(?:\.\d+)?\s*(?:y|,)\s*)*" + cual + r"(?!\.?\d)" + _DEL_CGP, n):
            citados.append((numero, glosario[numero]))
    return citados


def prompt_de(parte, glosario=None, edicto=False):
    """El prompt entero para esta parte resolutiva: el de siempre y, si nombra artículos del glosario, su versión en
    llano antes de la resolución."""
    citados = articulos_citados(parte, glosario)
    if edicto:
        # Lo mismo que para una resolución, avisando qué es y sin la versión en llano de los artículos.
        return PROMPT[:-len(_COLA_DEL_PROMPT)] + _AVISO_EDICTO + _COLA_EDICTO + parte
    if not citados:
        return PROMPT + parte
    lista = " ".join(f"Artículo {n} del CGP: {llano}" for n, llano in citados)
    return (PROMPT[:-len(_COLA_DEL_PROMPT)]
            + "La resolución nombra artículos del CGP. Cuando los nombra sin explicarlos, decí lo que significan con "
            + "estas palabras, que son las únicas que podés usar para eso, y no agregues nada sobre el artículo que no "
            + f"esté acá. {lista}\n\n" + _COLA_DEL_PROMPT + parte)

# Los estados de un pedido. Solo OK y NO_SE_ENTIENDE muestran algo; el resto deja la página como estaba.
OK, NO_ENTENDIBLE, SIN_PEDIDO, DESCARTADO, FALLO = "ok", "no_se_entiende", "sin_pedido", "descartado", "fallo"
# El motivo de descarte de una respuesta que llegó al tope de salida. Cortada, la última oración puede faltar
# entera y lo que queda se lee completo («El juzgado toma nota del domicilio que se informó.»), así que no hay
# verificación del texto que la agarre: la agarra la razón de parada que da la API.
CORTADA = "cortada en el tope de salida"


@dataclass(frozen=True)
class Resultado:
    estado: str
    texto: str = ""
    motivo: str = ""         # por qué no hay resumen; nunca lleva texto de la resolución
    entrada: int = 0         # tokens, para medir el costo
    salida: int = 0
    sin_explicar: int = 0    # en un resumen por puntos, cuántos quedaron dichos como no explicados
    cuenta: str = ""         # en FALLO, si la API rechazó por la cuenta (`CREDITO`, `CLAVE`, `LIMITE`); lo mira el vigía


# Las fallas de la API que son de la cuenta y no de un pedido: se repiten en todos hasta que alguien la arregla, y
# por eso el vigía le avisa al operador. Cualquier otra falla (red, 5xx, un 400 por otra cosa) queda en "".
CREDITO, CLAVE, LIMITE = "credito", "clave", "limite"


def falla_de_cuenta(error):
    """`CREDITO`, `CLAVE`, `LIMITE` o "" para un `ErrorAPI`. El crédito llega como 400 `invalid_request_error`, así que
    se reconoce por el mensaje y no por el estado."""
    if "credit balance is too low" in (error.mensaje or "").lower():
        return CREDITO
    return {401: CLAVE, 429: LIMITE}.get(error.estado, "")


def habilitado(entorno=None):
    """La llave de `politicas` (`EXPE_LLANO_IA=1`), leída del entorno que se pasa o del del proceso."""
    import politicas
    return politicas._llano_ia_activo(os.environ if entorno is None else entorno)


def exigir_clave(entorno=None):
    """Con la llave prendida y sin `ANTHROPIC_API_KEY`, la web no arranca: el botón ofrecería algo que siempre
    contesta «no pudimos» sin que nadie se entere. Lo llama `crear_app`, nunca el worker ni el sender, que no usan esto. El mensaje
    nombra la variable y no su valor."""
    import politicas
    e = os.environ if entorno is None else entorno
    if politicas._llano_ia_activo(e) and not e.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("EXPE_LLANO_IA=1 pide ANTHROPIC_API_KEY en el entorno (en producción, /etc/expe/env)")


def _normal(texto):
    sin = "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", sin)


def _palabras(texto):
    return re.findall(r"\w+", texto)


def parte_resolutiva(texto, edicto=False):
    """Lo que se le manda al modelo, separado con reglas (condiciones 2 y 3), o None si no se pide nada."""
    texto = (texto or "").strip()
    n = len(_palabras(texto))
    if n < MINIMO_PALABRAS:
        return None
    if n < LARGO_ENTERO or (edicto and n <= LARGO_MAXIMO_EDICTO):
        return texto
    m = _MARCAS.search(texto)
    return texto[m.start():].strip() if m else None


# Condición 9: la salida que le habla al operador y no a la persona.
_DEL_PEDIDO = re.compile(
    r"\b(no puedo|no podria|necesitaria|necesito|el texto (que me )?(proporcionad|pasad|enviad|brindad)\w*"
    r"|no se (me )?proporcion\w*|proporcionaste|me pasaste|solicitud|prompt|como (modelo|asistente|ia)\b"
    r"|lo siento|disculp\w*|inteligencia artificial)")
_MESES = ("enero febrero marzo abril mayo junio julio agosto setiembre septiembre octubre noviembre diciembre "
          "lunes martes miercoles jueves viernes sabado domingo").split()
# Lo que suena a plazo o a efecto, que solo puede decirse si el texto lo dice.
_PLAZOS = ("plazo", "dias", "horas", "vence", "vencimiento", "habiles", "termino")
# «Plazo» y «término» son la misma palabra en un juzgado: «un plazo de diez días» por «el término de diez días» no
# agrega nada. Lo que decide si el plazo es inventado es el número, y el número lo mira `_cantidades`.
_SINONIMOS = {"termino": "plazo", "terminos": "plazo", "plazos": "plazo"}

# Los números en letras, para que «diez días» y «10 días» sean lo mismo. «un», «uno» y «una» no están: son
# artículos casi siempre, y como cantidad no cambian nada que la persona haga distinto.
_UNIDADES = {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10,
             "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
             "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiun": 21, "veintiuno": 21, "veintiuna": 21,
             "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26,
             "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
             "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100,
             "doscientos": 200, "trescientos": 300, "cuatrocientos": 400, "quinientos": 500, "seiscientos": 600,
             "setecientos": 700, "ochocientos": 800, "novecientos": 900}
# Lo que vuelve cantidad a un número en letras del resumen: «diez días» sí, «las dos partes» no (la regla es contra
# plazos y cifras inventados, y «las dos partes» por «las partes» no inventa nada).
_UNIDAD_DE_MEDIDA = re.compile(r"(dias|horas|meses|mes|anos|semanas|hojas|fojas|fs|por ciento|%)\b")


# «Para que intenten ponerse de acuerdo entre ustedes» le habla a quien lee como si
# fuera las dos partes. Quien lee puede ser una de ellas o alguien que ayuda: el resumen va en tercera persona, y uno
# en segunda se descarta. Los pronombres y el voseo de los verbos que un resumen usaría; «les» y «su» no, que son de
# tercera, y «consulta» o «presentes» tampoco, que también son sustantivos («los presentes»).
_SEGUNDA_PERSONA = re.compile(
    r"\b(vos|ustedes|te|tu|tus|ti|contigo|vosotros|tenes|podes|debes|queres|sabes|tendras|podras|deberas|fijate"
    r"|presentate)\b")
# Los cargos, oficinas y figuras de un juzgado van con mayúscula y no son nombres de personas («defensor de oficio» no
# puede descartarse como «nombre que el texto no dice»). Una frase de estas que el
# resumen escribe con mayúscula no cuenta como nombre; lo de alrededor sí se sigue mirando.
_CARGOS = ("defensor de oficio", "defensora de oficio", "defensoria de oficio", "defensoria publica",
           "defensor publico", "defensora publica", "defensor", "defensora", "ministerio publico y fiscal",
           "ministerio publico", "fiscalia", "fiscal", "oficina actuaria", "actuaria", "actuario",
           "tribunal de apelaciones", "suprema corte de justicia", "poder judicial", "juzgado letrado", "juzgado de paz",
           "juzgado", "juez", "jueza", "alguacil", "alguacilato", "oficina de notificaciones", "curador",
           "curadora", "perito", "perita", "receptoria", "instituto tecnico forense", "registro de la propiedad",
           "registro civil", "inau", "bps", "dgi", "policia", "sede", "sala",
           # El nombre entero de un juzgado y las normas que una resolución cita no son nombres de personas.
           "juzgado letrado de primera instancia", "primera instancia", "juzgado de familia",
           "juzgado letrado de familia", "juzgado especializado", "defensoria de familia", "fiscalia letrada",
           "equipo tecnico", "codigo general del proceso", "codigo civil", "codigo de la ninez y la adolescencia",
           "diario oficial")
_VOCALES = {"a": "[aá]", "e": "[eé]", "i": "[ií]", "o": "[oó]", "u": "[uúü]", "n": "[nñ]"}
_CARGO = re.compile(r"\b(" + "|".join(
    r"\s+".join("".join(_VOCALES.get(c, re.escape(c)) for c in w) for w in frase.split())
    for frase in sorted(_CARGOS, key=len, reverse=True)) + r")\b", re.IGNORECASE)


def _en_letras(palabras):
    """Las cantidades escritas en letras en una lista de palabras normalizadas: [(valor, índice de la siguiente)].
    «treinta y cinco» es 35, «ciento veinte» es 120, «dos mil noventa y nueve» es 2099."""
    salida, i = [], 0
    while i < len(palabras):
        if palabras[i] not in _UNIDADES and palabras[i] != "mil":
            i += 1
            continue
        total, actual, j = 0, 0, i
        while j < len(palabras):
            w = palabras[j]
            if w in _UNIDADES:
                actual += _UNIDADES[w]
            elif w == "mil":
                total, actual = total + (actual or 1) * 1000, 0
            elif w == "y" and j + 1 < len(palabras) and palabras[j + 1] in _UNIDADES and actual % 10 == 0 < actual:
                pass
            else:
                break
            j += 1
        salida.append((total + actual, j))
        i = j
    return salida


def _cantidades(texto_normal, todas):
    """Los números de un texto normalizado, en cifras o en letras, como cadenas de cifras. Con `todas`, cada número en
    letras; sin, solo los que van delante de una unidad (días, horas, hojas, por ciento…)."""
    salida = {str(int(n)) for n in re.findall(r"\d+", texto_normal)}
    palabras = _palabras(texto_normal)
    for valor, siguiente in _en_letras(palabras):
        despues = " ".join(palabras[siguiente:siguiente + 2])
        if todas or _UNIDAD_DE_MEDIDA.match(despues):
            salida.add(str(valor))
    return salida


def _palabras_de_siglas(original):
    """Las palabras del significado de cada sigla de `SIGLAS` que el texto trae (en mayúsculas, con o sin
    puntos: «ITF», «I.T.F.»). Un resumen que desarrolla una de esas siglas no está nombrando a nadie que el texto no
    diga."""
    salida = set()
    compacto = _sin_puntos(original)
    for sigla, significado in SIGLAS:
        if re.search(rf"\b{sigla}\b", compacto):
            salida |= set(_palabras(_normal(significado)))
    return salida


def _sin_puntos(texto):
    """El texto con las siglas sin sus puntos («J.P.R.» queda «JPR»)."""
    return re.sub(r"(?<=[A-Z])\.(?=[A-Z])|(?<=[A-Z])\.(?=\W|$)", "", texto or "")


# Una sigla que no está en la lista no se desarrolla: con reglas, porque que lo pida el prompt no alcanza.
EXPANDE_SIGLA = "dice qué es una sigla que no conocemos"
# Las palabras cortas que un juzgado escribe en mayúsculas y no son siglas.
_NO_SON_SIGLAS = frozenset(
    "A AL CON DE DEL DR DRA EL EN ES FS ART ARTS IUE LA LAS LE LO LOS NO NRO O POR QUE SE SI SIN SR SRA SU UN UNA Y YA "
    "II III IV VI VII VIII IX XI XII".split())
# Cómo empieza el nombre largo de un organismo o de una norma, ya normalizado. «Dirección», «oficina» o «registro» solos
# son palabras de todos los días y no cuentan.
_NOMBRE_LARGO = re.compile(
    r"\b(juzgado (de|del|letrado)( la)? \w+|jefatura|policia|comisaria|fiscalia|defensoria|instituto|intendencia"
    r"|ministerio|hospital|junta (de|departamental|nacional)|direccion (general|nacional)"
    r"|(banco|comision|departamento|oficina|registro|unidad|centro|servicio) (de|del|central|civil|nacional)( la)? \w+"
    r"|codigo (de|del|general|civil|penal)( la)? \w+)")


def expande_sigla(salida, original):
    """Si el resumen dice qué es una sigla del texto que no está en `SIGLAS` ni en `SIGLAS_DE_GIROS`: al lado de la
    sigla («la JPR (…)», «la JPR, que es…», «… (JPR)») o en su lugar, con el nombre de un organismo o de una norma que
    el texto no trae. Lo que no ve: un nombre que no empieza como los de `_NOMBRE_LARGO`."""
    conocidas = dict(SIGLAS)
    compacto = _sin_puntos(original)
    del_texto = set(re.findall(r"\b[A-ZÑ]{2,5}\b", compacto))
    desconocidas = del_texto - _NO_SON_SIGLAS - set(conocidas) - set(SIGLAS_DE_GIROS)
    if not desconocidas:
        return False
    resumen, no = _normal(_sin_puntos(salida)), _normal(compacto)
    faltan = False
    for sigla in map(_normal, desconocidas):
        if re.search(rf"\b{sigla}\b ?\(|\b{sigla}\b,? (que es|es decir|o sea)|\({sigla}\)", resumen):
            return True
        faltan = faltan or not re.search(rf"\b{sigla}\b", resumen)
    if not faltan:
        return False
    # El desarrollo de una sigla conocida del mismo texto no reemplaza a la desconocida.
    for sigla in del_texto & set(conocidas):
        resumen = resumen.replace(_normal(conocidas[sigla]).split(" ", 1)[1], " ")
    return any(m.group() not in no for m in _NOMBRE_LARGO.finditer(resumen))


def _variantes(palabra):
    """La misma palabra en plural o en el otro género («Defensora» por «defensor», «Juzgados» por «juzgado»).
    Solo amplía contra palabras que el texto ya trae: no deja pasar nada que el texto no diga en otra forma."""
    v = {palabra, palabra + "s", palabra + "es", palabra + "a"}
    for fin in ("es", "s", "a", "o"):
        if palabra.endswith(fin) and len(palabra) > len(fin) + 2:
            base = palabra[:-len(fin)]
            v |= {base, base + "o", base + "a"}
    return v


# La atribución. «Su trastorno» o «el consumo del denunciado» donde el texto no dice de quién es no agrega ningún
# número ni nombre, y la verificación no lo veía. Con reglas, sobre las palabras normalizadas: lo sensible (salud, delitos,
# menores) tiene que estar atribuido en el texto de la misma forma; lo demás se descarta si el texto lo nombra sin dueño.
# Cuentan también «sigue», «está en», «le indicaron», «se atiende con», «recibe», «hace» y «toma».
# Lo que no ve: la dicha con verbos que no están en estas listas («va a terapia», «anda con»).
NO_LO_ATRIBUYE = "atribuye algo que el texto no atribuye"
_SENSIBLE = re.compile(
    r"^(salud|enferm|trastorn|patolog|diagnostic|discapaci|consum|adicci|adict|droga|alcohol|psiquiatr|psicolog|psiquic"
    r"|medic(?=(?:o|a|os|as|acion)$)|internaci|tratamiento|embaraz|vih$|violen|abus|delit|agresi|antecedente|condena"
    r"|prision|hurto|rapin|lesion|amenaza|hij|nin(?=[oa]s?$)|menor|adolescente)")
_ROL = re.compile(
    r"^(denunciad|denunciant|actor|demandad|demandant|part|padre|madre|progenitor|hij|nin(?=[oa]s?$)|adolescente|menor"
    r"|solicitant|peticionant|compareciente|persona|senor|imputad|indagad|victima|interesad|el$|ella|ellos)")
_NO_ES_EL_ROL = frozenset("la el las los lo un una otra otro misma mismo referida referido citada citado".split())
# Donde termina lo que un «su» o un «de» están calificando.
_CORTA_LA_FRASE = frozenset(
    "que a al para y o u e con en sobre por se le les no si como sin ante contra segun hasta desde ni pero".split())
_ADJETIVOS = frozenset("propio propia propios propias nuevo nueva anterior actual mismo misma otro otra grave ultimo "
                       "ultima primer primera".split())
_VERBOS = frozenset("tiene tienen tenia padece padecen padecia sufre sufren sufria consume consumen consumia cometio "
                    "cometieron sigue siguen seguia".split())
# Después de estos puede venir un «en» antes de lo sensible («está en tratamiento»).
_ESTADO = frozenset("es esta son estan estaba encuentra encuentran continua continuan".split())
# Con «le» o «les» delante: «le indicaron», «le diagnosticaron».
_LE_PASO = re.compile(r"^(indic|diagnostic|recet|prescri|detect)")
# Con «se» delante y «con», «en» o «por» detrás: «se atiende con». «Se trata de» no atribuye nada.
_SE_ATIENDE = re.compile(r"^(atiend|atendi|trata)")
# «Recibe», «hace» y «toma» también los hace el juzgado («recibe el certificado», «hace saber», «toma nota»): solo
# atribuyen si lo que sigue es algo que una persona recibe, hace o toma por su salud.
_RECIBE = frozenset("recibe reciben recibia hace hacen hacia toma toman tomaba".split())
_LO_QUE_SE_RECIBE = re.compile(r"^(tratamiento|medicaci|medicament|psiquiatr|psicolog|psiquic|droga|alcohol)")
_ANTES_DE_LO_RECIBIDO = frozenset("un una el la los las algun atencion terapia".split())
_PAPELES = frozenset("informe informes oficio oficios certificado expediente escrito".split())


def _tramos(texto):
    """Las palabras normalizadas, partidas donde un signo corta la frase."""
    return [re.findall(r"\w+", t) for t in re.split(r"[.,;:()«»!?¿¡]+", _normal(texto))]


# Las palabras del juzgado que el resumen traduce y nombran la misma cosa: «su letrado patrocinante» en el texto y «su
# abogado» en el resumen tienen el mismo dueño.
_MISMA_COSA = {"letrado": "abogado", "letrada": "abogada"}


# Un heredero lo es siempre de alguien: «Fulano y/o herederos» en el texto y «sus herederos» en el resumen dicen lo mismo.
# Vale solo para «su»: nombrar de quién («los herederos del demandado») sigue pidiendo que el texto lo diga.
_SIEMPRE_DE_ALGUIEN = re.compile(r"^(hereder[oa]|sucesor[ea]?)s?$")


def _raiz(palabra):
    m = _SENSIBLE.match(palabra)
    if m:
        return m.group(1)
    raiz = palabra[:-1] if len(palabra) > 3 and palabra.endswith("s") else palabra
    return _MISMA_COSA.get(raiz, raiz)


def _rol(tramo, i):
    """De quién, si `tramo[i]` abre un «de/del <persona>»; si no, None."""
    if tramo[i] not in ("de", "del"):
        return None
    resto = [w for w in tramo[i + 1:i + 5] if w not in _NO_ES_EL_ROL]
    if len(resto) > 1 and resto[0] in ("parte", "persona") and _ROL.match(resto[1]):
        resto = resto[1:]
    m = _ROL.match(resto[0]) if resto else None
    return m.group(1) if m else None


def _hasta_el_corte(palabras):
    salida = []
    for w in palabras:
        if w in _CORTA_LA_FRASE:
            break
        salida.append(w)
    return salida


def _calificadas(frase, dueno):
    """(raíz, dueño, si es el núcleo) del núcleo de la frase y de lo sensible que trae."""
    nucleo = next((x for x in frase if x not in _ADJETIVOS), None)
    return [(_raiz(x), dueno, x == nucleo) for x in frase if x == nucleo or _SENSIBLE.match(x)]


def _atribuciones(texto):
    """[(raíz de la cosa, dueño, si es el núcleo)] de un texto. El dueño es «su» o la persona de un «de/del»."""
    salida = []
    for t in _tramos(texto):
        for i, w in enumerate(t):
            if w in ("su", "sus"):
                salida += _calificadas(_hasta_el_corte(t[i + 1:i + 4]), "su")
            rol = _rol(t, i)
            if rol:
                # Hacia atrás: el núcleo es la palabra pegada al «de».
                salida += _calificadas(_hasta_el_corte(t[max(0, i - 3):i][::-1]), rol)
    return salida


def _por_verbo(texto):
    """Lo sensible que un texto le atribuye a alguien con un verbo («tiene un trastorno», «está embarazada»)."""
    salida = set()
    for t in _tramos(texto):
        for i, w in enumerate(t):
            if w in _VERBOS and t[i + 1:i + 2] != ["que"]:
                for x in _hasta_el_corte(t[i + 1:i + 5]):
                    if x in _PAPELES:
                        break
                    if _SENSIBLE.match(x):
                        salida.add(_raiz(x))
            if w in _VERBOS and t[max(0, i - 1):i] == ["que"]:
                salida |= {_raiz(x) for x in t[max(0, i - 5):i - 1] if _SENSIBLE.match(x)}
            if w in _RECIBE and "juzgado" not in t[max(0, i - 2):i + 3]:
                cerca = [x for x in t[i + 1:i + 5] if x not in _ANTES_DE_LO_RECIBIDO][:1]
                if t[max(0, i - 1):i] == ["que"] and t[i + 1:i + 2] not in (["llegar"], ["saber"]):
                    cerca += t[max(0, i - 4):i - 1]
                salida |= {_raiz(x) for x in cerca if _LO_QUE_SE_RECIBE.match(x)}
            if w in _ESTADO:
                sigue = [x for x in t[i + 1:i + 4] if x not in ("en", "un", "una")][:1]
                salida |= {_raiz(x) for x in sigue if _SENSIBLE.match(x)}
            antes = t[i - 1] if i else ""
            if antes in ("le", "les") and _LE_PASO.match(w):
                cerca = _hasta_el_corte(t[i + 1:i + 5])
                if t[max(0, i - 2):i - 1] == ["que"]:
                    cerca += t[max(0, i - 7):i - 2]
                salida |= {_raiz(x) for x in cerca if _SENSIBLE.match(x)}
            if antes == "se" and _SE_ATIENDE.match(w) and t[i + 1:i + 2] in (["con"], ["en"], ["por"]):
                salida |= {_raiz(x) for x in t[i + 2:i + 6] if _SENSIBLE.match(x)}
    return salida


def atribuye_de_mas(salida, original):
    """Si el resumen le pone dueño a algo que en el texto no lo tiene, o le pone otro."""
    duenos = {}
    for cosa, dueno, _ in _atribuciones(original):
        duenos.setdefault(cosa, set()).add(dueno)
    nombradas = {_raiz(w) for t in _tramos(original) for w in t}
    for cosa, dueno, nucleo in _atribuciones(salida):
        tiene = duenos.get(cosa, set())
        if _SENSIBLE.match(cosa):
            # «Su» no dice quién: alcanza con que el texto lo atribuya. Nombrar a la persona pide que el texto la nombre.
            if not tiene or (dueno != "su" and dueno not in tiene):
                return True
        elif dueno == "su" and _SIEMPRE_DE_ALGUIEN.match(cosa):
            continue
        elif nucleo and cosa in nombradas and not tiene:
            return True
    return bool(_por_verbo(salida) - _por_verbo(original) - set(duenos))


# Lo que el resumen agrega sin número, fecha ni nombre. Con reglas sobre las palabras normalizadas: quién tiene que ir,
# qué se pierde, «en su sede», «en el juzgado» y la parte cambiada. Lo que no ve: otras formas de decir lo mismo («le va
# mal», «ante el juez») ni las partes cruzadas cuando el texto nombra a las dos.
_TIENE_QUE_IR = re.compile(
    r"\b(tienen? que|tendran? que|deben?|deberan?|estan? obligad[oa]s? a)( \w+mente)? "
    r"(ir|concurrir|asistir|comparecer|presentarse)\b")
# «Las partes van a poder opinar» es un futuro y no manda a nadie: «van a» cuenta solo con «ir», «concurrir» o un lugar.
_VAN = re.compile(
    r"\b((las|ambas|las dos) partes|la (otra )?parte( que demando| demandada| actora)?) (tambien )?"
    r"(van?|iran?|concurren?|concurriran?|asisten?|asistiran?|comparecen?|compareceran?)\b"
    r"(?! a (?!ir\b|concurrir|asistir|la |el |esa ))")
_MANDA_IR = re.compile(r"comparec|comparez|concurr|asist|\bcit[aeo]|convoc|emplac|presentarse|conduccion")
_PIERDE_EL_JUICIO = re.compile(r"\b(pierd\w*|perder\w*|perdid[ao]) (el|este|su) (juicio|caso|pleito)\b")
_PIERDE = re.compile(r"\b(pierd|perder)\w*")
_HABLA_DE_PERDER = re.compile(r"pierd|\bperd|perencion|perim|decai|caduc|preclu")
_EN_LA_SEDE = re.compile(r"\ben (su|la|esa|esta) sede\b")
_EN_EL_JUZGADO = re.compile(r"\ben (el|este|ese) juzgado\b(?! de )")
_LADOS = (
    re.compile(r"\b(actor|actora|actores|actoras|demandante|demandantes)\b"
               r"|\b(parte|persona|quien) (que )?(demando|inicio (el juicio|la demanda))\b"),
    re.compile(r"\b(co)?demandad[oa]s?\b"),
)
IR_QUE_NO_DICE = "dice quien tiene que ir y el texto no"
PERDIDA_QUE_NO_DICE = "dice que se pierde algo y el texto no"
LUGAR_QUE_NO_DICE = "lugar que el texto no dice"
OTRA_PARTE = "nombra a la parte contraria de la que nombra el texto"


def _lados(texto_normal):
    return {i for i, lado in enumerate(_LADOS) if lado.search(texto_normal)}


def agrega_de_mas(ns, no):
    """El motivo si el resumen dice quién tiene que ir, que se pierde algo, que es en la sede, o nombra la parte contraria
    a la única que nombra el texto; "" si no. Recibe los dos textos ya normalizados."""
    if (_TIENE_QUE_IR.search(ns) or _VAN.search(ns)) and not _MANDA_IR.search(no):
        return IR_QUE_NO_DICE
    if _PIERDE_EL_JUICIO.search(ns) and not _PIERDE_EL_JUICIO.search(no):
        return PERDIDA_QUE_NO_DICE
    if _PIERDE.search(ns) and not _HABLA_DE_PERDER.search(no):
        return PERDIDA_QUE_NO_DICE
    if _EN_LA_SEDE.search(ns) and not re.search(r"\bsede\b", no):
        return LUGAR_QUE_NO_DICE
    if _EN_EL_JUZGADO.search(ns) and not re.search(r"\b(sede|juzgado|oficina)\b", no):
        return LUGAR_QUE_NO_DICE
    del_texto = _lados(no)
    if len(del_texto) == 1 and _lados(ns) - del_texto:
        return OTRA_PARTE
    return ""


# La red por si el modelo igual escribe una fecha numérica con el mes en letras, o le agrega «horas» a una hora.
# Solo vale para lo que el texto ya dice: la fecha tiene que coincidir en día, mes y (si se dice) año.
_FECHA_NUMERICA = re.compile(r"(?<![\d/.-])(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})(?![\d/-])")
_NOMBRES_DE_MES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
                   "setiembre": 9, "septiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
_FECHA_CON_MES = re.compile(r"\b(\d{1,2})(?:ro\b|[°º])? de (" + "|".join(_NOMBRES_DE_MES) +
                            r")\b(?: (?:de|del) (\d{4})\b)?")
_HORA_CON_HORAS = re.compile(r"\b(\d{1,2}[:.]\d{2}) (?:horas|hs)\b")


def _como_en_el_texto(resumen_normal, original_normal):
    """El resumen normalizado con cada fecha en letras que el texto dice en número vuelta a número, y sin el «horas»
    de una hora que el texto dice."""
    fechas = [(int(d), int(m), int(a) + (2000 if len(a) == 2 else 0))
              for d, _, m, a in _FECHA_NUMERICA.findall(original_normal)]

    def fecha(x):
        dia, mes, anio = int(x[1]), _NOMBRES_DE_MES[x[2]], x[3]
        for d, m, a in fechas:
            if (d, m) == (dia, mes) and (not anio or int(anio) == a):
                return f"{d}/{m}/{a}" if anio else f"{d}/{m}"
        return x[0]

    def hora(x):
        return x[1] if re.search(rf"(?<!\d){re.escape(x[1])}(?!\d)", original_normal) else x[0]

    return _HORA_CON_HORAS.sub(hora, _FECHA_CON_MES.sub(fecha, resumen_normal))


def no_se_entiende(salida):
    """True si la salida entera es la señal de «no se entiende», bien o mal escrita."""
    import difflib
    dicho, senal = (" ".join(re.findall(r"[a-z]+", _normal(t))) for t in (salida or "", NO_SE_ENTIENDE))
    return difflib.SequenceMatcher(None, dicho, senal).ratio() >= PARECIDO_DE_LA_SENAL


def verificar(salida, original):
    """El motivo para descartar la salida, o "" si se puede mostrar (condiciones 8 y 9). Lee los dos textos en memoria."""
    s = (salida or "").strip()
    if not s:
        return "vacia"
    if no_se_entiende(s) or _SENAL_INTERNA.search(s):
        return "señal interna"
    ns, no = _normal(s), _normal(original)
    if _DEL_PEDIDO.search(ns):
        return "habla del pedido"
    if _SEGUNDA_PERSONA.search(ns):
        return "le habla a quien lee"
    palabras_o = {_SINONIMOS.get(w, w) for w in _palabras(no)}
    ns = _como_en_el_texto(ns, no)
    if not _cantidades(ns, todas=False) <= _cantidades(no, todas=True):
        return "numero que el texto no dice"
    for w in _palabras(ns):
        w = _SINONIMOS.get(w, w)
        if (w in _MESES or w in _PLAZOS) and w not in palabras_o:
            return "fecha o plazo que el texto no dice"
    if expande_sigla(s, original):
        return EXPANDE_SIGLA
    # Un nombre: palabra con mayúscula que no abre la oración y que el texto no trae.
    cargos = [c.span() for c in _CARGO.finditer(s)]
    palabras_o |= _palabras_de_siglas(original)
    # Con «ü» la palabra entera: sin ella «Agüero» se corta en «Ag», que el texto no trae.
    for m in re.finditer(r"\b[A-ZÁÉÍÓÚÑÜ][a-záéíóúñü][^\W\d_]*", s):
        abre = re.search(r"(^|[.:!?¿¡]\s*)$", s[:m.start()])
        es_cargo = any(a <= m.start() and m.end() <= b for a, b in cargos)
        if not abre and not es_cargo and not (_variantes(_normal(m.group())) & palabras_o):
            return "nombre que el texto no dice"
    if atribuye_de_mas(s, original):
        return NO_LO_ATRIBUYE
    agregado = agrega_de_mas(ns, no)
    if agregado:
        return agregado
    # Un resumen de una línea puede necesitar más palabras que la línea; uno que duplica un texto largo ya está
    # agregando. Cuatro oraciones (lo que el prompt permite) llegan a `PISO_PALABRAS`.
    if len(_palabras(s)) > max(PISO_PALABRAS, 2 * len(_palabras(original))):
        return "mas largo que el original"
    # Los tres chequeos de claridad que un resumen bien escrito no dispara: si alguno salta, se descarta.
    import claridad as cl
    if cl.futuro_subjuntivo(s):
        return "futuro del subjuntivo"
    if cl.gerundio_doble(s):
        return "dos gerundios en una oracion"
    if cl.palabra_de_juzgado_sin_traducir(s):
        return "palabra de juzgado sin traducir"
    return ""


# Los puntos numerados de una resolución («1) …», «2.- …», «3°) …», «4. Agréguese»). Cuentan solo los que siguen la
# cuenta desde el 1: un «numeral 3)» citado o un año no abren un punto.
_PUNTO_DEL_TEXTO = re.compile(r"(?<![^\s:;.])(\d{1,2})\s?[°º]?(?:\s?\)|\.-|\.(?=\s+[A-ZÁÉÍÓÚÑ]))")
# El renglón del resumen que cuenta un punto, como lo pide el prompt: «1. El juzgado…».
_PUNTO_DEL_RESUMEN = re.compile(r"^\s*(\d{1,2})\s?[.)]\s*(.*)$")


def puntos_del_texto(original):
    """Cuántos puntos numerados trae la resolución; 0 si no trae por lo menos dos."""
    n = 0
    for m in _PUNTO_DEL_TEXTO.finditer(original or ""):
        n += int(m.group(1)) == n + 1
    return n if n > 1 else 0


def _por_puntos(salida):
    """(lo que viene antes del primer punto, [(número, texto)]). Un renglón sin número sigue al punto de arriba."""
    antes, puntos = [], []
    for renglon in salida.splitlines():
        if not renglon.strip():
            continue
        m = _PUNTO_DEL_RESUMEN.match(renglon)
        if m:
            puntos.append((int(m.group(1)), m.group(2).strip()))
        elif puntos:
            puntos[-1] = (puntos[-1][0], f"{puntos[-1][1]} {renglon.strip()}".strip())
        else:
            antes.append(renglon.strip())
    return " ".join(antes), puntos


def armar(salida, original):
    """(texto para mostrar, cuántos puntos quedaron sin explicar, motivo para descartar todo o "").

    Con puntos numerados en la resolución y en el resumen, cada punto pasa solo por `verificar` contra la resolución
    entera: el que no pasa, o no está, se dice en su lugar y en su orden, y ninguno desaparece. Si no pasa ninguno, o si
    la numeración del resumen no es la de la resolución (no se sabría cuál falta), se verifica y se descarta entero."""
    import textos
    n = puntos_del_texto(original)
    antes, puntos = _por_puntos(salida)
    numeros = [k for k, _ in puntos]
    if not n or not puntos or numeros != sorted(set(numeros)) or numeros[0] < 1 or numeros[-1] > n:
        motivo = verificar(salida, original)
        return ("" if motivo else salida), 0, motivo
    dichos = dict(puntos)
    renglones, explicados, motivos = [], [], []
    for k in range(1, n + 1):
        motivo = verificar(dichos.get(k, ""), original)
        if motivo:
            motivos.append(motivo)
            renglones.append(textos.llano_punto_sin_explicar(k))
        else:
            explicados.append(dichos[k])
            renglones.append(f"{k}. {dichos[k]}")
    if not explicados:
        # «vacia» es el punto que falta: si algún otro se descartó por algo, el motivo que se cuenta es ese.
        return "", 0, next((m for m in motivos if m != "vacia"), motivos[0])
    # Lo que abre antes del punto 1 no es un punto de la resolución: se muestra solo si pasa.
    if antes and not verificar(antes, original):
        renglones.insert(0, antes)
        explicados.insert(0, antes)
    # El tope de largo vale para el resumen entero, no solo para cada punto.
    if len(_palabras(" ".join(explicados))) > max(PISO_PALABRAS, 2 * len(_palabras(original))):
        return "", 0, "mas largo que el original"
    return "\n".join(renglones), len(motivos), ""


# La claridad es una red con un reintento, no un descarte. La falla frecuente es una oración de más de
# `claridad.MAX_PALABRAS` palabras, y es el único marcador que entra. El aviso se le agrega al pedido del
# reintento: dice qué falló y no repite la primera versión.
OTRA_VEZ_ORACION_LARGA = ("Una versión anterior tuvo una oración de más de {tope} palabras. Escribilo de nuevo con "
                          "las mismas reglas y con cada oración de {tope} palabras o menos.")


def claridad(salida, aprobadas=()):
    """El motivo de claridad que pide un reintento, o "" si la salida lo pasa. Nunca descarta: lo decide `explicar`.
    Las versiones en llano aprobadas que la salida copia (`aprobadas`) no cuentan: la del 44 tiene una oración de más
    de `claridad.MAX_PALABRAS`, y el reintento le pediría al modelo que la reescriba, y la frase está aprobada palabra por palabra."""
    import claridad as cl
    s = (salida or "").strip()
    for frase in aprobadas:
        s = s.replace(frase, " ")
    return "oracion larga" if cl.oraciones_largas(s.strip()) else ""


OTRA_VEZ_EL_PUNTO = ("Una versión anterior del punto {k} no sirvió, por esto: «{motivo}». Escribí solo el punto {k}, "
                     "en un renglón que empiece con «{k}. », con las mismas reglas y sin eso.")
# Lo que se le dice al modelo en lugar de un motivo que solo se entiende leyendo el código.
_MOTIVO_AL_MODELO = {"vacia": "faltaba ese punto"}


def _reintentar_puntos(salida, parte, pedido, cliente, aprobadas, empezo):
    """(salida, tokens de entrada, tokens de salida) con cada punto que no pasa `verificar` pedido de nuevo, solo ese,
    hasta que una versión pase. La que no pasa nunca reemplaza a nada. Con una numeración que no se puede seguir, no hay
    punto que pedir y queda como está. Se loguea el número y el motivo, nunca una letra (R2)."""
    n = puntos_del_texto(parte)
    antes, puntos = _por_puntos(salida)
    numeros = [k for k, _ in puntos]
    if not n or not puntos or numeros != sorted(set(numeros)) or numeros[0] < 1 or numeros[-1] > n:
        return salida, 0, 0
    dichos, ent, sal, quedan, cambio = dict(puntos), 0, 0, REINTENTOS_POR_RESOLUCION, False
    for k in range(1, n + 1):
        motivo = verificar(dichos.get(k, ""), parte)
        for _ in range(REINTENTOS_POR_PUNTO):
            if not motivo or not quedan or time.monotonic() - empezo >= TOPE_SEGUNDOS:
                break
            log.info("llano: reintento del punto %d (%s)", k, motivo)
            quedan -= 1
            otra = _pedir(cliente, pedido + "\n\n" +
                          OTRA_VEZ_EL_PUNTO.format(k=k, motivo=_MOTIVO_AL_MODELO.get(motivo, motivo)))
            if isinstance(otra, Resultado):     # la API no contestó: no se insiste
                quedan = 0
                break
            s2, e2, o2, p2 = otra
            ent, sal = ent + e2, sal + o2
            nuevo = dict(_por_puntos((s2 or "").strip())[1]).get(k, "")
            if p2 == "max_tokens" or not nuevo:
                continue
            motivo = verificar(nuevo, parte) or claridad(nuevo, aprobadas)
            if not motivo:
                dichos[k], cambio = nuevo, True
        if motivo:
            log.info("llano: punto %d sin explicar (%s)", k, motivo)
    if not cambio:
        return salida, ent, sal
    renglones = [antes] if antes else []
    return "\n".join(renglones + [f"{k}. {dichos[k]}" for k in sorted(dichos)]), ent, sal


# Un edicto no se descarta entero por una oración: se pide de nuevo una vez y, si tampoco pasa, se muestran las que sí.
OTRA_VEZ_EL_EDICTO = ("Una versión anterior no sirvió, por esto: «{motivo}». Escribilo de nuevo con las mismas reglas y sin eso: "
                      "solo nombres, números y fechas que el texto dice.")
_FIN_DE_ORACION = re.compile(r"(?<=[.!?])(?<!\bSr\.)(?<!\bSra\.)(?<!\bDr\.)(?<!\bDra\.)(?<!\bart\.)(?<!\bArt\.)\s+(?=[A-ZÁÉÍÓÚÑ¿¡])|\n+")


def oraciones_que_pasan(salida, original):
    """(las oraciones que pasan `verificar` cada una, juntas; cuántas quedaron afuera). "" si no queda ninguna o juntas no pasan."""
    todas = [o.strip() for o in _FIN_DE_ORACION.split(salida) if o and o.strip()]
    buenas = [o for o in todas if not verificar(o, original)]
    texto = " ".join(buenas)
    if not texto or verificar(texto, original):
        return "", len(todas)
    return texto, len(todas) - len(buenas)


def _edicto_por_partes(salida, parte, pedido, cliente, motivo, empezo):
    """(texto, cuántas oraciones quedaron afuera, motivo, entrada, salida) de un edicto cuya explicación no pasó `verificar`."""
    ent = sal = 0
    versiones = [salida]
    if time.monotonic() - empezo < TOPE_SEGUNDOS:
        log.info("llano: reintento del edicto (%s)", motivo)
        otra = _pedir(cliente, pedido + "\n\n" + OTRA_VEZ_EL_EDICTO.format(motivo=motivo))
        if not isinstance(otra, Resultado):
            s2, ent, sal, parada = otra
            s2 = (s2 or "").strip()
            if parada != "max_tokens" and not no_se_entiende(s2):
                if not verificar(s2, parte):
                    return s2, 0, "", ent, sal
                versiones.append(s2)
    texto, afuera = max((oraciones_que_pasan(v, parte) for v in versiones), key=lambda r: len(r[0]))
    if not texto:
        return "", 0, motivo, ent, sal
    import textos
    return texto + ("\n" + textos.EDICTO_LLANO_PARTE_SIN_EXPLICAR if afuera else ""), afuera, "", ent, sal


def aviso_de_reintento(motivo):
    """Lo que se le agrega al pedido del reintento, según el motivo de `claridad`."""
    import claridad as cl
    assert motivo == "oracion larga", motivo
    return OTRA_VEZ_ORACION_LARGA.format(tope=cl.MAX_PALABRAS)


class ErrorAPI(Exception):
    """La API contestó con un error. Lleva el estado HTTP, el tipo y el mensaje que da la API, ya limpios: sin
    la clave y sin el texto que se mandó (R2), así se pueden mostrar como motivo y loguear."""

    def __init__(self, estado, tipo, mensaje):
        self.estado, self.tipo, self.mensaje = estado, tipo, mensaje
        super().__init__(f"HTTP {estado} {tipo}: {mensaje}" if mensaje else f"HTTP {estado} {tipo}")


def _error_de_la_api(r, clave, prompt):
    """El `ErrorAPI` de una respuesta con estado de error. El cuerpo es `{"type": "error", "error": {"type", "message"}}`;
    si no se puede leer así, queda el estado solo (no se vuelca un cuerpo que no se sabe qué trae)."""
    tipo, mensaje = "error", ""
    try:
        e = (r.json() or {}).get("error") or {}
        tipo, mensaje = str(e.get("type") or tipo), str(e.get("message") or "")
    except Exception:
        pass
    if clave:
        mensaje = mensaje.replace(clave, "[clave]")
    # El prompt entero, la resolución que va al final o cualquier pedazo de 30 letras de ella: fuera.
    if prompt and (prompt in mensaje or any(prompt[i:i + 30] in mensaje for i in range(0, max(1, len(prompt) - 29)))):
        mensaje = "[el mensaje citaba el texto mandado; no se guarda]"
    mensaje = " ".join(mensaje.split())[:LARGO_ERROR]
    return ErrorAPI(int(getattr(r, "status_code", 0) or 0), tipo, mensaje)


def parametros_del_modelo(modelo):
    """El tope de salida y el razonamiento que acepta cada modelo."""
    if "opus" in modelo:
        return {"max_tokens": TOPE_SALIDA_OPUS, "output_config": {"effort": "low"}}
    return {"max_tokens": TOPE_SALIDA, "thinking": RAZONAMIENTO}


class ClienteAnthropic:
    """La API de mensajes, con `requests` (ya es dependencia). `pedir(prompt)` devuelve (texto, tokens_entrada,
    tokens_salida, razón de parada) o lanza. La clave sale del entorno y no se loguea."""

    def __init__(self, clave, modelo=MODELO, sesion=None):
        import requests
        self.clave, self.modelo, self.http = clave, modelo, sesion or requests.Session()

    def pedir(self, prompt):
        r = self.http.post(URL_API, timeout=TOPE_SEGUNDOS, json={
            "model": self.modelo, **parametros_del_modelo(self.modelo),
            "messages": [{"role": "user", "content": prompt}]},
            headers={"x-api-key": self.clave, "anthropic-version": VERSION_API, "content-type": "application/json"})
        if int(getattr(r, "status_code", 200) or 200) >= 400:
            raise _error_de_la_api(r, self.clave, prompt)
        r.raise_for_status()
        d = r.json()
        texto = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        u = d.get("usage") or {}
        return texto, int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)), d.get("stop_reason") or ""


def cliente_del_entorno():
    """El cliente real si está habilitado y hay clave; si no, None (y la página solo cuenta el pedido)."""
    clave = os.environ.get("ANTHROPIC_API_KEY", "")
    if not (habilitado() and clave):
        return None
    return ClienteAnthropic(clave)


def siglas_explicadas(resumen):
    """La sigla de `SIGLAS` que el resumen dejó sin decir qué es sale con su significado entre paréntesis, la
    primera vez. Lo hace el código: que lo diga el prompt no alcanzó."""
    for sigla, significado in SIGLAS:
        if _normal(significado.split(" ", 1)[1]) not in _normal(resumen):
            resumen = re.sub(rf"\b{sigla}\b", lambda m: f"{m.group()} ({significado})", resumen, count=1)
    return resumen


def explicar(texto, cliente, edicto=False):
    """El resumen de la resolución, verificado. Nunca lanza y nunca loguea el texto ni el resumen (R2)."""
    fija = frase_fija(texto)
    if fija:
        # Sin pedido al modelo y sin costo; la línea deja rastro de que se decidió no pedir.
        log.info("llano: frase de sentido fijo, sin pedido al modelo")
        return Resultado(OK, fija)
    if edicto and len(_palabras(texto or "")) > LARGO_MAXIMO_EDICTO:
        log.info("llano: sin pedido (%s)", DEMASIADO_LARGO)
        return Resultado(SIN_PEDIDO, motivo=DEMASIADO_LARGO)
    parte = parte_resolutiva(texto, edicto)
    if parte is None:
        log.info("llano: sin pedido (texto corto o largo sin marca)")
        return Resultado(SIN_PEDIDO, motivo="sin parte resolutiva separable")
    pedido = prompt_de(parte, edicto=edicto)
    empezo = time.monotonic()
    primera = _pedir(cliente, pedido)
    if isinstance(primera, Resultado):
        return primera
    salida, ent, sal, parada = primera
    if parada == "max_tokens":
        log.info("llano: descartado (%s)", CORTADA)
        return Resultado(DESCARTADO, motivo=CORTADA, entrada=ent, salida=sal)
    salida = (salida or "").strip()
    if no_se_entiende(salida):
        log.info("llano: el modelo dijo que no se entiende")
        return Resultado(NO_ENTENDIBLE, entrada=ent, salida=sal)
    # Primero la claridad. Si falla, un solo reintento con lo que falló dicho al modelo. La veracidad va al
    # final y sobre lo que se va a mostrar: el reintento si pasó la claridad, es veraz y no deja más puntos sin
    # explicar que la primera; si no, la primera.
    aprobadas = [llano for _, llano in articulos_citados(parte)]
    elegida = salida
    falla = claridad(salida, aprobadas)
    if falla:
        log.info("llano: reintento por claridad (%s)", falla)
        otra = _pedir(cliente, pedido + "\n\n" + aviso_de_reintento(falla))
        if not isinstance(otra, Resultado):
            s2, e2, o2, p2 = otra
            ent, sal = ent + e2, sal + o2
            s2 = (s2 or "").strip()
            # El reintento que perdió una versión aprobada que la primera traía entera la reescribió: no sirve.
            enteras = all(f in s2 for f in aprobadas if f in salida)
            if p2 != "max_tokens" and not no_se_entiende(s2) and enteras and not claridad(s2, aprobadas):
                _, sin1, motivo1 = armar(salida, parte)
                _, sin2, motivo2 = armar(s2, parte)
                if not motivo2 and (motivo1 or sin2 <= sin1):
                    log.info("llano: el reintento pasó la claridad")
                    elegida = s2
                else:
                    log.info("llano: el reintento no sirve (%s), queda la primera", motivo2 or "mas puntos sin explicar")
            else:
                log.info("llano: el reintento no pasó, queda la primera")
    elegida, e3, o3 = _reintentar_puntos(elegida, parte, pedido, cliente, aprobadas, empezo)
    ent, sal = ent + e3, sal + o3
    # La veracidad corre al final, sobre lo que se va a mostrar.
    texto, sin_explicar, motivo = armar(elegida, parte)
    if motivo and edicto:
        texto, sin_explicar, motivo, e4, o4 = _edicto_por_partes(elegida, parte, pedido, cliente, motivo, empezo)
        ent, sal = ent + e4, sal + o4
    if motivo:
        log.info("llano: descartado (%s)", motivo)
        return Resultado(DESCARTADO, motivo=motivo, entrada=ent, salida=sal)
    return _mostrable(texto, sin_explicar, ent, sal)


def _mostrable(texto, sin_explicar, entrada, salida):
    if sin_explicar:
        log.info("llano: parcial (%d puntos sin explicar)", sin_explicar)
    return Resultado(OK, siglas_explicadas(texto), entrada=entrada, salida=salida, sin_explicar=sin_explicar)


def _pedir(cliente, prompt):
    """(texto, entrada, salida, parada) del cliente, o el `Resultado` de FALLO. Nunca lanza ni loguea el texto (R2)."""
    try:
        return cliente.pedir(prompt)
    except ErrorAPI as e:
        # El tipo y el mensaje de la API, que `_error_de_la_api` ya limpió de la clave y del texto.
        log.warning("llano: la API contestó con error: %s", e)
        return Resultado(FALLO, motivo=str(e), cuenta=falla_de_cuenta(e))
    except Exception as e:
        # Solo la clase: el mensaje de otra excepción (de `requests`, por ejemplo) puede traer la URL o el cuerpo.
        log.warning("llano: el modelo no contestó: %s", type(e).__name__)
        return Resultado(FALLO, motivo=type(e).__name__)

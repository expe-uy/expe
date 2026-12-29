"""Auditoría de lenguaje claro sobre los textos (marcadores de Miller Genta, «El derecho a comprender», FHCE-Udelar, 2025) que se
pueden medir sobre una cadena. No reemplaza la revisión de un abogado. Los diminutivos no se controlan (daban solo falsos
positivos).
"""

import re

import pytest

import textos
from bot import comandos

# --- Qué se audita ---------------------------------------------------------

# Oración larga: el tope, `bloques` y `oraciones` viven en `claridad.py`, que `llano_ia.verificar` también usa.
from claridad import MAX_PALABRAS, bloques, oraciones  # noqa: E402,F401

# Párrafo: la fuente dice «al menos tres oraciones», sin pasar de ocho o diez líneas; el tope de 3 es nuestro.
MAX_ORACIONES = 3
MAX_LINEAS = 10

# Voz pasiva perifrástica (ser + participio), que es la que suena a expediente.
# La pasiva refleja con `se` NO se marca: en castellano rioplatense "se dictó
# un decreto" es la forma natural, y marcarla haría ruido en vez de señal.
PASIVA = re.compile(r"\b(es|son|fue|fueron|será|serán|sea|sean|fuera|siendo)"
                    r"\s+\w+(ad[oa]s?|id[oa]s?)\b", re.I)

# FALSOS POSITIVOS DE LA REGEX, DECLARADOS UNO POR UNO: «son demasiados»
# y «es reservado» son adjetivo + ser, no la pasiva de «fue notificado». Una
# frase que sí sea pasiva sigue fallando.
# «quien fue demandado» nombra a una de las partes, la
# demandada, y no esconde quién hace algo: quien emplaza está dicho, «el juzgado ordena llamar».
# «no es abogado» es sustantivo + ser.
PASIVA_FALSOS = {"son demasiados", "es reservado", "fue demandado", "es abogado"}

ABREVIATURAS = re.compile(
    r"\b(fs\.|art\.|arts\.|etc\.|cfr\.|inc\.|núm\.|nro\.|pág\.|ss\.)", re.I)

# La primera palabra pide 3 letras o más; las que siguen, 2. Un comando de dos
# palabras puede tener una corta (`QUE ES`) y con el mínimo de 3 en todas la
# expresión partía el comando en dos y después no reconocía ninguna mitad.
MAYUSCULAS = re.compile(
    r"\b[A-ZÁÉÍÓÚÑ]{3,}(?:\s+[A-ZÁÉÍÓÚÑ]{2,})*\b")

# Las siglas permitidas, cada una con lo que la define. `IUE` es la del papel de la persona y `API` la del título de la pregunta
# sobre otros sistemas.
SIGLAS = {"IUE": "úmero", "API": "se conectan", "BPS": "Banco de Previsión Social",
          # T3: se explican en la misma frase
          "WCAG": "pautas de accesibilidad", "AGESIC": "pide al Estado", "EUPL": "licencia",
          # El texto aprobado de los derechos en /privacidad y en borrar todo: la nombra con su nombre entero al lado.
          "URCDP": "Unidad Reguladora y de Control de Datos Personales",
          # La fuente oficial de /sobre-expe, con el texto de B1343: va al lado del código que publica.
          "IMPO": "Código General del Proceso"}

# Constantes que no son prosa de cara al usuario.
NO_ES_PROSA = {
    "MOVIMIENTO", "DESAPARICION", "RESERVA", "INACTIVIDAD", "RENOVACION",
    "SANGRIA_DIA", "ALIAS_AUTOMATICO",
}

# Única excepción al tope de oraciones: el pie de los mails tiene cuatro, y cada una dice algo que no se puede perder. «(IUE
# <número>)» explica la sigla.
SIN_DEFINICION_DE_SIGLA = {"EDICTOS_VER_FUENTES_IUE"}
# `BOT_COMANDOS` no es un párrafo: nadie lo recibe como mensaje, es la lista de la que sale el menú de comandos de
# Telegram, un renglón por comando.
# `TERMINOS_CORREO_LEGAL` son cuatro oraciones en un párrafo: el responsable lo aprobó así, sin cambiar una palabra.
# El primer párrafo de «¿Qué es expe?» es la frase aprobada entera más «Es gratis.»: cuatro oraciones.
EXCEPCIONES_PARRAFO = {"PIE", "PIE_POR_CANAL['email']", "BOT_COMANDOS", "BOT_AYUDA_COMANDOS", "TERMINOS_CORREO_LEGAL",
                       "FAQ[0][1]", "FAQ_CON_EDICTOS[0][1]", "FAQ_SIN_EDICTOS[0][1]"}
# Las oraciones largas de un texto aprobado que afirma un derecho, escritas enteras: se exime LA ORACIÓN y no la
# constante, así que cualquier otra oración larga del mismo texto sigue fallando. Partirla es cambiar un texto legal
# aprobado, y eso espera al responsable. Es la de /privacidad que repite borrar todo.
ORACIONES_LARGAS_APROBADAS = {
    # «¿Por qué existe?», con las palabras aprobadas.
    "expe nació de una experiencia concreta: no poder enterarse con facilidad de qué pasaba en un expediente propio, y lo difícil y tedioso que es buscar un nombre en los edictos.",
    "Si no te contestamos o no estás de acuerdo con la respuesta, podés [reclamar ante la Unidad Reguladora y de Control "
    "de Datos Personales (URCDP)](https://www.gub.uy/tramites/denuncias-unidad-reguladora-control-datos-personales-urcdp), "
    "el organismo del Estado que controla esto.",
    # Salen recién con el correo prendido. La primera es de la respuesta aprobada «tal cual» (chat, 17/11/2026
    # 20:45); la segunda suma la página de edictos. Partirlas cambia el texto: queda dicho en el informe de B698.
    "Desde ahí, los avisos te llegan por correo, y al pie de cada uno está «Tus expedientes», donde ves lo que seguís, "
    "le ponés nombre a cada uno y elegís si querés todos los avisos o solo los más importantes.",
    "Y si no tenés ni el número ni el juzgado, probá buscando el nombre en los edictos en la [página de edictos]"
    "(https://expe.com.uy/edictos/alta) o, en Telegram, escribiendo /buscar_edictos: si salió uno, ahí figura el número "
    "del expediente.",
    # Texto de privacidad y términos que eligió el responsable, literal.
    "Si en algún momento cambiamos algo de esta información, lo actualizaremos en esta página y te avisaremos por el "
    "mismo canal donde recibís los avisos antes de que el cambio empiece a regir.",
}


def cadenas():
    """Cada constante de texto de `textos.py`, con su nombre."""
    for nombre in sorted(dir(textos)):
        if nombre.startswith("_") or nombre in NO_ES_PROSA:
            continue
        valor = getattr(textos, nombre)
        if isinstance(valor, str):
            yield nombre, valor
        elif isinstance(valor, dict):
            for clave, s in valor.items():
                if isinstance(s, str):
                    yield f"{nombre}[{clave!r}]", s
        # TUPLAS Y LISTAS, que antes se salteaban en silencio. La FAQ es una
        # tupla de pares, así que sin esto sus catorce respuestas quedaban
        # FUERA de la auditoría con la suite en verde: la cobertura se leía
        # como "todos los textos" y era "los textos que son str o dict".
        elif isinstance(valor, (tuple, list)):
            for i, item in enumerate(valor):
                partes = item if isinstance(item, (tuple, list)) else (item,)
                for j, s in enumerate(partes):
                    if isinstance(s, str):
                        yield f"{nombre}[{i}][{j}]", s


def prosa():
    return [(n, s) for n, s in cadenas() if " " in s]


def _en_todos_los_textos(regla):
    """Una prueba por regla, que recorre todos los textos y junta todas las fallas en un solo mensaje."""
    def prueba():
        textos_en_prosa = prosa()
        assert textos_en_prosa, "no hay ningún texto para revisar"
        fallas = []
        for nombre, texto in textos_en_prosa:
            try:
                regla(nombre, texto)
            except AssertionError as e:
                fallas.append(f"{nombre}: {e}")
        assert not fallas, "\n".join(fallas)
    prueba.__name__ = "test" + regla.__name__
    prueba.__doc__ = regla.__doc__
    globals()[prueba.__name__] = prueba
    return regla


# --- Los marcadores --------------------------------------------------------

@_en_todos_los_textos
def _oraciones_breves(nombre, texto):
    largas = [(len(o.split()), o) for b in bloques(texto)
              for o in oraciones(b) if len(o.split()) > MAX_PALABRAS and o not in ORACIONES_LARGAS_APROBADAS]
    # Los ítems de lista, cada uno por su cuenta.
    largas += [(len(l.split()), l) for l in texto.splitlines()
               if l.strip().startswith("/") and len(l.split()) > MAX_PALABRAS]
    assert not largas, f"{nombre}: {largas}"


@_en_todos_los_textos
def _sin_voz_pasiva(nombre, texto):
    """Voz activa, y explicitar quién hace cada cosa.

    "Se te notificará" esconde quién notifica; "el juzgado te notifica" no. En
    un producto cuyo usuario no sabe quién es quién dentro del expediente, el
    sujeto tácito es parte del problema.
    """
    hallazgos = [m.group(0) for m in PASIVA.finditer(texto)
                 if m.group(0).lower() not in PASIVA_FALSOS]
    assert not hallazgos, f"{nombre}: {hallazgos}"


@_en_todos_los_textos
def _parrafos_cortos(nombre, texto):
    # El nombre completo Y la base: una excepción puede ser una constante
    # suelta (`PIE`) o una entrada concreta de un diccionario
    # (`PIE_POR_CANAL['email']`). Mirando solo la base, exceptuar una entrada
    # exceptuaría todas las del diccionario, incluida la del canal que alguien
    # agregue mañana.
    if (nombre in EXCEPCIONES_PARRAFO
            or nombre.split("[")[0] in EXCEPCIONES_PARRAFO):
        return  # excepción documentada en este archivo
    for b in bloques(texto):
        lineas = [l for l in b.splitlines() if l.strip()]
        assert len(lineas) <= MAX_LINEAS, f"{nombre}: {len(lineas)} líneas"
        n = len(oraciones(b))
        assert n <= MAX_ORACIONES, f"{nombre}: {n} oraciones en un párrafo"


@_en_todos_los_textos
def _sin_abreviaturas(nombre, texto):
    hallazgos = ABREVIATURAS.findall(texto)
    assert not hallazgos, f"{nombre}: {hallazgos}"


@_en_todos_los_textos
def _las_mayusculas_son_comandos_que_existen(nombre, texto):
    """Sin exceso de mayúsculas: las únicas permitidas son los comandos.

    Y de paso verifica algo más fuerte que el marcador de la tesis: que el
    comando en mayúsculas **exista**. Un texto que enseña un comando
    que el parser no reconoce manda a la persona a un callejón (sección 8), y
    el chequeo que ya hacía eso miraba solo la ayuda.
    """
    if nombre == "PORTADA_DEMO_CARATULA":
        return  # Carátula de ejemplo: el Poder Judicial las escribe en mayúsculas
    for hallazgo in MAYUSCULAS.findall(texto):
        if hallazgo in SIGLAS:
            continue
        comando = comandos.parsear(hallazgo)
        assert comando.nombre != comandos.DESCONOCIDO, (
            f"{nombre}: '{hallazgo}' va en mayúsculas y no es un comando")


@_en_todos_los_textos
def _las_siglas_van_definidas(nombre, texto):
    """"Sin abreviaturas, o con su definición".

    `IUE` no se puede evitar: es lo que dice el papel que la persona tiene en
    la mano. Lo que sí se puede es no soltarla sola, y por eso donde aparece
    tiene que estar la palabra que la explica.
    """
    if nombre in SIN_DEFINICION_DE_SIGLA:
        return  # excepción documentada en este archivo
    for sigla, definicion in SIGLAS.items():
        if re.search(rf"\b{sigla}\b", texto):
            assert definicion in texto, (
                f"{nombre}: usa '{sigla}' sin «{definicion}», que es lo que la explica")


# --- El registro (sección 15) ------------------------------------------------

# "El mismo" como PRONOMBRE: seguido de "que" o de un signo, sin sustantivo
# detrás. "Con el mismo correo" es adjetivo y pasa.
MISMO_PRONOMBRE = re.compile(
    r"\b(?:el|la|los|las|del)\s+mism[oa]s?(?=\s+que\b|\s*[.,;:)]|\s*$)", re.I)

FORMULAS_DE_TRAMITE = re.compile(
    r"\b(a los efectos de|el usuario|los usuarios|la usuaria|las usuarias|"
    r"a fin de|el presente|la presente)\b", re.I)

# EL CONDICIONAL, SOLO EN PRIMERA PERSONA DEL PLURAL: "te avisaríamos", "te lo
# diríamos". Con cualquier "-ría" marca riesgos legítimos ("te podría
# perjudicar") y la voz de la persona que pregunta ("¿por qué me avisarían?").
# NO CUBRE la primera del singular del bot ("te avisaría"), que no se distingue
# de la tercera con una expresión regular.
CONDICIONAL_NOSOTROS = re.compile(r"\b\w+ríamos\b", re.I)


@_en_todos_los_textos
def _sin_el_mismo_como_pronombre(nombre, texto):
    hallazgos = [m.group(0) for m in MISMO_PRONOMBRE.finditer(texto)]
    assert not hallazgos, f"{nombre}: {hallazgos}"


@_en_todos_los_textos
def _sin_formulas_de_tramite(nombre, texto):
    hallazgos = [m.group(0) for m in FORMULAS_DE_TRAMITE.finditer(texto)]
    assert not hallazgos, f"{nombre}: {hallazgos}"


@_en_todos_los_textos
def _sin_condicional_de_oficina(nombre, texto):
    """"Te lo vamos a decir", no "te lo diríamos"."""
    hallazgos = CONDICIONAL_NOSOTROS.findall(texto)
    assert not hallazgos, f"{nombre}: {hallazgos}"


@_en_todos_los_textos
def _sin_exclamaciones(nombre, texto):
    """La persona está mirando un asunto serio."""
    assert not re.search(r"[¡!]", texto), nombre


def test_el_registro_marca_lo_que_dice_marcar():
    """Las expresiones de arriba, contra los casos que describen: un test verde
    con una expresión que no encuentra nada no controla nada."""
    assert MISMO_PRONOMBRE.search("su sistema, el mismo que puede mirar cualquiera")
    assert not MISMO_PRONOMBRE.search("con el mismo correo")
    assert FORMULAS_DE_TRAMITE.search("A los efectos de avisarle al usuario")
    assert CONDICIONAL_NOSOTROS.search("te lo diríamos")
    assert not CONDICIONAL_NOSOTROS.search("te podría perjudicar")


def test_la_auditoria_ve_cada_texto_de_la_faq():
    """La auditoría se salteaba lo que no fuera str o dict, sin decirlo.

    Un test de claridad verde sobre catorce respuestas que nunca miró es la
    sección 14 aplicada a este mismo archivo: una verificación que contesta
    una pregunta más chica que la que parece. Este test cruza lo que la
    auditoría recorre contra lo que la FAQ contiene.
    """
    vistos = {s for _, s in cadenas()}
    for pregunta, respuesta in textos.FAQ:
        assert pregunta in vistos, pregunta
        assert respuesta in vistos, pregunta

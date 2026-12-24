"""
Auditoría de lenguaje claro sobre los textos de cara al usuario.

DE DÓNDE SALE. Miller Genta, María Emilia, "El derecho a comprender: lenguaje
jurídico claro en sentencias uruguayas del siglo XXI" (maestría en Ciencias
Humanas, FHCE-Udelar, marzo de 2025, dir. Gianella Bardazano). La tesis lista
marcadores de claridad; este archivo audita **los que se pueden verificar
sobre una cadena de texto**, y el resto queda como checklist para revisión
humana en la sección 6.

POR QUÉ AUTOMATIZAR SOLO UNA PARTE. "Definir los tecnicismos" o "énfasis en el
destinatario" no se miden con una regex, y fingir que sí sería peor que no
medirlos: un test verde diría que los textos son claros cuando lo único
comprobado es que las oraciones son cortas. Lo que este archivo garantiza está
enumerado y es acotado, y lo que no cubre está escrito acá y en la sección 6
(sección 14: cuando una verificación no alcanza, hay que decir qué no cubre
cada vez).

Y esto NO reemplaza la revisión con un abogado. Un texto puede pasar todos los
chequeos y decir algo falso, que es la falla que más nos importa.

EL REGISTRO (sección 15, 14/09/2026) SE CONTROLA ACÁ DESDE EL 15/09/2026. Hasta
ese día CLAUDE.md afirmaba que este archivo controlaba "el mismo", las
fórmulas de trámite, el condicional, los diminutivos y las exclamaciones, y no
controlaba nada de eso (sección 14.3). LOS DIMINUTIVOS NO ENTRAN: la regla
"-ito, -ita" dio 33 marcas sobre los textos de ese día y las 33 eran falsas
(escrito, gratuito, requisito, necesita). Un test con ese ruido se deja de
escuchar, y una lista de excepciones crece con el vocabulario.
"""

import re

import pytest

import textos
from bot import comandos

# --- qué se audita ---------------------------------------------------------

# Oración larga: el tope, `bloques` y `oraciones` viven en `claridad.py`, que `llano_ia.verificar` también usa (B982).
from claridad import MAX_PALABRAS, bloques, oraciones  # noqa: E402,F401

# Párrafo: la fuente dice «al menos tres oraciones», sin pasar de ocho o diez líneas; el tope de 3 es nuestro.
MAX_ORACIONES = 3
MAX_LINEAS = 10

# Voz pasiva perifrástica (ser + participio), que es la que suena a expediente.
# La pasiva refleja con `se` NO se marca: en castellano rioplatense "se dictó
# un decreto" es la forma natural, y marcarla haría ruido en vez de señal.
PASIVA = re.compile(r"\b(es|son|fue|fueron|será|serán|sea|sean|fuera|siendo)"
                    r"\s+\w+(ad[oa]s?|id[oa]s?)\b", re.I)

# FALSOS POSITIVOS DE LA REGEX, DECLARADOS UNO POR UNO (B397): «son demasiados»
# y «es reservado» son adjetivo + ser, no la pasiva de «fue notificado». Una
# frase que sí sea pasiva sigue fallando.
# «quien fue demandado» (B927, `FORMULAS_LLANO`, texto literal aprobado) nombra a una de las partes, la
# demandada, y no esconde quién hace algo: quien emplaza está dicho, «el juzgado ordena llamar».
# «no es abogado» (B1344) es sustantivo + ser.
PASIVA_FALSOS = {"son demasiados", "es reservado", "fue demandado", "es abogado"}

ABREVIATURAS = re.compile(
    r"\b(fs\.|art\.|arts\.|etc\.|cfr\.|inc\.|núm\.|nro\.|pág\.|ss\.)", re.I)

# La primera palabra pide 3 letras o más; las que siguen, 2. Un comando de dos
# palabras puede tener una corta —`QUE ES`— y con el mínimo de 3 en todas la
# expresión partía el comando en dos y después no reconocía ninguna mitad.
MAYUSCULAS = re.compile(
    r"\b[A-ZÁÉÍÓÚÑ]{3,}(?:\s+[A-ZÁÉÍÓÚÑ]{2,})*\b")

# Únicas mayúsculas que no son un comando. `IUE` es la sigla que la persona
# tiene en su papel, y tiene su propio test más abajo: no puede aparecer sin
# la palabra "número" al lado.
# LAS SIGLAS QUE PUEDEN APARECER, CADA UNA CON LO QUE TIENE QUE DEFINIRLA.
#
# Era un conjunto, y ampliarlo habría sido aflojar el test (14.3): una sigla
# más, permitida y sin obligación de explicarse. Con el diccionario, sumar una
# sigla OBLIGA a escribir con qué se define, así que la lista de permitidos
# crece con una aserción que acota lo nuevo, que es la única forma en que se
# amplía una.
#
# `IUE` no se puede evitar: es lo que dice el papel que la persona tiene en la
# mano. `API` entró el 19/09/2026 por decisión del responsable: el título de
# «¿Se puede conectar expe con otro sistema?» dejó de nombrarla, y quien la
# busca tiene que encontrarla igual.
SIGLAS = {"IUE": "úmero", "API": "se conectan", "BPS": "Banco de Previsión Social",
          # T3 (portada, texto literal del responsable): se explican en la misma frase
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

# El pie de los mails tiene CUATRO oraciones y no tres, y queda así.
#
# Es la única excepción, y se escribe acá en vez de bajar el umbral. Cada una
# de las cuatro carga algo que no se puede perder: que el aviso es automático,
# quién lo manda, que no es una notificación judicial, y por dónde llegan las
# de verdad. Juntar dos para cumplir el número haría la oración más larga y la
# lectura más difícil, que es lo contrario de lo que el marcador busca.
# `PIE_POR_CANAL["email"]` es la MISMA cadena, alcanzada por el otro camino:
# el diccionario por canal se recorre igual que las constantes sueltas. Se
# nombra explícito en vez de deducirlo, para que el día que alguien escriba un
# pie distinto para un canal nuevo tenga que agregarlo acá y decidir si
# también es excepción.
# B424: la frase la dictó el responsable con «(IUE <número>)» y esa pieza lleva
# el número pegado a la sigla, que es lo que la explica: no hay palabra que
# agregar sin cambiar el texto aprobado. Solo exime de la definición de la sigla.
SIN_DEFINICION_DE_SIGLA = {"EDICTOS_VER_FUENTES_IUE"}
# `BOT_COMANDOS` no es un párrafo: nadie lo recibe como mensaje, es la lista de la que sale el menú de comandos de
# Telegram, un renglón por comando (B909, n.º 17).
# `TERMINOS_CORREO_LEGAL` son cuatro oraciones en un párrafo: el responsable lo aprobó así, sin cambiar una palabra (B1200).
# El primer párrafo de «¿Qué es expe?» es la frase aprobada entera más «Es gratis.» (B1344): cuatro oraciones.
EXCEPCIONES_PARRAFO = {"PIE", "PIE_POR_CANAL['email']", "BOT_COMANDOS", "TERMINOS_CORREO_LEGAL",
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
    # B698: salen recién con el correo prendido. La primera es de la respuesta aprobada «tal cual» (chat, 17/11/2026
    # 20:45); la segunda suma la página de edictos. Partirlas cambia el texto: queda dicho en el informe de B698.
    "Desde ahí, los avisos te llegan por correo, y al pie de cada uno está «Tus expedientes», donde ves lo que seguís, "
    "le ponés nombre a cada uno y elegís si querés todos los avisos o solo los más importantes.",
    "Y si no tenés ni el número ni el juzgado, probá buscando el nombre en los edictos en la [página de edictos]"
    "(https://expe.com.uy/edictos/alta) o, en Telegram, escribiendo /buscar_edictos: si salió uno, ahí figura el número "
    "del expediente.",
    # B1191: texto de privacidad y términos que eligió el responsable (07/12/2026), literal.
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


# --- los marcadores --------------------------------------------------------

@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_oraciones_breves(nombre, texto):
    largas = [(len(o.split()), o) for b in bloques(texto)
              for o in oraciones(b) if len(o.split()) > MAX_PALABRAS and o not in ORACIONES_LARGAS_APROBADAS]
    # Los ítems de lista, cada uno por su cuenta.
    largas += [(len(l.split()), l) for l in texto.splitlines()
               if l.strip().startswith("/") and len(l.split()) > MAX_PALABRAS]
    assert not largas, f"{nombre}: {largas}"


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_sin_voz_pasiva(nombre, texto):
    """Voz activa, y explicitar quién hace cada cosa.

    "Se te notificará" esconde quién notifica; "el juzgado te notifica" no. En
    un producto cuyo usuario no sabe quién es quién dentro del expediente, el
    sujeto tácito es parte del problema.
    """
    hallazgos = [m.group(0) for m in PASIVA.finditer(texto)
                 if m.group(0).lower() not in PASIVA_FALSOS]
    assert not hallazgos, f"{nombre}: {hallazgos}"


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_parrafos_cortos(nombre, texto):
    # El nombre completo Y la base: una excepción puede ser una constante
    # suelta (`PIE`) o una entrada concreta de un diccionario
    # (`PIE_POR_CANAL['email']`). Mirando solo la base, exceptuar una entrada
    # exceptuaría todas las del diccionario, incluida la del canal que alguien
    # agregue mañana.
    if (nombre in EXCEPCIONES_PARRAFO
            or nombre.split("[")[0] in EXCEPCIONES_PARRAFO):
        pytest.skip("excepción documentada en este archivo")
    for b in bloques(texto):
        lineas = [l for l in b.splitlines() if l.strip()]
        assert len(lineas) <= MAX_LINEAS, f"{nombre}: {len(lineas)} líneas"
        n = len(oraciones(b))
        assert n <= MAX_ORACIONES, f"{nombre}: {n} oraciones en un párrafo"


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_sin_abreviaturas(nombre, texto):
    hallazgos = ABREVIATURAS.findall(texto)
    assert not hallazgos, f"{nombre}: {hallazgos}"


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_las_mayusculas_son_comandos_que_existen(nombre, texto):
    """Sin exceso de mayúsculas: las únicas permitidas son los comandos.

    Y de paso verifica algo más fuerte que el marcador de la tesis: que el
    comando en mayúsculas **exista de verdad**. Un texto que enseña un comando
    que el parser no reconoce manda a la persona a un callejón (sección 8), y
    el chequeo que ya hacía eso miraba solo la ayuda.
    """
    if nombre == "PORTADA_DEMO_CARATULA":
        return  # carátula de ejemplo: el Poder Judicial las escribe en mayúsculas
    for hallazgo in MAYUSCULAS.findall(texto):
        if hallazgo in SIGLAS:
            continue
        comando = comandos.parsear(hallazgo)
        assert comando.nombre != comandos.DESCONOCIDO, (
            f"{nombre}: '{hallazgo}' va en mayúsculas y no es un comando")


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_las_siglas_van_definidas(nombre, texto):
    """"Sin abreviaturas, o con su definición".

    `IUE` no se puede evitar: es lo que dice el papel que la persona tiene en
    la mano. Lo que sí se puede es no soltarla sola, y por eso donde aparece
    tiene que estar la palabra que la explica.
    """
    if nombre in SIN_DEFINICION_DE_SIGLA:
        pytest.skip("excepción documentada en este archivo")
    for sigla, definicion in SIGLAS.items():
        if re.search(rf"\b{sigla}\b", texto):
            assert definicion in texto, (
                f"{nombre}: usa '{sigla}' sin «{definicion}», que es lo que la explica")


# --- el registro (sección 15) ------------------------------------------------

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


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_sin_el_mismo_como_pronombre(nombre, texto):
    hallazgos = [m.group(0) for m in MISMO_PRONOMBRE.finditer(texto)]
    assert not hallazgos, f"{nombre}: {hallazgos}"


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_sin_formulas_de_tramite(nombre, texto):
    hallazgos = [m.group(0) for m in FORMULAS_DE_TRAMITE.finditer(texto)]
    assert not hallazgos, f"{nombre}: {hallazgos}"


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_sin_condicional_de_oficina(nombre, texto):
    """"Te lo vamos a decir", no "te lo diríamos"."""
    hallazgos = CONDICIONAL_NOSOTROS.findall(texto)
    assert not hallazgos, f"{nombre}: {hallazgos}"


@pytest.mark.parametrize("nombre,texto", prosa(), ids=[n for n, _ in prosa()])
def test_sin_exclamaciones(nombre, texto):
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

"""Glosario estático de términos jurídicos: explica la palabra, no el caso, sin modelos ni datos que salgan.
El riesgo es resaltar el apellido de un tercero, así que solo palabra completa y sensible a mayúsculas (los términos en
minúscula no matchean `VISTA`). Se aceptan falsos negativos. NO agregar `re.IGNORECASE`.
Las definiciones son borradores para un abogado. Agregar un término es una línea en TERMINOS.
"""

import re
from dataclasses import dataclass

from scripts.movimientos import MOVIMIENTOS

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
    """Hace que `téngase` matchee también `tengase`, porque el PJ escribe sin tildes. No afloja la protección de los apellidos
    (solo minúsculas). La ñ queda afuera.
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
    # La explicación «en una línea» que lee el prompt del resumen con IA
    # (`llano_ia`). Sin plazos, sin números y sin segunda persona, porque `llano_ia.verificar` descarta un resumen que
    # los trae. Un término sin línea no entra al prompt. Una sola fuente: la página usa `definicion` y el prompt esta.
    linea: str = ""

    def es_frase(self):
        """Más de una palabra. Es lo que habilita la mayúscula inicial."""
        return len(self.frase.split()) > 1

    def regex(self):
        if self.patron:
            return re.compile(rf"\b{self.patron}\b")
        cuerpo = tolerar_tildes(re.escape(self.frase))
        if self.es_frase():
            # Mayúscula inicial solo en frases de varias palabras, que no pueden ser un apellido; los decretos abren oraciones
            # con ellas.
            cuerpo = _inicial_con_mayuscula(self.frase) + cuerpo[len(
                tolerar_tildes(re.escape(self.frase[0]))):]
        # Sin IGNORECASE: ver el encabezado del módulo
        return re.compile(rf"\b{cuerpo}\b")


def _formas(*formas, antes="", despues=""):
    """El patrón de un término con variantes («comparecer», «comparezca»), con las mismas reglas que `Termino.regex`: sin
    tildes también vale, y la mayúscula inicial solo en las de varias palabras. `antes` y `despues` dejan afuera lo que se
    escribe igual y no es la palabra jurídica, como «sin embargo»."""
    partes = []
    for forma in sorted(formas, key=len, reverse=True):
        cuerpo = tolerar_tildes(re.escape(forma))
        if len(forma.split()) > 1:
            cuerpo = _inicial_con_mayuscula(forma) + cuerpo[len(tolerar_tildes(re.escape(forma[0]))):]
        partes.append(cuerpo)
    return antes + "(?:" + "|".join(partes) + r")\b" + tolerar_tildes(despues)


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
        # Fuente: Código General del Proceso, arts. 338.1, 321.1, 254, 94 y 95.
        "El juzgado le pasa a una parte lo que presentó la otra para que lo conteste dentro de un plazo. "
        "La resolución dice a quién se lo da. El plazo depende de lo que se contesta: para una demanda son 30 días; "
        "para un incidente o una apelación, 6. Cuenta desde que te notifican. Los plazos de hasta 15 días cuentan "
        "solo días hábiles; los más largos cuentan todos los días, salvo las ferias judiciales y la Semana de Turismo.",
        linea="se le manda a la otra parte lo que se presentó para que conteste",
    ),
    Termino(
        "vista",
        # Sin «Por lo general el plazo es de tres días», que no tenía fuente (como pasó con «traslado»).
        "Parecida al traslado: el juzgado le muestra a una parte lo que se presentó para que opine.",
        linea="se le manda a una parte lo que se presentó para que opine",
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
        linea="el juzgado llama a alguien para que se presente en el juicio",
    ),
    Termino(
        "emplazamiento",
        "El llamado del juzgado a quien fue demandado para que se presente al juicio dentro de un plazo. Si no se presenta, el juicio sigue sin esa persona.",
        linea="el juzgado llama a alguien para que se presente en el juicio",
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
        "El juzgado se remite a lo que ya había decidido sobre ese tema. Eso sigue valiendo y no hay una decisión nueva.",
    ),
    # Solo en el glosario y sin `linea`, así no entra al prompt ni es frase fija; qué
    # falta pedir queda para el abogado (CGP art. 3).
    Termino(
        "estese al impulso procesal",
        "El juzgado no da un paso nuevo por su cuenta: espera que alguien del juicio pida lo que sigue. No quiere decir que el juicio terminó. Qué falta pedir lo sabe el abogado.",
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
        linea="el expediente va al juez para que decida el próximo paso",
    ),
    # Lo que sigue se publica por certeza, antes de que conteste el abogado: cada ficha del glosario que se le mandó,
    # con su texto tal cual y una forma por `Termino`. Cuando conteste, se reemplaza ficha por ficha.
    # Glosario para el abogado, ficha 1b, certeza media.
    Termino(
        "vista personal",
        "El juzgado avisa que hay algo nuevo en el expediente, como un informe, para que esa parte lo lea y, si quiere, diga lo suyo.",
        linea="el juzgado avisa que hay algo nuevo en el expediente para que esa parte lo lea",
    ),
    # «Autos para sentencia» no se resalta, ni por su «autos»: la ficha la deja afuera hasta que conteste el abogado.
    # Glosario para el abogado, ficha 2, certeza media.
    Termino(
        "autos",
        "«Autos» quiere decir el expediente: los escritos y resoluciones de un juicio. «En autos» significa «en este expediente». «A sus autos» significa que un escrito se agrega a ese expediente. En singular, «auto» es otra cosa: una resolución del juez.",
        patron=r"autos(?!\s+para\s+sentencia\b)",
        linea="el expediente",
    ),
    # Glosario para el abogado, ficha 3, certeza mixta.
    Termino(
        "medidas cautelares",
        "Las medidas cautelares son decisiones del juez para proteger un derecho mientras dura el juicio, como un embargo preventivo. Se pueden pedir antes del juicio o durante él. Algunas se terminan solas si no se presenta la demanda a tiempo.",
    ),
    # Glosario para el abogado, ficha 4, certeza alta.
    Termino(
        "demanda",
        "La demanda es el pedido con el que una persona inicia un juicio y dice qué le pide al juez. Casi siempre se presenta por escrito. La contestación es la respuesta de la persona demandada. El plazo para contestar depende del tipo de juicio.",
    ),
    # Glosario para el abogado, ficha 4, certeza alta.
    Termino(
        "contestación",
        "La demanda es el pedido con el que una persona inicia un juicio y dice qué le pide al juez. Casi siempre se presenta por escrito. La contestación es la respuesta de la persona demandada. El plazo para contestar depende del tipo de juicio.",
    ),
    # Glosario para el abogado, ficha 5, certeza media.
    Termino(
        "Juzgado de Paz",
        "El Juzgado de Paz es un juzgado que atiende juicios de montos más bajos. También atiende trámites sin conflicto entre partes, intentos de conciliación y otros asuntos que fija la ley. Hay varias categorías. En el interior, algunos atienden también faltas.",
    ),
    # Glosario para el abogado, ficha 6, certeza media.
    Termino(
        "edictos",
        "Un edicto es un aviso del juzgado que se publica, por ejemplo para notificar a alguien cuando no se sabe dónde vive. También avisa a quienes pueden tener interés en un asunto, como una sucesión. Cuando notifica, la ley da por hecha la notificación el día de la última publicación, aunque la persona no lo haya leído.",
    ),
    # Glosario para el abogado, ficha 7, certeza media.
    Termino(
        "defensor",
        "Un defensor es el abogado que asiste a una parte en un juicio; los defensores públicos trabajan en la Defensoría Pública. En un juicio penal, si la persona imputada no elige abogado, actúa el defensor público de turno. Si no se sabe dónde está la persona demandada, el juez le nombra un defensor de oficio para que el juicio siga.",
    ),
    # Glosario para el abogado, ficha 7, certeza media.
    Termino(
        "defensoría",
        "Un defensor es el abogado que asiste a una parte en un juicio; los defensores públicos trabajan en la Defensoría Pública. En un juicio penal, si la persona imputada no elige abogado, actúa el defensor público de turno. Si no se sabe dónde está la persona demandada, el juez le nombra un defensor de oficio para que el juicio siga.",
    ),
    # Glosario para el abogado, ficha 8, certeza mixta.
    Termino(
        "pericia",
        "Una pericia es un estudio que hace una persona experta, llamada perito, cuando el juez necesita conocimientos técnicos, científicos o artísticos. El perito entrega un informe, llamado dictamen. El juez lo valora junto con las demás pruebas.",
    ),
    # Glosario para el abogado, ficha 8, certeza mixta.
    Termino(
        "perito",
        "Una pericia es un estudio que hace una persona experta, llamada perito, cuando el juez necesita conocimientos técnicos, científicos o artísticos. El perito entrega un informe, llamado dictamen. El juez lo valora junto con las demás pruebas.",
    ),
    # Glosario para el abogado, ficha 9, certeza alta.
    Termino(
        "Oficina Actuaria",
        "La Oficina Actuaria es la oficina administrativa del juzgado, donde se tramitan y se guardan los expedientes. La dirige el actuario o la actuaria, que es una persona abogada o escribana. En los decretos, «la Actuaria» puede nombrar a la oficina o a la funcionaria.",
    ),
    # Glosario para el abogado, ficha 9, certeza alta.
    Termino(
        "actuario",
        "La Oficina Actuaria es la oficina administrativa del juzgado, donde se tramitan y se guardan los expedientes. La dirige el actuario o la actuaria, que es una persona abogada o escribana. En los decretos, «la Actuaria» puede nombrar a la oficina o a la funcionaria.",
    ),
    # Glosario para el abogado, ficha 9, certeza alta.
    Termino(
        "actuaria",
        "La Oficina Actuaria es la oficina administrativa del juzgado, donde se tramitan y se guardan los expedientes. La dirige el actuario o la actuaria, que es una persona abogada o escribana. En los decretos, «la Actuaria» puede nombrar a la oficina o a la funcionaria.",
    ),
    # Glosario para el abogado, ficha 10, certeza media.
    Termino(
        "ITF",
        "El ITF es el Instituto Técnico Forense, un organismo del Poder Judicial. Hace pericias médicas, psiquiátricas, psicológicas, sociales, químicas y contables, entre otras. También guarda los antecedentes judiciales que piden los jueces y la fiscalía. El certificado de antecedentes que se pide para un trámite no lo da el ITF. Los jueces y la fiscalía le piden informes cuando un caso los necesita.",
    ),
    # La misma explicación que ya muestra la oficina ETEC (`scripts/movimientos.py`): la sigla también aparece
    # adentro del texto de las resoluciones («oficiándose a ETEC.»).
    Termino(
        "ETEC",
        MOVIMIENTOS["etec"]["detalle"],
    ),
    # Glosario para el abogado, ficha 11, certeza alta.
    Termino(
        "patrocinio",
        "El letrado patrocinante es el abogado que asiste a una parte en el juicio y firma sus escritos. En la mayoría de los juicios, la ley exige que cada parte actúe con abogado. «Patrocinio» también se usa para la Defensoría Pública o un consultorio jurídico.",
    ),
    # Glosario para el abogado, ficha 11, certeza alta.
    Termino(
        "letrado patrocinante",
        "El letrado patrocinante es el abogado que asiste a una parte en el juicio y firma sus escritos. En la mayoría de los juicios, la ley exige que cada parte actúe con abogado. «Patrocinio» también se usa para la Defensoría Pública o un consultorio jurídico.",
    ),
    # Glosario para el abogado, ficha 12, certeza mixta.
    Termino(
        "oficio",
        "Un oficio es una comunicación escrita del juzgado a otra institución u oficina. Sirve para comunicar lo que se resolvió o para pedir algo, como un informe. Puede ir a un organismo público, a una empresa o a otro juzgado. «Líbrese oficio» quiere decir que el juzgado ordena prepararlo y mandarlo. «De oficio» es otra cosa: el juzgado actúa sin que nadie se lo pida. «Defensor de Oficio» es el defensor público; la ley usa todavía esa expresión.",
    ),
    # Glosario para el abogado, ficha 13, certeza media.
    Termino(
        "sentencia definitiva",
        "El juzgado decide de tres maneras. Un decreto de trámite hace avanzar el expediente, por ejemplo fija una fecha o pide un papel. Una sentencia interlocutoria resuelve una cuestión que surgió en el medio del juicio, y algunas lo terminan. La sentencia definitiva resuelve el fondo: quién tiene razón.",
    ),
    # Glosario para el abogado, ficha 13, certeza media.
    Termino(
        "interlocutoria",
        "El juzgado decide de tres maneras. Un decreto de trámite hace avanzar el expediente, por ejemplo fija una fecha o pide un papel. Una sentencia interlocutoria resuelve una cuestión que surgió en el medio del juicio, y algunas lo terminan. La sentencia definitiva resuelve el fondo: quién tiene razón.",
    ),
    # Glosario para el abogado, ficha 13, certeza media.
    Termino(
        "decreto de trámite",
        "El juzgado decide de tres maneras. Un decreto de trámite hace avanzar el expediente, por ejemplo fija una fecha o pide un papel. Una sentencia interlocutoria resuelve una cuestión que surgió en el medio del juicio, y algunas lo terminan. La sentencia definitiva resuelve el fondo: quién tiene razón.",
    ),
    # Glosario para el abogado, ficha 14, certeza alta.
    # «poder» es sustantivo solo con un artículo o un posesivo antes («el poder», «su poder») o con «notarial»,
    # «general» o «especial» después. «Para poder notificar» (el verbo) no recibe la definición del documento.
    Termino(
        "poder",
        "Un poder es un documento por el que una persona autoriza a otra, llamada apoderado, a actuar en su nombre. Para un juicio se otorga ante escribano, y el apoderado tiene que ser abogado, escribano o procurador habilitado. El abogado también puede representar sin poder notarial, si lo acuerdan por escrito o en el juzgado.",
        patron=r"(?:(?<=\bel )|(?<=\bun )|(?<=\bdel )|(?<=\bal )|(?<=\bsu )|(?<=\beste )|(?<=\bese )|(?<=\bdicho ))poder|poder(?=\s+(?:notarial|general|especial)\b)",
    ),
    # Glosario para el abogado, ficha 14, certeza alta.
    Termino(
        "apoderado",
        "Un poder es un documento por el que una persona autoriza a otra, llamada apoderado, a actuar en su nombre. Para un juicio se otorga ante escribano, y el apoderado tiene que ser abogado, escribano o procurador habilitado. El abogado también puede representar sin poder notarial, si lo acuerdan por escrito o en el juzgado.",
    ),
    # Glosario para el abogado, ficha 15, certeza alta.
    Termino(
        "pensión alimenticia",
        "En los juicios, «alimentos» no es solo comida: es todo lo que cubre las necesidades de una persona. La pensión alimenticia es la cuota que se paga por eso, en forma periódica. Los alimentos provisionales son los que el juez fija al empezar el juicio, mientras se decide.",
    ),
    # Glosario para el abogado, ficha 15, certeza alta.
    Termino(
        "alimentos provisionales",
        "En los juicios, «alimentos» no es solo comida: es todo lo que cubre las necesidades de una persona. La pensión alimenticia es la cuota que se paga por eso, en forma periódica. Los alimentos provisionales son los que el juez fija al empezar el juicio, mientras se decide.",
    ),
    # «domicilio electrónico» no se resalta; la ficha 16 sigue en «domicilio constituido».
    # Glosario para el abogado, ficha 16, certeza mixta.
    Termino(
        "domicilio constituido",
        "El domicilio constituido es la dirección o casilla electrónica donde quien está en un juicio quiere recibir las comunicaciones. No es lo mismo que el domicilio real, que es donde vive. Si no lo indica, queda en el propio juzgado y las resoluciones se consideran notificadas a los tres días hábiles, aunque no se entere.",
    ),
    # Glosario para el abogado, ficha 17, certeza alta.
    Termino(
        "alguacil",
        "El alguacil es un funcionario del juzgado que hace lo que el juez le encarga, como embargar bienes muebles. Si hace falta, pide ayuda a la policía. A pedido de una parte, puede hacer intimaciones de pago sin orden del juez.",
    ),
    # Glosario para el abogado, ficha 18, certeza alta.
    Termino(
        "DPS",
        "El DPS es el Departamento de Pericias Sociales del Instituto Técnico Forense (ITF), del Poder Judicial. Sus licenciados en trabajo social hacen las pericias sociales que pide el juez, como un informe social. Hasta 2024 se llamaba Departamento de Asistencia Social.",
    ),
    # Glosario para el abogado, ficha 19, certeza media.
    Termino(
        "cedulón",
        "Un cedulón es el documento con que se notifica a una parte en su domicilio cuando no la encuentran. Se le entrega a alguien de la casa. Si no hay nadie, o no lo quieren recibir, se deja en un lugar visible.",
    ),
    # Glosario para el abogado, ficha 20, certeza media.
    Termino(
        "en confianza",
        "«En confianza» quiere decir que el expediente en papel se prestó y está fuera del juzgado. La ley permite retirarlo para estudiarlo, hasta tres días hábiles. También para escribir la apelación o su respuesta, en el plazo de ese escrito.",
    ),
    # Glosario para el abogado, ficha 21, certeza alta.
    Termino(
        "exhorto",
        "Un exhorto es un pedido de un juzgado a otro juzgado o autoridad. Se usa para hacer un trámite fuera del lugar del juzgado, como notificar, citar a un testigo o pedir una prueba. Si va a otro país, también se llama «carta rogatoria».",
    ),
    # Glosario para el abogado, ficha 22, certeza mixta.
    Termino(
        "rebeldía",
        "En un juicio civil, se declara rebelde a la parte citada en su domicilio que no se presentó a tiempo. Si es el demandado, se dan por ciertos los hechos de la demanda que la prueba no contradiga, salvo para ciertos derechos protegidos. En penal, al imputado que no va ni se justifica se lo manda detener, y el proceso queda en suspenso para él.",
    ),
    # Glosario para el abogado, ficha 23, certeza mixta.
    Termino(
        "audiencia preliminar",
        "En un juicio civil común, la audiencia preliminar es la primera con el juez, que intenta un acuerdo y fija qué se discute y probará. Las partes van en persona, salvo motivo fundado, y faltar sin justificar tiene consecuencias. Si queda prueba, hay una audiencia complementaria; en un expediente penal esta explicación no vale.",
    ),
    # Glosario para el abogado, ficha 23, certeza mixta.
    Termino(
        "audiencia complementaria",
        "En un juicio civil común, la audiencia preliminar es la primera con el juez, que intenta un acuerdo y fija qué se discute y probará. Las partes van en persona, salvo motivo fundado, y faltar sin justificar tiene consecuencias. Si queda prueba, hay una audiencia complementaria; en un expediente penal esta explicación no vale.",
    ),
    # Glosario para el abogado, ficha 24, certeza mixta.
    Termino(
        "incidente",
        "En el juzgado, un incidente no es un hecho violento: es una discusión aparte sobre un tema que depende del principal, como un pedido de nulidad. Como regla, no frena el juicio principal. Fuera de audiencia va por escrito, y la otra parte tiene seis días para responder.",
    ),
    # Glosario para el abogado, ficha 25, certeza alta.
    Termino(
        "reposición",
        "Un recurso pide que se revise una decisión: en la reposición, al mismo juez, y en la apelación, a un tribunal superior. La reposición se pide en audiencia o por escrito en tres días. Para apelar hay quince días contra la sentencia definitiva y seis contra una interlocutoria.",
    ),
    # Glosario para el abogado, ficha 25, certeza alta.
    Termino(
        "apelación",
        "Un recurso pide que se revise una decisión: en la reposición, al mismo juez, y en la apelación, a un tribunal superior. La reposición se pide en audiencia o por escrito en tres días. Para apelar hay quince días contra la sentencia definitiva y seis contra una interlocutoria.",
        linea="se pide que un tribunal superior revise lo resuelto",
    ),
    # Glosario para el abogado, ficha 26, certeza alta.
    Termino(
        "formalización",
        "En la formalización, la Fiscalía le dice al juez, en una audiencia, que tiene elementos de un delito y de quién sería responsable. El juez decide si la admite y si aplica medidas cautelares. Formalizar no es condenar: la persona queda sujeta al proceso y la culpa se decide solo en la sentencia.",
    ),
    # Glosario para el abogado, ficha 27, certeza mixta.
    Termino(
        "prisión preventiva",
        "Las medidas cautelares penales son límites que el juez impone al imputado durante el proceso. La víctima puede pedir medidas de protección, por ejemplo que el imputado no se le acerque. La prisión preventiva es la más fuerte: la persona queda presa antes de la sentencia. No es una condena: la persona sigue siendo tratada como inocente.",
    ),
    # Glosario para el abogado, ficha 27, certeza mixta.
    Termino(
        "medidas cautelares penales",
        "Las medidas cautelares penales son límites que el juez impone al imputado durante el proceso. La víctima puede pedir medidas de protección, por ejemplo que el imputado no se le acerque. La prisión preventiva es la más fuerte: la persona queda presa antes de la sentencia. No es una condena: la persona sigue siendo tratada como inocente.",
    ),
    # Glosario para el abogado, ficha 28, certeza mixta.
    Termino(
        "proceso abreviado",
        "El abreviado es un acuerdo: el imputado acepta los hechos, la Fiscalía puede pedir hasta un tercio menos de pena y el juez lo controla. El simplificado es un juicio más corto, con acusación oral. En los dos puede haber condena.",
    ),
    # Glosario para el abogado, ficha 28, certeza mixta.
    Termino(
        "proceso simplificado",
        "El abreviado es un acuerdo: el imputado acepta los hechos, la Fiscalía puede pedir hasta un tercio menos de pena y el juez lo controla. El simplificado es un juicio más corto, con acusación oral. En los dos puede haber condena.",
    ),
    # Glosario para el abogado, ficha 29, certeza media.
    Termino(
        "auxiliatoria de pobreza",
        "La auxiliatoria de pobreza es un beneficio para personas de bajos recursos con un juicio. Se pide en el mismo juzgado del juicio. Con ella, por ejemplo, los edictos se publican solo en el Diario Oficial y en la web del Poder Judicial.",
    ),
    # Glosario para el abogado, ficha 30, certeza alta.
    Termino(
        "archivo",
        "En un juicio civil, «archívese» quiere decir que el expediente se guarda, y no siempre que terminó. En penal, se suele llamar «archivo» a que la Fiscalía no investigue o termine una investigación. La víctima o el denunciante puede pedirle al juez, en 30 días desde la notificación, que otro fiscal lo revise.",
    ),
    # Glosario para el abogado, ficha 30, certeza alta.
    Termino(
        "archívese",
        "En un juicio civil, «archívese» quiere decir que el expediente se guarda, y no siempre que terminó. En penal, se suele llamar «archivo» a que la Fiscalía no investigue o termine una investigación. La víctima o el denunciante puede pedirle al juez, en 30 días desde la notificación, que otro fiscal lo revise.",
    ),
    # Palabras frecuentes en edictos y sentencias, cada una con su fuente. Sin validar por un abogado. Cada una junta sus
    # variantes en una sola entrada, así la lista de la página no repite la misma definición.
    # Cuando el juzgado llama a alguien.
    # Fuente: Código General del Proceso, art. 123.
    Termino(
        "comparecer",
        "Comparecer es presentarse en el juicio, por escrito o en persona.",
        patron=_formas("comparecer", "comparezca", "comparezcan", "comparecencia"),
    ),
    # Fuente: Código General del Proceso, art. 123.
    Termino(
        "estar a derecho",
        "Estar a derecho es presentarse en el juicio y participar en él.",
    ),
    # Fuente: Código General del Proceso, art. 127.
    Termino(
        "cítese",
        "El juzgado llama a alguien para que se presente.",
        patron=_formas("cítese", "citándose", "se cita a"),
    ),
    # Fuente: Código General del Proceso, art. 127.
    Termino(
        "defensor de oficio",
        "Es el abogado que nombra el juzgado para representar a alguien que fue llamado por edictos y no se presentó.",
        patron=_formas("defensor de oficio", "Defensor de Oficio", "defensora de oficio", "Defensora de Oficio"),
    ),
    # Fuente: Código General del Proceso, art. 253 y 404.
    Termino(
        "dentro del término",
        "«Término» quiere decir plazo: el tiempo que hay para hacer algo en el juicio.",
        patron=_formas("dentro del término", "por el término", "en el término"),
    ),
    # Fuente: uso común, sin artículo que lo defina; la nombra el Código General del Proceso, art. 94.
    Termino(
        "feria judicial",
        "Es el período de vacaciones de los juzgados.",
    ),
    # Sucesiones.
    # Fuente: Código General del Proceso, art. 407 y 414; es la frase que ya usa expe.
    Termino(
        "sucesión",
        "Una sucesión es el juicio que reparte lo que dejó una persona que murió.",
        patron=_formas("sucesión", "apertura de la sucesión", despues=r"(?!\s+de\s+(?:hechos|actos|leyes|normas|empresas))"),
    ),
    # Fuente: Código Civil, art. 1037.
    Termino(
        "herederos",
        "Los herederos son quienes reciben lo que dejó una persona que murió, por ley o por testamento.",
        patron=_formas("herederos", "heredero", "heredera"),
    ),
    # Fuente: Código General del Proceso, art. 415.
    Termino(
        "causante",
        "En una sucesión, el causante es la persona que murió.",
        patron=_formas("causante", despues=r"(?!\s+del?\s)"),
    ),
    # Fuente: Código Civil, art. 1037.
    Termino(
        "intestada",
        "Una sucesión intestada es la de una persona que murió sin dejar testamento.",
        patron=_formas("intestada", "sucesión intestada"),
    ),
    # Fuente: Código General del Proceso, art. 379.
    Termino(
        "acreedores",
        "Los acreedores son las personas o empresas a las que se les debe algo, por ejemplo plata.",
        patron=_formas("acreedores", "acreedor", "acreedora"),
    ),
    # Quién es quién.
    # Fuente: Código General del Proceso, art. 117.
    Termino(
        "actor",
        "El actor o la actora es quien empezó el juicio.",
        patron=_formas("actor", "actora"),
    ),
    # Fuente: Código General del Proceso, art. 117.
    Termino(
        "demandado",
        "El demandado o la demandada es la persona contra la que se hace el juicio.",
        patron=_formas("demandado", "demandada", "codemandado"),
    ),
    # Fuente: Código Civil, art. 431 y 458.
    Termino(
        "curador",
        "El curador es la persona que el juez nombra para representar a alguien que no puede manejar solo sus asuntos.",
        patron=_formas("curador", "curadora", "curatela", "curaduría"),
    ),
    # Fuente: Código Civil, art. 432 y 433.
    Termino(
        "incapacidad",
        "En un juicio, declarar la incapacidad es resolver que una persona mayor de edad no puede manejar sola sus asuntos.",
        patron=_formas("declaración de incapacidad", "declarar la incapacidad", "juicio de incapacidad", "proceso de incapacidad"),
    ),
    # Fuente: uso común, sin artículo que lo defina.
    Termino(
        "Ministerio Público",
        "El Ministerio Público es la Fiscalía.",
    ),
    # Fuente: Código General del Proceso, art. 334 y 335.
    Termino(
        "tercería",
        "Una tercería es cuando alguien que no era parte entra al juicio a reclamar algo, por ejemplo que un bien embargado es suyo.",
        patron=_formas("tercería", "tercerista"),
    ),
    # Familia.
    # Fuente: Código Civil, art. 252.
    Termino(
        "patria potestad",
        "La patria potestad son los derechos y deberes de los padres sobre sus hijos menores de edad y los bienes de esos hijos.",
    ),
    # Fuente: Código de la Niñez y la Adolescencia, art. 34 y 35.
    Termino(
        "tenencia",
        "La tenencia define con quién vive un niño o adolescente cuando los padres están separados.",
        patron=_formas("tenencia", despues=r"(?!\s+(?:de\s+(?:armas?|estupefacientes|drogas?|sustancias?|municiones|explosivos)|no\s+para|ilegal|ilícita|irregular|responsable))"),
    ),
    # Fuente: Código de la Niñez y la Adolescencia, art. 38 y 39.
    Termino(
        "régimen de visitas",
        "Son los momentos en que un niño o adolescente está con el padre, la madre o los familiares con los que no vive.",
    ),
    # Bienes, deudas y remates.
    # Fuente: Código General del Proceso, art. 380.
    Termino(
        "embargo",
        "Un embargo es una orden del juez que afecta un bien para asegurar que se pague una deuda.",
        patron=_formas("embargo", "embargado", "embárguese", antes=r"(?<!sin )(?<!Sin )"),
    ),
    # Fuente: Código General del Proceso, art. 386.
    Termino(
        "remate",
        "Un remate judicial es la venta pública de un bien, por orden del juez, a quien ofrezca más.",
        patron=_formas("remate", "subasta"),
    ),
    # Fuente: Código General del Proceso, art. 385 y 387.
    Termino(
        "rematador",
        "El rematador es quien dirige el remate.",
        patron=_formas("rematador", "rematadora", "martillero"),
    ),
    # Fuente: Código General del Proceso, art. 386.
    Termino(
        "mejor postor",
        "El mejor postor es quien ofrece más plata en el remate.",
    ),
    # Fuente: Código General del Proceso, art. 387.
    Termino(
        "seña",
        "La seña es la parte del precio que paga en el momento quien gana el remate.",
    ),
    # Fuente: Código General del Proceso, art. 56; la definición es de uso común.
    Termino(
        "tasación",
        "Una tasación es el cálculo de cuánto vale un bien, hecho por alguien que sabe del tema.",
        patron=_formas("tasación", "tasador", "tasadora"),
    ),
    # Fuente: Código Civil, art. 2322.
    Termino(
        "hipoteca",
        "Una hipoteca es una garantía sobre un inmueble para asegurar una deuda. El inmueble sigue en manos de quien debe.",
        patron=_formas("hipoteca", "hipotecario"),
    ),
    # Fuente: Código Civil, art. 2292.
    Termino(
        "prenda",
        "Una prenda es una garantía sobre algo que no es un inmueble, para asegurar una deuda.",
        patron=_formas("prenda", "prendario", despues=r"(?!\s+de\s+vestir)"),
    ),
    # Fuente: Código Civil, art. 1188 y 1204.
    Termino(
        "prescripción adquisitiva",
        "Es hacerse dueño de un bien por haberlo tenido durante los años y con los requisitos que pide la ley.",
        patron=_formas("prescripción adquisitiva", "usucapión"),
    ),
    # Fuente: Código Civil, art. 1188.
    Termino(
        "prescripción",
        "Prescripción puede ser dos cosas: adquirir un derecho, o perderlo por no usarlo, cuando pasa el tiempo que marca la ley.",
        patron=_formas("prescripción", despues=r"(?!\s+médica)"),
    ),
    # Fuente: uso común, sin artículo que lo defina.
    Termino(
        "padrón",
        "El padrón es el número que identifica a un inmueble.",
        patron=_formas("padrón", "empadronado", despues=r"(?!\s+electoral)"),
    ),
    # Fuente: uso común, sin artículo que lo defina.
    Termino(
        "desalojo",
        "Un desalojo es el juicio para que alguien deje el inmueble que ocupa.",
    ),
    # Fuente: uso común, sin artículo que lo defina.
    Termino(
        "lanzamiento",
        "El lanzamiento es el momento en que se hace salir a quien ocupa un inmueble, por orden del juez.",
    ),
    # Papeles y decisiones del juzgado.
    # Fuente: uso común, sin artículo que lo defina.
    Termino(
        "líbrese",
        "El juzgado ordena que se prepare y se mande un documento, por ejemplo un oficio.",
        patron=_formas("líbrese", "líbrense"),
    ),
    # Fuente: Código General del Proceso, art. 105.
    Termino(
        "testimonio",
        "En un expediente, un testimonio es una copia oficial del expediente o de una parte.",
        patron=_formas("testimonio", antes=r"(?<!falso )", despues=r"(?!\s+de(?:l\s+testigo|\s+la\s+(?:testigo|víctima)))"),
    ),
    # Fuente: Código General del Proceso, art. 72.
    Termino(
        "desglose",
        "Desglosar es sacar del expediente un documento, con permiso del juzgado.",
        patron=_formas("desglose", "desglósese", "desglósase"),
    ),
    # Fuente: Código General del Proceso, art. 136.
    Termino(
        "reconvención",
        "La reconvención es el reclamo que hace el demandado, a su vez, contra quien empezó el juicio.",
    ),
    # Fuente: Código General del Proceso, art. 133.
    Termino(
        "excepciones",
        "Son defensas que plantea el demandado, por ejemplo que ese juzgado no es el que corresponde.",
        patron=_formas("excepciones", "excepciones previas", antes=r"(?<!sin )"),
    ),
    # Fuente: Código General del Proceso, art. 223 y 293.
    Termino(
        "conciliación",
        "La conciliación es un intento de llegar a un acuerdo.",
    ),
    # Fuente: Código General del Proceso, art. 197.
    Termino(
        "fallo",
        "El fallo es la parte de la sentencia que dice qué decidió el juez.",
    ),
    # Fuente: Código General del Proceso, art. 268.
    Termino(
        "segunda instancia",
        "Es cuando un tribunal superior revisa lo que decidió el primer juez.",
    ),
    # Fuente: Código General del Proceso, art. 268.
    Termino(
        "casación",
        "La casación es un recurso para que la Suprema Corte de Justicia revise una sentencia de segunda instancia.",
    ),
    # Fuente: Código General del Proceso, art. 215.
    Termino(
        "ejecutoriada",
        "Una decisión ejecutoriada, o que pasó en «cosa juzgada», es la que ya no se puede cambiar con recursos.",
        patron=_formas("ejecutoriada", "cosa juzgada"),
    ),
    # Fuente: Código General del Proceso, art. 56.
    Termino(
        "costas",
        "Las costas son los gastos del juicio, como tributos y honorarios de peritos.",
    ),
    # Fuente: Código General del Proceso, art. 56.
    Termino(
        "costos",
        "En un juicio, los costos son los honorarios de los abogados y procuradores.",
        patron=_formas("costos", despues=r"(?!\s+de\b)"),
    ),
]


def linea(frase):
    """La explicación «en una línea» de un término, o una falla si no la tiene: el prompt no inventa la suya."""
    for t in TERMINOS:
        if t.frase == frase and t.linea:
            return t.linea
    raise KeyError(f"el término {frase!r} no tiene explicación en una línea en glosario.TERMINOS")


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
    """(html, términos encontrados). Se escapa antes de insertar markup, y el resaltado es un ancla a la definición (en el teléfono
    no hay hover).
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


# «C/» de la carátula, subrayado como palabra, para explicarlo a quien lo pida. No va en TERMINOS: se marca solo en la carátula, no en el texto de una resolución. Solo «C/» o «c/»
# como palabra entera entre espacios; ninguna otra abreviatura de la carátula.
CONTRA = Termino("C/", "«C/» quiere decir «contra».")
_RE_CONTRA = re.compile(r"(?<!\S)[Cc]/(?!\S)")


def resaltar_caratula(caratula):
    """(html, terminos) de la carátula, con «C/» marcado igual que las palabras de una resolución.

    La carátula se marca al mostrarla, sobre el texto que se trae en vivo: no se guarda (R1). Se escapa antes de
    insertar el enlace, como en `resaltar`. Sin carátula, ("", []).
    """
    from html import escape

    from markupsafe import Markup

    escapado = escape(caratula or "")
    marcado, cuantos = _RE_CONTRA.subn(
        lambda m: f'<a class="termino" href="#{_ancla(CONTRA)}">{m.group(0)}</a>', escapado)
    return Markup(marcado), ([(_ancla(CONTRA), CONTRA)] if cuantos else [])


def resaltar_varios(textos):
    """`resaltar` sobre varios textos de una misma página: ([html], terminos), con cada término una sola vez."""
    htmls, terminos = [], {}
    for texto in textos:
        html, encontrados = resaltar(texto or "")
        htmls.append(html)
        terminos.update(encontrados)
    return htmls, list(terminos.items())

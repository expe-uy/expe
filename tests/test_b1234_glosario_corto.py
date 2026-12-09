"""B1234 (el responsable, 08/12/2026 18:40): las definiciones cortas del glosario, sin números de artículo.

Son las 23 que el responsable vio y aprobó, con la 7 reescrita y la 20 con la frase de la víctima. Van escritas acá
enteras: si una cambia en `web/glosario.py` sin que el responsable lo decida, esto se pone rojo."""
import re

import pytest

from web import glosario

# (las formas que comparten el texto, el texto)
CORTAS = [
    (("medidas cautelares",),
     "Las medidas cautelares son decisiones del juez para proteger un derecho mientras dura el juicio, como un embargo preventivo. Se pueden pedir antes del juicio o durante él. Algunas se terminan solas si no se presenta la demanda a tiempo."),
    (("edictos",),
     "Un edicto es un aviso del juzgado que se publica, por ejemplo para notificar a alguien cuando no se sabe dónde vive. También avisa a quienes pueden tener interés en un asunto, como una sucesión. Cuando notifica, la ley da por hecha la notificación el día de la última publicación, aunque la persona no lo haya leído."),
    (("defensor", "defensoría"),
     "Un defensor es el abogado que asiste a una parte en un juicio; los defensores públicos trabajan en la Defensoría Pública. En un juicio penal, si la persona imputada no elige abogado, actúa el defensor público de turno. Si no se sabe dónde está la persona demandada, el juez le nombra un defensor de oficio para que el juicio siga."),
    (("pericia", "perito"),
     "Una pericia es un estudio que hace una persona experta, llamada perito, cuando el juez necesita conocimientos técnicos, científicos o artísticos. El perito entrega un informe, llamado dictamen. El juez lo valora junto con las demás pruebas."),
    (("Oficina Actuaria", "actuario", "actuaria"),
     "La Oficina Actuaria es la oficina administrativa del juzgado, donde se tramitan y se guardan los expedientes. La dirige el actuario o la actuaria, que es una persona abogada o escribana. En los decretos, «la Actuaria» puede nombrar a la oficina o a la funcionaria."),
    (("patrocinio", "letrado patrocinante"),
     "El letrado patrocinante es el abogado que asiste a una parte en el juicio y firma sus escritos. En la mayoría de los juicios, la ley exige que cada parte actúe con abogado. «Patrocinio» también se usa para la Defensoría Pública o un consultorio jurídico."),
    (("sentencia definitiva", "interlocutoria", "decreto de trámite"),
     "El juzgado decide de tres maneras. Un decreto de trámite hace avanzar el expediente, por ejemplo fija una fecha o pide un papel. Una sentencia interlocutoria resuelve una cuestión que surgió en el medio del juicio, y algunas lo terminan. La sentencia definitiva resuelve el fondo: quién tiene razón."),
    (("poder", "apoderado"),
     "Un poder es un documento por el que una persona autoriza a otra, llamada apoderado, a actuar en su nombre. Para un juicio se otorga ante escribano, y el apoderado tiene que ser abogado, escribano o procurador habilitado. El abogado también puede representar sin poder notarial, si lo acuerdan por escrito o en el juzgado."),
    (("pensión alimenticia", "alimentos provisionales"),
     "En los juicios, «alimentos» no es solo comida: es todo lo que cubre las necesidades de una persona. La pensión alimenticia es la cuota que se paga por eso, en forma periódica. Los alimentos provisionales son los que el juez fija al empezar el juicio, mientras se decide."),
    (("domicilio constituido",),
     "El domicilio constituido es la dirección o casilla electrónica donde quien está en un juicio quiere recibir las comunicaciones. No es lo mismo que el domicilio real, que es donde vive. Si no lo indica, queda en el propio juzgado y las resoluciones se consideran notificadas a los tres días hábiles, aunque no se entere."),
    (("alguacil",),
     "El alguacil es un funcionario del juzgado que hace lo que el juez le encarga, como embargar bienes muebles. Si hace falta, pide ayuda a la policía. A pedido de una parte, puede hacer intimaciones de pago sin orden del juez."),
    (("cedulón",),
     "Un cedulón es el documento con que se notifica a una parte en su domicilio cuando no la encuentran. Se le entrega a alguien de la casa. Si no hay nadie, o no lo quieren recibir, se deja en un lugar visible."),
    (("en confianza",),
     "«En confianza» quiere decir que el expediente en papel se prestó y está fuera del juzgado. La ley permite retirarlo para estudiarlo, hasta tres días hábiles. También para escribir la apelación o su respuesta, en el plazo de ese escrito."),
    (("exhorto",),
     "Un exhorto es un pedido de un juzgado a otro juzgado o autoridad. Se usa para hacer un trámite fuera del lugar del juzgado, como notificar, citar a un testigo o pedir una prueba. Si va a otro país, también se llama «carta rogatoria»."),
    (("rebeldía",),
     "En un juicio civil, se declara rebelde a la parte citada en su domicilio que no se presentó a tiempo. Si es el demandado, se dan por ciertos los hechos de la demanda que la prueba no contradiga, salvo para ciertos derechos protegidos. En penal, al imputado que no va ni se justifica se lo manda detener, y el proceso queda en suspenso para él."),
    (("audiencia preliminar", "audiencia complementaria"),
     "En un juicio civil común, la audiencia preliminar es la primera con el juez, que intenta un acuerdo y fija qué se discute y probará. Las partes van en persona, salvo motivo fundado, y faltar sin justificar tiene consecuencias. Si queda prueba, hay una audiencia complementaria; en un expediente penal esta explicación no vale."),
    (("incidente",),
     "En el juzgado, un incidente no es un hecho violento: es una discusión aparte sobre un tema que depende del principal, como un pedido de nulidad. Como regla, no frena el juicio principal. Fuera de audiencia va por escrito, y la otra parte tiene seis días para responder."),
    (("reposición", "apelación"),
     "Un recurso pide que se revise una decisión: en la reposición, al mismo juez, y en la apelación, a un tribunal superior. La reposición se pide en audiencia o por escrito en tres días. Para apelar hay quince días contra la sentencia definitiva y seis contra una interlocutoria."),
    (("formalización",),
     "En la formalización, la Fiscalía le dice al juez, en una audiencia, que tiene elementos de un delito y de quién sería responsable. El juez decide si la admite y si aplica medidas cautelares. Formalizar no es condenar: la persona queda sujeta al proceso y la culpa se decide solo en la sentencia."),
    (("prisión preventiva", "medidas cautelares penales"),
     "Las medidas cautelares penales son límites que el juez impone al imputado durante el proceso. La víctima puede pedir medidas de protección, por ejemplo que el imputado no se le acerque. La prisión preventiva es la más fuerte: la persona queda presa antes de la sentencia. No es una condena: la persona sigue siendo tratada como inocente."),
    (("proceso abreviado", "proceso simplificado"),
     "El abreviado es un acuerdo: el imputado acepta los hechos, la Fiscalía puede pedir hasta un tercio menos de pena y el juez lo controla. El simplificado es un juicio más corto, con acusación oral. En los dos puede haber condena."),
    (("auxiliatoria de pobreza",),
     "La auxiliatoria de pobreza es un beneficio para personas de bajos recursos con un juicio. Se pide en el mismo juzgado del juicio. Con ella, por ejemplo, los edictos se publican solo en el Diario Oficial y en la web del Poder Judicial."),
    (("archivo", "archívese"),
     "En un juicio civil, «archívese» quiere decir que el expediente se guarda, y no siempre que terminó. En penal, se suele llamar «archivo» a que la Fiscalía no investigue o termine una investigación. La víctima o el denunciante puede pedirle al juez, en 30 días desde la notificación, que otro fiscal lo revise."),
]
POR_FRASE = {frase: texto for formas, texto in CORTAS for frase in formas}


@pytest.mark.parametrize("frase", sorted(POR_FRASE))
def test_la_definicion_es_la_aprobada(frase):
    assert [t.definicion for t in glosario.TERMINOS if t.frase == frase] == [POR_FRASE[frase]]


def test_ninguna_definicion_del_glosario_cita_un_articulo():
    for t in glosario.TERMINOS:
        assert not re.search(r"\bart(s?\.|ículos?\b)|\bCGP\b|\bCPP\b|\bCNA\b|\bLey \d", t.definicion), t.frase

"""B970 (el responsable 29/11/2026 08:09): lo que vio el chat en las 37 reales de B968. Los textos reales no salen de
`local/b968/` (R2, R6): estos casos están reescritos e inventados enteros, con la forma de los que fallaron.

(1) la 3 (pensión provisoria con traslado de la demanda) y la 13 (emplazamiento por edictos al progenitor) se
descartaron por «nombre que el texto no dice»; (2) la 8, de una o dos líneas, por «más largo que el original»;
(3) el resumen decía «no queda claro» con siglas que sabe; (4) sin resumen, la página dice «Por el momento, no
podemos explicar el texto»."""
import pytest

import dias
import llano_ia
import textos
from tests.test_b959_llano_ia import CORTA, Modelo, _plano, con_modelo  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, montar  # noqa: F401  (fixture)

# --- (1) los nombres que no son de nadie ------------------------------------------------------------------

PENSION = ("Atento a lo dispuesto por el art. 46 del CNA, fíjase una pensión alimenticia provisoria a cargo del "
           "demandado. De la demanda, traslado por el término legal. Ofíciese al INAU a sus efectos.")
EDICTOS = ("Emplácese al progenitor por edictos a publicarse en el Diario Oficial y en otro diario, para que "
           "comparezca a estar a derecho, bajo apercibimiento de designársele Defensor de Oficio. Pase al ITF.")


@pytest.mark.parametrize("original, resumen", [
    (PENSION, "El juzgado fija, mientras dura el juicio, una pensión de alimentos que tiene que pagar la parte "
              "demandada, como dice el Código de la Niñez y la Adolescencia. Le manda la demanda a la otra parte para "
              "que conteste y le escribe al Instituto del Niño y Adolescente del Uruguay."),
    (EDICTOS, "El juzgado llama al progenitor a presentarse en el juicio con avisos en el Diario Oficial y en otro "
              "diario. Si no se presenta, le nombra un Defensor de Oficio. Además, manda el expediente al Instituto "
              "Técnico Forense."),
    (EDICTOS, "El juzgado llama al Progenitor a presentarse con edictos; si no viene, lo representa una Defensora "
              "de Oficio."),
    # El nombre entero del juzgado, que el texto da corto.
    ("Remítase al Juzgado Letrado de Familia de 3er. Turno.",
     "El juzgado manda el expediente al Juzgado Letrado de Primera Instancia de Familia de 3er. Turno."),
    ("Cítese a la señora Agüero a la audiencia.", "El juzgado cita a la señora Agüero a la audiencia."),
    # La misma palabra en el otro género.
    ("Agréguese el informe de la Actuaria Adjunta.", "El juzgado agrega el informe del Actuario Adjunto."),
])
def test_los_que_se_descartaban_por_nombre_pasan(original, resumen):
    assert llano_ia.verificar(resumen, original) == ""


@pytest.mark.parametrize("original, resumen", [
    # Sin la sigla en el texto, su desarrollo sí es algo que el texto no dice.
    ("Ofíciese a sus efectos.", "El juzgado le escribe al Instituto del Niño y Adolescente del Uruguay."),
    # Un nombre inventado al lado de un cargo, y uno parecido a uno del texto que no es variante.
    (EDICTOS, "El juzgado llama a Gómez a presentarse; si no viene, lo representa un Defensor de Oficio."),
    ("Cítese a la señora Agüero a la audiencia.", "El juzgado cita a la señora Aguirre a la audiencia."),
])
def test_un_nombre_que_el_texto_no_dice_sigue_descartandose(original, resumen):
    assert llano_ia.verificar(resumen, original) == "nombre que el texto no dice"


# --- (2) el largo de una resolución de una o dos líneas ---------------------------------------------------

UNA_LINEA = "Téngase presente el domicilio constituido y notifíquese personalmente a la parte actora."
LARGO = ("El juzgado toma nota del domicilio que la parte informó para recibir las notificaciones del juicio. "
         "Además ordena que a la parte que inició el juicio se le haga saber esta resolución en persona, y no por "
         "otro medio. Ese domicilio queda anotado en el expediente y es el que se va a usar de ahora en adelante "
         "para todo lo que haya que avisarle a esa parte mientras siga el juicio.")


def test_un_resumen_de_cuatro_oraciones_de_una_linea_no_se_descarta_por_largo():
    n = len(llano_ia._palabras(LARGO))
    assert 60 < n <= llano_ia.PISO_PALABRAS, f"precondición: el caso de la 8 pasa el piso viejo ({n} palabras)"
    assert n > 2 * len(llano_ia._palabras(UNA_LINEA)), "precondición: más del doble que el original"
    assert llano_ia.verificar(LARGO, UNA_LINEA) == ""


def test_lo_desproporcionado_sigue_descartandose():
    resumen = "El juzgado toma nota del domicilio. " * 20
    assert len(llano_ia._palabras(resumen)) > llano_ia.PISO_PALABRAS
    assert llano_ia.verificar(resumen, UNA_LINEA) == "mas largo que el original"


# --- (3) el prompt b959-4 ---------------------------------------------------------------------------------

def test_el_prompt_b959_4_explica_las_siglas_y_no_dice_no_queda_clara_por_una_palabra():
    assert llano_ia.VERSION_PROMPT.startswith(("b959-4", "b959-5", "b959-6", "b959-7", "b959-8", "b959-9", "b959-10", "b959-11", "b959-13"))  # B978: b959-5 a b959-7 conservan lo de b959-4
    p = llano_ia.PROMPT
    for sigla, significado in llano_ia.SIGLAS:
        assert f"{sigla} es {significado}" in p
    assert "ITF es el Instituto Técnico Forense" in p
    # Los giros de B957 con la explicación aprobada, leída del mismo lugar que la página (14.4).
    for sigla in llano_ia.SIGLAS_DE_GIROS:
        explicacion = dias.explicacion_oficina(sigla)
        assert explicacion and dias.en_minuscula(explicacion).rstrip(".") in p, sigla
    assert "Nunca lo digas por una palabra suelta o una sigla que podés explicar" in p
    assert "«notifíquese personalmente»" in p and "en persona" in p  # b959-8: la explicación sale de PERSONAL_SIN_GLOSARIO
    # Lo de b959-3 sigue.
    assert llano_ia.NO_QUEDA_CLARA in p and "no lo adivines" in p and "tercera persona" in p


def test_el_pedido_lleva_el_prompt_b959_4():
    m = Modelo()
    llano_ia.explicar(CORTA, m)
    assert m.pedidos == [llano_ia.PROMPT + CORTA] and "INAU es" in m.pedidos[0]


# --- (4) sin resumen, la frase del responsable --------------------------------------------------------------------

def test_el_texto_sin_resumen_es_el_del_responsable():
    assert textos.LLANO_IA_SIN_RESUMEN == ("No pudimos explicar esta resolución sin riesgo de equivocarnos. "
                                           "Leé el texto o consultá con tu abogado.")
    assert not hasattr(textos, "LLANO_IA_NO_DISPONIBLE") and not hasattr(textos, "LLANO_IA_NO_SE_ENTIENDE")


@pytest.mark.parametrize("modelo, texto", [
    (Modelo(llano_ia.NO_SE_ENTIENDE), CORTA),                       # no se entiende
    (Modelo("El juzgado le da 10 días a la otra parte."), CORTA),    # descartado
    (Modelo(lanza=TimeoutError()), CORTA),                         # falló
    (Modelo(), "Agréguese. Cúmplase."),                             # sin pedido
])
def test_sin_resumen_por_cualquier_motivo_la_pagina_dice_la_frase(montar, con_modelo, modelo, texto):
    con_modelo(modelo)
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=texto)
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    assert textos.LLANO_IA_TITULO in html
    assert f"<p>{textos.LLANO_IA_SIN_RESUMEN}</p>" in html
    assert "10 días" not in html and llano_ia.NO_SE_ENTIENDE not in html

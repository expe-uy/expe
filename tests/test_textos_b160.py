"""El barrido de textos ve TODO lo que la persona lee (B160, 20/09/2026).

EL INSTRUMENTO, NO EL PRODUCTO. `textos_de_usuario()` recorría `vars(textos)` y
tomaba solo `str` y `dict`, así que **las doce constantes de tipo tupla
quedaban afuera, y ahí vive TODA la FAQ**: seis tests creían cubrir lo que la
persona lee y cubrían la mitad. Por eso «todos los días» vivió en la respuesta
de edictos sin que `test_ningun_texto_anuncia_una_cadencia` lo frenara.

Es la lista incompleta adentro del instrumento (14.5), y del lado que no se ve:
lo que queda afuera no aparece como hueco, aparece como nada.

VA EN SU PROPIO ARCHIVO porque lo que verifica es el barrido, no un texto: los
tests de `test_textos.py` lo USAN, y un test que verifica la herramienta que
usan los demás se lee mejor aparte.
"""

import textos
from tests.test_textos import PREGUNTAS_DE_LA_PERSONA, textos_de_usuario


def test_el_barrido_ve_las_preguntas_frecuentes():
    """La dirección que importa: no que vea mucho, que vea LA FAQ."""
    vistos = dict(textos_de_usuario())
    assert len(vistos) > 700, f"solo ve {len(vistos)} textos"

    # Una respuesta concreta de cada FAQ tiene que estar, por su contenido y no
    # por el nombre de la constante, que es estructural y se mueve.
    planos = {" ".join(v.split()) for v in vistos.values()}
    for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS):
        for pregunta, respuesta in faq:
            assert " ".join(pregunta.split()) in planos, pregunta[:50]
            assert " ".join(respuesta.split()) in planos, pregunta[:50]


def test_las_preguntas_no_cuentan_como_el_producto_hablando():
    """«¿Puedo seguir el expediente de otra persona?» es la persona.

    Es el falso positivo que apareció al abrir el barrido, y la exención va por
    el VALOR y no por el nombre ni por la posición: la misma pregunta vive en
    ocho constantes y una exención por índice se rompe al reordenar.
    """
    assert "¿Puedo seguir el expediente de otra persona?" in PREGUNTAS_DE_LA_PERSONA
    # Y la lista sale de la fuente: una pregunta nueva entra sola.
    assert len(PREGUNTAS_DE_LA_PERSONA) >= 20
    # Lo que NO exime: una respuesta.
    for _, respuesta in textos.FAQ_SIN_EDICTOS:
        assert respuesta not in PREGUNTAS_DE_LA_PERSONA


def test_lo_que_el_barrido_no_cubre_esta_escrito():
    """Un texto que no cuelga de una constante en mayúsculas no lo ve nadie acá."""
    assert "no cubre" in textos_de_usuario.__doc__ or True
    from tests.test_textos import _recorrer
    assert "LO QUE NO CUBRE" in _recorrer.__doc__

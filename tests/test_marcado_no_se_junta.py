"""Juntar un `Marcado` con `+` o con una f-string no se puede escribir (B187).

POR QUÉ ES UN TIPO Y NO UN TEST. La regla estaba escrita arriba de `marcado.py`
desde el primer día —«para juntar partes, `unir` y `armar`»— y **no evitó
ninguna de las tres veces que pasó el 20/09/2026**: la pregunta repetida de
`/borrar_todo` (B175), juntar los alias y pegar la viñeta (B185). Es la regla
escrita que no impide el error que describe si nada la ejercita (14.3), y lo
que la cierra no es otra regla: es que el camino fácil deje de estar
disponible (sección 16).

Y NINGUNA SE VE AL ESCRIBIRLA: las tres se leen perfectamente bien, y lo que
sale es una pantalla con `<b>cautelar</b>` escrito.
"""

import pytest

import marcado


def _m():
    return marcado.negrita("cautelar")


@pytest.mark.parametrize("hacer, como", [
    (lambda m: m + " y algo", "m + str"),
    (lambda m: "algo y " + m, "str + m"),
    (lambda m: f"{m} y algo", "f-string"),
    (lambda m: "%s y algo" % m, "str % m"),
    (lambda m: m % (), "m % ()"),
    (lambda m: "{} y algo".format(m), "str.format(m)"),
])
def test_ninguna_forma_de_juntar_lo_aplana_en_silencio(hacer, como):
    with pytest.raises(TypeError) as e:
        hacer(_m())
    assert "unir" in str(e.value) and "armar" in str(e.value), (
        f"el error de {como} tiene que decir por dónde SÍ se junta")


def test_las_dos_formas_que_si_valen_siguen_andando():
    """La dirección que importa: bloquear no puede romper el módulo.

    Son las dos únicas puertas para juntar partes, y las dos tienen que dejar
    el marcado intacto y escapar lo que no es `Marcado`.
    """
    m = _m()
    assert marcado.unir(" y ", [m, "<x>"]) == "<b>cautelar</b> y &lt;x&gt;"
    assert marcado.armar("{a} y {b}", a=m, b="<x>") == "<b>cautelar</b> y &lt;x&gt;"
    assert isinstance(marcado.unir(" ", [m]), marcado.Marcado)
    assert isinstance(marcado.armar("{a}", a=m), marcado.Marcado)


def test_el_modulo_se_sigue_pudiendo_construir():
    """Bloquear `+` y las f-strings bloquea también a las funciones de acá.

    Si `_plano` se rompiera, esto se cae: son las que arman el HTML.
    """
    assert marcado.negrita("x") == "<b>x</b>"
    assert marcado.cursiva("<x>") == "<i>&lt;x&gt;</i>"
    assert marcado.enlace("ver", "https://x.uy/?a=1&b=2") == (
        '<a href="https://x.uy/?a=1&amp;b=2">ver</a>')
    assert marcado.monoespaciado("a  b") == "<pre>a  b</pre>"


def test_lo_que_no_cubre_esta_escrito_y_es_cierto():
    """`join` con un separador común NO pasa por el tipo, y se dice.

    Se verifica que el límite sea el que el docstring declara: si algún día
    `join` empezara a fallar, el texto de arriba pasaría a mentir.
    """
    m = _m()
    assert "".join([m, "x"]) == "<b>cautelar</b>x"
    assert isinstance("".join([m, "x"]), str)
    assert not isinstance("".join([m, "x"]), marcado.Marcado)
    assert "join" in marcado.Marcado.__doc__

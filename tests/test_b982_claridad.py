"""B982 (el responsable 29/11/2026 10:53), punto (1): la claridad del resumen con IA es una red con un solo reintento.

B979 midió que el problema es el largo de las oraciones (18 de 34 resúmenes con una de más de 30 palabras). `verificar`
sigue siendo la veracidad; `claridad` mira el largo; `explicar` pide una vez más si la claridad falla, y la veracidad
corre al final sobre lo que se va a mostrar. Los textos son inventados enteros (R5)."""
import claridad as cl
import llano_ia
from tests import test_claridad as tc
from tests.test_b959_llano_ia import CORTA, RESUMEN

LARGO = ("El juzgado toma nota de lo que se le informó y deja que las partes lo vean en persona y además sacó las "
         "hojas 103 y 104 que estaban en este expediente por error y las pasó al expediente que corresponde.")
INVENTA = "El juzgado le da 10 días a la otra parte."
LARGO_E_INVENTA = ("El juzgado toma nota de lo que se le informó y deja que las partes lo vean en persona y además le da "
                   "a la otra parte un plazo de 10 días para que diga lo que le parezca sobre todo lo que se presentó.")


class Modelo:
    """El doble: contesta en orden lo de la lista, o lanza si el elemento es una excepción, y anota cada pedido."""

    def __init__(self, *respuestas):
        self.respuestas, self.pedidos = list(respuestas), []

    def pedir(self, prompt):
        self.pedidos.append(prompt)
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r, 300, 80, "end_turn"


def test_los_casos_son_lo_que_dicen():
    # Que cada caso caiga del lado que el test supone (14.3: un caso que se lee igual dado vuelta no prueba nada).
    assert len(LARGO.split()) > cl.MAX_PALABRAS and len(LARGO_E_INVENTA.split()) > cl.MAX_PALABRAS
    assert llano_ia.verificar(LARGO, CORTA) == "" and llano_ia.verificar(RESUMEN, CORTA) == ""
    assert llano_ia.verificar(INVENTA, CORTA) and llano_ia.verificar(LARGO_E_INVENTA, CORTA)
    assert not cl.oraciones_largas(RESUMEN) and not cl.oraciones_largas(INVENTA)


def test_la_claridad_marca_la_oracion_larga():
    assert llano_ia.claridad(LARGO) == "oracion larga"
    assert llano_ia.claridad(RESUMEN) == ""
    # Sin punto final también es una oración.
    assert llano_ia.claridad(LARGO.rstrip(".")) == "oracion larga"


def test_una_sola_definicion_de_oracion_larga():
    # La auditoría de textos, la medición de B979 y la red de producción usan la misma (14.4).
    assert tc.MAX_PALABRAS is cl.MAX_PALABRAS and tc.oraciones is cl.oraciones and tc.bloques is cl.bloques
    assert str(cl.MAX_PALABRAS) in llano_ia.aviso_de_reintento("oracion larga")


def test_clara_de_entrada_no_se_pide_dos_veces():
    m = Modelo(RESUMEN)
    r = llano_ia.explicar(CORTA, m)
    assert (r.estado, r.texto, len(m.pedidos)) == (llano_ia.OK, RESUMEN, 1)


def test_larga_se_pide_otra_vez_diciendo_que_fallo():
    m = Modelo(LARGO, RESUMEN)
    r = llano_ia.explicar(CORTA, m)
    assert (r.estado, r.texto) == (llano_ia.OK, RESUMEN)
    assert len(m.pedidos) == 2 and m.pedidos[0] == llano_ia.PROMPT + CORTA
    assert m.pedidos[1] == llano_ia.PROMPT + CORTA + "\n\n" + llano_ia.aviso_de_reintento("oracion larga")
    # El reintento no le repite la primera versión.
    assert LARGO not in m.pedidos[1]
    # Los tokens de los dos pedidos se cuentan.
    assert (r.entrada, r.salida) == (600, 160)


def test_un_solo_reintento_y_si_tampoco_pasa_queda_la_primera():
    m = Modelo(LARGO, LARGO + " Otra más.", RESUMEN)
    r = llano_ia.explicar(CORTA, m)
    assert (r.estado, r.texto, len(m.pedidos)) == (llano_ia.OK, LARGO, 2)


def test_claridad_antes_que_veracidad():
    # La primera es larga y no es veraz: si la veracidad corriera primero se descartaba sin reintento.
    m = Modelo(LARGO_E_INVENTA, RESUMEN)
    r = llano_ia.explicar(CORTA, m)
    assert (r.estado, r.texto, len(m.pedidos)) == (llano_ia.OK, RESUMEN, 2)


def test_la_veracidad_corre_sobre_lo_que_se_muestra():
    # El reintento es claro pero inventa: no se muestra; queda la primera, que es veraz.
    r = llano_ia.explicar(CORTA, Modelo(LARGO, INVENTA))
    assert (r.estado, r.texto) == (llano_ia.OK, LARGO)
    # Y si la primera tampoco es veraz, no se muestra nada.
    r = llano_ia.explicar(CORTA, Modelo(LARGO_E_INVENTA, INVENTA))
    assert r.estado == llano_ia.DESCARTADO and r.texto == ""
    r = llano_ia.explicar(CORTA, Modelo(LARGO_E_INVENTA, LARGO))
    assert r.estado == llano_ia.DESCARTADO and r.texto == ""


def test_si_el_reintento_falla_queda_la_primera():
    r = llano_ia.explicar(CORTA, Modelo(LARGO, TimeoutError("x")))
    assert (r.estado, r.texto) == (llano_ia.OK, LARGO)
    r = llano_ia.explicar(CORTA, Modelo(LARGO, llano_ia.NO_SE_ENTIENDE))
    assert (r.estado, r.texto) == (llano_ia.OK, LARGO)


def test_el_reintento_no_loguea_texto(caplog):
    caplog.set_level("INFO", logger="llano_ia")
    llano_ia.explicar(CORTA, Modelo(LARGO, RESUMEN))
    todo = " ".join(r.getMessage() for r in caplog.records)
    assert "reintento por claridad" in todo
    for pedazo in ("hojas 103", "toma nota", "Téngase", "noviembre"):
        assert pedazo not in todo

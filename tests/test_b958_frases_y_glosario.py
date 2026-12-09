"""B958 (chat de decisiones, 28/11/2026 17:30, por capturas del responsable en producción): la caja de frases y el glosario.

1. Una frase de la caja (B927) aparece solo si la fórmula está en la resolución: «téngase presente lo informado» no
   muestra la de «lo manifestado», y el título de la caja es lo que dice la resolución.
2. «vista» sin «Por lo general el plazo es de tres días», que no tenía fuente.
3. Una sola definición de «téngase presente» en la página.
4. Un término del glosario dentro de la resolución se ve como palabra o enlace, nunca como «[vista](https://…)».

Con la resolución del banco 9009/2099 (escenario `lo_informado_b958`), la de la captura con las fojas inventadas."""
import datetime
import re

import pytest

import escenarios_pj
import formulas_llano
import pj_inventado
import textos
from tests.test_b947_glosario_en_el_decreto import MARCADO, _resoluciones
from tests.test_web import DECRETOS, fila, montar, mov  # noqa: F401  (fixtures)
from web import glosario

DECRETO_BANCO = pj_inventado.llenar(escenarios_pj.ESCENARIOS["lo_informado_b958"]["decretos"]["9009/2099"],
                                    datetime.datetime(2099, 3, 3, 10, 0))
RUTAS = ["/v/tok/decreto/3031/2026", "/v/tok"]


def _pagina(montar, ruta, texto):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS, decreto_texto=texto)
    return cliente.get(ruta).get_data(as_text=True)


def test_el_decreto_del_banco_es_el_de_la_captura():
    """Si el escenario cambia, el resto no prueba lo que dice."""
    for pedazo in ("Téngase presente lo informado", "vista personal a las partes", "Desglósase las fs. 103"):
        assert pedazo in DECRETO_BANCO


# 1 -------------------------------------------------------------------------------------------------------------------

def test_lo_informado_no_muestra_la_frase_de_lo_manifestado():
    assert formulas_llano.encontrar(DECRETO_BANCO) == []
    assert formulas_llano.encontrar("Téngase presente lo informado.") == []
    assert formulas_llano.encontrar("Téngase presente lo expuesto.") == []
    assert formulas_llano.encontrar("Agréguese y estése a lo que se resolverá.") == []


@pytest.mark.parametrize("ruta", RUTAS)
def test_la_pagina_de_lo_informado_no_tiene_caja(montar, ruta):
    html = _pagina(montar, ruta, DECRETO_BANCO)
    assert _resoluciones(html), "la página no trae la resolución: el test no prueba nada"
    assert 'class="llano"' not in html and textos.FORMULAS_LLANO_ENCABEZADO not in html


def test_el_titulo_de_la_caja_es_lo_que_dice_la_resolucion():
    """Cada variante, sola en una resolución, sale con su propio texto de título y la frase de su fórmula."""
    for nombre, variantes in formulas_llano.VARIANTES.items():
        for v in variantes:
            assert formulas_llano.encontrar(f"Montevideo, 3 de marzo de 2099. {v}.") == \
                [(v, textos.FORMULAS_LLANO[nombre])], v


def test_con_otra_variante_el_titulo_no_es_el_nombre_de_la_formula():
    """El caso asimétrico: la variante no es el nombre, así que un título con el nombre pondría esto en rojo."""
    (titulo, frase), = formulas_llano.encontrar("Córrase traslado por el término legal.")
    assert titulo == "Córrase traslado por el término legal"
    assert frase == textos.FORMULAS_LLANO["Confiérese traslado por el término legal"]


@pytest.mark.parametrize("ruta", RUTAS)
def test_en_la_pagina_el_titulo_de_la_caja_esta_en_la_resolucion(montar, ruta):
    texto = "Montevideo, 3 de marzo de 2099. Córrase traslado por el término legal."
    html = _pagina(montar, ruta, texto)
    caja = html[html.index('class="llano"'):]
    titulos = re.findall(r"<dt>(.*?)</dt>", caja[:caja.index("</dl>")])
    assert titulos == ["Córrase traslado por el término legal"]
    assert "Confiérese" not in html


# 2 -------------------------------------------------------------------------------------------------------------------

def test_vista_no_dice_un_plazo():
    (vista,) = [t for t in glosario.TERMINOS if t.frase == "vista"]
    assert "tres días" not in vista.definicion and "plazo" not in vista.definicion
    assert vista.definicion == "Parecida al traslado: el juzgado le muestra a una parte lo que se presentó para que opine."


# 3 -------------------------------------------------------------------------------------------------------------------

def _normal(s):
    return formulas_llano._normal(s)


def test_ninguna_frase_de_la_caja_vuelve_a_definir_tengase_presente():
    """El glosario define «téngase presente» en toda resolución que la trae; la caja no la define otra vez."""
    for nombre, variantes in formulas_llano.VARIANTES.items():
        for v in [nombre, *variantes]:
            if "tengase presente" in _normal(v):
                assert _normal(v) != "tengase presente lo manifestado"
    assert "Téngase presente lo manifestado" not in textos.FORMULAS_LLANO


@pytest.mark.parametrize("ruta", RUTAS)
@pytest.mark.parametrize("texto", [DECRETO_BANCO, "Montevideo, 3 de marzo de 2099. Téngase presente lo manifestado."])
def test_tengase_presente_tiene_una_sola_definicion_en_la_pagina(montar, ruta, texto):
    html = _pagina(montar, ruta, texto)
    titulos = [re.sub(r"<[^>]+>", "", t) for t in re.findall(r"<dt[^>]*>(.*?)</dt>", html, re.S)]
    con = [t for t in titulos if "tengase presente" in _normal(t)]
    assert con == ["téngase presente"], titulos


# 4 -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ruta", RUTAS)
def test_los_terminos_del_decreto_del_banco_se_ven_como_enlace_y_nunca_como_marcado(montar, ruta):
    html = _pagina(montar, ruta, DECRETO_BANCO)
    bloques = _resoluciones(html)
    assert bloques, "la página no trae la resolución: el test no prueba nada"
    texto = " ".join(bloques[0]["texto"].split())
    assert texto == " ".join(DECRETO_BANCO.split()), texto
    for marca in MARCADO:
        assert marca not in texto, f"se ve marcado en el decreto: {marca!r} en {texto!r}"
    hrefs = [a["href"] for a in bloques[0]["enlaces"]]
    # «Téngase presente», «vista personal» (B990, el responsable 16:33; antes «vista») y «fs. 103»: tres enlaces, cada uno a una
    # definición de la misma página.
    assert hrefs == ["#def-t-ngase-presente", "#def-vista-personal", "#def-fs"], hrefs
    for h in hrefs:
        assert f'id="{h[1:]}"' in html
    # Y en ningún lado de la página, ni en el glosario del pie, un enlace escrito con la sintaxis de markdown.
    assert not re.search(r"\[[^\]\n]*\]\((https?://|#)", html)

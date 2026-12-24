"""B952 (27/11/2026, reabre B337): la historia larga se recorre en el teléfono sin perderse.

De la segunda página en adelante, arriba de los días, una línea dice qué tramo se está viendo (las fechas del día más
viejo y del más nuevo de la página). En la primera página no sale: ahí lo más reciente es lo que se ve, y la tarjeta de
estado ya dice dónde está.

B1318 («Sacar el link de ir a movimientos más recientes (confunde)»; 20:38: «Hay un enlace más
abajo que dice volver al anterior, al posterior, así que dejate de hacer el matón y sacarlo.»): antes, debajo de la
línea del tramo salía el enlace «Ir a los movimientos más recientes» (`?desde=0`). Se fue; a lo reciente se vuelve con
el paginador del final.

Las flechas y el `//` de B337 NO entran: derogan B326 y B334 (2) y siguen esperando al responsable.
"""
import re
from datetime import date

import textos
from test_web import fila, montar, mov  # noqa: F401  (montar es un fixture)


def _historia(montar):
    veinticinco = [mov("Decreto", f"{n}/2026", date(2026, 8, n)) for n in range(1, 26)]
    cliente, _ = montar(fila(nivel="MAS"), veinticinco)
    return {d: cliente.get(f"/v/tok?desde={d}").get_data(as_text=True) for d in (0, 10, 20)}


def _bloque_tramo(html):
    inicio = html.index('<div class="tramo-historia">')
    return html[inicio:html.index("</div>", inicio)]


def test_la_pagina_del_medio_dice_su_tramo_sin_salto_a_lo_mas_reciente(montar):
    paginas = _historia(montar)
    media = paginas[10]
    tramo = textos.tramo_historia("06/08/2026", "15/08/2026")
    assert tramo in media
    # arriba de los días: antes del primer día de la página
    assert media.index(tramo) < media.index("15/08/2026", media.index(tramo) + len(tramo))
    # B1318: el bloque del tramo no lleva enlace; a lo reciente se vuelve con el paginador del final
    assert "<a " not in _bloque_tramo(media)
    assert "Ir a los movimientos más recientes" not in media
    assert textos.VER_DIAS_POSTERIORES in media[media.index('class="paginacion"'):]


def test_la_ultima_pagina_tambien_y_con_sus_fechas(montar):
    ultima = _historia(montar)[20]
    assert textos.tramo_historia("01/08/2026", "05/08/2026") in ultima
    assert "<a " not in _bloque_tramo(ultima)
    assert "Ir a los movimientos más recientes" not in ultima


def test_la_primera_pagina_no_lleva_tramo_ni_salto(montar):
    primera = _historia(montar)[0]
    assert "Estás viendo los movimientos" not in primera
    assert "Ir a los movimientos más recientes" not in primera
    assert 'class="tramo-historia"' not in primera


def test_el_texto_del_salto_ya_no_existe():
    assert not hasattr(textos, "VER_LO_MAS_RECIENTE")


def test_un_solo_dia_lleva_una_sola_fecha():
    assert textos.tramo_historia("05/08/2026", "05/08/2026") == "Estás viendo los movimientos del 05/08/2026."
    assert not re.search(r"del .* al ", textos.tramo_historia("05/08/2026", "05/08/2026"))

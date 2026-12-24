"""B760 (25/11/2026, tablero de B903, n.º 9): «Dejar de seguir» es un enlace del pie, no un botón de la caja.

En el aviso de novedad era un botón con borde del mismo tamaño que «Ver movimientos», y en el de reserva el único enlace de la
caja: en un teléfono chico se toca sin querer, y la acción que más se ve invita a irse. Ahora va fuera de la caja, en la fila
del aviso legal, junto a «Menos avisos» y «Tus expedientes» y antes del texto legal. La bienvenida no cambia: ahí «Dejar de
seguirlo» es la salida de quien se anotó por error.
"""
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import galeria            # noqa: E402
import textos             # noqa: E402
from sender.transporte import con_marca


@pytest.fixture(scope="module")
def los_correos():
    return [(galeria._html_de(msg), msg) for _, _, msg, _ in galeria.correos() if msg is not None]


def _partes(html):
    return html.split('class="x-legal-fila"')


def _con_asunto(los_correos, asunto):
    hallados = [h for h, msg in los_correos if msg["Subject"] == con_marca(asunto)]
    assert hallados, f"no hay un correo con el asunto {asunto!r}"
    return hallados


_BAJA = re.compile(r'href="[^"]*/b/(?![^"]*/borrar)[^"]*"')


def test_en_el_aviso_de_novedad_la_baja_es_un_enlace_del_pie_y_ver_movimientos_queda_solo(los_correos):
    for html in _con_asunto(los_correos, textos.ASUNTOS[textos.MOVIMIENTO]):
        caja, legal = _partes(html)
        assert not _BAJA.search(caja), "la baja no va en la caja"
        enlace = re.search(r'<p class="x-legal"[^>]*><a class="x-enlace" href="[^"]*/b/[^"]*"[^>]*>([^<]*)</a></p>', legal)
        assert enlace and enlace.group(1) == "Dejar de seguir"
        assert ">Ver movimientos</a>" in caja
        assert "x-boton-2" not in legal
        assert len(re.findall(r'class="x-boton-2"', caja)) == 1, "el único secundario es «Ver movimientos»"


def test_en_el_aviso_de_reserva_la_baja_sale_de_la_caja(los_correos):
    for html in _con_asunto(los_correos, textos.ASUNTOS[textos.RESERVA]):
        caja, legal = _partes(html)
        assert not _BAJA.search(caja)
        assert re.search(r'/b/[^"]*"[^>]*>Dejar de seguir este expediente</a>', legal)


def test_ningun_aviso_lleva_la_baja_en_la_caja_salvo_la_bienvenida_y_va_antes_del_texto_legal(los_correos):
    pie_fijo = " ".join(textos.PIE.split())[:40]
    for html, msg in los_correos:
        if 'class="x-legal-fila"' not in html:
            continue
        caja, legal = _partes(html)
        if msg["Subject"] == con_marca(textos.ASUNTOS[textos.BIENVENIDA]):
            assert re.search(r'class="x-boton-2-a"[^>]*href="[^"]*/b/|href="[^"]*/b/[^"]*"[^>]*>Dejar de seguirlo</a>', caja)
            continue
        assert not _BAJA.search(caja), msg["Subject"]
        if _BAJA.search(legal):
            plano = " ".join(re.sub(r"<[^>]+>", " ", legal).split())
            assert plano.find(pie_fijo) > plano.find("Dejar de seguir"), msg["Subject"]


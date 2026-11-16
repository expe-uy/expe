"""
Lo que sostiene /ultimos sobre el recorrido de un día y sobre las oficinas con señal nula.

El resumen por oficina que vivía acá salió con el código que lo armaba (B655): `/ultimos` es ahora la lista cronológica de
`dias.render_ultimos_bot`, que cubren `tests/test_bot.py` y `tests/test_dias_tiempo.py`.
"""

from datetime import date

import dias

D3, D5, D8 = date(2026, 9, 3), date(2026, 9, 5), date(2026, 9, 8)


def m(fecha, tipo, decreto=""):
    return {"fecha": fecha, "tipo": tipo, "decreto": decreto}


def test_el_recorrido_no_cuenta_el_decreto_como_una_oficina():
    j = dias.agrupar([m(D3, "Despacho Del Juez"), m(D3, "Decreto", "5/2026")], "MAS")[0]
    assert j.recorrido == ["Despacho Del Juez"]


def test_notificaciones_y_cedulones_no_tienen_enfasis_y_siguen_avisando():
    """B139, 19/09/2026, decisión del responsable. Los dos insinúan que hay algo
    dirigido a la persona, y no sabemos a quién se notifica ni para quién es el
    cedulón: sin título del día, sin marca en el recorrido y, en /ultimos, con
    los días de trámite. B634 (02/11/2026): ya no avisan en /menos (solo el decreto y el cambio de juzgado), sí en CLAVE y MAS."""
    from worker import reglas
    for tipo in ("Notificaciones", "Casillero Cedulón para Retirar"):
        assert not dias.oficina_alta(tipo), tipo
        assert reglas.avisa(tipo, "CLAVE") and not reglas.avisa(tipo, "MENOS"), tipo
    assert dias.oficina_alta("Alguacil"), "el mecanismo sigue para el resto"

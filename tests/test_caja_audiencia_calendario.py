"""La caja de la audiencia: tres botones de calendario iguales con nombre accesible, avisos con tres casillas visibles y
confirmación corta. El envío no cambia (R5).
"""
import pathlib
import _base_css
import re

import _base_css
import pytest

import _base_css
import textos
from tests.test_audiencias_web import CON_HORA, UID, falsas  # noqa: F401 (fixture)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401 (fixtures)

RUTAS = ["/v/tok/decreto/3031/2026", "/v/tok"]


def _cliente(montar, **cambios):
    cliente, _ = montar(fila(nivel="MAS", usuario_id=3, **cambios), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=CON_HORA)
    return cliente


def _caja(cliente, ruta):
    html = cliente.get(ruta).get_data(as_text=True)
    caja = html[html.index('class="limite audiencia"'):]
    return caja[:caja.index("</div>")]


def _plano(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _visible(html):
    """Lo que se ve: sin lo que es solo para el lector de pantalla."""
    return _plano(re.sub(r'<span class="solo-lector">[^<]*</span>', " ", html))


@pytest.mark.parametrize("ruta", RUTAS)
def test_los_tres_botones_del_calendario_son_iguales_cortos_y_dicen_que_hacen_al_lector(montar, falsas, ruta):
    caja = _caja(_cliente(montar), ruta)
    lista = caja[caja.index('class="audiencia__calendarios"'):caja.index("</ul>")]
    enlaces = re.findall(r'<a class="([^"]+)"[^>]*>(.*?)</a>', lista)
    assert len(enlaces) == 3
    assert {c for c, _ in enlaces} == {"boton secundario boton-accion"}, "los tres del mismo estilo"
    assert [_visible(t) for _, t in enlaces] == ["Google Calendar", "Outlook", "Otros"]
    # El nombre accesible: el rótulo visible adentro (WCAG 2.5.3) y lo que hace.
    assert [_plano(t) for _, t in enlaces] == ["Agregar a Google Calendar (se abre en otra pestaña)",
                                               "Agregar a Outlook (se abre en otra pestaña)",
                                               "Agregar a Otros calendarios (se descarga el evento)"]
    visible = _visible(caja)
    assert textos.AUDIENCIA_CALENDARIO == "Agregar al calendario" and textos.AUDIENCIA_CALENDARIO in visible
    assert "se descarga el evento; abrilo" not in caja and "Agregar a " not in visible.replace(textos.AUDIENCIA_CALENDARIO, "")


def test_la_fila_de_botones_se_parte_sola_y_no_va_en_columna():
    css = _base_css.leer(pathlib.Path(__file__).resolve().parents[1] / "web/plantillas/base.html")
    regla = re.search(r"\.audiencia__calendarios \{([^}]*)\}", css).group(1)
    assert "flex-direction: row" in regla and "flex-wrap: wrap" in regla and "column" not in regla


def test_la_confirmacion_es_listo_los_avisos_y_volver_nada_mas(montar, falsas):
    cliente = _cliente(montar)
    _caja(cliente, RUTAS[0])
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["hora"]})
    html = r.get_data(as_text=True)
    cuerpo = _plano(html[html.index('<div class="pantalla-paso">'):html.index("</div>", html.index('<div class="pantalla-paso">'))])
    assert r.status_code == 200
    assert cuerpo == "Listo Te vamos a recordar la audiencia una hora antes. ‹ Volver Inicio Salir"  # La barra de abajo
    # El control de la fila: el envío recibe lo mismo que antes.
    assert falsas.pedidos == [(5, 1, ("hora",))]


def test_si_uno_de_los_elegidos_ya_no_llega_lo_dice_y_guarda_los_otros(montar, falsas, monkeypatch):
    cliente = _cliente(montar)
    _caja(cliente, RUTAS[0])
    monkeypatch.setattr(falsas, "a_tiempo", lambda fecha, hora, c, ahora: c != "hora")
    monkeypatch.setattr(falsas, "avisos_pedidos", lambda conn, a, s: ["semana"])  # Lo que la base real deja: el de la hora no entra
    plano = _plano(cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["semana", "hora"]}).get_data(as_text=True))
    assert "Te vamos a recordar la audiencia una semana antes. El de una hora antes ya no llega a tiempo." in plano
    assert falsas.pedidos == [(5, 1, ("semana", "hora"))], "`recordar` decide igual que antes; la ruta solo lo dice"


def test_la_frase_de_los_avisos_en_orden_y_con_los_que_no_llegan():
    assert textos.audiencia_avisos_listos(["hora", "semana", "dia"]) == \
        "Te vamos a recordar la audiencia una semana antes, un día antes y una hora antes."
    assert textos.audiencia_avisos_listos(["semana"], ["hora"]) == \
        "Te vamos a recordar la audiencia una semana antes. El de una hora antes ya no llega a tiempo."
    assert textos.audiencia_avisos_listos(["semana"], ["hora", "dia"]) == \
        "Te vamos a recordar la audiencia una semana antes. Los de un día antes y una hora antes ya no llegan a tiempo."

"""B924 (el responsable, 26/11/2026 11:28, 11:32 y 11:33): la caja de la audiencia, más clara.

- El calendario: «Agregá la audiencia a tu calendario» y tres botones IGUALES en una fila, «Google Calendar», «Outlook» y
  «Otros»; el nombre accesible dice «Agregar a…» (y «se abre en otra pestaña» en los dos que la abren), oculto a la vista.
- Los avisos: «Te avisamos antes de la audiencia», una línea que dice por qué canal, y el botón «Guardar los avisos». Con
  avisos guardados, la caja dice cuáles en vez del formulario.
- La confirmación: «Listo», los avisos que quedaron, cuál ya no llega a tiempo, y «Volver al expediente». Nada más.

El envío no cambia: `recordar` recibe lo mismo que antes (el control de la fila). Datos inventados enteros (R5)."""
import pathlib
import _base_css
import re

import _base_css
import pytest

import _base_css
import textos
from tests.test_audiencias_web import CON_HORA, UID, falsas  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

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
    assert textos.AUDIENCIA_CALENDARIO == "Agregá la audiencia a tu calendario" and textos.AUDIENCIA_CALENDARIO in visible
    assert textos.AUDIENCIA_CALENDARIO_ICS_NOTA in visible and "Agregar a" not in visible


def test_la_fila_de_botones_se_parte_sola_y_no_va_en_columna():
    css = _base_css.leer(pathlib.Path(__file__).resolve().parents[1] / "web/plantillas/base.html")
    regla = re.search(r"\.audiencia__calendarios \{([^}]*)\}", css).group(1)
    assert "flex-direction: row" in regla and "flex-wrap: wrap" in regla and "column" not in regla


@pytest.mark.parametrize("ruta", RUTAS)
def test_los_avisos_se_explican_con_el_canal_y_el_boton_no_repite_el_titulo(montar, falsas, ruta):
    caja = _caja(_cliente(montar), ruta)
    plano = _plano(caja)
    assert "Te avisamos antes de la audiencia" in plano
    assert "<legend>Te mandamos un mensaje por Telegram antes de la audiencia. Elegí cuándo:</legend>" in caja
    assert '<button type="submit" class="boton-accion secundario">Guardar los avisos</button>' in caja
    assert "Recordármela" not in plano


def test_sin_cuenta_conocida_no_inventa_el_canal(montar, falsas):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS, decreto_texto=CON_HORA)
    assert "Te mandamos un mensaje por el medio que elegiste al empezar antes" in _plano(_caja(cliente, RUTAS[0]))


@pytest.mark.parametrize("ruta", RUTAS)
def test_con_avisos_guardados_la_caja_dice_cuales_en_vez_del_formulario(montar, falsas, ruta):
    cliente = _cliente(montar)
    _caja(cliente, ruta)  # Abre la página: la audiencia queda guardada
    cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["dia", "semana"]})
    caja = _caja(cliente, ruta)
    assert "Te vamos a avisar una semana antes y un día antes de la audiencia." in _plano(caja)
    assert "/recordar" not in caja and "<fieldset" not in caja
    assert "Te avisamos antes de la audiencia" in _plano(caja), "el título sigue: la persona sabe de qué es la línea"


def test_la_confirmacion_es_listo_los_avisos_y_volver_nada_mas(montar, falsas):
    cliente = _cliente(montar)
    _caja(cliente, RUTAS[0])
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["hora"]})
    html = r.get_data(as_text=True)
    cuerpo = _plano(html[html.index('<div class="pantalla-paso">'):html.index("</div>", html.index('<div class="pantalla-paso">'))])
    assert r.status_code == 200
    assert cuerpo == "Listo Te vamos a avisar una hora antes de la audiencia. Volver"  # B928: «Volver», no «Volver al expediente»
    # El control de la fila: el envío recibe lo mismo que antes.
    assert falsas.pedidos == [(5, 1, ("hora",))]


def test_si_uno_de_los_elegidos_ya_no_llega_lo_dice_y_guarda_los_otros(montar, falsas, monkeypatch):
    cliente = _cliente(montar)
    _caja(cliente, RUTAS[0])
    monkeypatch.setattr(falsas, "a_tiempo", lambda fecha, hora, c, ahora: c != "hora")
    monkeypatch.setattr(falsas, "avisos_pedidos", lambda conn, a, s: ["semana"])  # Lo que la base real deja: el de la hora no entra
    plano = _plano(cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["semana", "hora"]}).get_data(as_text=True))
    assert "Te vamos a avisar una semana antes de la audiencia. El de una hora antes ya no llega a tiempo." in plano
    assert falsas.pedidos == [(5, 1, ("semana", "hora"))], "`recordar` decide igual que antes; la ruta solo lo dice"


def test_la_frase_de_los_avisos_en_orden_y_con_los_que_no_llegan():
    assert textos.audiencia_avisos_listos(["hora", "semana", "dia"]) == \
        "Te vamos a avisar una semana antes, un día antes y una hora antes de la audiencia."
    assert textos.audiencia_avisos_listos(["semana"], ["hora"]) == \
        "Te vamos a avisar una semana antes de la audiencia. El de una hora antes ya no llega a tiempo."
    assert textos.audiencia_avisos_listos(["semana"], ["hora", "dia"]) == \
        "Te vamos a avisar una semana antes de la audiencia. Los de un día antes y una hora antes ya no llegan a tiempo."

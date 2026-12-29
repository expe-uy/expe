"""En la página del expediente, la audiencia primero, qué es un edicto y, con atraso, la hora y que seguimos
intentando. Datos inventados enteros (R5)."""
from datetime import date, datetime, timedelta

import pytest

import politicas
import textos
from tests import test_audiencias_web as ta
from tests.test_web import fila, mov, montar  # noqa: F401
from web import app as mod_app

AHORA = datetime.now(politicas.TZ)


def _pagina(montar, f=None, edictos=(), texto="Téngase presente."):
    cliente, _ = montar(f or fila(), movimientos=[mov("Decreto", "3031/2026")], decretos={"3031/2026": texto},
                        decreto_texto=texto, edictos=edictos)
    return cliente.get("/v/tok").get_data(as_text=True)


def _edicto(dia):
    return {"fecha": date(2026, 9, dia), "hasta": date(2026, 9, dia), "publicaciones": 1, "token": "tok-e",
            "huella": f"h{dia}"}


def _lo_nuevo(html):
    desde = html.index('class="ficha__nuevo"')
    return html[desde:html.index("</section>", desde)]


def test_en_lo_nuevo_va_en_orden_de_fecha_y_la_audiencia_al_final(montar, monkeypatch):
    monkeypatch.setattr(mod_app, "audiencias_db", ta.AudienciasFalsas())
    nuevo = _lo_nuevo(_pagina(montar, edictos=(_edicto(9),), texto=ta.CON_HORA))
    assert nuevo.index('href="#resolucion-') < nuevo.index(textos.LO_NUEVO_AUDIENCIA)
    assert 'href="#edicto-' not in nuevo, "el edicto ya lo dice la frase de arriba"


def test_con_edictos_dice_que_es_un_edicto_una_sola_vez(montar):
    html = _pagina(montar, edictos=(_edicto(9), _edicto(1)))
    assert html.count('id="edicto-') == 2
    assert html.count(textos.EDICTOS_CORREO_QUE_ES) == 1
    assert html.index('id="edicto-') < html.index(textos.EDICTOS_CORREO_QUE_ES) < html.rindex('id="edicto-')


def test_sin_edictos_no_se_explica(montar):
    assert textos.EDICTOS_CORREO_QUE_ES not in _pagina(montar)


@pytest.mark.parametrize("activa", [True, False])
def test_con_atraso_dice_la_hora_y_seguimos_solo_si_la_sigue(montar, activa):
    cuando = AHORA - timedelta(hours=30)
    html = _pagina(montar, f=fila(ultimo_chequeo_at=cuando, activa=activa))
    local = cuando.astimezone(politicas.TZ)
    assert f"desde el {local:%d/%m/%Y} a las {local:%H:%M}: " in html
    assert (textos.SIN_CONSULTAR_SEGUIMOS in html) is activa


def test_sin_atraso_no_dice_que_seguimos_intentando(montar):
    html = _pagina(montar, f=fila(ultimo_chequeo_at=AHORA - timedelta(hours=2)))
    assert textos.SIN_CONSULTAR_SEGUIMOS not in html

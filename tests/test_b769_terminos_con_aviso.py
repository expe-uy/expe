"""B769: el cambio de términos sale con aviso por el bot y rige siete días después del aviso, no antes."""
import datetime
import types

import politicas
import textos
from tests.test_avisar_cierre import _usuario, avisar_cierre, base  # noqa: F401  (fixture)
from tests.test_b697_terminos import SECCIONES, _plano, _secciones_de
from tests.test_web import montar  # noqa: F401  (fixture)
from web import app as mod_app

HOY = datetime.date(2026, 12, 7)
RIGE = datetime.date(2026, 12, 14)
AVISO = ('Vamos a cambiar la redacción de los términos de uso. Rige desde el 14 de diciembre de 2026. Podés ver el cambio '
         'en <a href="https://expe.com.uy/terminos/cambios">esta página</a>.')
NUEVO = ["La búsqueda de edictos. Es para tu nombre o el de quien te lo pidió.",
         "Los enlaces de los avisos abren la información de tu expediente. Si se los reenviás a alguien, esa persona "
         "puede verla."]


class Anota:
    def __init__(self, ok=True):
        self.ok, self.mensajes = ok, []

    def enviar(self, mensaje):
        self.mensajes.append(mensaje)
        return types.SimpleNamespace(ok=self.ok, bloquea=False)


def test_el_texto_del_aviso_lleva_la_fecha_siete_dias_despues():
    assert politicas.DIAS_DE_AVISO_DE_TERMINOS == 7
    assert str(avisar_cierre.texto_del_cambio(HOY)) == AVISO


def test_en_seco_no_manda_ni_fija_la_vigencia(base):  # noqa: F811
    _usuario(base, "111", suscripcion=True)
    transporte = Anota()
    avisar_cierre.avisar_cambio_de_terminos(base, transporte, HOY, en_seco=True)
    assert transporte.mensajes == [] and avisar_cierre.metricas.terminos_rigen_desde(base) is None


def test_enviar_fija_la_vigencia_y_no_se_manda_dos_veces(base):  # noqa: F811
    _usuario(base, "111", suscripcion=True)
    transporte = Anota()
    avisar_cierre.avisar_cambio_de_terminos(base, transporte, HOY, en_seco=False, dormir=lambda s: None)
    assert [(c, str(t)) for c, t, _ in transporte.mensajes] == [("111", AVISO)]
    assert avisar_cierre.metricas.terminos_rigen_desde(base) == RIGE
    otra = avisar_cierre.avisar_cambio_de_terminos(base, transporte, HOY + datetime.timedelta(days=1), en_seco=False)
    assert otra["ya_avisado"] and len(transporte.mensajes) == 1


def test_si_no_salio_ningun_mensaje_no_rige(base):  # noqa: F811
    _usuario(base, "111", suscripcion=True)
    avisar_cierre.avisar_cambio_de_terminos(base, Anota(ok=False), HOY, en_seco=False, dormir=lambda s: None)
    assert avisar_cierre.metricas.terminos_rigen_desde(base) is None


def _pagina(montar, monkeypatch, ruta, hoy, desde):  # noqa: F811
    monkeypatch.setattr(mod_app.metricas, "terminos_rigen_desde", lambda conn: desde)
    momento = datetime.datetime.combine(hoy, datetime.time(0, 1), politicas.TZ)
    cliente, *_ = montar(ahora=lambda: momento)
    r = cliente.get(ruta)
    assert r.status_code == 200
    return r


def test_los_terminos_nuevos_salen_recien_el_dia_de_la_vigencia(montar, monkeypatch):  # noqa: F811
    for hoy, desde in ((RIGE, None), (RIGE - datetime.timedelta(days=1), RIGE)):
        html = _pagina(montar, monkeypatch, "/terminos", hoy, desde).get_data(as_text=True)
        assert textos.TERMINOS_ACTUALIZADA in html
        assert dict(_secciones_de(html))["Cómo se usa bien"] == " ".join(SECCIONES[2][1])
    html = _pagina(montar, monkeypatch, "/terminos", RIGE, RIGE).get_data(as_text=True)
    secciones = dict(_secciones_de(html))
    # B1216 (B1301): el último cambio de redacción es del 9; manda la más nueva de las dos fechas.
    assert "Última actualización: 14 de diciembre de 2026." in html
    antes = datetime.date(2026, 12, 8)
    assert textos.TERMINOS_ACTUALIZADA in _pagina(montar, monkeypatch, "/terminos", antes, antes).get_data(as_text=True)
    despues = datetime.date(2026, 12, 23)
    assert "Última actualización: 23 de diciembre de 2026." in _pagina(montar, monkeypatch, "/terminos", despues, despues).get_data(as_text=True)
    assert secciones["Cómo se usa bien"] == " ".join(NUEVO)
    assert "otros medios" not in secciones["Qué hace expe y qué no"]


def test_la_pagina_de_cambios_muestra_antes_y_despues_y_la_fecha_solo_con_aviso(montar, monkeypatch):  # noqa: F811
    r = _pagina(montar, monkeypatch, "/terminos/cambios", HOY, None)
    html = r.get_data(as_text=True)
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow" and "Rige desde" not in html
    secciones = _secciones_de(html)
    assert [t for t, _ in secciones] == ["Si expe puede fallar", "Qué expedientes seguir", "La búsqueda de edictos",
                                         "Los nombres repetidos"]
    falla, segui, busqueda = SECCIONES[1][1][3], SECCIONES[2][1][0], SECCIONES[2][1][1]
    assert [c for _, c in secciones] == [
        f"Antes: {falla} Después: expe puede fallar. Puede no avisarte de un movimiento, avisarte tarde o explicarlo mal.",
        f"Antes: {segui} Después: Se saca.",
        f"Antes: {busqueda} Después: {NUEVO[0]}",
        f"Antes: {SECCIONES[2][1][2]} Después: Se saca."]
    con = _pagina(montar, monkeypatch, "/terminos/cambios", HOY, RIGE).get_data(as_text=True)
    assert "Rige desde el 14 de diciembre de 2026." in _plano(con)

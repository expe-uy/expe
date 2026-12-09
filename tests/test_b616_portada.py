"""B616 (01/11/2026, el responsable, textos literales y sin consulta): las mejoras de la portada. Los textos se escriben ACÁ, literales (14.3), y no se leen de `textos`."""
import _base_css
import pathlib
import re

from tests.test_web import montar  # noqa: F401  (fixture)

import politicas
import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent
BASE = _base_css.leer((RAIZ / "web" / "plantillas" / "base.html"))
PORTADA = (RAIZ / "web" / "plantillas" / "portada.html").read_text(encoding="utf-8") + (RAIZ / "web" / "static" / "portada.css").read_text(encoding="utf-8")


def _plano(montar, monkeypatch, web, bot):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", web)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    cliente, *_ = montar()
    return " ".join(re.sub(r"<[^>]+>", " ", cliente.get("/").get_data(as_text=True)).split())


def test_la_etiqueta_dice_sin_costo_alguno_y_ya_no_gratis_ni_sin_fines_de_lucro_en_la_etiqueta(montar, monkeypatch):
    plano = _plano(montar, monkeypatch, web=False, bot=True)
    assert textos.PORTADA_ETIQUETA == "Sin costo alguno" and "Sin costo alguno" in plano
    assert "Gratis y sin fines de lucro" not in plano


def test_el_paso_elegi_por_donde_sin_el_correo(montar, monkeypatch):
    plano = _plano(montar, monkeypatch, web=False, bot=True)
    assert "Telegram, vía web o instalalo en tu celular." in plano
    assert "También podés instalar la web como una app" not in plano and "correo electrónico" not in plano


def test_el_paso_elegi_por_donde_con_el_correo(montar, monkeypatch):
    plano = _plano(montar, monkeypatch, web=True, bot=True)
    assert "Telegram, correo electrónico, vía web o instalalo en tu celular." in plano


def test_la_frase_de_accesibilidad_va_en_el_paso_de_los_canales_y_no_hay_tarjeta_multicanal(montar, monkeypatch):
    """B977 (respuesta 3 = A de B973): salió la tarjeta «Multicanal y accesible», que repetía el paso 2, y su frase
    de accesibilidad pasó a ese paso. Lo de B616 que sigue: la web no es «ágil» y no se afirma que cumple las pautas."""
    sin = _plano(montar, monkeypatch, web=False, bot=True)
    con = _plano(montar, monkeypatch, web=True, bot=True)
    assert ("Telegram, vía web o instalalo en tu celular. La web se construye siguiendo pautas de accesibilidad "
            "(WCAG 2.2 nivel AA).") in sin
    assert ("Telegram, correo electrónico, vía web o instalalo en tu celular. La web se construye siguiendo pautas de "
            "accesibilidad (WCAG 2.2 nivel AA).") in con
    assert "Multicanal y accesible" not in sin + con and "Vía web que se instala como" not in sin + con
    assert "ágil" not in (sin + con).lower() and "cumple" not in re.findall(r"La web [a-z]+", sin + con)


def test_el_logo_de_la_barra_sube_un_veinticinco_por_ciento_en_las_dos_barras():
    assert ".marca__iso { width: 2.4rem; height: 2.4rem;" in BASE and "calc(var(--t-xl) * 1.25)" in BASE
    assert ".px-iso { width: 2.4rem; height: 2.4rem;" in PORTADA and ".px-inicio__nombre { font-weight: 700; font-size: 1.875rem;" in PORTADA


def test_la_bajada_es_la_de_responsable_con_su_punto_y_sin_un_segundo_punto(montar, monkeypatch):
    """B616 suma (01/11/2026, el responsable): «Seguimiento de edictos y expedientes judiciales para gente de a pie de todo Uruguay.» y a continuación «Te explicamos las palabras raras.»"""
    cliente, *_ = montar()
    html = cliente.get("/").get_data(as_text=True)
    assert ('<p class="px-bajada">Seguimiento de edictos y expedientes judiciales para gente de a pie de todo Uruguay. '
            'Te explicamos las palabras raras.') in html
    assert "Uruguay.." not in html and "Uruguay. ." not in html

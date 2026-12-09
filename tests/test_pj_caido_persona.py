"""B465 (23/10/2026): lo que ve la persona si entra mientras el Poder Judicial no responde.

Una sola función para la línea (`textos.pj_caido` por `fuentes_pj.linea`), usada en la ficha web, en
`/ultimos` del bot y en el cuerpo del edicto; la fecha sale siempre de la última consulta buena."""

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

import fuentes_pj as fp
import politicas
import textos
from tests.test_fuentes_pj import mins, T0
from tests.test_integracion import base  # noqa: F401  (fixture)
from tests.test_web import fila, montar  # noqa: F401  (fixture)
from web import app as mod_app

RAIZ = Path(__file__).resolve().parents[1]
ULTIMA_BUENA = datetime(2026, 10, 22, 14, 5, tzinfo=politicas.TZ)


def _cae(conn, fuente=fp.EXPEDIENTES):
    for m in (0, 6, 12):
        fp.registrar(conn, fuente, fp.MANTENIMIENTO, mins(m))


# --- la función ----------------------------------------------------------------------------

def test_sin_caida_no_hay_linea():
    assert textos.pj_caido(False, ULTIMA_BUENA) == ""


def test_con_caida_y_dato_dice_cuando_fue_lo_ultimo_registrado():
    t = textos.pj_caido(True, ULTIMA_BUENA)
    assert "no está respondiendo" in t and "22/10/2026" in t and "14:05" in t
    assert "Lo volvemos a mirar solos" in t


def test_con_caida_y_sin_dato_no_dice_lo_ultimo_y_deja_volver_a_intentar():
    t = textos.pj_caido(True, None)
    assert "no está respondiendo" in t and "volver a intentar" in t
    assert "último" not in t and not re.search(r"\d{2}:\d{2}", t)


def test_la_linea_de_la_base_sale_solo_si_la_fuente_cae(base):
    assert fp.linea(base, fp.EXPEDIENTES, ULTIMA_BUENA) == ""
    _cae(base)
    assert "22/10/2026" in fp.linea(base, fp.EXPEDIENTES, ULTIMA_BUENA)
    fp.registrar(base, fp.EXPEDIENTES, fp.OK, mins(40))
    assert fp.linea(base, fp.EXPEDIENTES, ULTIMA_BUENA) == ""      # vuelve y desaparece sola


def test_un_intento_fallido_no_cambia_la_fecha_mostrada(base):
    _cae(base)
    antes = fp.linea(base, fp.EXPEDIENTES, ULTIMA_BUENA)
    fp.registrar(base, fp.EXPEDIENTES, fp.ERROR, mins(90))
    assert fp.linea(base, fp.EXPEDIENTES, ULTIMA_BUENA) == antes


def test_edictos_sin_fecha_propia_usa_la_ultima_consulta_buena_de_la_fuente(base):
    fp.registrar(base, fp.EDICTOS, fp.OK, ULTIMA_BUENA)
    for m in (0, 6, 12):
        fp.registrar(base, fp.EDICTOS, fp.ERROR, T0 + timedelta(minutes=m))
    assert "22/10/2026" in fp.linea(base, fp.EDICTOS)


def test_la_linea_nunca_lanza_aunque_la_base_no_tenga_la_tabla(base):
    base.execute("drop table pj_episodios; drop table pj_fuentes")
    assert fp.linea(base, fp.EXPEDIENTES, ULTIMA_BUENA) == ""
    assert base.execute("select 1").fetchone() == (1,)               # y la transacción sigue sana


def test_los_dias_sin_mirar_se_dicen_en_vez_de_no_aparecio_nada(base):
    assert textos.edictos_faltan([]) == ""
    uno = textos.edictos_faltan([date(2026, 10, 22)])
    assert "Todavía no pudimos mirar los edictos del 22/10/2026" in uno and "intentar solos" in uno
    varios = textos.edictos_faltan([date(2026, 10, 20), date(2026, 10, 22)])
    assert "Todavía no pudimos mirar los edictos de 2 días, desde el 20/10/2026" in varios
    base.execute("insert into edictos_dias (fecha, estado, intentos) values "
                 "('2026-10-20','no_leida',1), ('2026-10-21','sin_publicacion',0), ('2026-10-22','no_leida',0)")
    assert fp.dias_sin_leer(base, date(2026, 10, 1)) == [date(2026, 10, 20), date(2026, 10, 22)]


def test_el_dia_que_agoto_sus_intentos_no_promete_volver_a_intentar(base):
    d20, d22 = date(2026, 10, 20), date(2026, 10, 22)
    assert textos.edictos_faltan([], [d20]) == (
        "No pudimos mirar los edictos del 20/10/2026, porque el Poder Judicial no respondió.")
    assert textos.edictos_faltan([], [d20, d22]) == (
        "No pudimos mirar los edictos de 2 días, desde el 20/10/2026, porque el Poder Judicial no respondió.")
    assert textos.edictos_faltan([d22], [d20]) == (
        f"{textos.edictos_faltan([], [d20])} {textos.edictos_faltan([d22])}")
    base.execute("insert into edictos_dias (fecha, estado, intentos) values (%s,'no_leida',%s), (%s,'no_leida',%s)",
                 (d20, politicas.INTENTOS_DIA_EDICTOS, d22, politicas.INTENTOS_DIA_EDICTOS - 1))
    assert fp.dias_sin_leer(base, date(2026, 10, 1)) == [d22]
    assert fp.dias_sin_leer(base, date(2026, 10, 1), agotados=True) == [d20]


# --- los lugares ---------------------------------------------------------------------------

def test_la_ficha_web_muestra_la_linea_solo_con_la_fuente_caida(montar, monkeypatch):
    f = fila(ultimo_chequeo_at=ULTIMA_BUENA)
    cliente, _ = montar(f)
    sin = cliente.get("/v/tok").get_data(as_text=True)
    assert "no está respondiendo" not in sin
    monkeypatch.setattr(fp, "fallando_desde", lambda conn, fuente: T0)
    con = cliente.get("/v/tok").get_data(as_text=True)
    assert "no está respondiendo" in con and "22/10/2026" in con


def test_todos_los_lugares_usan_la_misma_funcion_y_ninguno_arma_la_linea_a_mano():
    """Un solo lugar decide qué dice y de cuándo es (14.4): nadie más formatea esas constantes."""
    usan = {}
    for ruta in ["web/app.py", "bot/sesion.py", "sender/envio.py", "telegram/adaptador.py",
                 "web/plantillas/_ficha.html", "web/plantillas/_edicto_cuerpo.html"]:
        texto = (RAIZ / ruta).read_text(encoding="utf-8")
        assert "PJ_CAIDO" not in texto and "EDICTOS_UN_DIA_FALTA" not in texto, ruta
        usan[ruta] = ("fuentes_pj.linea" in texto or "linea_pj(" in texto)
    assert usan["bot/sesion.py"] and usan["web/plantillas/_ficha.html"]
    assert usan["web/plantillas/_edicto_cuerpo.html"]


def test_ultimos_del_bot_usa_la_forma_de_textos_visto():
    """La fecha de /ultimos sale de `textos.visto`, no de un cálculo propio del bot."""
    texto = (RAIZ / "bot" / "sesion.py").read_text(encoding="utf-8")
    assert "BOT_ULTIMOS_CONSULTADO" not in texto
    assert "textos.visto(visto_at, ultimos=True)" in texto
    assert textos.visto(ULTIMA_BUENA, ahora=ULTIMA_BUENA, ultimos=True) == "Consultado hoy a las 14:05."
    assert textos.visto(ULTIMA_BUENA, ahora=ULTIMA_BUENA + timedelta(days=2),
                        ultimos=True) == "Consultado el 22/10/2026 a las 14:05."

"""B901 (el responsable, 24/11/2026, bandeja 09:25 y 21:00): el cuerpo de cada aviso lleva el número de expediente y el juzgado, que
ya están en la base; la carátula no, porque no se guarda. Lo que se ve sin abrir nada, el asunto del correo y la primera
línea del aviso, no cambia.

El control fuerte que pide la decisión: que el asunto y la primera línea sigan igual, y que un aviso sin juzgado en la base
salga igual, con el número solo. Contra Postgres real, con la IUE inventada (R5). Lo esperado va letra por letra (14.3)."""
from datetime import date, datetime

import pytest

import juzgados
import textos
from bot import repositorio as bot_repo
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from tests.test_integracion import IUE, base  # noqa: F401

BASE_URL = "http://127.0.0.1:5003"
SEDE = "Jdo.Ldo. Ejemplo 2ºT"
LEGIBLE = "Juzgado Letrado de Ejemplo de 2º Turno"
NUMERO = f"Número de expediente: {IUE}"
MOTIVOS = ["desaparicion", "reserva", "renovacion", "bienvenida", "inactividad"]


@pytest.fixture(autouse=True)
def sin_ficha(monkeypatch):
    # Sin datos en la tabla de sedes: la reserva no trae la ficha, y el renglón del expediente lleva el nombre.
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: None)


def _armado(base, motivo, canal, sede):
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    tipo = "telegram" if canal == "telegram" else "email"
    destino = base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, %s, %s, now()) returning id",
                           (uid, tipo, "12345" if tipo == "telegram" else "ana@ejemplo.invalid")).fetchone()[0]
    sus = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    base.execute("update suscripciones set alias = 'mi juicio' where id = %s", (sus["id"],))
    base.execute("update expedientes set sede = %s, ultimo_mov_at = %s where id = (select expediente_id from suscripciones where id = %s)",
                 (sede, datetime(2099, 1, 5, tzinfo=textos.politicas.TZ), sus["id"]))
    envio = base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo) values (%s, %s, %s, %s) returning id",
                         (sus["id"], destino, date(2099, 11, 2), motivo)).fetchone()[0]
    return sender_envio.armar(base, sender_repo.datos(base, envio), BASE_URL, canal=canal)


@pytest.mark.parametrize("canal", ["email", "telegram"])
@pytest.mark.parametrize("motivo", MOTIVOS)
def test_el_numero_y_el_juzgado_van_en_el_cuerpo_y_el_asunto_y_la_primera_linea_no_cambian(base, motivo, canal):
    a = _armado(base, motivo, canal, SEDE)
    cuerpo = str(a.cuerpo)
    primera = cuerpo.split("\n", 1)[0]
    assert a.asunto == textos.ASUNTOS[motivo] and IUE not in a.asunto and "Juzgado" not in a.asunto
    assert IUE not in primera and LEGIBLE not in primera and "Número de expediente" not in primera
    assert f"{NUMERO}\nJuzgado: {LEGIBLE}" in cuerpo
    assert cuerpo.count(IUE) == 1, "una sola vez, en su renglón"


@pytest.mark.parametrize("canal", ["email", "telegram"])
@pytest.mark.parametrize("motivo", MOTIVOS)
def test_sin_juzgado_en_la_base_el_aviso_sale_igual_con_el_numero_solo(base, motivo, canal):
    a = _armado(base, motivo, canal, None)
    cuerpo = str(a.cuerpo)
    assert a.asunto == textos.ASUNTOS[motivo]
    assert NUMERO in cuerpo and "Juzgado:" not in cuerpo
    assert "\n\n\n" not in cuerpo, "el renglón que falta no deja un hueco"


def test_el_renglon_sin_numero_es_vacio_y_el_aviso_sale_como_antes():
    assert textos.expediente_del_aviso(None, LEGIBLE) == "" and textos.expediente_del_aviso("", None) == ""
    assert textos.expediente_del_aviso(IUE, None) == NUMERO
    # Quien arma un aviso sin pasar el renglón lo arma como antes de B901: sin hueco y sin la llave suelta.
    _, cuerpo = textos.armar(textos.RENOVACION, None, "email", alias="mi juicio", link="https://ej.uy/v/x")
    # B938: el cuerpo empieza diciendo que el anterior venció; el resto, como antes.
    assert cuerpo.startswith("El enlace anterior venció. Tu seguimiento sigue igual.\n\n"
                             "Este es tu nuevo enlace para ver el expediente «mi juicio».\n\nVer expediente:\n")
    assert "{expediente}" not in cuerpo


def test_el_recordatorio_y_el_ics_sin_juzgado_salen_con_el_alias_como_antes():
    aud = {"uid": "uid-b901", "fecha": date(2099, 11, 3), "hora": None, "decreto_fecha": date(2099, 10, 1)}
    from audiencias_db import ics
    t = ics(aud, "mi juicio")
    assert "SUMMARY:Audiencia · mi juicio" in t and "LOCATION" not in t and IUE not in t
    t = ics(aud, "mi juicio", iue=IUE, juzgado=LEGIBLE, direccion="Calle Inventada 123", enlace="https://ej.uy/v/x/decretos")
    # Con el número, el formato de B923: título con el número, sin el alias ni la carátula.
    assert f"SUMMARY:Audiencia · {IUE}" in t and f"LOCATION:{LEGIBLE}\\, Calle Inventada 123" in t
    assert "DESCRIPTION:Resolución del 01/10/2099.\\nPara mayor información\\, verificá la resolución en Expe." in t
    assert "mi juicio" not in t
    # B1068: sin número el aviso sale sin su segunda línea; con él, la primera no cambia (R1).
    sin = textos.audiencia_recordatorio("dia", "mi juicio", aud)
    con = textos.audiencia_recordatorio("dia", "mi juicio", aud, IUE)
    assert con == sin.replace("\n", f"\nNúmero de expediente: {IUE}\n", 1)
    assert con.split("\n", 1)[0] == sin.split("\n", 1)[0] and IUE not in con.split("\n", 1)[0]


def test_lo_que_el_sender_lee_de_la_base_no_trae_la_caratula(base):
    """La carátula no se guarda (21:00): lo que arma el aviso trae el número y la sede, y nada más del expediente."""
    a = _armado(base, "bienvenida", "email", SEDE)
    envio = base.execute("select max(id) from envios").fetchone()[0]
    d = sender_repo.datos(base, envio)
    assert d["iue"] == IUE and d["sede"] == SEDE and not any("caratula" in k for k in d)
    assert "PEREZ" not in str(a.cuerpo)


@pytest.mark.parametrize("sede, esperado", [(SEDE, f"{NUMERO}\nJuzgado: {LEGIBLE}"), (None, NUMERO)])
def test_B901_el_edicto_por_IUE_trae_el_numero_y_el_juzgado_de_la_base(base, sede, esperado):
    """La consulta real de `sender.edictos.expediente_de` (bandeja 23:00, A): el renglón de la suscripción, con la sede
    si está y el número solo si no; de una suscripción que no existe, vacío."""
    from sender import edictos as sender_edictos
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    sus = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    base.execute("update expedientes set sede = %s where id = (select expediente_id from suscripciones where id = %s)",
                 (sede, sus["id"]))
    assert sender_edictos.expediente_de(base, sus["id"]) == esperado
    assert sender_edictos.expediente_de(base, 987654321) == ""

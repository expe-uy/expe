"""B1111 (03/12/2026): «Agendar» ponía la audiencia una hora antes.

El `.ics` salía con `TZID=America/Montevideo` y sin `VTIMEZONE`: el calendario del teléfono resolvía la zona con sus
reglas, y con las del horario de verano que Uruguay ya no usa leía las 13:30 como 12:30. Ahora el instante va en UTC.
El `.ics` se lee a mano (RFC 5545): `icalendar` no es una dependencia. Datos inventados.
"""
from datetime import date, datetime, time, timezone
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest

import audiencias_db as adb

MONTEVIDEO = ZoneInfo("America/Montevideo")
AUD = {"uid": "UIDINVENTADO", "fecha": date(2026, 12, 3), "hora": time(13, 30), "decreto_fecha": date(2026, 11, 20)}


def _propiedades(texto):
    """Nombre (con sus parámetros) y valor de cada línea, con las líneas plegadas ya unidas."""
    lineas = texto.replace("\r\n ", "").replace("\r\n\t", "").split("\r\n")
    return dict(linea.split(":", 1) for linea in lineas if ":" in linea)


def _instante(valor):
    return datetime.strptime(valor, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def test_el_ics_lleva_el_comienzo_y_el_fin_en_utc_y_sin_zona():
    t = adb.ics(AUD, "mi juicio", iue="1-12345/2025")
    assert "\r\nDTSTART:20261203T163000Z\r\n" in t and "\r\nDTEND:20261203T173000Z\r\n" in t
    assert "TZID" not in t


@pytest.mark.parametrize("fecha,hora", [(date(2026, 12, 3), time(13, 30)), (date(2099, 7, 1), time(9, 0)),
                                        (date(2026, 12, 31), time(22, 30))])
def test_el_ics_leido_da_la_hora_de_la_audiencia_en_montevideo(fecha, hora):
    p = _propiedades(adb.ics({**AUD, "fecha": fecha, "hora": hora}, "mi juicio"))
    inicio, fin = (_instante(p[c]).astimezone(MONTEVIDEO) for c in ("DTSTART", "DTEND"))
    assert inicio.replace(tzinfo=None) == datetime.combine(fecha, hora)
    assert (fin - inicio).total_seconds() == 3600


def test_google_lleva_las_fechas_en_utc_y_outlook_la_hora_con_su_desfase():
    e = adb.enlaces_externos(AUD)
    google, outlook = (parse_qs(urlsplit(e[c]).query) for c in ("google", "outlook"))
    assert google["dates"] == ["20261203T163000Z/20261203T173000Z"] and "ctz" not in google
    assert outlook["startdt"] == ["2026-12-03T13:30:00-03:00"] and outlook["enddt"] == ["2026-12-03T14:30:00-03:00"]


def test_sin_hora_el_ics_sigue_siendo_una_fecha():
    p = _propiedades(adb.ics({**AUD, "hora": None}, "mi juicio"))
    assert p["DTSTART;VALUE=DATE"] == "20261203" and p["DTEND;VALUE=DATE"] == "20261204"
    assert "DTSTART" not in p and "DTEND" not in p

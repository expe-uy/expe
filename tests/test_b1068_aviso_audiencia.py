"""B1068 (el responsable, 02/12/2026): el aviso de audiencia con la forma que escribió el responsable. Los textos van letra por letra (14.3).

Primera línea con el alias y sin el número (R1); el número en la segunda; día y hora; el juzgado con dirección; el teléfono. El mapa,
agendar (el `.ics`) y la resolución, como botones en Telegram y como enlaces en el correo. Sin ninguna frase de la versión de antes.
Datos inventados (R5): el número es `1-12345/2025`."""
import re
from datetime import date, time

import pytest

import juzgados
import textos

IUE = "1-12345/2025"
AUD = {"fecha": date(2099, 11, 3), "hora": time(13, 30), "decreto_fecha": date(2099, 10, 1)}
JUZGADO = {"tiene_datos": True, "nombre": "Juzgado Letrado de Ejemplo de 2º Turno", "direccion": "Calle Inventada 123, Villa Inventada",
           "telefonos": [{"texto": "1907 int. 8761", "tel": True, "central": "1907", "interno": "8761"},
                         {"texto": "1907 int. 8762", "tel": True, "central": "1907", "interno": "8762"}]}
MAPA = "https://mapa.invalid/?q=x"
AGENDAR = "https://ej.uy/v/t/audiencia/u.ics"
RESOLUCION = "https://ej.uy/v/t/decreto/12"
FRASES_DE_ANTES = ("El dato sale", "consultá con tu abogado", "cédula", "minutos", "sede", "videoconferencia", "consultá en el juzgado",
                   "presencial", "Si no podés ir", "En los avisos aparece", "Ver la resolución")


@pytest.fixture
def juzgado():
    return juzgados.datos_aviso(JUZGADO, textos)


def test_datos_del_juzgado_en_una_linea_y_los_internos_juntos(juzgado):
    assert juzgado["linea"] == "Juzgado Letrado de Ejemplo de 2º Turno · Calle Inventada 123, Villa Inventada"
    assert juzgado["telefonos"] == "1907, int. 8761 y 8762"
    assert juzgado["mapa"].startswith(juzgados.URL_MAPA)


def test_el_aviso_entero_de_telegram_y_sus_botones(juzgado):
    t = textos.audiencia_recordatorio("dia", "Cautelar", AUD, IUE, juzgado)
    assert t == ("Mañana tenés una audiencia por «Cautelar»\n"
                 "Número de expediente: 1-12345/2025\n"
                 "Martes 3 de noviembre, 13:30 hs\n"
                 "Juzgado Letrado de Ejemplo de 2º Turno · Calle Inventada 123, Villa Inventada\n"
                 "Tel. 1907, int. 8761 y 8762")
    assert textos.botones_audiencia(MAPA, AGENDAR, RESOLUCION) == [
        [{"text": "Ver en el mapa", "url": MAPA}], [{"text": "Agendar", "url": AGENDAR}], [{"text": "Más información", "url": RESOLUCION}]]


def test_el_aviso_entero_del_correo_con_los_tres_enlaces(juzgado):
    t = textos.audiencia_recordatorio("dia", "Cautelar", AUD, IUE, juzgado, MAPA, AGENDAR, RESOLUCION, correo=True)
    assert t == ("Mañana tenés una audiencia por «Cautelar»\n"
                 "Número de expediente: 1-12345/2025\n"
                 "Martes 3 de noviembre, 13:30 hs\n"
                 "Juzgado Letrado de Ejemplo de 2º Turno · Calle Inventada 123, Villa Inventada\n"
                 "Tel. 1907, int. 8761 y 8762\n\n"
                 f"Ver en el mapa: {MAPA}\n\n"
                 f"Agendar: {AGENDAR}\n\n"
                 f"Más información: {RESOLUCION}")


@pytest.mark.parametrize("antes, primera", [("semana", "Tenés una audiencia el martes 3 de noviembre por «Cautelar»"),
                                            ("dia", "Mañana tenés una audiencia por «Cautelar»"),
                                            ("hora", "Hoy tenés una audiencia por «Cautelar»")])
@pytest.mark.parametrize("correo", [False, True])
def test_la_primera_linea_lleva_el_alias_y_nunca_el_numero(antes, primera, correo, juzgado):
    t = textos.audiencia_recordatorio(antes, "Cautelar", AUD, IUE, juzgado, MAPA, AGENDAR, RESOLUCION, correo=correo)
    assert t.splitlines()[0] == primera and IUE not in primera
    assert t.splitlines()[1] == f"Número de expediente: {IUE}"
    assert not any(f in t for f in FRASES_DE_ANTES)


def test_el_asunto_no_lleva_numero_ni_alias():
    for antes in ("semana", "dia", "hora"):
        asunto = textos.audiencia_recordatorio_asunto(antes, time(13, 30))
        assert not re.search(r"\d+-\d+/\d{4}", asunto) and "Cautelar" not in asunto


def test_sin_hora_y_sin_juzgado_el_aviso_no_inventa_nada():
    t = textos.audiencia_recordatorio("dia", "Cautelar", {**AUD, "hora": None}, IUE)
    assert t == "Mañana tenés una audiencia por «Cautelar»\nNúmero de expediente: 1-12345/2025\nMartes 3 de noviembre"
    assert textos.botones_audiencia(None, AGENDAR, RESOLUCION) == [[{"text": "Agendar", "url": AGENDAR}],
                                                                   [{"text": "Más información", "url": RESOLUCION}]]


def test_sin_datos_de_la_sede_va_el_nombre_de_la_sede_y_sin_sede_nada():
    ficha = juzgados.datos_aviso({"tiene_datos": False, "nombre": "x", "direccion": None, "telefonos": []}, textos, "SEDE EJEMPLO")
    assert ficha["telefonos"] == "" and ficha["mapa"] is None and ficha["linea"]
    assert juzgados.datos_aviso(None, textos) is None


def test_el_telefono_sin_interno_y_los_que_no_se_pudieron_leer():
    assert textos._telefonos_del_aviso([{"texto": "1907", "tel": True, "central": "1907", "interno": None}]) == "1907"
    assert textos._telefonos_del_aviso([{"texto": "Tel: 2900 0000", "tel": False, "central": None, "interno": None}]) == "Tel: 2900 0000"
    assert textos._telefonos_del_aviso([]) == ""

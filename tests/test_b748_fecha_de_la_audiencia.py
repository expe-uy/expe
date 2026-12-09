"""B748: la fecha de una audiencia va con el día de la semana y el año, en todo lo que la persona lee.

«el 2 de diciembre» solo no dice qué día cae ni de qué año es, y es el día en que la persona tiene que estar en un lugar
(B902, situaciones 1 y 2). Las esperas van escritas letra por letra y no armadas con `fechas.larga`: un test que arma lo
esperado con la misma función que verifica no puede fallar (14.3).
"""

from datetime import date, time

import fechas
import textos

# 03/11/2099 es martes, y el 20 es viernes: dos días que no son el primero de la lista.
MARTES = date(2099, 11, 3)
DECRETO = date(2099, 10, 1)


def test_la_fecha_larga_tiene_el_dia_de_la_semana_y_el_anio():
    assert fechas.larga(MARTES) == "martes 3 de noviembre de 2099"
    assert fechas.larga(date(2099, 12, 31)) == "jueves 31 de diciembre de 2099"
    assert fechas.larga(date(2100, 1, 1)) == "viernes 1 de enero de 2100"
    assert fechas.larga(date(2099, 9, 7)) == "lunes 7 de setiembre de 2099"


def test_cada_dia_de_la_semana_es_el_suyo():
    """Una semana entera, del lunes 2 al domingo 8: un corrimiento de un día en la tabla da rojo acá."""
    dias = [fechas.larga(date(2099, 11, d)).split(" ")[0] for d in range(2, 9)]
    assert dias == ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def test_el_aviso_dice_el_dia_de_la_semana_y_el_anio():
    con = textos.aviso_audiencia({"fecha": MARTES, "hora": time(10, 30)})
    assert con == "Esta resolución cita a una audiencia el martes 3 de noviembre de 2099 a las 10:30. Verificá la fecha en la resolución."
    sin = textos.aviso_audiencia({"fecha": MARTES, "hora": None})
    assert sin == "Esta resolución cita a una audiencia el martes 3 de noviembre de 2099. Verificá la fecha en la resolución."


def test_la_caja_de_la_resolucion_dice_el_dia_de_la_semana_y_el_anio():
    aud = {"fecha": MARTES, "hora": time(10, 30), "anio_inferido": False, "decreto_fecha": DECRETO}
    assert textos.audiencia_frase(aud).startswith("Esta resolución convoca a una audiencia el martes 3 de noviembre de 2099 a las 10:30.")
    assert textos.audiencia_frase({**aud, "hora": None}).startswith(
        "Esta resolución convoca a una audiencia el martes 3 de noviembre de 2099. No pudimos leer la hora")


def test_con_el_anio_inferido_se_ve_el_anio_y_la_salvedad():
    """El año que ponemos es nuestro cuando la resolución no lo dice: va a la vista, y la salvedad sigue."""
    aud = {"fecha": MARTES, "hora": time(10, 30), "anio_inferido": True, "decreto_fecha": DECRETO}
    assert ("el martes 3 de noviembre de 2099 a las 10:30 (la resolución no indica el año; tomamos el próximo 3 de noviembre)."
            in textos.audiencia_frase(aud))


def test_la_prorroga_dice_la_fecha_nueva_entera():
    aud = {"fecha": date(2099, 11, 20), "hora": time(15, 30), "anio_inferido": False, "decreto_fecha": DECRETO,
           "fecha_anterior": MARTES}
    assert textos.audiencia_frase(aud).startswith("La audiencia del 3 de noviembre se pasó al viernes 20 de noviembre de 2099 a las 15:30,")


def test_el_aviso_dice_el_dia_de_la_semana_por_los_dos_canales():
    """B1068: la forma del responsable lleva el día de la semana y el día del mes, sin el año («Martes 3 de noviembre, 10:00 hs»)."""
    aud = {"fecha": MARTES, "hora": time(10, 0), "decreto_fecha": DECRETO}
    for correo in (False, True):
        t = textos.audiencia_recordatorio("dia", "mi juicio", aud, correo=correo)
        assert "\nMartes 3 de noviembre, 10:00 hs" in t
    sin = textos.audiencia_recordatorio("semana", "mi juicio", {**aud, "hora": None})
    assert sin == "Tenés una audiencia el martes 3 de noviembre por «mi juicio»\nMartes 3 de noviembre"


def test_la_lista_de_audiencias_dice_el_dia_de_la_semana_y_el_anio():
    filas = [{"alias": "mi juicio", "iue": "1-12345/2025", "fecha": MARTES, "hora": time(10, 0), "decreto_fecha": DECRETO,
              "anio_inferido": False}]
    assert textos.audiencias_lineas(filas) == [
        "mi juicio (1-12345/2025): martes 3 de noviembre de 2099 a las 10:00 (según la resolución del 01/10/2099)"]

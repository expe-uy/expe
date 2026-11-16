"""B580: la fecha y la hora que un decreto convoca. Decretos inventados enteros (R5, R2)."""
from datetime import date, time

import pytest

import audiencia_decreto as ad

DEC = date(2099, 10, 15)


def test_con_anio_y_hora():
    r = ad.extraer("Convócase a las partes a audiencia preliminar el día 5 de Abril de 2100 a la hora 9.00.", DEC)
    assert r == ad.Audiencia(date(2100, 4, 5), time(9, 0), False)


def test_hora_con_coma_y_hora_entera():
    t = "Señálase audiencia para el día 3 de noviembre de 2099 a las 15,30 horas."
    assert ad.extraer(t, DEC).hora == time(15, 30)
    t = "Señálase audiencia para el día 3 de noviembre de 2099 a las 10 horas."
    assert ad.extraer(t, DEC).hora == time(10, 0)


@pytest.mark.parametrize("texto,esperada", [
    ("Señálase audiencia para el día 27 de octubre a la hora 15.30.", date(2099, 10, 27)),  # mismo año
    ("Señálase audiencia para el día 3 de marzo a la hora 15.30.", date(2100, 3, 3)),       # año siguiente
])
def test_el_anio_se_infiere_posterior_al_decreto_y_se_dice(texto, esperada):
    r = ad.extraer(texto, DEC)
    assert r.fecha == esperada and r.anio_inferido is True


def test_el_mismo_dia_del_decreto_es_del_mismo_anio():
    r = ad.extraer("Señálase audiencia para el día 15 de octubre a la hora 15.30.", DEC)
    assert r.fecha == DEC and r.anio_inferido


def test_con_fecha_y_sin_hora_la_hora_es_none():
    r = ad.extraer("Convócase a las partes a audiencia para el día 3 de noviembre de 2099. Notifíquese.", DEC)
    assert r.fecha == date(2099, 11, 3) and r.hora is None


def test_dos_fechas_distintas_no_se_ofrecen():
    t = "Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.00 o el día 4 de noviembre de 2099 a la hora 11.00."
    assert ad.extraer(t, DEC) is None


def test_la_misma_fecha_dos_veces_es_una():
    t = "Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.00. Se reitera: audiencia el día 3 de noviembre de 2099."
    assert ad.extraer(t, DEC).fecha == date(2099, 11, 3)


def test_fecha_imposible_o_hora_imposible_no_se_ofrece():
    assert ad.extraer("Señálase audiencia para el día 31 de abril de 2099 a la hora 10.00.", DEC) is None
    r = ad.extraer("Señálase audiencia para el día 3 de noviembre de 2099 a la hora 27.00.", DEC)
    assert r is not None and r.hora is None


def test_un_decreto_que_solo_menciona_o_difiere_no_ofrece_nada():
    assert ad.extraer("Téngase presente lo manifestado respecto de la audiencia del año pasado.", DEC) is None
    assert ad.extraer("Señálase audiencia, a fijarse oportunamente.", DEC) is None
    assert ad.extraer("Agréguese el escrito.", DEC) is None


def test_no_devuelve_texto():
    r = ad.extraer("Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.00.", DEC)
    # `reemplaza` es un booleano (B316 punto 8): no tiene dónde traer un texto, que es lo que este test existe para garantizar.
    assert set(vars(r)) == {"fecha", "hora", "anio_inferido", "reemplaza"}
    assert type(r.reemplaza) is bool


# --- B316 punto 8: PRÓRROGA ---------------------------------------------------------------------------------

def test_una_prorroga_marca_que_reemplaza_y_una_convocatoria_comun_no():
    prorroga = ad.extraer("Prorrógase la audiencia señalada y señálase para el día 12 de marzo de 2099 a la hora 10.30, notifíquese.", date(2099, 2, 1))
    comun = ad.extraer("Señálase audiencia para el día 12 de marzo de 2099 a la hora 10.30, notifíquese.", date(2099, 2, 1))
    assert prorroga is not None and prorroga.reemplaza is True
    assert comun is not None and comun.reemplaza is False


def test_nueva_fecha_tambien_marca_reemplazo():
    a = ad.extraer("Convócase a audiencia en nueva fecha: el día 12 de marzo de 2099 a la hora 10.30.", date(2099, 2, 1))
    assert a is not None and a.reemplaza is True


# --- EL ENCABEZADO «LUGAR, FECHA» y las fechas que no son de la audiencia (B580, 30/10/2026) -----------------

ENCABEZADO = "Montevideo, 3 de setiembre de 2099. "


def test_un_decreto_con_su_encabezado_se_ofrece_igual():
    """El encabezado es la fecha del propio decreto y queda a tres palabras del verbo: sin ignorarlo se leía como una segunda fecha y no se ofrecía NINGÚN decreto
    real. La primera versión de los tests no traía encabezado y no lo vio."""
    a = ad.extraer(ENCABEZADO + "Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.30. Notifíquese.", date(2099, 9, 3))
    assert a is not None and (a.fecha, a.hora) == (date(2099, 11, 3), time(10, 30))


def test_el_encabezado_de_otra_ciudad_tambien_se_ignora():
    a = ad.extraer("Las Piedras, 3 de setiembre de 2099. Cítase a las partes a audiencia el día 3 de noviembre de 2099 a las 10 horas.", date(2099, 9, 3))
    assert a is not None and a.fecha == date(2099, 11, 3)


def test_una_fecha_citada_lejos_de_la_convocatoria_no_cuenta_como_otra_audiencia():
    relleno = " ".join(["y"] * 40)
    a = ad.extraer(ENCABEZADO + "Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.30. " + relleno
                   + " Vista la sentencia del 15 de marzo de 2099.", date(2099, 9, 3))
    assert a is not None and a.fecha == date(2099, 11, 3)


def test_dos_fechas_cerca_de_la_convocatoria_siguen_sin_ofrecerse():
    a = ad.extraer(ENCABEZADO + "Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.30, o el día 4 de noviembre de 2099 a la hora 9.", date(2099, 9, 3))
    assert a is None


def test_la_fecha_del_encabezado_sola_no_hace_una_audiencia():
    assert ad.extraer(ENCABEZADO + "Señálase audiencia, oportunamente se fijará.", date(2099, 9, 3)) is None

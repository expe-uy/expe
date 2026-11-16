"""B581 (29/10/2026): la hora y la fecha de una audiencia no se miden contra «audiencia» a la misma distancia que el verbo.

LOS DECRETOS SON INVENTADOS ENTEROS (R5, R2) y copian la FORMA de los dos que se contrastaron con sus páginas: las partes con nombres largos entre «audiencia»
y la fecha, y la hora pegada al final de la fecha. Con `PALABRAS = 10` para todo, la primera forma salía «convoca sin fecha» y la segunda «convoca con fecha, sin hora»."""
import re

import pytest

from scripts import audiencias as a

# Forma (a): «Convócase para audiencia a {partes} con asistencia letrada para el día {N} de {mes} de {AAAA} a la hora {HH.MM}»
FORMA_A = ("Convócase para audiencia a PEREZ GOMEZ, ANA MARIA y a LOPEZ RUIZ, LUIS ALBERTO con asistencia letrada para el día 12 de marzo de 2099 "
           "a la hora 10.30. Notifíquese.")
# Forma (b): «Convócase a las partes a audiencia {tipo} a celebrarse el día {N} de {Mes con mayúscula} de {AAAA} a la hora {HH.MM}»
FORMA_B = ("Convócase a las partes a audiencia preliminar con diligenciamiento de prueba y tentativa de conciliación a celebrarse el día 5 de Abril de 2099 "
           "a la hora 9.00. Notifíquese.")


def _palabras_entre(texto, desde, hasta):
    i, j = texto.lower().index(desde), texto.lower().index(hasta)
    return len(texto[i:j].split())


def test_las_dos_formas_estan_mas_lejos_de_audiencia_que_el_verbo_pero_dentro_de_la_ventana_de_la_fecha():
    """Si no estuvieran más lejos que `PALABRAS`, estos casos no ejercerían el cambio."""
    for texto in (FORMA_A, FORMA_B):
        d = _palabras_entre(texto, "audiencia", "día 12" if texto is FORMA_A else "día 5")
        assert a.PALABRAS < d <= a.PALABRAS_FECHA, d


def test_forma_a_convoca_con_fecha_y_hora():
    r = a.clasificar(FORMA_A)
    assert r["clase"] == a.CON_FECHA_Y_HORA, r
    assert "a la hora N[.N]" in r["horas"] and "día N de MES" in r["fechas"]


def test_forma_b_convoca_con_fecha_y_hora():
    r = a.clasificar(FORMA_B)
    assert r["clase"] == a.CON_FECHA_Y_HORA, r
    assert "a la hora N[.N]" in r["horas"] and "día N de MES" in r["fechas"]


def test_la_distancia_de_la_hora_es_al_final_de_la_fecha_y_no_a_audiencia():
    r = a.clasificar(FORMA_A)
    assert r["horas"]["a la hora N[.N]"] <= 3
    assert r["fechas"]["día N de MES"] > a.PALABRAS


def test_una_hora_lejos_de_la_fecha_no_es_la_hora_de_esa_fecha():
    texto = ("Convócase a las partes a audiencia para el día 12 de marzo de 2099 y se les hace saber, por el mismo acto y bajo apercibimiento, "
             "que deberán comparecer con sus abogados a la hora 10.30.")
    palabras_hasta_la_hora = _palabras_entre(texto, "marzo", "a la hora")
    assert palabras_hasta_la_hora > a.PALABRAS_HORA
    assert a.clasificar(texto)["clase"] == a.CON_FECHA


def test_la_hora_justo_dentro_de_la_ventana_cuenta_y_una_palabra_mas_no():
    """La fecha «12 de marzo de 2099» la reconocen DOS patrones y el que termina en «2099» es el último: la hora se mide desde ahí, así que el relleno son
    exactamente las palabras entre el final de la fecha y el inicio de la hora."""
    base = "Convócase a audiencia para el día 12 de marzo de 2099 {relleno} a la hora 10.30."
    dentro = base.format(relleno=" ".join(["y"] * a.PALABRAS_HORA))
    fuera = base.format(relleno=" ".join(["y"] * (a.PALABRAS_HORA + 1)))
    assert a.clasificar(dentro)["clase"] == a.CON_FECHA_Y_HORA, a.clasificar(dentro)
    assert a.clasificar(fuera)["clase"] == a.CON_FECHA, a.clasificar(fuera)


def test_la_hora_ANTES_de_la_fecha_no_cuenta_como_su_hora():
    texto = "Convócase a audiencia a las 10 horas del día 12 de marzo de 2099."
    assert a.clasificar(texto)["clase"] == a.CON_FECHA


def test_siendo_las_y_hora_con_minutos_son_horas():
    for hora in ("siendo las 10.30", "siendo las 10", "hora 10.30", "hora: 10:30"):
        texto = f"Convócase a las partes a audiencia para el día 12 de marzo de 2099 {hora}."
        assert a.clasificar(texto)["clase"] == a.CON_FECHA_Y_HORA, (hora, a.clasificar(texto))


def test_un_decreto_que_solo_menciona_no_gana_fecha_ni_hora_por_la_ventana_nueva():
    """La fecha y la hora solo se miden en un decreto que CONVOCA. Acá la fecha, la hora y «audiencia» están juntas (la fecha a menos de `PALABRAS_FECHA`), pero el
    único verbo está a más de `PALABRAS` de «audiencia»: no convoca, y no se le adjudican fecha ni hora."""
    texto = ("Atento a lo solicitado, prorrógase el plazo de la prueba hasta el día 20 de abril de 2099 a la hora 11.00 y se hace saber que ello no "
             "afecta la audiencia.")
    assert _palabras_entre(texto, "prorrógase", "audiencia") > a.PALABRAS
    assert _palabras_entre(texto, "día 20", "audiencia") <= a.PALABRAS_FECHA
    r = a.clasificar(texto)
    assert r["clase"] == a.MENCIONA, r
    assert r["fechas"] == {} and r["horas"] == {}


def test_la_fecha_tambien_se_ancla_al_verbo_que_convoca_y_no_solo_a_audiencia():
    """Una fecha a más de `PALABRAS_FECHA` de «audiencia» pero a `PALABRAS_FECHA` o menos del verbo que la convoca SÍ cuenta (la fila: «se ancla al verbo de
    señalamiento o a "audiencia"»). El relleno se calcula para que sea exactamente ese caso.

    LA FECHA SE ESCRIBE «12/03/2099» A PROPÓSITO: la reconoce UN SOLO patrón (`N/N/N`). Con «el día 12 de marzo de 2099» la reconocen dos, y el segundo
    (`N de MES de N`) empieza una palabra después y caía justo dentro de la ventana, así que la mutación «anclar solo a audiencia» sobrevivía en el
    catálogo (29/10/2026): el test no distinguía el verbo."""
    for n in range(60):
        texto = "Para el 12/03/2099 a la hora 10.30 " + " ".join(["y"] * n) + " convócase a audiencia a las partes."
        d_verbo = _palabras_entre(texto, "12/03", "convócase")
        d_audiencia = _palabras_entre(texto, "12/03", "audiencia")
        if d_verbo <= a.PALABRAS_FECHA < d_audiencia:
            r = a.clasificar(texto)
            assert r["clase"] == a.CON_FECHA_Y_HORA, (n, d_verbo, d_audiencia, r)
            assert list(r["fechas"]) == ["N/N/N"], r["fechas"]
            return
    pytest.fail("no se armó el caso: revisar las ventanas")


def test_la_ventana_de_la_fecha_corta_una_fecha_lejana_aunque_convoque():
    relleno = " ".join(["y"] * (a.PALABRAS_FECHA + 5))
    texto = f"Convócase a audiencia {relleno} para el día 12 de marzo de 2099 a la hora 10.30."
    r = a.clasificar(texto)
    assert r["clase"] == a.SIN_FECHA and r["fechas"] == {}


def test_sigue_sin_devolver_una_letra_del_texto():
    r = a.clasificar(FORMA_A)
    todo = repr(r)
    for fragmento in ("PEREZ", "LOPEZ", "Notifíquese", "12 de marzo"):
        assert fragmento not in todo


def test_las_ventanas_son_las_documentadas():
    """El encabezado dice 30 y 6 y de dónde salen (el doble del peor caso medido): cambiarlas pide cambiar el encabezado."""
    assert (a.PALABRAS, a.PALABRAS_FECHA, a.PALABRAS_HORA) == (10, 30, 6)
    fuente = open(a.__file__, encoding="utf-8").read()
    assert "el doble del peor caso que convoca" in fuente and "el doble del" in fuente

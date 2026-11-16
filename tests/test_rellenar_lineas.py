"""
El relleno en frío de las líneas de los avisos ya guardados (B307).

POR QUÉ LLEVA TESTS SIENDO UN SCRIPT: **un error en el producto rompe una
pantalla; uno en el instrumento produce un informe creíble y falso** (14.3), y
este además ESCRIBE en la base de producción. Lo que decide es qué línea le
corresponde a cada coincidencia de un aviso que ya salió, y una línea mal
puesta muestra el edicto de otra persona —que la huella atajaría, pero la
huella la escribe este mismo script—.

Nombres e IUEs inventados (R5). No toca ninguna base ni la red.
"""

from datetime import date

import archivo_edictos as archivo
import edictos
from scripts import rellenar_lineas_edictos as mod

IUE = "999-99999/2099"
FECHA = date(2099, 1, 5)


def _publicacion(carpeta, fecha, texto):
    entradas = list(edictos.entradas_de_paginas([(0, texto)]))
    archivo.ruta_precomputado(carpeta, fecha).write_text(
        edictos.guardar_precomputado(entradas), encoding="utf-8")
    archivo.ruta_indice_iue(carpeta, fecha).write_text(
        edictos.guardar_indice_iue(entradas), encoding="utf-8")
    return entradas


def test_el_relleno_pone_una_posicion_por_coincidencia(tmp_path):
    """Dos entradas de la misma IUE en la misma publicación son dos posiciones,
    con el número REPETIDO: es la misma forma que escribe la tanda, y sale de la
    misma función (14.4)."""
    _publicacion(tmp_path, FECHA,
                 f"Citase a INVENTADO EJEMPLO, ANA. I.U.E. {IUE}. "
                 f"Edicto Nro. 10 - Aviso Nro. 20\n"
                 f"Citase a OTRO INVENTADO, LUIS. I.U.E. {IUE}. "
                 f"Edicto Nro. 11 - Aviso Nro. 21\n")
    nums, fechas, _d, _h, lineas, huellas = mod.lineas_del_aviso(
        tmp_path, IUE, [500], [FECHA])
    assert nums == [500, 500] and fechas == [FECHA, FECHA]
    assert lineas == [0, 1]
    assert len(set(huellas)) == 2, "dos edictos distintos, dos huellas (B308)"


def test_sin_la_publicacion_en_el_archivo_NO_RELLENA_NADA(tmp_path):
    """None y no media fila: el `check` de la 024 no admite una sola columna, y
    una posición sin línea obliga a quien la lea a adivinar a cuál corresponde.
    Es la publicación rotada, y ahí la página sigue leyendo por página."""
    assert mod.lineas_del_aviso(tmp_path, IUE, [500], [FECHA]) is None


def test_si_la_iue_ya_no_aparece_en_la_publicacion_NO_SE_INVENTA_NADA(tmp_path):
    """El aviso dice que coincidió y el archivo dice que no: algo cambió, así que
    no se escribe. Rellenar con la entrada que haya sería poner la línea de otro.
    """
    _publicacion(tmp_path, FECHA,
                 "Citase a OTRO INVENTADO, LUIS. I.U.E. 02-88888/2088. "
                 "Edicto Nro. 11 - Aviso Nro. 21\n")
    assert mod.lineas_del_aviso(tmp_path, IUE, [500], [FECHA]) is None


def test_las_huellas_que_escribe_el_relleno_son_las_QUE_LA_PAGINA_VERIFICA(tmp_path):
    """LA PRUEBA DE QUE LOS DOS LADOS COINCIDEN, y es la que importa: si el
    relleno escribiera una huella distinta de la que la página calcula, la
    página descartaría TODAS las líneas rellenadas y nada fallaría (14.1).
    """
    import resultado_edictos as r
    _publicacion(tmp_path, FECHA,
                 f"Citase a INVENTADO EJEMPLO, ANA. I.U.E. {IUE}. "
                 f"Edicto Nro. 10 - Aviso Nro. 20\n")
    _nums, _f, _d, _h, lineas, huellas = mod.lineas_del_aviso(
        tmp_path, IUE, [500], [FECHA])
    fichas = r.fichas_por_linea(tmp_path, FECHA, 500, edictos.PorIue(IUE),
                                list(zip(lineas, huellas)))
    assert fichas is not None, "la página descartó la línea que el relleno escribió"
    assert fichas[0][0].edicto == 10

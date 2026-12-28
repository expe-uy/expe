"""Las publicaciones perdidas se calculan como estado y no como evento, así no se cuentan dos veces."""

import datetime
import pathlib

import archivo_edictos


class Conexion:
    """Devuelve las filas de `edictos_dias` que le pongan, ordenadas."""

    def __init__(self, filas):
        self.filas = sorted(filas)

    def execute(self, sql, params=None):
        assert "edictos_dias" in sql
        self.resultado = list(self.filas)
        return self

    def fetchall(self):
        return self.resultado


def dia(n):
    return datetime.date(2026, 9, n)


LEIDA, NO_LEIDA, SIN_PUB = (archivo_edictos.LEIDA, archivo_edictos.NO_LEIDA,
                            archivo_edictos.SIN_PUBLICACION)


def test_sin_huecos_no_hay_perdidas():
    conn = Conexion([(dia(1), LEIDA, 100), (dia(2), LEIDA, 101),
                     (dia(3), LEIDA, 102)])
    assert archivo_edictos.perdidas_en_la_ventana(conn) == 0


def test_un_salto_entre_dos_leidas_es_una_perdida():
    """Aunque la consulta del día del medio haya dicho que no hubo: el número
    correlativo es el control que no depende de lo que contestó el PJ."""
    conn = Conexion([(dia(1), LEIDA, 100), (dia(2), SIN_PUB, None),
                     (dia(3), LEIDA, 102)])
    assert archivo_edictos.perdidas_en_la_ventana(conn) == 1


def test_un_dia_que_no_pudimos_leer_no_es_una_perdida():
    """Es el único hueco declarado, y ya se cuenta aparte: sumarlo acá sería el
    mismo hecho en dos contadores (14.5)."""
    conn = Conexion([(dia(1), LEIDA, 100), (dia(2), NO_LEIDA, None),
                     (dia(3), LEIDA, 102)])
    assert archivo_edictos.perdidas_en_la_ventana(conn) == 0


def test_EL_CASO_DE_B15_no_se_cuenta_dos_veces():
    """A(100), X sin leer, B(103): falta UNA, y sigue faltando una después de
    que X se lee con el 101. Antes salía en el resumen de los dos días."""
    antes = Conexion([(dia(1), LEIDA, 100), (dia(2), NO_LEIDA, None),
                      (dia(3), LEIDA, 103)])
    assert archivo_edictos.perdidas_en_la_ventana(antes) == 1

    despues = Conexion([(dia(1), LEIDA, 100), (dia(2), LEIDA, 101),
                        (dia(3), LEIDA, 103)])
    assert archivo_edictos.perdidas_en_la_ventana(despues) == 1


def test_recuperar_el_dia_sin_leer_BAJA_la_cuenta():
    """Lo que el contador no podía hacer: restar. Si X se lee y cierra el hueco
    entero, las pérdidas vuelven a cero solas."""
    conn = Conexion([(dia(1), LEIDA, 100), (dia(2), LEIDA, 101),
                     (dia(3), LEIDA, 102)])
    assert archivo_edictos.perdidas_en_la_ventana(conn) == 0


def test_con_un_dia_del_medio_sin_consultar_no_se_cuenta():
    """Un salto alrededor de un día que no miramos no es una pérdida: es algo
    que no miramos. Contarlo sería afirmar lo que no nos consta (14.5)."""
    conn = Conexion([(dia(1), LEIDA, 100), (dia(5), LEIDA, 110)])
    assert archivo_edictos.perdidas_en_la_ventana(conn) == 0


def test_varios_huecos_se_suman():
    conn = Conexion([(dia(1), LEIDA, 100), (dia(2), SIN_PUB, None),
                     (dia(3), LEIDA, 103), (dia(4), SIN_PUB, None),
                     (dia(5), LEIDA, 106)])
    assert archivo_edictos.perdidas_en_la_ventana(conn) == 4


# --- B16: por qué un día leído no se reemplaza -------------------------------

def test_el_llenado_no_vuelve_a_bajar_un_dia_YA_LEIDO():
    """El llenado no vuelve a bajar un día ya leído: la tanda no re-compara, y un «refrescar» futuro perdería edictos sin que
    fallara nada.
    """
    fuente = (pathlib.Path(archivo_edictos.__file__)).read_text(encoding="utf-8")
    assert 'not in (LEIDA, SIN_PUBLICACION)' in fuente, (
        "si el llenado deja de excluir los días ya leídos, B16 pasa a ser real: "
        "la tanda no vuelve a comparar un día que se reemplazó")

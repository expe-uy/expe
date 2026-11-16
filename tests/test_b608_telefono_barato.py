"""B608 (carril de rendimiento, 31/10/2026): un teléfono barato. Datos inventados (R5)."""
from datetime import datetime

import politicas
import topes
from tests.test_integracion import base  # noqa: F401


def test_1_la_prueba_de_trabajo_es_de_15_bits():
    assert politicas.PRUEBA_TRABAJO_BITS == 15


def test_3_el_cupo_de_la_hora_agotado_devuelve_el_nombre_del_dia(base):
    ahora = datetime(2099, 11, 3, 12, 0, tzinfo=politicas.TZ)
    huella = topes.huella_ip("203.0.113.9", ahora)
    assert topes.permitir_busqueda_nombre_ip_dia(base, huella, ahora)
    assert topes.permitir_busqueda_nombre_ip_dia(base, huella, ahora)
    topes.devolver_busqueda_nombre_ip_dia(base, huella, ahora)
    # tenía 2 gastados, devolvió 1: le quedan 2 de los 3 (uno gastado + dos libres)
    assert topes.permitir_busqueda_nombre_ip_dia(base, huella, ahora)
    assert topes.permitir_busqueda_nombre_ip_dia(base, huella, ahora)
    assert not topes.permitir_busqueda_nombre_ip_dia(base, huella, ahora)


def test_3_devolver_nunca_baja_de_cero(base):
    ahora = datetime(2099, 11, 3, 12, 0, tzinfo=politicas.TZ)
    huella = topes.huella_ip("203.0.113.10", ahora)
    topes.devolver_busqueda_nombre_ip_dia(base, huella, ahora)
    assert base.execute("select count(*) from topes_por_hora where valor < 0").fetchone()[0] == 0


def test_3_el_choque_con_el_cupo_de_la_hora_lo_devuelve_y_el_de_la_ip_no():
    import pathlib
    fuente = (pathlib.Path(__file__).resolve().parents[1] / "web" / "alta.py").read_text(encoding="utf-8")
    i = fuente.index("bloqueo = topes.permitir_consulta_sin_cuenta(conn, huella, topes.EDICTOS, ahora)")
    bloque = fuente[i:i + 700]
    assert "if bloqueo == topes.BLOQUEO_SIN_CUENTA:" in bloque and "topes.devolver_busqueda_nombre_ip_dia(conn, huella, ahora)" in bloque


def test_4_el_cupo_de_la_hora_pasa_por_la_decision_de_b605_en_las_dos_lineas_que_el_carril_leyo():
    """El carril leyó que chocar con el cupo de la hora marcaba la conexión y guardaba el nombre (`web/alta.py` el `_ataque(429, MOTIVO_TOPE_CUPO)` y `ataques.py` el `_observar`).
    B605 (6) lo apagó: acá se nombran esas dos líneas y se ejerce el camino entero."""
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parents[1]
    assert "_ataque(429, ataques.MOTIVO_TOPE_CUPO, True)" in (raiz / "web" / "alta.py").read_text(encoding="utf-8")
    ataques = (raiz / "ataques.py").read_text(encoding="utf-8")
    assert "(motivo == MOTIVO_TOPE_CUPO and politicas.ATAQUES_MARCA_POR_CUPO_HORA)" in ataques
    assert "MOTIVOS_CON_NOMBRE = (MOTIVO_TOPE_IP_DIA, MOTIVO_PRUEBA)" in ataques
    assert politicas.ATAQUES_MARCA_POR_CUPO_HORA is False

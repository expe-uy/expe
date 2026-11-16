"""B577 (29/10/2026, el responsable): el paquete contra la cosecha de nombres, parte de los topes.

Sus puntos: (1) dos cupos separados, (2) IPv6 por bloque /64, (4) tope diario por conexión para la búsqueda por nombre, (6) el aviso crítico al
llegar al número de aviso del día, con el corte en un fusible más alto. Datos inventados (R5); el doble de la conexión imita el upsert real."""
import hashlib
from datetime import datetime, timedelta

import pytest

import dobles
import metricas
import politicas
import topes

AHORA = datetime(2026, 10, 29, 12, 0, tzinfo=politicas.TZ)


# --- (2) IPv6 por /64 -----------------------------------------------------------------------------

def test_dos_direcciones_del_mismo_bloque_64_comparten_huella():
    a = topes.huella_ip("2001:db8:1:2::1", AHORA)
    b = topes.huella_ip("2001:db8:1:2:ffff:ffff:ffff:ffff", AHORA)
    assert a == b


def test_dos_bloques_64_distintos_no_comparten_huella():
    assert topes.huella_ip("2001:db8:1:2::1", AHORA) != topes.huella_ip("2001:db8:1:3::1", AHORA)


def test_la_huella_de_una_ipv4_no_cambio():
    """IPv4 queda igual: la huella de siempre, `sha256(ordinal|ip)[:20]`."""
    esperada = hashlib.sha256(f"{AHORA.date().toordinal()}|203.0.113.9".encode()).hexdigest()[:20]
    assert topes.huella_ip("203.0.113.9", AHORA) == esperada


def test_una_ipv4_metida_en_ipv6_cuenta_como_la_ipv4():
    assert topes.huella_ip("::ffff:203.0.113.9", AHORA) == topes.huella_ip("203.0.113.9", AHORA)


def test_lo_que_no_es_una_direccion_sigue_siendo_una_clave():
    assert topes.huella_ip("?", AHORA) == topes.huella_ip("?", AHORA) != topes.huella_ip("203.0.113.9", AHORA)


def test_la_huella_de_ipv6_sigue_cambiando_con_el_dia():
    assert topes.huella_ip("2001:db8:1:2::1", AHORA) != topes.huella_ip("2001:db8:1:2::1", AHORA + timedelta(days=1))


# --- (1) dos cupos separados ----------------------------------------------------------------------

def test_agotar_el_cupo_de_edictos_no_toca_el_de_expedientes(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA", 2)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    conn = dobles.ConexionFalsa()
    assert [topes.permitir_consulta_sin_cuenta(conn, f"h{n}", topes.EDICTOS, AHORA) for n in range(3)] == [None, None, topes.BLOQUEO_SIN_CUENTA]
    assert topes.permitir_consulta_sin_cuenta(conn, "otra", topes.EXPEDIENTE, AHORA) is None
    assert topes.mirar_consulta_sin_cuenta(conn, "otra2", topes.EXPEDIENTE, AHORA) is None


def test_agotar_el_cupo_de_expedientes_no_toca_el_de_edictos(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA", 1)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    conn = dobles.ConexionFalsa()
    assert topes.permitir_consulta_sin_cuenta(conn, "a", topes.EXPEDIENTE, AHORA) is None
    assert topes.permitir_consulta_sin_cuenta(conn, "b", topes.EXPEDIENTE, AHORA) == topes.BLOQUEO_SIN_CUENTA
    assert topes.permitir_consulta_sin_cuenta(conn, "c", topes.EDICTOS, AHORA) is None


def test_cada_tipo_usa_su_clave_y_su_maximo():
    assert topes._cupo(topes.EXPEDIENTE) == (topes.SIN_CUENTA_EXPEDIENTE, politicas.MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA)
    assert topes._cupo(topes.EDICTOS) == (topes.SIN_CUENTA_EDICTOS, politicas.MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA)
    assert topes.SIN_CUENTA_EXPEDIENTE != topes.SIN_CUENTA_EDICTOS


def test_el_cupo_de_expedientes_es_mas_alto_que_el_de_edictos():
    """El de expedientes no muestra carátula ni nombres (R1): no sirve para armar una lista. El de edictos es el que cuida R8."""
    assert politicas.MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA > politicas.MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA


def test_un_tipo_desconocido_es_un_error_y_no_un_cupo_nuevo():
    with pytest.raises(ValueError):
        topes.permitir_consulta_sin_cuenta(dobles.ConexionFalsa(), "h", "otro", AHORA)


# --- (4) tope diario por conexión ----------------------------------------------------------------

def test_la_cuarta_busqueda_del_dia_desde_la_misma_conexion_se_corta():
    conn = dobles.ConexionFalsa()
    h = topes.huella_ip("203.0.113.9", AHORA)
    assert [topes.permitir_busqueda_nombre_ip_dia(conn, h, AHORA + timedelta(hours=n)) for n in range(4)] == [True, True, True, False]
    assert metricas.TOPE_BUSQUEDA_NOMBRE_IP_DIA in dobles.contadas(conn)


def test_otra_conexion_y_el_dia_siguiente_arrancan_de_cero():
    conn = dobles.ConexionFalsa()
    h = topes.huella_ip("203.0.113.9", AHORA)
    for n in range(4):
        topes.permitir_busqueda_nombre_ip_dia(conn, h, AHORA)
    assert topes.permitir_busqueda_nombre_ip_dia(conn, topes.huella_ip("203.0.113.10", AHORA), AHORA)
    assert topes.permitir_busqueda_nombre_ip_dia(conn, topes.huella_ip("203.0.113.9", AHORA + timedelta(days=1)), AHORA + timedelta(days=1))


def test_con_ipv6_las_direcciones_de_un_mismo_bloque_gastan_el_mismo_dia():
    conn = dobles.ConexionFalsa()
    resultados = [topes.permitir_busqueda_nombre_ip_dia(conn, topes.huella_ip(f"2001:db8:1:2::{n:x}", AHORA), AHORA) for n in range(1, 6)]
    assert resultados == [True, True, True, False, False]


def test_el_numero_de_busquedas_por_conexion_es_3():
    assert politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_IP_DIA == 3


# --- (6) el aviso al llegar al número del día, y el fusible ---------------------------------------

def test_el_aviso_sale_una_sola_vez_al_cruzar_el_numero_y_el_corte_es_el_fusible(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA", 3)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA", 5)
    conn = dobles.ConexionFalsa()
    avisos = []
    permitidas = [topes.permitir_busqueda_nombre_dia(conn, AHORA, avisar=avisos.append) for _ in range(7)]
    assert permitidas == [True] * 5 + [False] * 2
    assert avisos == [3], "un solo aviso, justo al cruzar el número"
    contadas = dobles.contadas(conn)
    assert metricas.BUSQUEDA_NOMBRE_TECHO_AVISADO in contadas and metricas.TOPE_BUSQUEDA_NOMBRE_DIA in contadas


def test_el_dia_siguiente_vuelve_a_avisar(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA", 2)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA", 5)
    conn = dobles.ConexionFalsa()
    avisos = []
    for dia in (0, 1):
        for _ in range(3):
            topes.permitir_busqueda_nombre_dia(conn, AHORA + timedelta(days=dia), avisar=avisos.append)
    assert avisos == [2, 2]


def test_si_el_canal_del_aviso_falla_la_busqueda_igual_se_atiende(monkeypatch):
    import alertas

    def roto(*a, **k):
        raise RuntimeError("canal caído")
    monkeypatch.setattr(alertas, "avisar", roto)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA", 1)
    assert topes.permitir_busqueda_nombre_dia(dobles.ConexionFalsa(), AHORA) is True


def test_el_aviso_no_lleva_nada_de_nadie(monkeypatch):
    import alertas
    mensajes = []
    monkeypatch.setattr(alertas, "avisar", lambda m, *a, **k: mensajes.append(m))
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA", 1)
    topes.permitir_busqueda_nombre_dia(dobles.ConexionFalsa(), AHORA)
    assert len(mensajes) == 1 and "nombre" in mensajes[0].lower()
    import re
    assert "@" not in mensajes[0] and not re.search(r"\d+-\d+/\d{4}", mensajes[0]), "ni una dirección ni algo con forma de IUE"


def test_el_fusible_es_mayor_que_el_numero_de_aviso():
    assert politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA > politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA

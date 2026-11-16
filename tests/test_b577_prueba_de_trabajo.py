"""B577 (29/10/2026): la prueba de trabajo de la búsqueda por nombre sin cuenta (`prueba_de_trabajo.py`). Datos inventados (R5)."""
from datetime import datetime, timedelta

import dobles
import politicas
import prueba_de_trabajo as pt

AHORA = datetime(2026, 10, 29, 12, 0, tzinfo=politicas.TZ)


def _con_solucion(ahora=AHORA, bits=None):
    d = pt.nuevo_desafio(ahora, bits)
    return d, str(pt.resolver(d))


def test_un_desafio_resuelto_es_valido_y_se_gasta():
    conn = dobles.ConexionFalsa()
    d, n = _con_solucion()
    assert pt.verificar(conn, d, n, AHORA) is None


def test_el_mismo_desafio_no_sirve_dos_veces():
    conn = dobles.ConexionFalsa()
    d, n = _con_solucion()
    assert pt.verificar(conn, d, n, AHORA) is None
    assert pt.verificar(conn, d, n, AHORA + timedelta(seconds=5)) == pt.USADA


def test_el_segundo_uso_cae_en_la_misma_fila_aunque_cruce_una_hora():
    """La fila lleva la hora de la EMISIÓN: un uso a las 12:59 y otro a las 13:01 son el mismo desafío."""
    conn = dobles.ConexionFalsa()
    emitido = AHORA.replace(minute=58)
    d, n = _con_solucion(emitido)
    assert pt.verificar(conn, d, n, emitido + timedelta(minutes=1)) is None
    assert pt.verificar(conn, d, n, emitido + timedelta(minutes=4)) == pt.USADA


def test_sin_desafio_o_sin_solucion_es_falta():
    conn = dobles.ConexionFalsa()
    d, n = _con_solucion()
    assert pt.verificar(conn, None, n, AHORA) == pt.FALTA
    assert pt.verificar(conn, d, "", AHORA) == pt.FALTA
    assert pt.verificar(conn, "", "", AHORA) == pt.FALTA


def test_una_solucion_que_no_cumple_es_invalida():
    conn = dobles.ConexionFalsa()
    d, n = _con_solucion()
    mala = str(int(n) + 1)
    while pt.empieza_con_ceros(d, mala, politicas.PRUEBA_TRABAJO_BITS):
        mala = str(int(mala) + 1)
    assert pt.verificar(conn, d, mala, AHORA) == pt.INVALIDA


def test_un_desafio_con_la_firma_cambiada_es_invalido():
    conn = dobles.ConexionFalsa()
    d, n = _con_solucion()
    assert pt.verificar(conn, d[:-1] + ("0" if d[-1] != "0" else "1"), n, AHORA) == pt.INVALIDA


def test_un_desafio_inventado_por_el_cliente_es_invalido():
    """Aunque resuelva el trabajo, sin nuestra firma no vale. El desafío falso trae los bits de hoy y una fecha vigente A PROPÓSITO: así lo único que
    puede rechazarlo es la firma (con 1 bit lo rechazaba el chequeo de bits y la mutación de la firma sobrevivía)."""
    conn = dobles.ConexionFalsa()
    falso = f"v1.{int(AHORA.timestamp())}.0123456789abcdef.{politicas.PRUEBA_TRABAJO_BITS}.{'0' * 32}"
    assert pt.verificar(conn, falso, str(pt.resolver(falso)), AHORA) == pt.INVALIDA


def test_cambiar_los_bits_del_desafio_firmado_lo_invalida():
    conn = dobles.ConexionFalsa()
    d, _ = _con_solucion()
    partes = d.split(".")
    partes[3] = "1"
    facil = ".".join(partes)
    assert pt.verificar(conn, facil, str(pt.resolver(facil)), AHORA) == pt.INVALIDA


def test_la_forma_rota_es_invalida_y_no_levanta():
    conn = dobles.ConexionFalsa()
    for rota in ("basura", "v1.a.b.c.d", "v2.1.2.3.4", "v1." + "x" * 500):
        assert pt.verificar(conn, rota, "1", AHORA) == pt.INVALIDA
    d, _ = _con_solucion()
    for solucion in ("-1", "1.5", "abc", "9" * 20):
        assert pt.verificar(conn, d, solucion, AHORA) == pt.INVALIDA


def test_un_desafio_vencido_o_del_futuro_no_vale():
    conn = dobles.ConexionFalsa()
    d, n = _con_solucion()
    vence = timedelta(seconds=politicas.PRUEBA_TRABAJO_VENCE_SEGUNDOS)
    assert pt.verificar(conn, d, n, AHORA + vence + timedelta(seconds=1)) == pt.VENCIDA
    assert pt.verificar(conn, d, n, AHORA - timedelta(seconds=5)) == pt.VENCIDA
    assert pt.verificar(conn, d, n, AHORA + vence) is None


def test_un_desafio_de_menos_bits_que_los_de_hoy_se_rechaza(monkeypatch):
    conn = dobles.ConexionFalsa()
    d, n = _con_solucion(bits=8)
    monkeypatch.setattr(politicas, "PRUEBA_TRABAJO_BITS", 16)
    assert pt.verificar(conn, d, n, AHORA) == pt.INVALIDA


def test_el_desafio_no_lleva_nada_de_la_persona_ni_de_lo_buscado():
    d = pt.nuevo_desafio(AHORA)
    partes = d.split(".")
    assert partes[0] == "v1" and len(partes) == 5
    assert partes[1].isdigit() and len(partes[2]) == 16 and partes[3] == str(politicas.PRUEBA_TRABAJO_BITS)


def test_dos_desafios_nunca_son_iguales():
    assert len({pt.nuevo_desafio(AHORA) for _ in range(50)}) == 50


def test_la_clave_ya_no_sale_de_la_base(monkeypatch):
    """Con el código público, una clave derivada de la dirección de la base se adivina: cambiarla no toca las firmas."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://a/uno")
    d = pt.nuevo_desafio(AHORA)
    n = str(pt.resolver(d))
    monkeypatch.setenv("DATABASE_URL", "postgresql://a/otro")
    assert pt.verificar(dobles.ConexionFalsa(), d, n, AHORA) is None


def test_la_dificultad_se_cumple_bit_a_bit():
    """16 bits son dos bytes en cero; 12 son un byte y medio: el JavaScript hace la misma cuenta (`ceros`)."""
    d = pt.nuevo_desafio(AHORA, bits=12)
    n = pt.resolver(d)
    assert pt.empieza_con_ceros(d, n, 12)

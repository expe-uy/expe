"""B587, sumas del responsable del 30/10/2026 (18:55 a 18:58): el registro corto de TODA búsqueda (IP, subred, cadencia; sin nombre ni IUE), las alertas que lo conservan 90 días
y la marca por subred. Contra Postgres real y datos inventados (R5)."""
from datetime import datetime, timedelta

import pytest

import ataques
import metricas
import politicas
import registro_busquedas as rb
import sobre_sellado
import topes
from tests.test_integracion import base  # noqa: F401

AHORA = datetime(2099, 11, 3, 12, 0, tzinfo=politicas.TZ)
PRIVADA, PUBLICA = sobre_sellado.generar_par()
CABECERAS = {"User-Agent": "ua/1.0", "Accept": "*/*", "Cookie": "sesion=secreto"}
NOMBRES = {"apellidos": "Inventado Ejemplo", "nombres": "Ana"}


@pytest.fixture(autouse=True)
def avisos(monkeypatch):
    mandados = []
    monkeypatch.setattr(rb, "_avisar", mandados.append)
    return mandados


def _reg(base, ip="203.0.113.9", ahora=AHORA, resultado=200, tipo="edictos", prueba=True):
    return rb.registrar(base, ahora, ip, tipo, resultado, "ua/1.0", CABECERAS, prueba, clave=PUBLICA)


def _filas(base):
    return base.execute("select ip, subred, momento, intervalo_s, resultado, conservar_hasta, sobre from registro_busquedas order by id").fetchall()


# --- toda búsqueda deja una fila, sin nombre ni IUE --------------------------------------------------------------

def test_toda_busqueda_deja_una_fila_con_ip_subred_hora_cadencia_y_las_cabeceras_cifradas(base):
    assert _reg(base) and _reg(base, ahora=AHORA + timedelta(seconds=7, milliseconds=500), resultado=429)
    (ip, sub, momento, intervalo, resultado, conservar, sobre), (_, _, _, intervalo2, resultado2, *_) = _filas(base)
    assert (ip, sub, momento, intervalo, resultado, conservar) == ("203.0.113.9", "203.0.113.0/24", AHORA, None, 200, None)
    assert intervalo2 == 7.5 and resultado2 == 429, "el intervalo desde el pedido anterior de la MISMA IP"
    c = __import__("json").loads(sobre_sellado.abrir(PRIVADA, sobre))
    assert c == {"User-Agent": "ua/1.0", "Accept": "*/*"}, "las cabeceras van cifradas y sin cookies"


def test_el_registro_corto_no_guarda_el_nombre_ni_la_iue_en_ningun_lado(base):
    for tipo in ("edictos", "expediente"):
        _reg(base, tipo=tipo)
    volcado = " ".join(str(bytes(x) if isinstance(x, memoryview) else x) for f in base.execute("select * from registro_busquedas") for x in f).lower()
    assert "inventado" not in volcado and "ejemplo" not in volcado and "999-99999" not in volcado and "sesion=secreto" not in volcado
    cols = {r[0] for r in base.execute("select column_name from information_schema.columns where table_name = 'registro_busquedas'")}
    assert not ({"nombre", "nombres", "apellidos", "iue", "usuario_id", "suscripcion_id", "email"} & cols)


def test_sin_clave_publica_la_fila_se_guarda_igual_sin_las_cabeceras(base, tmp_path, monkeypatch):
    """Lo que el responsable pidió que «tendría que estar» es la IP; las cabeceras son lo que viaja cifrado."""
    monkeypatch.setattr(politicas, "ATAQUES_CLAVE_PUBLICA", str(tmp_path / "no-existe.pub"))
    assert rb.registrar(base, AHORA, "203.0.113.9", "edictos", 200, "ua", CABECERAS, True) is True
    assert _filas(base)[0][6] is None


def test_una_ip_de_otra_no_comparte_cadencia(base):
    _reg(base, ip="203.0.113.9")
    _reg(base, ip="203.0.113.10", ahora=AHORA + timedelta(seconds=3))
    assert _filas(base)[1][3] is None


# --- 48 horas, y 90 días si salta una alerta -----------------------------------------------------------------------

def test_a_las_48_horas_se_borra_y_antes_no(base):
    _reg(base)
    assert rb.borrar_vencidos(base, AHORA + timedelta(hours=politicas.HORAS_REGISTRO_BUSQUEDAS - 1)) == 0
    assert rb.borrar_vencidos(base, AHORA + timedelta(hours=politicas.HORAS_REGISTRO_BUSQUEDAS, minutes=1)) == 1


def test_con_una_alerta_las_filas_de_las_48_horas_sobreviven_y_se_borran_a_los_90_dias(base):
    _reg(base, ahora=AHORA - timedelta(hours=30))
    _reg(base, ahora=AHORA - timedelta(hours=60))          # fuera de las 48 horas: no se conserva
    assert rb.alertar(base, AHORA, rb.ALERTA_UMBRAL_DIA) is True
    tarde = AHORA + timedelta(hours=politicas.HORAS_REGISTRO_BUSQUEDAS + 5)
    assert rb.borrar_vencidos(base, tarde) == 1, "la de 60 horas se borró y la de 30 se conserva"
    assert len(_filas(base)) == 1
    assert rb.borrar_vencidos(base, AHORA + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA + 1)) == 1


def test_una_busqueda_que_llega_despues_de_la_alerta_el_mismo_dia_tambien_se_conserva(base):
    rb.alertar(base, AHORA, rb.ALERTA_CONEXION)
    _reg(base, ahora=AHORA + timedelta(hours=2))
    assert _filas(base)[0][5] is not None


def test_lo_marcado_denuncia_no_se_borra(base):
    _reg(base)
    base.execute("update registro_busquedas set denuncia = true")
    assert rb.borrar_vencidos(base, AHORA + timedelta(days=400)) == 0


def test_el_aviso_critico_sale_una_vez_por_dia_y_sin_ninguna_ip(base, avisos):
    _reg(base)
    assert rb.alertar(base, AHORA, rb.ALERTA_UMBRAL_DIA) is True
    assert rb.alertar(base, AHORA + timedelta(minutes=5), rb.ALERTA_CONEXION) is False
    assert len(avisos) == 1 and "203.0.113" not in avisos[0] and "umbral del dia" in avisos[0].replace("í", "i")
    assert rb.alertar(base, AHORA + timedelta(days=1), rb.ALERTA_UMBRAL_DIA) is True and len(avisos) == 2


def test_pasar_el_umbral_del_dia_dispara_la_alerta_en_el_30_y_no_en_el_29(base, avisos):
    for _ in range(politicas.MODO_REGISTRO_BUSQUEDAS_DIA - 1):
        topes.permitir_busqueda_nombre_dia(base, AHORA, avisar=lambda v: None)
    assert base.execute("select count(*) from registro_alertas").fetchone()[0] == 0
    topes.permitir_busqueda_nombre_dia(base, AHORA, avisar=lambda v: None)
    assert base.execute("select motivo from registro_alertas").fetchall() == [(rb.ALERTA_UMBRAL_DIA,)]


# --- una conexión que choca dispara la alerta -----------------------------------------------------------------------------------

def test_una_conexion_que_choca_contra_un_tope_dispara_la_alerta(base):
    _reg(base)
    ataques.observar(base, AHORA, "203.0.113.9", 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA, avisar=lambda m: None)
    assert base.execute("select motivo from registro_alertas").fetchall() == [(rb.ALERTA_CONEXION,)]
    assert _filas(base)[0][5] is not None, "la fila anterior pasó a conservarse"


# --- la subred --------------------------------------------------------------------------------------------------------------------------

def _buscar_desde(base, ips, ahora=AHORA):
    return [ataques.observar(base, ahora, ip, 200, None, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA, avisar=lambda m: None) for ip in ips]


def test_varias_ip_de_una_misma_24_pasan_el_umbral_y_la_subred_queda_marcada_sin_guardar_nombres(base):
    n = politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA
    ips = [f"203.0.113.{i + 1}" for i in range(n)]
    assert not any(_buscar_desde(base, ips)), "ninguna chocó contra su tope: «Ok b», sin choque no se guarda el nombre"
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == 0
    assert base.execute("select red from ataques_conexiones where hasta > %s", (AHORA,)).fetchall() == [("203.0.113.0/24",)]
    assert base.execute("select motivo from registro_alertas").fetchall() == [(rb.ALERTA_SUBRED,)]
    assert base.execute("select ultima_ip from ataques_conexiones where red = '203.0.113.0/24'").fetchone()[0] == ips[-1], "la última IP: la que hizo pasar el umbral"
    # la ÚLTIMA IP, la que la hizo pasar el umbral, queda en el registro corto —que la alerta conserva 90 días—
    # y desde ahí, un pedido de esa subred que CHOCA sí deja su sobre con IP
    assert ataques.observar(base, AHORA, "203.0.113.200", 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA, avisar=lambda m: None) is True
    assert base.execute("select ip, subred from ataques_pedidos").fetchall() == [("203.0.113.200", "203.0.113.0/24")]


def test_lo_mismo_con_una_48_en_ipv6(base):
    n = politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA
    ips = [f"2001:db8:1:{i:x}::1" for i in range(n)]          # bloques /64 distintos de una misma /48
    _buscar_desde(base, ips)
    assert base.execute("select red from ataques_conexiones where hasta > %s", (AHORA,)).fetchall() == [("2001:db8:1::/48",)]


def test_subredes_distintas_no_se_suman(base):
    """H7 (B594): antes afirmaba «ninguno devolvió True» y «cero filas de pedidos», que con «Ok b» son ciertas sumadas o no. Ahora mira lo que el código decide: las marcas y la alerta."""
    n = politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA
    ips = [f"203.0.{i % 2 + 113}.{i + 1}" for i in range(n)]       # la mitad en cada /24
    _buscar_desde(base, ips)
    assert base.execute("select count(*) from ataques_conexiones where red like '%/24'").fetchone()[0] == 0
    assert base.execute("select count(*) from registro_alertas where motivo = %s", (rb.ALERTA_SUBRED,)).fetchone()[0] == 0


def test_la_marca_de_subred_solo_registra_y_el_aviso_no_lleva_la_ip(base, avisos, monkeypatch):
    monkeypatch.setattr(rb, "_avisar", avisos.append)
    n = politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA
    for i in range(n):
        ataques.observar(base, AHORA, f"203.0.113.{i + 1}", 200, None, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA)
    assert len(avisos) == 2 and all("203.0.113" not in a for a in avisos)        # la alerta del día y la línea de la subred
    assert [a for a in avisos if "subred" in a], "el aviso de la subred"
    # NO CORTA (H20, B594): `observar` no tiene cómo cortar —devuelve si guardó una fila, no si dejar pasar— y la marca de subred no toca los topes que sí cortan.
    assert base.execute("select count(*) from topes_por_hora where clave like 'busqueda_nombre:%' or clave like 'edicto:%'").fetchone()[0] == 0


def test_con_el_tope_global_agotado_no_se_registra_a_nadie(base):
    """Llegar tarde no es atacar: ni siquiera cuenta para la subred."""
    n = politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA
    for i in range(n + 5):
        assert ataques.observar(base, AHORA, f"203.0.113.{i % 200 + 1}", 429, ataques.MOTIVO_TOPE_GLOBAL, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA) is False
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == 0
    assert base.execute("select count(*) from ataques_conexiones").fetchone()[0] == 0, "la subred no se marca por lo que cortó el tope global"


def test_una_busqueda_sin_prueba_de_trabajo_valida_no_cuenta_para_la_subred(base):
    n = politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA
    for i in range(n + 3):
        ataques.observar(base, AHORA, f"203.0.113.{i + 1}", 400, None, NOMBRES, CABECERAS, "ua", False, clave=PUBLICA)
    assert base.execute("select count(*) from ataques_conexiones where red like '%/24'").fetchone()[0] == 0, "sin prueba válida no hay subred marcada"


def test_la_subred_cuenta_por_dia(base):
    """H7 (B594): la cuenta de ayer no suma a la de hoy. Mira la marca, no el valor que devuelve `observar` (que con «Ok b» es False con o sin marca)."""
    n = politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA
    _buscar_desde(base, [f"203.0.113.{i + 1}" for i in range(n - 1)])
    _buscar_desde(base, ["203.0.113.250"], ahora=AHORA + timedelta(days=1))
    assert base.execute("select count(*) from ataques_conexiones where red like '%/24'").fetchone()[0] == 0


# --- la ruta -------------------------------------------------------------------------------------------------------------------------------

from tests.test_alta import montar, RepoFalso  # noqa: E402,F401  (fixture)
from tests.test_alta_edictos_resultado_primero import _buscar, archivo_con, puerta, ENTRADA  # noqa: E402,F401
from tests.test_alta_resultado_primero import _con_base_compartida  # noqa: E402


def test_la_ruta_registra_toda_salida_con_su_codigo_y_sin_el_nombre(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    vistos = []
    monkeypatch.setattr(rb, "registrar", lambda conn, ahora, ip, tipo, resultado, ua, cab, prueba, clave=None: vistos.append((tipo, resultado, prueba, repr((ua, cab)))) or True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cliente.post("/edictos/alta/buscar", data=_buscar())                              # 200
    cliente.post("/edictos/alta/buscar", data={**_buscar(), "apellidos": ""})        # sin nombre: 400
    malo = _buscar(); malo["solucion"] = "0"
    cliente.post("/edictos/alta/buscar", data=malo)                                    # prueba mala: 400
    assert [(t, r, p) for t, r, p, _ in vistos] == [("edictos", 200, True), ("edictos", 400, None), ("edictos", 400, False)]
    assert all("Inventado" not in x for *_, x in vistos)


def test_la_ruta_de_expedientes_tambien_se_registra_sin_la_iue(montar, monkeypatch):
    vistos = []
    monkeypatch.setattr(rb, "registrar", lambda conn, ahora, ip, tipo, resultado, *a, **k: vistos.append((tipo, resultado)) or True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cliente.post("/alta/buscar", data={"iue": ""})
    assert vistos and vistos[0][0] == "expediente"


def test_si_el_registro_corto_revienta_la_busqueda_contesta_igual(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(rb, "registrar", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no")))
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert cliente.post("/edictos/alta/buscar", data=_buscar()).status_code == 200


def test_mantenimiento_borra_el_registro_corto(base):
    """H20 (B594): antes buscaba el texto de la llamada en el fuente (pasaba con la llamada en un comentario). Ahora corre el barrido contra la base."""
    import mantenimiento
    _reg(base)
    mantenimiento.barrer(base, AHORA + timedelta(hours=politicas.HORAS_REGISTRO_BUSQUEDAS, minutes=5))
    assert _filas(base) == []


# --- la herramienta del responsable y el resumen -------------------------------------------------------------------------------------------

def test_la_herramienta_muestra_el_ritmo_por_ip_y_las_ip_por_subred_sin_ningun_nombre(tmp_path):
    import io
    from scripts import leer_ataques
    csv_ = tmp_path / "r.csv"
    csv_.write_text(
        "1,edictos,203.0.113.9,203.0.113.0/24,2099-11-03 12:00:00+00,,200,t,,f\n"
        "2,edictos,203.0.113.9,203.0.113.0/24,2099-11-03 12:00:02+00,2,429,t,2099-12-01 00:00:00+00,f\n"
        "3,edictos,203.0.113.10,203.0.113.0/24,2099-11-03 12:00:03+00,,200,t,,f\n")
    salida = io.StringIO()
    leer_ataques.cadencia(csv_, salida)
    t = salida.getvalue()
    assert "3 pedidos de 2 IP en 1 subredes; 1 conservados" in t and "203.0.113.9: 2 pedidos, intervalo mediano 2.0 s, códigos 200,429" in t
    assert "subred 203.0.113.0/24: 2 IP distintas" in t


def test_el_resumen_muestra_las_alertas_y_las_subredes_marcadas():
    from tests.test_resumen import SANOS, _capacidad
    s = _capacidad(conteos={**SANOS["conteos"], metricas.REGISTRO_ALERTA: 1, metricas.ATAQUE_SUBRED_MARCADA: 2})
    assert "alertas del registro de búsquedas" in s and "subredes marcadas" in s

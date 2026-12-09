"""B587 (30/10/2026): el registro de ataques a la búsqueda por nombre. EXCEPCIÓN A R8 decidida por el responsable. Contra Postgres real y datos inventados (R5)."""
import io
import json
from datetime import datetime, timedelta

import pytest

import ataques
import metricas
import politicas
import sobre_sellado
from scripts import leer_ataques
from tests.test_integracion import base  # noqa: F401

AHORA = datetime(2099, 11, 3, 12, 0, tzinfo=politicas.TZ)


@pytest.fixture(autouse=True)
def _sin_avisos_reales(monkeypatch):
    import registro_busquedas
    monkeypatch.setattr(registro_busquedas, "_avisar", lambda m: None)
PRIVADA, PUBLICA = sobre_sellado.generar_par()
IP = "203.0.113.9"
NOMBRES = {"apellidos": "Inventado Ejemplo", "nombres": "Ana"}
CABECERAS = {"User-Agent": "bot-malo/1.0", "Accept": "*/*", "Cookie": "sesion=secreto", "Authorization": "Bearer x"}


def _ver(base, ip=IP, ahora=AHORA, motivo=None, resultado=200, clave=PUBLICA, **kw):
    return ataques.observar(base, ahora, ip, resultado, motivo, NOMBRES, CABECERAS, "bot-malo/1.0", True, clave=clave, **kw)


def _filas(base):
    return base.execute("select ip, momento, user_agent, resultado, motivo, sobre from ataques_pedidos order by id").fetchall()


def _metrica(base, clave):
    return int(base.execute("select coalesce(sum(valor), 0) from metricas_diarias where clave = %s", (clave,)).fetchone()[0])


# --- el sobre ----------------------------------------------------------------------------------------

def test_el_sobre_se_abre_con_la_privada_y_con_ninguna_otra():
    sobre = sobre_sellado.sellar(PUBLICA, b"hola")
    assert sobre_sellado.abrir(PRIVADA, sobre) == b"hola"
    otra_priv, _ = sobre_sellado.generar_par()
    with pytest.raises(ValueError):
        sobre_sellado.abrir(otra_priv, sobre)


def test_un_sobre_alterado_no_se_abre_y_dos_sobres_iguales_no_se_parecen():
    sobre = bytearray(sobre_sellado.sellar(PUBLICA, b"hola"))
    sobre[-1] ^= 1
    with pytest.raises(ValueError):
        sobre_sellado.abrir(PRIVADA, bytes(sobre))
    assert sobre_sellado.sellar(PUBLICA, b"hola") != sobre_sellado.sellar(PUBLICA, b"hola")


# --- quién queda marcado ------------------------------------------------------------------------------

def test_una_conexion_que_no_choca_contra_nada_no_deja_ninguna_fila(base):
    assert _ver(base) is False
    assert _filas(base) == [] and base.execute("select count(*) from ataques_conexiones").fetchone()[0] == 0


@pytest.mark.parametrize("motivo", [ataques.MOTIVO_TOPE_IP_DIA])
def test_chocar_contra_un_tope_marca_la_conexion_y_guarda_ip_hora_ua_y_el_nombre_cifrado(base, motivo):
    assert _ver(base, motivo=motivo, resultado=429) is True
    (ip, momento, ua, resultado, mot, sobre), = _filas(base)
    assert (ip, momento, ua, resultado, mot) == (IP, AHORA, "bot-malo/1.0", 429, motivo)
    assert b"Inventado" not in bytes(sobre) and b"Ana" not in bytes(sobre), "el servidor no guarda el nombre en claro"
    c = json.loads(sobre_sellado.abrir(PRIVADA, sobre))
    assert ["apellidos", "Inventado Ejemplo"] in c["nombres"] and ["nombres", "Ana"] in c["nombres"]
    assert c["cabeceras"]["Accept"] == "*/*"
    assert "Cookie" not in c["cabeceras"] and "Authorization" not in c["cabeceras"], "las cookies de sesión no se guardan"


def test_despues_del_choque_solo_el_pedido_que_choca_deja_sobre_y_el_que_pasa_no(base):
    """«Ok b» (el responsable, 30/10/2026 21:07): el vecino honesto de una red marcada que PASA no deja su nombre."""
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    assert _ver(base, ahora=AHORA + timedelta(minutes=5)) is False
    assert [f[4] for f in _filas(base)] == [ataques.MOTIVO_TOPE_IP_DIA]
    assert _ver(base, ahora=AHORA + timedelta(minutes=9), motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429) is True
    assert [f[4] for f in _filas(base)] == [ataques.MOTIVO_TOPE_IP_DIA, ataques.MOTIVO_TOPE_IP_DIA]


def test_lo_anterior_al_choque_no_existe(base):
    _ver(base, ahora=AHORA - timedelta(minutes=5))
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    assert len(_filas(base)) == 1


def test_la_marca_vence_a_las_24_horas(base):
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    assert _ver(base, ahora=AHORA + timedelta(hours=politicas.ATAQUES_MARCA_HORAS, minutes=1)) is False


def test_otra_conexion_no_queda_marcada_por_lo_de_la_primera(base):
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    assert _ver(base, ip="198.51.100.7") is False and len(_filas(base)) == 1


def test_en_ipv6_se_marca_el_bloque_64_y_se_guarda_la_ip_completa(base):
    _ver(base, ip="2001:db8:1:2::1", motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    assert _ver(base, ip="2001:db8:1:2:ffff::9") is False, "pasó: no deja sobre"
    assert _ver(base, ip="2001:db8:1:2:ffff::9", motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429) is True
    assert [f[0] for f in _filas(base)] == ["2001:db8:1:2::1", "2001:db8:1:2:ffff::9"]


def test_las_pruebas_invalidas_marcan_solo_al_llegar_al_umbral_dentro_de_la_ventana(base):
    for i in range(politicas.ATAQUES_PRUEBAS_INVALIDAS_UMBRAL - 1):
        assert _ver(base, ahora=AHORA + timedelta(minutes=i), motivo=ataques.MOTIVO_PRUEBA, resultado=400) is False
    assert _filas(base) == []
    assert _ver(base, ahora=AHORA + timedelta(minutes=10), motivo=ataques.MOTIVO_PRUEBA, resultado=400) is True


def test_la_metrica_cuenta_una_conexion_marcada_por_pruebas_invalidas_y_una_sola_vez(base):
    """Verificador B381: la fila ya existía (la creó el conteo de pruebas) y la métrica no sumaba."""
    for i in range(politicas.ATAQUES_PRUEBAS_INVALIDAS_UMBRAL):
        _ver(base, ahora=AHORA + timedelta(minutes=i), motivo=ataques.MOTIVO_PRUEBA, resultado=400)
    assert _metrica(base, metricas.ATAQUE_CONEXION_MARCADA) == 1
    _ver(base, ahora=AHORA + timedelta(minutes=20), motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    assert _metrica(base, metricas.ATAQUE_CONEXION_MARCADA) == 1, "ya estaba marcada: no es otra"


def test_las_pruebas_invalidas_espaciadas_fuera_de_la_ventana_no_marcan(base):
    for i in range(politicas.ATAQUES_PRUEBAS_INVALIDAS_UMBRAL + 2):
        assert _ver(base, ahora=AHORA + timedelta(hours=2 * i), motivo=ataques.MOTIVO_PRUEBA, resultado=400) is False


def test_el_tope_global_no_marca_a_quien_llega_con_el_tope_agotado(base):
    """Con el tope del día agotado, cada persona honesta que llegue choca contra él: marcarla guardaría datos de gente que no atacó nada."""
    assert _ver(base, motivo=ataques.MOTIVO_TOPE_GLOBAL, resultado=429) is False
    assert base.execute("select count(*) from ataques_conexiones").fetchone()[0] == 0 and _filas(base) == []


def test_el_tope_global_marca_solo_si_responsable_prende_la_constante(base, monkeypatch):
    """Aun prendida la constante, el pedido que choca contra el global NO deja sobre (nunca se guarda el nombre por el global)."""
    monkeypatch.setattr(politicas, "ATAQUES_MARCA_POR_TOPE_GLOBAL", True)
    assert _ver(base, motivo=ataques.MOTIVO_TOPE_GLOBAL, resultado=429) is False
    assert base.execute("select count(*) from ataques_conexiones where red = '203.0.113.9'").fetchone()[0] == 1, "la conexión queda marcada"
    assert _filas(base) == []


# --- sin clave, no se guarda nada ----------------------------------------------------------------------

def test_sin_clave_publica_no_se_guarda_nada_y_se_cuenta(base, tmp_path, monkeypatch):
    monkeypatch.setattr(politicas, "ATAQUES_CLAVE_PUBLICA", str(tmp_path / "no-existe.pub"))
    assert ataques.observar(base, AHORA, IP, 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True) is False
    assert _filas(base) == [] and _metrica(base, metricas.ATAQUE_SIN_CLAVE) == 1


def test_la_clave_se_lee_del_archivo_configurado(base, tmp_path, monkeypatch):
    ruta = tmp_path / "ataques.pub"
    ruta.write_text(PUBLICA + "\n")
    monkeypatch.setattr(politicas, "ATAQUES_CLAVE_PUBLICA", str(ruta))
    assert ataques.observar(base, AHORA, IP, 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True) is True


def test_si_el_registro_revienta_el_pedido_sigue_y_no_se_loguea_el_nombre(base, caplog):
    assert ataques.observar(base, AHORA, IP, 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave="no-es-una-clave") is False
    assert "Inventado" not in caplog.text and "Ana" not in caplog.text.replace("Analy", "")


# --- aislamiento, borrado y nada en claro ------------------------------------------------------------------

def test_las_tablas_no_se_unen_con_cuentas_suscripciones_ni_nombres_vigilados(base):
    for tabla in ("ataques_pedidos", "ataques_conexiones"):
        fks = base.execute("select 1 from information_schema.table_constraints where table_name = %s and constraint_type = 'FOREIGN KEY'", (tabla,)).fetchall()
        assert fks == [], f"{tabla} no puede referenciar nada"
        cols = {r[0] for r in base.execute("select column_name from information_schema.columns where table_name = %s", (tabla,))}
        assert not ({"usuario_id", "suscripcion_id", "destino_id", "apellidos", "nombres", "nombre", "cabeceras", "email"} & cols)


def test_a_los_90_dias_se_borra_salvo_lo_marcado_denuncia(base):
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    _ver(base, ahora=AHORA + timedelta(minutes=1), motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    base.execute("update ataques_pedidos set denuncia = true where id = (select min(id) from ataques_pedidos)")
    antes = ataques.borrar_vencidos(base, AHORA + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA - 1))
    assert antes == 0 and len(_filas(base)) == 2
    n = ataques.borrar_vencidos(base, AHORA + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA + 1))
    assert n == 1 and [f[4] for f in _filas(base)] == [ataques.MOTIVO_TOPE_IP_DIA], "la denuncia se conserva"


def test_ningun_nombre_queda_en_claro_en_la_base_ni_en_las_metricas(base):
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    _ver(base, ahora=AHORA + timedelta(minutes=1))
    volcado = []
    for tabla in ("ataques_pedidos", "ataques_conexiones", "metricas_diarias"):
        volcado += [str(bytes(x) if isinstance(x, memoryview) else x) for fila in base.execute(f"select * from {tabla}") for x in fila]
    texto = " ".join(volcado).lower()
    assert "inventado" not in texto and "ejemplo" not in texto and "sesion=secreto" not in texto


def test_mantenimiento_borra_el_registro_vencido(base):
    """H20 (B594): corre el barrido contra la base y mira el hecho, no el fuente."""
    import mantenimiento
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    mantenimiento.barrer(base, AHORA + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA + 1))
    assert _filas(base) == []


# --- la herramienta del responsable ----------------------------------------------------------------------------------------

def test_la_herramienta_genera_la_clave_privada_solo_para_su_dueno_y_no_pisa_una_existente(tmp_path):
    assert leer_ataques.generar(tmp_path) == 0
    assert (tmp_path / "ataques.key").stat().st_mode & 0o777 == 0o600
    assert leer_ataques.generar(tmp_path) == 1, "pisarla dejaría ilegible lo guardado"
    assert sobre_sellado.abrir((tmp_path / "ataques.key").read_text().strip(), sobre_sellado.sellar((tmp_path / "ataques.pub").read_text().strip(), b"x")) == b"x"


def test_la_herramienta_lee_un_volcado_y_muestra_los_nombres_y_las_cabeceras(base, tmp_path):
    _ver(base, motivo=ataques.MOTIVO_TOPE_IP_DIA, resultado=429)
    (ip, momento, ua, resultado, mot, sobre), = _filas(base)
    csv_ = tmp_path / "v.csv"
    csv_.write_text(f'1,{ip},{momento.isoformat()},{ua},{resultado},{mot},t,f,{bytes(sobre).hex()}\n')
    (tmp_path / "k").write_text(PRIVADA + "\n")
    salida = io.StringIO()
    leer_ataques.leer(tmp_path / "k", csv_, salida)
    texto = salida.getvalue()
    assert IP in texto and "Inventado Ejemplo" in texto and "Accept: */*" in texto and "tope_ip_dia" in texto


# --- la ruta: cada salida avisa al registro con su motivo ---------------------------------------------------------------

from tests.test_alta import montar, RepoFalso  # noqa: E402,F401  (fixture)
from tests.test_alta_edictos_resultado_primero import _buscar, archivo_con, puerta, ENTRADA  # noqa: E402,F401
from tests.test_alta_resultado_primero import _con_base_compartida  # noqa: E402


@pytest.fixture
def vistos(monkeypatch):
    llamadas = []
    monkeypatch.setattr(ataques, "observar", lambda conn, ahora, ip, resultado, motivo=None, formulario=None, cabeceras=None, user_agent=None,
                        prueba_resuelta=None, clave=None: llamadas.append((resultado, motivo, formulario, prueba_resuelta)) or False)
    return llamadas


def test_la_ruta_avisa_al_registro_con_el_motivo_de_cada_salida(montar, puerta, archivo_con, vistos, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA", 1000)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    for _ in range(4):
        cliente.post("/edictos/alta/buscar", data=_buscar())
    assert [(r, m) for r, m, *_ in vistos] == [(200, None)] * 3 + [(429, ataques.MOTIVO_TOPE_IP_DIA)]
    assert vistos[0][2] == {"apellidos": "Inventado Ejemplo", "nombres": "Ana"} and vistos[0][3] is True


def test_una_prueba_de_trabajo_mala_avisa_al_registro_como_prueba_invalida(montar, puerta, archivo_con, vistos, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    datos = _buscar()
    datos["solucion"] = "0"
    cliente.post("/edictos/alta/buscar", data=datos)
    assert [(r, m, p) for r, m, _, p in vistos] == [(400, ataques.MOTIVO_PRUEBA, False)]


def test_si_el_registro_revienta_la_busqueda_contesta_igual(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)

    def roto(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(ataques, "observar", roto)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert cliente.post("/edictos/alta/buscar", data=_buscar()).status_code == 200


# --- el resumen diario ------------------------------------------------------------------------------------------

def test_el_resumen_muestra_lo_registrado_y_alerta_si_faltaba_la_clave():
    from tests.test_resumen import SANOS, _capacidad
    sano = _capacidad()
    assert "ataques" not in sano and "clave pública" not in sano, "sin ataques, el resumen no dice nada de esto"
    s = _capacidad(conteos={**SANOS["conteos"], metricas.ATAQUE_REGISTRADO: 7, metricas.ATAQUE_CONEXION_MARCADA: 2})
    assert "pedidos de ataques registrados" in s and "7 (2 conexiones marcadas)" in s and "ALERTA" not in s
    s = _capacidad(conteos={**SANOS["conteos"], metricas.ATAQUE_SIN_CLAVE: 3})
    assert "ALERTA: 3 pedidos de una conexión marcada NO se registraron porque falta la clave pública" in s


def test_la_faq_del_registro_dice_la_ip_las_48_horas_el_cifrado_y_los_dias_salen_de_la_constante():
    import textos
    r = " ".join(next(r for p, r in textos._CON_EDICTOS_PLANA if p == textos.PREGUNTA_ATAQUES).split())
    assert f"los borramos a las {politicas.HORAS_REGISTRO_BUSQUEDAS} horas" in r and "No guardamos el número de expediente ni el nombre que escribiste" in r
    assert f"conservamos {politicas.ATAQUES_DIAS_DE_VIDA} días lo de las últimas {politicas.HORAS_REGISTRO_BUSQUEDAS} horas" in r, "B592: la alerta por volumen alcanza a quien no hizo nada"
    assert "aunque sea una sola vez" in r and "Eso queda cifrado" in r and "el servidor no puede leerlo" in r
    assert "Si no llegás a esos límites, tu nombre no se guarda" in r and "lo comparten todas las personas que usan tu misma conexión" in r
    assert "Si hace falta para una denuncia, se conserva hasta que esta termine" in r


# --- cuarta pasada de seguridad (30/10/2026): techo, tope de filas y fallos que se ven ---------------------------------------------

def test_un_contenido_de_un_megabyte_queda_acotado_por_el_techo():
    grande = {"User-Agent": "x" * 1_000_000, "Accept": "y" * 500_000}
    dato = ataques._contenido(NOMBRES, grande)
    assert len(dato) <= politicas.ATAQUES_MAX_BYTES_SOBRE
    assert json.loads(dato)["nombres"] == [["apellidos", "Inventado Ejemplo"], ["nombres", "Ana"]], "los nombres, que son lo que se denuncia, siempre entran"


def test_un_contenido_normal_no_se_recorta():
    dato = json.loads(ataques._contenido(NOMBRES, {"Accept": "*/*", "User-Agent": "ua/1.0"}))
    assert dato["cabeceras"] == {"Accept": "*/*", "User-Agent": "ua/1.0"}


def test_una_cabecera_enorme_en_un_pedido_real_deja_un_sobre_chico(base):
    ataques.observar(base, AHORA, IP, 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, {"X": "z" * 2_000_000}, "ua", True, clave=PUBLICA)
    sobre = base.execute("select sobre from ataques_pedidos").fetchone()[0]
    assert len(bytes(sobre)) < politicas.ATAQUES_MAX_BYTES_SOBRE + 200


def test_n_mas_uno_pedidos_marcados_dejan_como_mucho_n_filas_y_el_resto_se_cuenta(base):
    n = politicas.ATAQUES_MAX_FILAS_MARCA
    ataques.observar(base, AHORA, IP, 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA)
    for i in range(n + 5):
        ataques.observar(base, AHORA + timedelta(seconds=i + 1), IP, 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA)
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == n
    assert _metrica(base, metricas.ATAQUE_NO_GRABADO) == 6, "los que no entraron se cuentan: el resumen avisa de los huecos"


def test_el_tope_de_filas_vale_tambien_para_una_subred(base):
    n = politicas.ATAQUES_MAX_FILAS_MARCA
    base.execute("insert into ataques_conexiones (red, marcada_at, hasta) values ('203.0.113.0/24', %s, %s)", (AHORA, AHORA + timedelta(hours=24)))
    for i in range(n + 3):
        ataques.observar(base, AHORA + timedelta(seconds=i), f"203.0.113.{i % 250 + 1}", 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", False, clave=PUBLICA)
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == n


def test_una_insercion_que_falla_suma_no_grabado(base, monkeypatch):
    def roto(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(ataques.sobre_sellado, "sellar", roto)
    assert ataques.observar(base, AHORA, IP, 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA) is False
    assert _metrica(base, metricas.ATAQUE_NO_GRABADO) == 1


def test_el_resumen_alerta_si_no_se_pudo_grabar():
    from tests.test_resumen import SANOS, _capacidad
    s = _capacidad(conteos={**SANOS["conteos"], metricas.ATAQUE_NO_GRABADO: 4})
    assert "ALERTA: 4 pedidos de una conexión marcada NO se guardaron" in s and "huecos" in s
    assert "NO se guardaron" not in _capacidad()


# --- «Ok b»: el nombre solo de lo que chocó (el responsable, 30/10/2026 21:07) --------------------------------------------------------------

def test_desde_una_red_marcada_el_pedido_que_pasa_no_deja_sobre_y_el_que_choca_si(base):
    base.execute("insert into ataques_conexiones (red, marcada_at, hasta) values ('203.0.113.0/24', %s, %s)", (AHORA, AHORA + timedelta(hours=24)))
    assert ataques.observar(base, AHORA, "203.0.113.5", 200, None, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA) is False
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == 0
    assert ataques.observar(base, AHORA, "203.0.113.5", 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA) is True
    sobre = base.execute("select sobre from ataques_pedidos").fetchone()[0]
    assert ["apellidos", "Inventado Ejemplo"] in json.loads(sobre_sellado.abrir(PRIVADA, sobre))["nombres"]


def test_el_tope_global_agotado_no_guarda_el_nombre_ni_siquiera_en_una_red_marcada(base):
    """Verificador B381: con el día agotado cada persona honesta choca contra el tope global; su nombre no se guarda."""
    base.execute("insert into ataques_conexiones (red, marcada_at, hasta) values ('203.0.113.0/24', %s, %s)", (AHORA, AHORA + timedelta(hours=24)))
    assert ataques.observar(base, AHORA, "203.0.113.5", 429, ataques.MOTIVO_TOPE_GLOBAL, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA) is False
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == 0


def test_una_marca_con_un_pedido_denuncia_no_vence_a_los_90_dias_y_conserva_la_ultima_ip(base):
    ataques._marcar(base, "203.0.113.0/24", AHORA, "203.0.113.77")
    ataques.observar(base, AHORA, "203.0.113.5", 429, ataques.MOTIVO_TOPE_IP_DIA, NOMBRES, CABECERAS, "ua", True, clave=PUBLICA)
    base.execute("update ataques_pedidos set denuncia = true")
    ataques.borrar_vencidos(base, AHORA + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA + 5))
    assert base.execute("select ultima_ip from ataques_conexiones where red = '203.0.113.0/24'").fetchone() == ("203.0.113.77",)
    base.execute("update ataques_pedidos set denuncia = false")
    ataques.borrar_vencidos(base, AHORA + timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA + 5))
    assert base.execute("select count(*) from ataques_conexiones where red = '203.0.113.0/24'").fetchone()[0] == 0, "sin denuncia, la marca vence"


def test_B605_chocar_contra_el_cupo_por_hora_no_marca_ni_guarda_el_nombre(base):
    """El responsable (31/10/2026 08:53, «ok»): el cupo por hora es del sistema entero y no de quien lo gasta, como el tope global del día. Choca contra él quien llega tarde,
    no quien abusa: marcarlo guardaría el nombre sellado de gente que no atacó nada."""
    assert politicas.ATAQUES_MARCA_POR_CUPO_HORA is False
    assert _ver(base, motivo=ataques.MOTIVO_TOPE_CUPO, resultado=429) is False
    assert _filas(base) == [] and base.execute("select count(*) from ataques_conexiones").fetchone()[0] == 0
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == 0


def test_B605_con_la_marca_por_cupo_prendida_marca_pero_igual_no_guarda_el_nombre(base, monkeypatch):
    monkeypatch.setattr(politicas, "ATAQUES_MARCA_POR_CUPO_HORA", True)
    assert _ver(base, motivo=ataques.MOTIVO_TOPE_CUPO, resultado=429) is False
    assert base.execute("select count(*) from ataques_conexiones").fetchone()[0] == 1
    assert base.execute("select count(*) from ataques_pedidos").fetchone()[0] == 0, "el cupo no está entre los motivos que guardan el nombre"

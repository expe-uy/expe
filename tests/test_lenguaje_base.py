"""B402 tramo 2: el registro del conteo del lenguaje contra Postgres real. Nada del caso llega a las tablas."""
import logging
from datetime import date

import pytest

import lenguaje
import politicas
from tests.test_integracion import base  # noqa: F401

LUNES = date(2099, 1, 5)
FORMULA = "se cita a la parte para que conteste dentro del plazo"


def _conteo(texto=FORMULA):
    return lenguaje.contar(texto)


def _fila(conn, fuente="edictos"):
    return conn.execute("select veces, fuentes_distintas, texto from lenguaje_formulas where fuente = %s", (fuente,)).fetchone()


def test_el_texto_se_guarda_recien_con_cinco_fuentes_distintas(base):
    conteo = _conteo()
    assert conteo[1], "la oración de prueba tiene que ser una fórmula"
    for i in range(1, politicas.FUENTES_PARA_GUARDAR_FORMULA + 1):
        lenguaje.registrar(base, LUNES, "movimientos", conteo, True)
        veces, fuentes, texto = _fila(base, "movimientos")
        assert (veces, fuentes) == (i, i)
        assert (texto is not None) == (i >= politicas.FUENTES_PARA_GUARDAR_FORMULA)


def test_los_decretos_suman_veces_y_nunca_fuentes(base):
    conteo = _conteo()
    for _ in range(politicas.FUENTES_PARA_GUARDAR_FORMULA + 2):
        lenguaje.registrar(base, LUNES, "decretos", conteo, False)
    veces, fuentes, texto = _fila(base, "decretos")
    assert veces == politicas.FUENTES_PARA_GUARDAR_FORMULA + 2
    assert fuentes == 0 and texto is None


def test_las_palabras_se_suman_por_semana_y_fuente(base):
    lenguaje.registrar(base, LUNES, "edictos", _conteo(), True)
    lenguaje.registrar(base, LUNES, "edictos", _conteo(), True)
    assert base.execute("select veces from lenguaje_palabras where palabra = 'plazo' and fuente = 'edictos'").fetchone()[0] == 2


def test_las_tablas_no_tienen_ninguna_columna_de_persona(base):
    columnas = {c for (c,) in base.execute(
        "select column_name from information_schema.columns where table_name in ('lenguaje_palabras', 'lenguaje_formulas')")}
    for prohibida in ("usuario_id", "suscripcion_id", "token", "iue", "expediente_id", "edicto", "unidad", "hash"):
        assert not any(prohibida in c for c in columnas), prohibida


def test_un_nombre_no_llega_a_ninguna_tabla(base):
    lenguaje.registrar(base, LUNES, "edictos", lenguaje.contar("se cita a zzqxwv para que conteste dentro del plazo"), True)
    todo = " ".join(str(f) for t in ("lenguaje_palabras", "lenguaje_formulas") for f in base.execute(f"select * from {t}").fetchall())
    assert "zzqxwv" not in todo


def test_una_fuente_desconocida_se_rechaza(base):
    with pytest.raises(ValueError):
        lenguaje.registrar(base, LUNES, "otra", _conteo(), True)


def test_apagado_no_cuenta_nada(base, monkeypatch):
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", False)
    assert lenguaje.registrar_seguro(base, FORMULA, "edictos", True) is False
    assert base.execute("select count(*) from lenguaje_formulas").fetchone()[0] == 0


def test_prendido_cuenta(base, monkeypatch):
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    assert lenguaje.registrar_seguro(base, FORMULA, "edictos", True) is True
    assert base.execute("select count(*) from lenguaje_formulas").fetchone()[0] == 1


def test_un_error_no_rompe_y_loguea_solo_la_clase(base, monkeypatch, caplog):
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    base.execute("drop table lenguaje_formulas")
    with caplog.at_level(logging.ERROR):
        assert lenguaje.registrar_seguro(base, FORMULA, "edictos", True) is False
    assert "UndefinedTable" in caplog.text
    assert "se cita" not in caplog.text


def test_el_interruptor_rechaza_valores_raros():
    assert politicas._lenguaje_activo({}) is False
    assert politicas._lenguaje_activo({"LENGUAJE_ACTIVO": "1"}) is True
    with pytest.raises(RuntimeError):
        politicas._lenguaje_activo({"LENGUAJE_ACTIVO": "si"})


# --- los tres puntos de conteo ---------------------------------------------------------------------------------------------------------

COMUN = "se cita a la parte para que conteste dentro del plazo"


def _paginas(i, nombre="ZZQXWV INVENTADO"):
    """Una publicación sintética: la oración común, una con un nombre y una IUE inventada (R5), y una cédula inventada."""
    return [(0, f"{COMUN}.\nCítase a {nombre} por el plazo de 10 días.\nI.U.E. 999-99999/2099, edicto {i}, cédula 1.234.567-8.\n"
                f"Edicto Nro. {i} - Aviso Nro. {i}\n")]


def _volcado(conn):
    return " ".join(str(f) for t in ("lenguaje_palabras", "lenguaje_formulas") for f in conn.execute(f"select * from {t}").fetchall())


def test_cinco_publicaciones_dejan_la_formula_y_ninguna_cosa_del_caso(base, monkeypatch, tmp_path):
    import archivo_edictos
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    for i in range(1, 5):
        archivo_edictos.escribir_derivados(tmp_path, date(2099, 1, 4 + i), _paginas(i), conn=base)
    assert _fila(base)[2] is None, "con cuatro publicaciones todavía no hay texto"
    archivo_edictos.escribir_derivados(tmp_path, date(2099, 1, 9), _paginas(5), conn=base)
    # B645: de los edictos se guarda huella y conteo, NUNCA el texto, ni con cinco fuentes.
    assert _fila(base) == (5, 5, None)
    volcado = _volcado(base).lower()
    for ajeno in ("zzqxwv", "999-99999", "1.234.567", "inventado"):
        assert ajeno not in volcado, ajeno


def test_regenerar_derivados_no_vuelve_a_contar(base, monkeypatch, tmp_path):
    import archivo_edictos
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    archivo_edictos.escribir_derivados(tmp_path, date(2099, 1, 5), _paginas(1), conn=None)
    assert base.execute("select count(*) from lenguaje_formulas").fetchone()[0] == 0


def test_apagado_las_tres_fuentes_no_cuentan_nada(base, monkeypatch, tmp_path):
    import archivo_edictos
    from tests import test_integracion as ti
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", False)
    archivo_edictos.escribir_derivados(tmp_path, date(2099, 1, 5), _paginas(1), conn=base)
    ti._alta(base)
    ti._corrida(base, monkeypatch, ti.HISTORIAL)
    base.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    ti._corrida(base, monkeypatch, ti.HISTORIAL + [ti.NUEVO])
    lenguaje.registrar_seguro(base, COMUN, "decretos", False)
    assert base.execute("select (select count(*) from lenguaje_palabras) + (select count(*) from lenguaje_formulas)").fetchone()[0] == 0


def test_los_movimientos_nuevos_se_cuentan_una_vez_por_expediente(base, monkeypatch):
    from tests import test_integracion as ti
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    ti._alta(base)
    ti._corrida(base, monkeypatch, ti.HISTORIAL)
    base.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    ti._corrida(base, monkeypatch, ti.HISTORIAL + [ti.NUEVO])
    assert base.execute("select count(*) from lenguaje_palabras where fuente = 'movimientos'").fetchone()[0] > 0


def test_el_reporte_semanal_lista_el_texto_y_cuenta_las_que_no_lo_tienen(base):
    from scripts import lenguaje_semanal
    conteo = _conteo()
    for _ in range(politicas.FUENTES_PARA_GUARDAR_FORMULA):
        lenguaje.registrar(base, LUNES, "movimientos", conteo, True)
    otra = lenguaje.contar("el plazo de la parte es de diez dias")
    lenguaje.registrar(base, LUNES, "movimientos", otra, True)
    salida = "\n".join(lenguaje_semanal.reporte(base, LUNES))
    assert COMUN in salida
    assert "el plazo de la parte" not in salida
    assert "1 fórmulas más sin texto todavía, con 1 apariciones" in salida
    assert "palabras distintas" in salida


def test_la_linea_del_resumen_cuenta_palabras_y_formulas(base, monkeypatch):
    import metricas
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    assert lenguaje.registrar_seguro(base, COMUN, "decretos", False)
    hoy = {c: v for c, v in base.execute("select clave, valor from metricas_diarias").fetchall()}
    assert hoy[metricas.LENGUAJE_FORMULAS] == 1
    assert hoy[metricas.LENGUAJE_PALABRAS] == len(COMUN.split())


def test_una_publicacion_que_ya_estaba_leida_no_se_cuenta_otra_vez(base, monkeypatch, tmp_path):
    import archivo_edictos as ae
    import edictos
    recibidas = []
    monkeypatch.setattr(ae, "guardar_texto", lambda carpeta, fecha, datos, conn=None: recibidas.append(conn))
    monkeypatch.setattr(ae, "se_puede_abrir", lambda d: True)
    monkeypatch.setattr(edictos, "titulos_desconocidos", lambda d: 0)
    monkeypatch.setattr(edictos, "entradas_de_pdf", lambda d: [])

    class Cliente:
        pedidos = 0

        def publicacion(self, fecha):
            return ae.LEIDA, 7, b"%PDF"

    hoy = date(2099, 1, 5)
    ae.bajar_dia(base, Cliente(), tmp_path, date(2099, 1, 4), hoy)
    ae.bajar_dia(base, Cliente(), tmp_path, date(2099, 1, 4), hoy)
    assert recibidas == [base, None]


def test_dos_lotes_del_mismo_expediente_son_una_sola_fuente(base, monkeypatch):
    from tests import test_integracion as ti
    visto = []
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    monkeypatch.setattr(lenguaje, "registrar_seguro", lambda conn, texto, fuente, unidad_nueva, **k: visto.append((fuente, unidad_nueva)))
    ti._alta(base)
    ti._corrida(base, monkeypatch, ti.HISTORIAL)
    base.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    ti._corrida(base, monkeypatch, ti.HISTORIAL + [ti.NUEVO])
    assert visto == [("movimientos", True), ("movimientos", False)]


def test_b645_el_texto_de_un_edicto_no_se_guarda_ni_con_muchas_fuentes(base):
    for _ in range(politicas.FUENTES_PARA_GUARDAR_FORMULA * 3):
        lenguaje.registrar(base, LUNES, "edictos", _conteo(), True)
    veces, fuentes, texto = _fila(base)
    assert (veces, fuentes) == (15, 15) and texto is None
    assert base.execute("select count(*) from lenguaje_formulas where fuente = 'edictos' and texto is not null").fetchone()[0] == 0

"""B596, la parte de calidad (hallazgos H de un informe interno, no publicado): un test por hallazgo arreglado."""
import politicas
import http.server
import pathlib
import re
import threading
from datetime import date

import pytest

import calendario
import prueba_de_trabajo as pt
from tests.test_integracion import base  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]


# --- H6: la feria mayor se lee de su constante ---------------------------------------------------------------------------------------------

def test_H6_la_feria_mayor_sale_de_sus_constantes_y_no_de_numeros_escritos_a_mano(monkeypatch):
    """`resumen/calendario_vencido.py` manda a corregir `FERIA_MAYOR_DESDE`; si nadie la lee, quien obedece cambia una constante muerta y los días hábiles siguen con la feria vieja."""
    monkeypatch.setattr(calendario, "FERIA_MAYOR_DESDE", (20, 12))
    monkeypatch.setattr(calendario, "FERIA_MAYOR_HASTA", (28, 1))
    ferias = calendario.ferias_ordinarias(2100)
    assert ferias[2] == (date(2100, 12, 20), date(2101, 1, 28))
    assert ferias[0] == (date(2099, 12, 20), date(2100, 1, 28))


def test_H6_sin_tocar_nada_la_feria_mayor_sigue_siendo_del_25_de_diciembre_al_31_de_enero():
    assert calendario.ferias_ordinarias(2100)[2] == (date(2100, 12, 25), date(2101, 1, 31))
    assert calendario.ferias_ordinarias(2100)[0] == (date(2099, 12, 25), date(2100, 1, 31))


# --- H3: los estados del Poder Judicial tienen UNA definición ----------------------------------------------------------------------------

def test_H3_el_bot_no_tiene_una_copia_de_los_estados():
    """Una copia de los estados en el bot es la segunda definición que H3 sacó: se usan los de `worker.reglas`."""
    from bot import sesion
    assert not hasattr(sesion, "ESTADO_OK") and not hasattr(sesion, "ESTADO_RESERVA")


@pytest.mark.parametrize("escrito", ["DATOS DEL EXPEDIENTE", "Datos del Expediente", "  datos del   expediente ", "DATOS DEL EXPEDIÉNTE"])
def test_H3_un_estado_escrito_distinto_se_reconoce_igual_que_en_el_worker(escrito):
    """Si el Poder Judicial contesta «Datos del Expediente», el worker sigue andando; el bot y la web no pueden decirle a la persona que su número no existe."""
    from bot import sesion
    assert sesion.estado_ok(escrito), escrito
    assert not sesion.estado_reserva(escrito)


def test_H3_la_reserva_y_lo_desconocido_se_distinguen_y_none_no_rompe():
    from bot import sesion
    assert sesion.estado_reserva("el expediente mantiene reserva") and not sesion.estado_ok("el expediente mantiene reserva")
    for raro in (None, "", "otra cosa"):
        assert not sesion.estado_ok(raro) and not sesion.estado_reserva(raro), raro


def test_H3_el_bot_y_la_web_no_comparan_el_estado_exacto_contra_el_literal():
    """La comparación exacta fue el bug: se prohíbe en el código que habla con la persona."""
    patron = re.compile(r"(==|!=)\s*(bot_sesion\.|sesion\.)?ESTADO_(OK|RESERVA)\b")
    ofensores = []
    for f in [*sorted((RAIZ / "bot").glob("*.py")), *sorted((RAIZ / "web").glob("*.py"))]:
        for n, linea in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if patron.search(linea) and not linea.lstrip().startswith("#"):
                ofensores.append(f"{f.name}:{n}: {linea.strip()[:80]}")
    assert not ofensores, ofensores


# --- H9: la prueba de trabajo del navegador se prueba contra la del servidor ------------------------------------------------------------

DESAFIO_FIJO, SOLUCION_FIJA = "vector.fijo.b596", 5476      # SHA-256 con exactamente 12 bits en cero al principio


def test_H9_el_vector_fijo_tiene_exactamente_12_bits_en_cero():
    """Con `empieza_con_ceros` roto el test viejo (que buscaba la primera solución con la misma función) también pasaba; esto fija la cuenta bit a bit."""
    assert pt.empieza_con_ceros(DESAFIO_FIJO, SOLUCION_FIJA, 12) is True
    assert pt.empieza_con_ceros(DESAFIO_FIJO, SOLUCION_FIJA, 11) is True
    assert pt.empieza_con_ceros(DESAFIO_FIJO, SOLUCION_FIJA, 13) is False
    assert pt.empieza_con_ceros(DESAFIO_FIJO, SOLUCION_FIJA, 16) is False


def test_H9_el_navegador_resuelve_el_mismo_desafio_que_acepta_el_servidor():
    """El script real, en Chromium, con un desafío real de 12 bits: la solución que escribe tiene que ser LA MISMA que busca Python. Si la cuenta de `ceros` del navegador se desfasara
    un bit, cada búsqueda real sería INVÁLIDA, y a las cinco seguidas la conexión queda marcada como ataque (14.5)."""
    from playwright.sync_api import sync_playwright

    # FIJO, y elegido para que la primera solución de 11 bits (1857), la de 12 (11203) y la de 13 (29395) sean tres números distintos: con un desafío al azar, una cuenta desfasada
    # un bit coincide por casualidad la mitad de las veces y la mutación pasaba sin que ningún test se pusiera rojo.
    desafio = "navegador.fijo.b5966.12"
    pagina = ("<!doctype html><meta charset=utf-8><form data-prueba-de-trabajo method=post action=/x>"
              f"<input name=desafio value='{desafio}'><input name=solucion value=''><p id=estado-busqueda data-espera=espera data-error=error></p>"
              "<button type=submit>Buscar</button></form><script src=/prueba_de_trabajo.js></script>")
    js = (RAIZ / "web" / "static" / "prueba_de_trabajo.js").read_bytes()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            cuerpo, tipo = (js, "application/javascript") if self.path.endswith(".js") else (pagina.encode(), "text/html")
            self.send_response(200); self.send_header("Content-Type", tipo); self.send_header("Content-Length", str(len(cuerpo))); self.end_headers(); self.wfile.write(cuerpo)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            try:
                nav = pw.chromium.launch()
            except Exception as e:  # noqa: BLE001 - sin Chromium (el CI de GitHub no lo instala) el test se saltea, como los demás que usan el navegador
                pytest.skip(f"B596: no hay Chromium instalado: {type(e).__name__}")
            pag = nav.new_page()
            pag.goto(f"http://127.0.0.1:{srv.server_port}/")
            pag.evaluate("(() => { HTMLFormElement.prototype.submit = function () { window.__solucion = this.elements.solucion.value; }; })()")
            pag.click("button[type=submit]")
            pag.wait_for_function("window.__solucion !== undefined", timeout=60000)
            solucion = pag.evaluate("window.__solucion")
            nav.close()
    finally:
        srv.shutdown()
    assert solucion.isdigit(), solucion
    assert pt.empieza_con_ceros(desafio, int(solucion), 12), "el servidor rechazaría lo que el navegador resolvió"
    assert int(solucion) == 11203 == pt.resolver(desafio), "la primera solución del navegador es la primera que encuentra Python (y la de 12 bits exactos)"


# --- H11: la consulta de los movimientos de un aviso tiene UNA definición ----------------------------------------------------------------

def test_H11_la_pagina_del_aviso_usa_la_misma_consulta_que_el_aviso(monkeypatch):
    """El docstring de la web decía que es lo que hace que el enlace muestre «la resolución que ese mail anunciaba»; con el SQL copiado, tocar una copia los separaba."""
    from sender import repositorio as sender_repo
    from web import repositorio as web_repo
    llamadas = []
    monkeypatch.setattr(sender_repo, "movimientos_del_lote", lambda *a: llamadas.append(a) or ["fila"])
    assert web_repo.movimientos_del_lote("conn", 7, "2026-09-10", "UTC", "optin") == ["fila"]
    assert llamadas == [("conn", 7, "2026-09-10", "UTC", "optin")]
    import inspect
    assert "select" not in inspect.getsource(web_repo.movimientos_del_lote).lower(), "sin una segunda copia del SQL"


# --- H13: la alerta de atraso del archivo no cuenta días negativos -----------------------------------------------------------------------

def test_H13_con_el_atraso_pasado_del_plazo_la_alerta_manda_a_llenar_a_mano_y_no_dice_quedan_negativos(monkeypatch):
    import politicas
    from resumen import job
    from tests.test_resumen import datos
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    pasado = " ".join(job.cuerpo(datos(edictos_atraso=politicas.DIAS_PONERSE_AL_DIA_EDICTOS + 2)).split())
    assert "Quedan -" not in pasado and "Quedan 0" not in pasado
    assert "se llena a mano con `llenar`" in pasado
    dentro = " ".join(job.cuerpo(datos(edictos_atraso=politicas.DIAS_ATRASO_ARCHIVO_ALERTA + 1)).split())
    assert f"Quedan {politicas.DIAS_PONERSE_AL_DIA_EDICTOS - politicas.DIAS_ATRASO_ARCHIVO_ALERTA - 1} días" in dentro


# --- H10: si los avisos de edictos o los recordatorios fallan, el sender no sale con 0 -----------------------------------------------------

def _correr_main_del_sender(monkeypatch, edictos=None, recordatorios=None):
    import sys

    from sender import envio

    class Conexion:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def rollback(self):
            pass

    for k, v in (("DATABASE_URL", "postgresql://falsa/x"), ("BASE_URL", "https://expe.com.uy"), ("REMITENTE", "avisos@expe.com.uy")):
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(sys, "argv", ["envio", "--dry-run"])
    monkeypatch.setattr(envio.enlaces, "revisar_base_url", lambda: None)
    monkeypatch.setattr(envio.psycopg, "connect", lambda *a, **k: Conexion())
    monkeypatch.setattr(envio, "correr", lambda *a, **k: {})

    def _levanta(*a, **k):
        raise RuntimeError("falla de prueba")
    monkeypatch.setattr(envio.sender_edictos, "correr", _levanta if edictos else (lambda *a, **k: {}))
    monkeypatch.setattr(envio.sender_recordatorios, "correr", _levanta if recordatorios else (lambda *a, **k: {}))
    monkeypatch.setattr(envio.sender_confirmar, "correr", lambda *a, **k: {})
    return envio.main()


def test_H10_si_fallan_los_avisos_de_edictos_el_sender_sale_con_1_y_no_con_0(monkeypatch):
    assert _correr_main_del_sender(monkeypatch, edictos=True) == 1


def test_H10_si_fallan_los_recordatorios_el_sender_sale_con_1(monkeypatch):
    assert _correr_main_del_sender(monkeypatch, recordatorios=True) == 1


def test_H10_sin_fallos_el_sender_sigue_saliendo_con_0(monkeypatch):
    assert _correr_main_del_sender(monkeypatch) == 0


# --- H15: el día se corta con la zona de Montevideo, no con la de la máquina ni la de la sesión de la base ---------------------------------

def test_H15_hoy_es_el_dia_de_montevideo_aunque_en_utc_ya_sea_el_siguiente(monkeypatch):
    """Entre las 21:00 y las 24:00 de Montevideo, un servidor en UTC ya está en el día siguiente: la vigencia del calendario, de `hola@` y de los recursos vencía tres horas antes."""
    from datetime import datetime, timezone

    import fechas
    import politicas

    class Reloj(datetime):
        @classmethod
        def now(cls, tz=None):
            utc = datetime(2026, 11, 4, 1, 30, tzinfo=timezone.utc)           # 22:30 del 03/11 en Montevideo
            return utc.astimezone(tz) if tz else utc.replace(tzinfo=None)

    monkeypatch.setattr(fechas, "datetime", Reloj)
    assert fechas.hoy() == date(2026, 11, 3)
    assert Reloj.now().date() == date(2026, 11, 4), "lo que habría dado la zona de la máquina"
    assert str(politicas.TZ) == "America/Montevideo"


def test_H15_ningun_modulo_de_produccion_corta_el_dia_con_la_zona_de_la_maquina():
    patron = re.compile(r"\bdate\.today\(\)|datetime\.date\.today\(\)|datetime\.now\(\)\.date\(\)")
    ofensores = []
    for f in sorted(RAIZ.rglob("*.py")):
        partes = f.relative_to(RAIZ).parts
        if partes[0] in ("tests", "scripts", "informes", "docs", "local") or ".venv" in partes or partes[:2] == ("db", "migraciones") or "__pycache__" in partes:
            continue
        for n, linea in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if patron.search(linea) and not linea.lstrip().startswith("#"):
                ofensores.append(f"{f.relative_to(RAIZ)}:{n}: {linea.strip()[:80]}")
    assert not ofensores, ofensores


def test_H15_con_la_sesion_de_la_base_en_utc_un_tipo_visto_a_las_22_30_de_montevideo_sale_en_el_dia_de_montevideo(base):
    from resumen import repositorio
    conn = base
    conn.execute("set time zone 'UTC'")
    conn.execute("insert into tipos_desconocidos (tipo, primera_vez) values ('Tipo Inventado', '2026-11-04 01:30+00')")   # 22:30 del 03/11 en Montevideo
    assert [f["tipo"] for f in repositorio.tipos_desconocidos_nuevos(conn, date(2026, 11, 3))] == ["Tipo Inventado"]
    assert repositorio.tipos_desconocidos_nuevos(conn, date(2026, 11, 4)) == []


def test_H15_el_retardo_de_publicacion_cuenta_los_dias_de_montevideo(base):
    from resumen import repositorio
    conn = base
    conn.execute("set time zone 'UTC'")
    exp = conn.execute("insert into expedientes (iue, iue_original) values ('999-99999/2099', '999-99999/2099') returning id").fetchone()[0]
    conn.execute("insert into movimientos (expediente_id, fecha, tipo, hash, historico, visto_at) values (%s, '2026-11-03', 'Decreto', 'h-b596-15', false, '2026-11-04 01:30+00')", (exp,))
    fila = repositorio.retardo_de_publicacion(conn, date(2026, 11, 4))
    assert fila["n"] == 1 and fila["minimo"] == 0 and fila["maximo"] == 0, "visto a las 22:30 del 03/11 en Montevideo, publicado el 03/11: retardo 0, no 1"


# --- H16: dos lecturas de PDF que fallan ya no se ven igual que el caso normal ---------------------------------------------------------------

def test_H16_titulos_desconocidos_devuelve_none_y_loguea_la_clase_si_el_pdf_no_se_lee(caplog):
    import logging

    import edictos
    with caplog.at_level(logging.WARNING, logger="edictos"):
        assert edictos.titulos_desconocidos(b"esto no es un pdf") is None
    assert any("no se pudieron leer los títulos" in r.getMessage() for r in caplog.records)
    assert not any("esto no es un pdf" in r.getMessage() for r in caplog.records), "solo la clase del error, nunca el contenido"


def test_H16_fichas_devuelve_none_si_no_se_puede_extraer_y_no_una_lista_vacia():
    import edictos
    import resultado_edictos
    assert resultado_edictos.fichas(b"no es un pdf", date(2099, 1, 5), 1, edictos.PorNombre("Inventado", "Ana")) is None


# --- H19: duplicaciones chicas y topes copiados -----------------------------------------------------------------------------------------------

def test_H19_apagar_edictos_tiene_una_sola_definicion(monkeypatch):
    from bot import repositorio as bot_repo
    from web import repositorio as web_repo
    llamadas = []
    monkeypatch.setattr(bot_repo, "apagar_edictos", lambda *a: llamadas.append(a))
    web_repo.apagar_edictos("conn", 7, 9)
    assert llamadas == [("conn", 7, 9)]
    import inspect
    assert "delete from" not in inspect.getsource(web_repo.apagar_edictos), "sin una segunda copia del SQL"


def test_H19_bloquear_destino_tiene_una_sola_definicion():
    from sender import edictos, repositorio
    assert edictos.bloquear_destino is repositorio.bloquear_destino


def test_H19_los_topes_por_defecto_salen_de_politicas_y_no_son_copias_de_un_numero():
    import inspect

    import politicas
    from sender import edictos, recordatorios, repositorio
    from worker import repositorio as worker_repo
    for f in (repositorio.reclamar, edictos.reclamar, edictos.correr, recordatorios.correr):
        assert inspect.signature(f).parameters["limite"].default == politicas.MAX_ENVIOS_POR_CORRIDA, f.__module__ + "." + f.__name__
        # y que NO sea un número escrito que hoy coincide por casualidad: se mira la firma en el fuente
        firma = inspect.getsource(f).split("):")[0] if f.__name__ != "correr" else inspect.getsource(f).split("\n    ")[0]
        assert not re.search(r"limite=\d", firma), f.__module__ + "." + f.__name__
    assert inspect.signature(worker_repo.expedientes_a_chequear).parameters["limite"].default == politicas.MAX_EXPEDIENTES_POR_CORRIDA


def test_H19_la_faq_de_los_recordatorios_nombra_cada_aviso_que_existe():
    """La FAQ dice «una semana, un día o una hora antes» y el test de B580 la fija literal: un cuarto tipo de aviso no ponía nada en rojo. Ahora las claves de `audiencias_db.ANTES`, sus rótulos y la FAQ se cruzan."""
    import audiencias_db
    import textos
    assert set(audiencias_db.ANTES) == set(textos.AUDIENCIA_ANTES)
    faq = " ".join(r for _, _, r in textos._FAQ if "una semana, un día o una hora antes" in r).lower()
    assert faq, "la FAQ de los recordatorios no está"
    for rotulo in textos.AUDIENCIA_ANTES.values():
        assert rotulo.removesuffix(" antes").lower() in faq, rotulo

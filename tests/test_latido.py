"""B544 (27/10/2026): el latido externo de cada timer (`latido.py`) y su conexión a las units.

Ningún test sale a la red: el pedido HTTP es un doble que anota la URL. La clave de prueba es inventada.
LO QUE NO CUBRE: el servicio real (Healthchecks.io), que se verá la primera vez que el responsable cree los chequeos; ni que `$SERVICE_RESULT` llegue a `ExecStopPost` en el systemd del
servidor (es una variable documentada de systemd, no probada acá porque la Mac no tiene systemd).
"""
import datetime
import json
import logging
import pathlib
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import latido  # noqa: E402

CLAVE = "clave-inventada-0123"
AHORA = datetime.datetime(2026, 10, 28, 8, 0)


class Http:
    def __init__(self, falla=None):
        self.pedidos, self.falla = [], falla

    def __call__(self, url, timeout=None):
        self.pedidos.append((url, timeout))
        if self.falla:
            raise self.falla


def _entorno(**extra):
    return {latido.VARIABLE: CLAVE, **extra}


def test_un_exito_pega_a_la_url_del_chequeo_con_un_tiempo_maximo(tmp_path):
    http = Http()
    assert latido.pingear("expe-worker.service", "success", _entorno(), http, AHORA, tmp_path / "e.json") == "ok"
    assert http.pedidos == [(f"https://hc-ping.com/{CLAVE}/expe-worker", latido.TIMEOUT)]
    assert latido.TIMEOUT <= 5


@pytest.mark.parametrize("resultado", ["exit-code", "timeout", "signal", "core-dump", "watchdog", "start-limit-hit", "resources"])
def test_cualquier_resultado_que_no_sea_exito_pega_a_fail(tmp_path, resultado):
    http = Http()
    latido.pingear("expe-vigia.service", resultado, _entorno(), http, AHORA, tmp_path / "e.json")
    assert http.pedidos[0][0] == f"https://hc-ping.com/{CLAVE}/expe-vigia/fail"


def test_sin_clave_no_hace_ningun_pedido(tmp_path):
    http = Http()
    assert latido.pingear("expe-worker.service", "success", {}, http, AHORA, tmp_path / "e.json") == "sin-clave"
    assert latido.pingear("expe-worker.service", "success", {latido.VARIABLE: "   "}, http, AHORA, tmp_path / "e.json") == "sin-clave"
    assert http.pedidos == []


def test_sin_clave_lo_dice_una_sola_vez_por_dia(tmp_path, caplog):
    estado = tmp_path / "e.json"
    with caplog.at_level(logging.WARNING, logger="latido"):
        for _ in range(5):
            latido.pingear("expe-edictos-pedidas.service", "success", {}, Http(), AHORA, estado)
    assert len([r for r in caplog.records if "falta HEALTHCHECKS_PING_KEY" in r.message]) == 1
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="latido"):
        latido.pingear("expe-edictos-pedidas.service", "success", {}, Http(), AHORA + datetime.timedelta(days=1), estado)
    assert any("falta HEALTHCHECKS_PING_KEY" in r.message for r in caplog.records), "al día siguiente vuelve a decirlo"


def test_un_error_de_red_no_levanta_ni_cambia_el_resultado_y_no_filtra_la_clave(tmp_path, caplog):
    """El mensaje de una excepción de `requests` lleva la URL entera, y la URL lleva la clave: solo se registra la clase."""
    falla = RuntimeError(f"HTTPSConnectionPool: https://hc-ping.com/{CLAVE}/expe-worker timed out")
    with caplog.at_level(logging.DEBUG, logger="latido"):
        assert latido.pingear("expe-worker.service", "success", _entorno(), Http(falla), AHORA, tmp_path / "e.json") == "error-de-red"
    assert caplog.records and CLAVE not in caplog.text and "hc-ping" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_la_clave_nunca_sale_en_un_log_ni_en_la_salida(tmp_path, caplog, capsys):
    with caplog.at_level(logging.DEBUG, logger="latido"):
        latido.pingear("expe-worker.service", "success", _entorno(), Http(), AHORA, tmp_path / "e.json")
        latido.pingear("expe-worker.service", "exit-code", _entorno(), Http(ValueError(CLAVE)), AHORA, tmp_path / "e.json")
        latido.pingear("raro", "success", _entorno(), Http(), AHORA, tmp_path / "e.json")
    salida = capsys.readouterr()
    assert CLAVE not in caplog.text + salida.out + salida.err


@pytest.mark.parametrize("unidad", ["", None, "worker", "../expe-worker", "expe-worker.service/../x", "otra-unit.service", "expe-.service", "EXPE-worker", "expe-worker;rm"])
def test_un_nombre_de_unit_que_no_se_reconoce_no_arma_ninguna_url(tmp_path, unidad):
    http = Http()
    assert latido.pingear(unidad, "success", _entorno(), http, AHORA, tmp_path / "e.json") == "unidad-invalida"
    assert http.pedidos == []


def test_el_nombre_del_chequeo_es_el_de_la_unit_con_o_sin_sufijo():
    assert latido.nombre_de("expe-edictos-noche.service") == "expe-edictos-noche" == latido.nombre_de("expe-edictos-noche")


def test_main_sale_cero_aunque_todo_falle(monkeypatch, tmp_path):
    monkeypatch.delenv(latido.VARIABLE, raising=False)
    monkeypatch.setenv("LATIDO_ESTADO", str(tmp_path / "e.json"))
    assert latido.main(["latido", "expe-worker.service"]) == 0
    assert latido.main(["latido"]) == 0
    monkeypatch.setattr(latido, "pingear", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("roto")))
    assert latido.main(["latido", "expe-worker.service"]) == 0, "un latido roto no puede cambiar el resultado de nadie"


# --- las units -----------------------------------------------------------------------------------------------------------------------------------

UNITS = RAIZ / "despliegue" / "systemd"
LINEA = "ExecStopPost=-/opt/expe/.venv/bin/python -m latido %n"


def test_las_diez_units_con_timer_terminan_con_el_latido_y_ninguna_otra():
    con_timer = sorted(t.stem for t in UNITS.glob("expe-*.timer"))
    assert len(con_timer) == 13  # B561 sumó expe-recursos; B558 sumó expe-dump; el parte de la noche, expe-actividad (el nombre del test conserva «diez»: lo ancla el catálogo)
    for nombre in con_timer:
        assert LINEA in (UNITS / f"{nombre}.service").read_text().splitlines(), nombre
    for otra in ("expe-web", "expe-telegram"):
        assert "latido" not in (UNITS / f"{otra}.service").read_text(), f"{otra} es continua: no tiene corridas que latir"
    assert "latido" not in (UNITS / "expe-caido@.service").read_text(), "el aviso de caída no late: no hay a quién avisarle de que falló"


def test_el_latido_no_puede_cambiar_el_resultado_de_la_unit():
    """El `-` delante del comando hace que un fallo del latido se ignore."""
    assert LINEA.startswith("ExecStopPost=-")


def test_cada_nombre_de_chequeo_sale_de_una_unit_que_existe_y_es_valido():
    for t in UNITS.glob("expe-*.timer"):
        assert latido.nombre_de(f"{t.stem}.service") == t.stem

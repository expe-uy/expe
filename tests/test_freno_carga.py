"""B373 (b): el freno de la prueba de carga. Con tareas de juguete y relojes inyectados."""
import pathlib
import sys
import threading
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import freno_carga  # noqa: E402


def _tarea_que_cuenta(estado, duracion=0.02):
    def t():
        with estado["cerrojo"]:
            estado["vuelo"] += 1
            estado["max"] = max(estado["max"], estado["vuelo"])
        time.sleep(duracion)
        with estado["cerrojo"]:
            estado["vuelo"] -= 1
    return t


def _estado():
    return {"cerrojo": threading.Lock(), "vuelo": 0, "max": 0}


def test_nunca_hay_mas_tareas_en_vuelo_que_el_limite():
    e = _estado()
    r = freno_carga.correr_con_freno([_tarea_que_cuenta(e) for _ in range(30)], 3, 30)
    assert r["lanzadas"] == 30 and r["terminadas"] == 30 and r["errores"] == 0
    assert r["motivo"] == "terminó"
    assert 1 <= e["max"] <= 3, f"llegaron a {e['max']} a la vez"


def test_el_corte_por_tiempo_deja_de_lanzar():
    e = _estado()
    r = freno_carga.correr_con_freno([_tarea_que_cuenta(e, 0.05) for _ in range(1000)], 2, 0.3)
    assert "corte por tiempo" in r["motivo"] and r["lanzadas"] < 1000
    assert r["terminadas"] == r["lanzadas"], "lo que salió se espera"


def test_el_corte_por_salud_para_a_la_primera_respuesta_negativa():
    e = _estado()
    respuestas = iter([True, True, False])
    r = freno_carga.correr_con_freno([_tarea_que_cuenta(e, 0.05) for _ in range(500)], 2, 30,
                                     salud=lambda: next(respuestas), cada_segundos=0.05)
    assert "corte por salud" in r["motivo"] and "no contestó" in r["motivo"]
    assert r["lanzadas"] < 500


def test_no_poder_preguntar_la_salud_no_es_que_este_bien():
    def explota():
        raise ConnectionError("sin red")
    r = freno_carga.correr_con_freno([lambda: None] * 50, 2, 30, salud=explota, cada_segundos=0.01)
    assert "corte por salud" in r["motivo"] and "ConnectionError" in r["motivo"]
    assert r["lanzadas"] == 0, "con la salud en duda no se lanza nada"


def test_los_errores_de_las_tareas_se_cuentan_y_no_paran_la_prueba():
    def mala():
        raise RuntimeError("falla de prueba")
    r = freno_carga.correr_con_freno([mala, lambda: None, mala], 2, 30)
    assert r["lanzadas"] == 3 and r["errores"] == 2 and r["motivo"] == "terminó"


def test_una_tarea_trabada_no_cuelga_el_freno():
    suelta = threading.Event()
    t0 = time.monotonic()
    r = freno_carga.correr_con_freno([lambda: suelta.wait(30)], 1, 30, espera_final=0.3)
    suelta.set()
    assert time.monotonic() - t0 < 5
    assert "no terminaron" in r["motivo"]


def test_un_limite_invalido_se_rechaza():
    with pytest.raises(ValueError):
        freno_carga.correr_con_freno([], 0, 1)


def test_una_pregunta_de_salud_colgada_no_cuelga_el_freno():
    """Verificador, 19/10/2026: `salud()` sin tope colgaba el freno y el corte por tiempo con él."""
    suelta = threading.Event()
    t0 = time.monotonic()
    r = freno_carga.correr_con_freno([lambda: None] * 20, 2, 30, salud=lambda: suelta.wait(60),
                                     cada_segundos=0.01, segundos_salud=0.2)
    suelta.set()
    assert time.monotonic() - t0 < 5
    assert "no contestó en 0.2 s" in r["motivo"] and r["lanzadas"] == 0


def test_una_tarea_trabada_no_retiene_el_proceso_al_salir():
    """Los hilos son daemon: el intérprete no espera a una tarea que nunca termina."""
    import subprocess
    codigo = (f"import sys, threading; sys.path.insert(0, {str(pathlib.Path(freno_carga.__file__).parent)!r})\n"
              "import freno_carga\n"
              "e = threading.Event()\n"
              "r = freno_carga.correr_con_freno([lambda: e.wait(600)], 1, 30, espera_final=0.2)\n"
              "print(r['motivo'])\n")
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, timeout=30)
    assert time.monotonic() - t0 < 10, "el proceso quedó colgado al salir"
    assert "no terminaron" in p.stdout

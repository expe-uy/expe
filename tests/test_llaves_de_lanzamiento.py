"""Las llaves de lanzamiento: el bot público y el alta por web prendidos (B698), y las otras tres quedan como antes.

B707 (bandeja 17/11/2026 13:35, corrección del responsable 13:31): se cierra solo el correo hasta que tenga lo que tiene
Telegram; Telegram se sigue anunciando. Es el estado que la portada ya tiene armado (`PORTADA_POR_AHORA`). Se prenden en su función (el valor sin la variable de prueba), no fijando la constante: así la puerta de prueba
sigue exigiendo una base de prueba. Las otras tres llaves no se tocan con el lanzamiento: `ALTA_RESULTADO_PRIMERO` sigue
prendido por su constante, y `EDICTOS_ACTIVO` y `LENGUAJE_ACTIVO` siguen dependiendo del entorno de producción.
"""
import pathlib
import re

import pytest

import politicas

RAIZ = pathlib.Path(__file__).resolve().parent.parent
LLAVES = ("ALTA_WEB_ACTIVA", "BOT_PUBLICO", "EDICTOS_ACTIVO")
SIN_ENTORNO = {}


def llaves_fijadas(fuente):
    """Las llaves asignadas a un literal (True, False, 1…) en vez de a su función. `EDICTOS_ACTIVO` se asigna en tupla."""
    fijadas = []
    for llave in LLAVES:
        for m in re.finditer(rf"^{llave}\b[^=\n]*=\s*(.*)$", fuente, re.M):
            valor = m.group(1).split("#")[0].strip()
            if not re.match(r"_\w+\(", valor):
                fijadas.append((llave, valor))
    return fijadas


def test_el_detector_encuentra_una_llave_fijada_en_true():
    assert llaves_fijadas("ALTA_WEB_ACTIVA = True  # lanzamiento\n") == [("ALTA_WEB_ACTIVA", "True")]
    assert llaves_fijadas("BOT_PUBLICO = True\n") == [("BOT_PUBLICO", "True")]
    assert llaves_fijadas("EDICTOS_ACTIVO, EDICTOS_PRENDIDO_EL = True, None\n")
    assert llaves_fijadas("ALTA_WEB_ACTIVA = _alta_web_prendida()\nBOT_PUBLICO = _bot_publico()\nEDICTOS_ACTIVO, X = _prendido()\n") == []


def test_las_llaves_se_asignan_desde_su_funcion_y_no_fijadas():
    fuente = (RAIZ / "politicas.py").read_text(encoding="utf-8")
    for llave in LLAVES:
        assert re.search(rf"^{llave}\b", fuente, re.M), f"{llave} ya no se asigna en politicas.py: el test no vigila nada"
    assert llaves_fijadas(fuente) == [], "una llave está fijada en un literal: se prende en su función, no en la constante"


def test_el_bot_publico_y_el_alta_por_web_estan_prendidos():
    assert politicas._bot_publico(SIN_ENTORNO) is True
    assert politicas._alta_web_prendida(SIN_ENTORNO) is True


@pytest.mark.parametrize("funcion, variable", [
    (politicas._alta_web_prendida, "ALTA_WEB_ACTIVA_PRUEBA"),
    (politicas._bot_publico, "BOT_PUBLICO_PRUEBA"),
])
def test_la_puerta_de_prueba_sigue_exigiendo_una_base_de_prueba(funcion, variable):
    with pytest.raises(RuntimeError, match="base de prueba"):
        funcion({variable: "1", "DATABASE_URL": "postgresql:///expe"})
    with pytest.raises(RuntimeError, match="solo acepta 1"):
        funcion({variable: "si"})
    assert funcion({variable: "1", "DATABASE_URL": "postgresql:///expe_test"}) is True


def test_las_otras_tres_llaves_quedan_como_antes_del_lanzamiento():
    assert politicas.ALTA_RESULTADO_PRIMERO_EN_PRODUCCION is True
    assert politicas._alta_resultado_primero(SIN_ENTORNO) is True
    assert politicas._prendido(SIN_ENTORNO) == (False, None)
    assert politicas._lenguaje_activo(SIN_ENTORNO) is False
    assert politicas._lenguaje_activo({"LENGUAJE_ACTIVO": "1"}) is True

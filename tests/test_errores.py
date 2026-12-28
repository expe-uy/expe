"""De una excepción de base no sale el valor que la hizo fallar: una vez el log quedó con un nombre buscado junto al `usuario_id`
(R8). El nombre del test es inventado y se arma al correr (R5).
"""
import logging
import pathlib
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import errores  # noqa: E402
from fuentes import lineas_de_docstring  # noqa: E402

CENTINELA = "Inventad" + "ez Nombreinventado"


def test_una_excepcion_que_no_es_de_base_se_loguea_entera():
    """La otra dirección: filtrar todo dejaría sin diagnóstico lo que no tiene
    por qué traer valores, y una verificación que grita por nada se deja de
    escuchar (14.3). El límite está escrito en el módulo."""
    try:
        raise ValueError("un mensaje que sí tiene que verse")
    except ValueError as e:
        salida = errores.traza(e)
    assert "un mensaje que sí tiene que verse" in salida


# --- Y LO QUE HACE QUE LA REGLA NO DEPENDA DE ACORDARSE ---------------
#
# El filtro no sirve si alguien vuelve a escribir `log.exception` en el próximo
# manejador: la regla la sostiene esto, no el módulo.
FUERA = ("tests", "scripts", "local", ".venv", "docs", ".git")
PROHIBIDO = ("log.exception(", "logger.exception(", "exc_info=True")


def _modulos_de_produccion():
    for f in sorted(RAIZ.rglob("*.py")):
        partes = f.relative_to(RAIZ).parts
        if any(p in FUERA for p in partes):
            continue
        yield f


def test_ningun_modulo_de_produccion_loguea_una_excepcion_por_su_cuenta():
    """En producción todo pasa por `errores.loguear`: `log.exception` y `exc_info=True` imprimen el `DETAIL` con valores. Quedan
    afuera `tests/`, `scripts/` y `local/`.
    """
    malos = []
    for f in _modulos_de_produccion():
        texto = f.read_text(encoding="utf-8", errors="replace")
        # LOS DOCSTRINGS NO SON CÓDIGO, y este módulo NOMBRA la forma prohibida para explicarla: un filtro por `#` no los
        # ve (el caso). La función es la misma que usa el escaneo de límites muertos (14.4).
        docs = lineas_de_docstring(texto)
        for n, linea in enumerate(texto.split("\n"), start=1):
            if linea.lstrip().startswith("#") or n in docs:
                continue          # Un comentario que lo NOMBRA para explicarlo
            for forma in PROHIBIDO:
                if forma in linea:
                    malos.append(f"{f.relative_to(RAIZ)}:{n}: {forma}")
    assert not malos, (
        "estas líneas loguean la excepción entera, y el mensaje de una de base "
        "trae el DETAIL con los valores (B370, R8). Van por `errores.loguear`:\n  "
        + "\n  ".join(malos))


def test_la_lista_de_prohibidos_no_puede_quedar_vacia():
    """La forma de arriba al revés: con `PROHIBIDO = ()` el test no busca nada y
    pasa en verde, o sea que la regla se desactiva sin que se note (14.3, y lo
    mismo que el test de esperar por nombre)."""
    assert set(PROHIBIDO) >= {"log.exception(", "exc_info=True"}, PROHIBIDO

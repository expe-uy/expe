"""B647 (05/11/2026): LA CAÍDA DEL DUODÉCIMO. `politicas.py:599` usaba `datetime.now(TZ)` sin importar `datetime`, en la rama que solo corre con `EDICTOS_ACTIVO_PRODUCCION` puesta: una variable que existe en
`/etc/expe/env` de producción y en NINGÚN test ni en el CI. `expe-web` y `expe-telegram` murieron al importar `politicas` con un `NameError`, y la suite y el CI dieron verde (14.1: el camino de producción no es el que se prueba).

Tres cosas, una por cada forma en que se escapó:
1. la rama que falló, con su test (fecha pasada y fecha futura);
2. un control de nombres sin definir sobre TODO el código de producción (`pyflakes`): lo hubiera visto sin ejecutar nada;
3. el arranque con el ENTORNO DE PRODUCCIÓN: se importan `web.app` y `telegram.adaptador` con cada variable que lee `politicas.py` en un valor válido de producción, y la lista de variables sale del código: una nueva obliga a decir cuál es su valor.
"""
import ast
import os
import pathlib
import re
import subprocess
import sys
from datetime import date, timedelta

import pytest

import politicas

RAIZ = pathlib.Path(__file__).resolve().parents[1]


# --- 1. la rama que se cayó ------------------------------------------------------------------------------------------------------------------

def test_edictos_activo_produccion_con_fecha_pasada_prende_y_dice_desde_cuando():
    assert politicas._prendido({"EDICTOS_ACTIVO_PRODUCCION": "2026-09-17"}) == (True, date(2026, 9, 17))


def test_edictos_activo_produccion_con_fecha_futura_es_un_error_dicho_y_no_un_nameerror():
    manana = (date.today() + timedelta(days=2)).isoformat()
    with pytest.raises(RuntimeError, match="fecha futura"):
        politicas._prendido({"EDICTOS_ACTIVO_PRODUCCION": manana})


def test_edictos_activo_produccion_con_fecha_mal_escrita_es_un_error_dicho():
    with pytest.raises(RuntimeError, match="AAAA-MM-DD"):
        politicas._prendido({"EDICTOS_ACTIVO_PRODUCCION": "17/09/2026"})


# --- 2. nombres sin definir en todo el código de producción -------------------------------------------------------------------------------

CARPETAS_FUERA = {"tests", "scripts", "informes", "docs", ".venv", ".git", "local", "datos", "node_modules", "__pycache__"}


def _archivos_de_produccion():
    for ruta in sorted(RAIZ.rglob("*.py")):
        partes = set(ruta.relative_to(RAIZ).parts[:-1])
        if not partes & CARPETAS_FUERA and not any(p.startswith(".") for p in partes):
            yield ruta


def nombres_sin_definir(fuente, nombre="<fuente>"):
    from pyflakes import checker, messages
    arbol = ast.parse(fuente, filename=nombre)
    malos = (messages.UndefinedName, messages.UndefinedLocal, messages.UndefinedExport)
    return [(m.lineno, m.message % m.message_args) for m in checker.Checker(arbol, filename=nombre).messages if isinstance(m, malos)]


def test_ningun_archivo_de_produccion_usa_un_nombre_que_no_define():
    sueltos = {}
    for ruta in _archivos_de_produccion():
        malos = nombres_sin_definir(ruta.read_text(encoding="utf-8"), str(ruta))
        if malos:
            sueltos[str(ruta.relative_to(RAIZ))] = malos
    assert not sueltos, f"nombres sin definir (un NameError que solo salta cuando corre esa rama): {sueltos}"


def test_el_control_ve_el_nameerror_que_tumbo_el_duodecimo():
    """El control tiene que ponerse rojo con la línea que no se probó: `datetime` sin importar dentro de una rama."""
    viejo = ("from datetime import date\n\ndef prendido(produccion):\n    if produccion:\n"
             "        if date.fromisoformat(produccion) > datetime.now(TZ).date():\n            raise RuntimeError('futura')\n")
    assert [m for _, m in nombres_sin_definir(viejo)] == ["undefined name 'datetime'", "undefined name 'TZ'"]
    assert nombres_sin_definir("import os\nprint(os.sep)\n") == []


# --- 3. el arranque con el entorno de producción ------------------------------------------------------------------------------------------

# Cada variable que lee `politicas.py`, con un valor válido DE PRODUCCIÓN. Las `*_PRUEBA` son del banco y en producción no existen. Valores inventados: nada de `/etc/expe/env` real.
VALORES_DE_PRODUCCION = {
    "EDICTOS_ACTIVO_PRODUCCION": "2026-09-17",
    "EDICTOS_PROCESOS": "2",
    "LENGUAJE_ACTIVO": "1",
    "ATAQUES_CLAVE_PUBLICA_ARCHIVO": "/ruta/que/no/existe/ataques.pub",
    "EXPE_CODIGO_PUBLICADO": "1",
    "EXPE_CODIGO_URL": "https://example.org/expe",
    "EXPE_LLANO_IA": "1",
    "EXPE_INICIO_CON_CODIGO": "1",
}
SOLO_DEL_BANCO = {
    "DATABASE_URL",
    "EDICTOS_SIN_LIMITES_PRUEBA", "EDICTOS_MESES_PRUEBA", "EDICTOS_ACTIVO_PRUEBA", "BOT_USUARIO_PRUEBA", "BOT_PUBLICO_PRUEBA",
    "ALTA_WEB_ACTIVA_PRUEBA", "ALTA_RESULTADO_PRIMERO_PRUEBA",
}


def variables_que_lee_politicas():
    texto = (RAIZ / "politicas.py").read_text(encoding="utf-8")
    return set(re.findall(r'(?:entorno\.get|os\.environ\.get|environ\.get|getenv)\(\s*"([A-Z][A-Z0-9_]+)"', texto)) | set(
        re.findall(r'(?:os\.environ|entorno)\[\s*"([A-Z][A-Z0-9_]+)"', texto))


def test_cada_variable_que_lee_politicas_tiene_su_valor_de_produccion_o_es_del_banco():
    """Una variable nueva en `politicas.py` obliga a decir acá cuál es su valor válido de producción (o que es solo del banco): si no, su rama de producción no se prueba nunca."""
    sin_clasificar = variables_que_lee_politicas() - set(VALORES_DE_PRODUCCION) - SOLO_DEL_BANCO
    assert not sin_clasificar, f"variables de politicas.py sin su valor de producción en este test: {sorted(sin_clasificar)}"
    assert set(VALORES_DE_PRODUCCION) <= variables_que_lee_politicas()


def _entorno_de_produccion():
    from bases import dsn_de_prueba
    entorno = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")}
    entorno.update(VALORES_DE_PRODUCCION)
    entorno["DATABASE_URL"] = dsn_de_prueba(RAIZ)
    entorno["BASE_URL"] = "https://ejemplo.invalido"
    entorno["TELEGRAM_TOKEN"] = "123456:token-de-prueba"
    # Con `EXPE_LLANO_IA=1`, la web no arranca sin la clave (`llano_ia.exigir_clave`); la lee el entorno, no `politicas`.
    entorno["ANTHROPIC_API_KEY"] = "sk-" + "ant-" + "de-mentira-0123456789"
    entorno["PYTHONDONTWRITEBYTECODE"] = "1"
    return entorno


@pytest.mark.parametrize("modulo", ["politicas", "web.app", "telegram.adaptador", "worker.chequeo", "sender.envio", "resumen.job", "tanda_edictos"])
def test_el_modulo_se_importa_con_el_entorno_de_produccion(modulo):
    r = subprocess.run([sys.executable, "-c", f"import {modulo}"], cwd=RAIZ, env=_entorno_de_produccion(), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"{modulo} no se importa con el entorno de producción:\n{r.stderr[-1500:]}"

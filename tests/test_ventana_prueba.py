"""
La ventana reducida para la prueba del flow (R8, 15/09/2026): solo en meses,
solo con una base de prueba, y los textos siguen al valor. Corre en un proceso
aparte porque la ventana se fija al importar `politicas`. No se conecta a
ninguna base: el nombre sale del DSN.
"""

import os
import pathlib
import subprocess
import sys

import pytest

pytest.importorskip("psycopg")

RAIZ = pathlib.Path(__file__).resolve().parent.parent
LEER = ("import politicas, textos\n"
        "print(politicas.MESES_NOMBRE_EDICTOS, politicas.DIAS_NOMBRE_EDICTOS,\n"
        "      politicas.MESES_ARCHIVO_EDICTOS)\n"
        "print(' '.join(textos.EDICTOS_BUSQUEDA_HACIA_ATRAS.split()))\n"
        "print(' '.join(dict(textos.FAQ_CON_EDICTOS)['Si aparece un edicto en la búsqueda, ¿significa que todavía estoy a tiempo?'].split()))\n")


def correr(**entorno):
    env = {k: v for k, v in os.environ.items()
           if k not in ("EDICTOS_MESES_PRUEBA", "DATABASE_URL")}
    env.update(entorno, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", LEER], cwd=RAIZ, env=env,
                          capture_output=True, text=True, timeout=60)


def test_sin_la_variable_la_ventana_es_la_de_produccion():
    r = correr(DATABASE_URL="postgresql:///expe")
    assert r.returncode == 0, r.stderr
    meses, dias, archivo = r.stdout.splitlines()[0].split()
    assert int(meses) == 12 and int(dias) == 12 * 365 // 12
    assert int(archivo) == 12, "el archivo guarda doce y la búsqueda mira los mismos"
    assert "del último año" in r.stdout   # B906: doce meses se dicen «del último año»


def test_un_mes_con_base_de_prueba_y_el_texto_lo_dice():
    r = correr(EDICTOS_MESES_PRUEBA="1", DATABASE_URL="postgresql:///expe_prueba")
    assert r.returncode == 0, r.stderr
    primera, hacia_atras, guardan = r.stdout.splitlines()[:3]
    assert primera == f"1 {365 // 12} 1", "la prueba baja LAS DOS ventanas"
    for texto in (hacia_atras, guardan):
        assert "del último mes" in texto
        assert "seis meses" not in texto, "el texto sigue al valor, sin salvedad"


@pytest.mark.parametrize("dsn", [
    "postgresql:///expe",
    "postgresql:///expe?host=/var/run/postgresql_test",
    "",
])
def test_la_ventana_reducida_se_niega_sin_base_de_prueba(dsn):
    """La base de desarrollo tiene expedientes reales (R6): la ventana de prueba
    no arranca contra ella, ni contra una que solo parezca de prueba."""
    r = correr(EDICTOS_MESES_PRUEBA="1", DATABASE_URL=dsn)
    assert r.returncode != 0
    assert "EDICTOS_MESES_PRUEBA" in r.stderr


ACTIVO = ("import politicas, textos, bot.sesion\n"
          "print(politicas.EDICTOS_ACTIVO, "
          "textos.FAQ == textos.FAQ_CON_EDICTOS)\n")


def correr_activo(**entorno):
    env = {k: v for k, v in os.environ.items()
           if k not in ("EDICTOS_ACTIVO_PRUEBA", "EDICTOS_MESES_PRUEBA", "DATABASE_URL")}
    env.update(entorno, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", ACTIVO], cwd=RAIZ, env=env,
                          capture_output=True, text=True, timeout=60)


def test_sin_la_variable_el_seguimiento_queda_apagado():
    r = correr_activo(DATABASE_URL="postgresql:///expe")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["False", "False"]


def test_el_seguimiento_se_prende_para_la_prueba_con_base_de_prueba():
    r = correr_activo(EDICTOS_ACTIVO_PRUEBA="1", DATABASE_URL="postgresql:///expe_prueba")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["True", "True"], "prendido, con las preguntas de edictos"


@pytest.mark.parametrize("dsn, valor", [
    ("postgresql:///expe", "1"),
    ("postgresql:///expe?host=/var/run/postgresql_test", "1"),
    ("", "1"),
    ("postgresql:///expe_prueba", "si"),
])
def test_el_seguimiento_de_prueba_se_niega_sin_base_de_prueba(dsn, valor):
    """En la base de desarrollo o en producción, prenderlo no arranca."""
    r = correr_activo(EDICTOS_ACTIVO_PRUEBA=valor, DATABASE_URL=dsn)
    assert r.returncode != 0
    assert "EDICTOS_ACTIVO_PRUEBA" in r.stderr


@pytest.mark.parametrize("valor", ["0", "12", "13", "uno", "0.5"])
def test_la_ventana_reducida_solo_en_meses_menores(valor):
    r = correr(EDICTOS_MESES_PRUEBA=valor, DATABASE_URL="postgresql:///expe_prueba")
    assert r.returncode != 0
    assert "EDICTOS_MESES_PRUEBA" in r.stderr

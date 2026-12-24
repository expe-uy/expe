"""B1058: la suite del CI se parte en dos trabajos por archivo; las dos partes juntas son la colección entera, sin repetidos ni faltantes."""
import os
import pathlib
import re
import subprocess
import sys

import pytest

import conftest
from tests.taller_marca import solo_en_el_taller

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _coleccion(extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CI_PART")}
    env.update(extra)
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
                        "tests/test_b1058_ci_partido.py", "tests/test_ci.py", "tests/test_b725_riesgo_bajo.py"],
                       cwd=RAIZ, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return [l for l in r.stdout.splitlines() if "::" in l]


@solo_en_el_taller
def test_las_dos_partes_juntas_son_la_coleccion_entera_sin_repetidos():
    entera = _coleccion({})
    uno = _coleccion({"CI_PARTE": "1", "CI_PARTES": "2"})
    dos = _coleccion({"CI_PARTE": "2", "CI_PARTES": "2"})
    assert entera and uno and dos, "una parte vacía: la partición no reparte"
    assert not set(uno) & set(dos), "un test está en las dos partes"
    assert sorted(uno + dos) == sorted(entera), "las dos partes no suman la colección entera"
    assert not ({a.partition("::")[0] for a in uno} & {a.partition("::")[0] for a in dos}), "un archivo partido en dos"


def test_el_reparto_equilibra_por_cantidad_es_estable_y_no_parte_archivos():
    conteos = {"a.py": 100, "b.py": 60, "c.py": 50, "d.py": 10, "e.py": 5}
    reparto = conftest.repartir_archivos(conteos, 2)
    assert set(reparto) == set(conteos) and set(reparto.values()) == {1, 2}
    carga = {p: sum(n for a, n in conteos.items() if reparto[a] == p) for p in (1, 2)}
    assert abs(carga[1] - carga[2]) <= 10
    assert reparto == conftest.repartir_archivos(dict(reversed(list(conteos.items()))), 2)
    assert set(conftest.repartir_archivos(conteos, 1).values()) == {1}


def test_las_variables_de_la_particion_no_las_heredan_los_subprocesos(monkeypatch):
    """B1060: con las dos puestas, después de `pytest_configure` no están en `os.environ` y la partición pedida queda en `config`."""
    class Plugins:
        def hasplugin(self, nombre):
            return False

    class Config:
        pluginmanager = Plugins()
    monkeypatch.setenv("CI_PARTE", "2")
    monkeypatch.setenv("CI_PARTES", "2")
    config = Config()
    conftest.pytest_configure(config)
    assert "CI_PARTE" not in os.environ and "CI_PARTES" not in os.environ
    assert config._ci_partes == (2, 2)


def test_sin_las_variables_no_cambia_nada_y_con_valores_rotos_falla():
    assert conftest._partes_pedidas({}) is None
    assert conftest._partes_pedidas({"CI_PARTE": "2", "CI_PARTES": "2"}) == (2, 2)
    for rota in ({"CI_PARTE": "1"}, {"CI_PARTES": "2"}, {"CI_PARTE": "3", "CI_PARTES": "2"},
                 {"CI_PARTE": "0", "CI_PARTES": "2"}, {"CI_PARTE": "a", "CI_PARTES": "2"}):
        with pytest.raises(pytest.UsageError):
            conftest._partes_pedidas(rota)


def test_el_workflow_corre_las_dos_partes_y_ci_verde_espera_al_trabajo():
    lineas = (RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8").splitlines()
    t = "\n".join(l for l in lineas if not l.lstrip().startswith("#"))
    assert "    strategy:\n      fail-fast: false\n      matrix:\n        parte: [1, 2]\n" in t
    assert "CI_PARTE: ${{ matrix.parte }}" in t and 'CI_PARTES: "2"' in t
    assert re.search(r"ci-verde:\n    needs: suite\n", t), "ci-verde tiene que esperar al trabajo `suite` (las dos partes)"
    assert "--junitxml=junit.xml" in t and "name: junit-${{ matrix.parte }}" in t, "B1076: sin el junit no se regeneran las duraciones"


def test_b1076_el_reparto_por_duracion_equilibra_el_tiempo_y_un_archivo_desconocido_no_lo_rompe():
    conteos = {"a.py": 1, "b.py": 50, "c.py": 50, "d.py": 50, "nuevo.py": 5}
    duraciones = {"a.py": 300.0, "b.py": 100.0, "c.py": 100.0, "d.py": 100.0}
    reparto = conftest.repartir_archivos(conteos, 2, duraciones)
    assert set(reparto) == set(conteos), "un archivo desconocido quedó sin parte"
    carga = {p: sum(duraciones.get(a, 100.0) for a in conteos if reparto[a] == p) for p in (1, 2)}
    assert abs(carga[1] - carga[2]) <= 100.0
    assert reparto == conftest.repartir_archivos(dict(reversed(list(conteos.items()))), 2, duraciones)
    assert set(conftest.repartir_archivos({"x.py": 3, "y.py": 4}, 2, {}).values()) == {1, 2}, "sin datos, cae a la cantidad"


@solo_en_el_taller
def test_b1076_el_json_de_duraciones_es_legible_y_el_guion_lo_regenera(tmp_path):
    import json
    import sys
    sys.path.insert(0, str(RAIZ / "scripts"))
    import duraciones_ci
    assert duraciones_ci.archivo_de("tests.test_x.TestY") == "tests/test_x.py"
    assert duraciones_ci.archivo_de("otra.cosa") is None
    xml = tmp_path / "j.xml"
    xml.write_text('<testsuites><testsuite><testcase classname="tests.test_x" name="a" time="1.5"/>'
                   '<testcase classname="tests.test_x.TestY" name="b" time="2"/></testsuite></testsuites>', encoding="utf-8")
    assert duraciones_ci.sumar([xml]) == {"tests/test_x.py": 3.5}
    real = RAIZ / "tests" / "duraciones_ci.txt"
    if real.exists():
        datos = json.loads(real.read_text(encoding="utf-8"))
        assert datos and all(isinstance(v, (int, float)) for v in datos.values())
        assert conftest._duraciones_conocidas() == {k: float(v) for k, v in datos.items()}

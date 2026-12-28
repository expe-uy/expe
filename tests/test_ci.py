"""El workflow de CI, leído como texto porque PyYAML no está en `requirements`. Verifica la forma, no que GitHub lo corra en verde."""
import pathlib
import re
from tests.taller_marca import solo_en_el_taller

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CI = RAIZ / ".github" / "workflows" / "ci.yml"


def _texto():
    assert CI.exists(), "no hay .github/workflows/ci.yml"
    # Sin los comentarios: lo que se afirma tiene que estar en lo que corre
    return "\n".join(l for l in CI.read_text(encoding="utf-8").splitlines()
                     if not l.lstrip().startswith("#"))


def test_corre_en_cada_push_y_en_los_pull_request_a_main():
    t = _texto()
    assert re.search(r"(?m)^on:\n  push:\n(    #.*\n)*    branches: \[main\]\n", t), \
        "tiene que correr en cada push a main y en ninguna otra rama: el mismo commit en dos ramas cobra los minutos dos veces"
    assert re.search(r"pull_request:\n    branches: \[main\]", t)


def test_ningun_camino_se_saltea_porque_todo_lo_versionado_tiene_un_test_que_lo_lee():
    """Ebbb893a (21/10) ignoraba `informes/**` por los minutos de
    Actions, con el supuesto de que los informes no tienen tests. Era falso:
    c9227756 arregló un rojo tocando solo `informes/b927/formulas.md` y el CI no
    corrió. Ignorar solo los que ningún test lee da el conjunto vacío:
    `test_llave_fuera_del_repo` lee cada archivo versionado, y otros leen
    `PARA-*`, `PREGUNTA-*`, `LANZAMIENTO-lista-*` y tablas de `informes/bNNN/`.
    Si algún día vuelve un filtro de caminos, este test pide rehacer esa cuenta."""
    t = _texto()
    for filtro in ("paths-ignore:", "paths:"):
        assert filtro not in t, f"{filtro} saltea commits cuyos archivos lee algún test (B992)"


@solo_en_el_taller
def test_el_test_que_lee_todo_lo_versionado_sigue_leyendo_los_informes():
    """La razón de arriba depende de esto: si ese test deja de leer `informes/`, la
    cuenta de B992 cambia y hay que rehacerla, no heredar la conclusión."""
    fuente = (RAIZ / "tests" / "test_llave_fuera_del_repo.py").read_text(encoding="utf-8")
    assert '["git", "ls-files", "-z"]' in fuente
    assert "informes" not in fuente.split("def _archivos")[1].split("def ")[0]


def test_la_suite_corre_en_paralelo_con_una_base_por_worker():
    """`-n auto` reparte la suite sin saltear ningún test; `pytest-xdist` va fijo en requirements-dev.txt y el conftest
    le da a cada worker su propia base (`expe_gwN_integracion`), porque las fixtures hacen `drop schema public
    cascade`."""
    assert "tests/ -n auto" in _texto()
    assert re.search(r"(?m)^pytest-xdist==\d", (RAIZ / "requirements-dev.txt").read_text(encoding="utf-8"))
    conftest = (RAIZ / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert "PYTEST_XDIST_WORKER" in conftest and "DATABASE_URL_TEST" in conftest


def test_la_base_de_cada_worker_es_propia_y_sigue_siendo_de_prueba(monkeypatch):
    import bases
    monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    sola = bases.propia_de_la_carpeta("migrar")
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw3")
    propia = bases.propia_de_la_carpeta("migrar")
    assert propia != sola and propia.endswith("_gw3_prueba") and len(propia) < 63
    assert bases.es_base_de_prueba(f"postgresql:///{propia}")
    assert bases.nombre_de_base_de_prueba(RAIZ).endswith("_gw3_test")


def test_corre_la_suite_entera_y_el_escaneo_R5():
    t = _texto()
    assert "python -m pytest" in t and "tests/" in t
    assert "scripts/verificar.py --r5" in t


def test_usa_postgres_17_de_servicio_como_produccion():
    t = _texto()
    assert re.search(r"image: postgres:17\b", t), "producción es Postgres 17"
    assert "pg_isready" in t, "sin healthcheck el primer test llega antes que la base"


def test_crea_los_roles_y_las_bases_que_el_ensayo_mostro_que_hacen_falta():
    """Sin esto la suite saltea los tests de base EN SILENCIO (14.3): se ensayó
    contra un Postgres vacío y dio 2 fallos y varios saltos."""
    t = _texto()
    for rol in ("admin", "expe", "expe_lectura"):
        assert re.search(rf"create role {rol}\b", t), f"falta el rol {rol}"
    for base in ("expe_integracion", "expe_prueba"):
        assert re.search(rf"create database {base}\b", t), f"falta la base {base}"
    for var in ("PGHOST", "PGUSER", "PGPASSWORD", "DATABASE_URL_TEST"):
        assert var in t, f"falta {var}: varios tests se conectan sin host"


def test_no_usa_ningun_token_de_modelo_ni_secretos():
    """«Sin tokens de modelo» es una decisión del responsable, y un
    workflow con un secreto es otra superficie."""
    t = _texto()
    assert "ANTHROPIC" not in t and "secrets." not in t and "claude" not in t.lower()


def test_las_acciones_y_las_imagenes_van_con_version_fija():
    """«Toda dependencia va con versión fija» (14.7): `@v4` es un rango que se
    mueve sin que nadie lo toque."""
    t = _texto()
    usos = re.findall(r"uses: (\S+)", t)
    assert usos, "el workflow no usa ninguna acción: el test no probó nada"
    for u in usos:
        assert re.search(r"@v\d+\.\d+\.\d+$", u), f"{u} no está fijada a una versión exacta"


def test_las_dependencias_que_instala_son_las_fijas_del_repo():
    t = _texto()
    assert "pip install -r requirements.txt -r requirements-dev.txt" in t
    assert not re.search(r"pip install (?!-r)", t), "instala algo suelto, sin versión fija"

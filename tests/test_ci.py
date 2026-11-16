"""El workflow de CI hace lo que dice (B379 = B120, 17/10/2026).

SE LEE COMO TEXTO, NO CON PyYAML, y no es una comodidad: PyYAML está instalado en
el venv por arrastre y NO figura en `requirements*.txt`, así que un test que lo
importara pasaría en esta máquina y rompería en el runner, que instala solo lo que
está fijado. Es exactamente la clase de falla que el CI existe para encontrar.

QUÉ VERIFICA: la FORMA del workflow —que corra donde tiene que correr, con las
precondiciones que el ensayo contra un Postgres vacío mostró que hacen falta, y
sin ningún token de modelo—. **QUÉ NO VERIFICA:** que GitHub lo ejecute en verde.
Eso solo se sabe con el primer push, y no hay `gh` en esta máquina para leerlo
(B379 lo anota). La protección de `main` tampoco es verificable desde acá.
"""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CI = RAIZ / ".github" / "workflows" / "ci.yml"


def _texto():
    assert CI.exists(), "no hay .github/workflows/ci.yml"
    # sin los comentarios: lo que se afirma tiene que estar en lo que corre
    return "\n".join(l for l in CI.read_text(encoding="utf-8").splitlines()
                     if not l.lstrip().startswith("#"))


def test_corre_en_cada_push_y_en_los_pull_request_a_main():
    t = _texto()
    assert re.search(r"(?m)^on:\n  push:\n    branches: \[main\]\n", t), \
        "no corre en cada push a main (y solo a main: las ramas catalogo-* no gastan minutos)"
    assert re.search(r"pull_request:\n    branches: \[main\]", t)


def test_un_commit_de_solo_informes_no_corre_la_suite_y_ningun_documento_con_tests_se_ignora():
    """21/10/2026: el cupo de minutos del mes casi se agota. Los informes no tienen
    tests; `BACKLOG.md`, `CLAUDE.md` y `docs/**` sí, y no se pueden ignorar."""
    t = _texto()
    ignorados = re.search(r"paths-ignore:\n((?:      - .*\n)+)", t)
    assert ignorados, "no hay paths-ignore"
    lista = ignorados.group(1)
    assert '"informes/**"' in lista
    for protegido in ("BACKLOG", "CLAUDE", "docs", "tests", "scripts", ".py"):
        assert protegido not in lista, protegido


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
    """«Sin tokens de modelo» es una decisión del responsable (17/10/2026), y un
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

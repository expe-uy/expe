"""B598 (el responsable, 31/10/2026): cada carpeta con su propia base de pruebas, para poder tener dos constructores sin que las fixtures (`drop schema public cascade`) se pisen."""
from tests.taller_marca import solo_en_el_taller
import pathlib
import re

import bases

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_dos_carpetas_distintas_resuelven_a_bases_distintas(tmp_path):
    a, b = tmp_path / "expe-cola", tmp_path / "expe-seguridad"
    a.mkdir(), b.mkdir()
    assert bases.nombre_de_base_de_prueba(a) != bases.nombre_de_base_de_prueba(b)


def test_dos_carpetas_con_el_mismo_nombre_en_distinto_lugar_tampoco_coinciden(tmp_path):
    a, b = tmp_path / "uno" / "w", tmp_path / "dos" / "w"
    a.mkdir(parents=True), b.mkdir(parents=True)
    assert bases.nombre_de_base_de_prueba(a) != bases.nombre_de_base_de_prueba(b)


def test_la_misma_carpeta_siempre_da_la_misma_base_y_se_declara_de_prueba(tmp_path):
    c = tmp_path / "Expe Cola (2)"
    c.mkdir()
    n = bases.nombre_de_base_de_prueba(c)
    assert n == bases.nombre_de_base_de_prueba(c)
    assert re.fullmatch(r"expe_[a-z0-9_]+_[0-9a-f]{8}(_gw[0-9]+)?_test", n) and len(n) <= 63
    assert bases.es_base_de_prueba(bases.dsn_de_prueba(c, entorno={}))


def test_database_url_test_manda_y_no_se_borra(tmp_path):
    entorno = {"DATABASE_URL_TEST": "postgresql://u:p@h/expe_integracion"}
    assert bases.dsn_de_prueba(tmp_path, entorno) == entorno["DATABASE_URL_TEST"]
    assert bases.borrar_base_de_prueba(tmp_path, entorno) is False


def test_ningun_test_vuelve_a_fijar_la_base_compartida():
    for ruta in (RAIZ / "tests").glob("test_*.py"):
        if ruta.name in ("test_b598_base_por_carpeta.py", "test_garantias.py", "test_ci.py"):
            continue
        assert 'postgresql:///expe_integracion' not in ruta.read_text(encoding="utf-8"), ruta.name


@solo_en_el_taller
def test_el_catalogo_borra_la_base_de_su_copia_temporal():
    fuente = (RAIZ / "scripts" / "catalogo_aparte.py").read_text(encoding="utf-8")
    assert "bases.borrar_base_de_prueba(trabajo)" in fuente

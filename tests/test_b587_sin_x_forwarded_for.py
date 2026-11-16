"""B587 (chat de decisiones, 30/10/2026 21:05): el código de PRODUCCIÓN no lee `X-Forwarded-For` para decidir una IP.

nginx arma esa cabecera con `$proxy_add_x_forwarded_for`: su parte izquierda la escribe el cliente. Los topes, las marcas y el registro usan `request.remote_addr`, que `IPReal` (web/app.py) fija desde `X-Real-IP`
SOLO cuando el pedido llega desde la propia máquina y nginx lo pisó con `$remote_addr`. Leer `X-Forwarded-For` dejaría que cualquiera eligiera la IP a la que se le cuentan los topes."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent
PATRON = re.compile(r"x[-_]forwarded[-_]for", re.I)
EXCLUIDOS = ("tests", ".venv", "venv", "node_modules", "informes", "docs", "local", "scripts")
# Cuatro módulos de `scripts/` SON producción (los importan el worker, el bot y la web): se miran también (B594, H20).
SCRIPTS_DE_PRODUCCION = ("audiencias.py", "consulta_expedientes.py", "movimientos.py", "sedes_pj.py")


def _codigo_de_produccion():
    for p in RAIZ.rglob("*.py"):
        partes = p.relative_to(RAIZ).parts
        if partes[0] in EXCLUIDOS or any(x.startswith(".") for x in partes):
            continue
        yield p
    for nombre in SCRIPTS_DE_PRODUCCION:
        yield RAIZ / "scripts" / nombre


def test_ningun_codigo_de_produccion_lee_x_forwarded_for():
    leen = [str(p.relative_to(RAIZ)) for p in _codigo_de_produccion() if PATRON.search(p.read_text(encoding="utf-8"))]
    assert leen == [], f"estos archivos leen X-Forwarded-For (lo escribe el cliente): {leen}"


def test_el_detector_ve_las_dos_formas_de_leerla():
    assert PATRON.search('request.headers.get("X-Forwarded-For")') and PATRON.search("environ['HTTP_X_FORWARDED_FOR']")

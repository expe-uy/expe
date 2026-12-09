"""B1157: las hojas y los scripts van con la huella en la URL, se pueden guardar y salen comprimidos; las páginas no."""
import gzip
import hashlib
import pathlib
import re

from tests.test_alta import montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUARDAR = "public, max-age=31536000, immutable"
NO_GUARDAR = "no-store, max-age=0"
NOMBRES = sorted(p.name for p in (RAIZ / "web" / "static").iterdir() if p.suffix in (".css", ".js"))


def _huella(datos):
    return hashlib.sha256(datos).hexdigest()[:10]


def test_ninguna_plantilla_pide_una_hoja_o_un_script_sin_huella():
    for p in sorted((RAIZ / "web" / "plantillas").glob("*.html")):
        t = re.sub(r"\{#.*?#\}|<!--.*?-->", "", p.read_text(encoding="utf-8"), flags=re.S)
        assert not re.search(r"""(src|href)=["'][^"']*\.(js|css)\b""", t), p.name
        for nombre in re.findall(r"estatico\('([^']+)'\)", t):
            assert nombre in NOMBRES, f"{p.name} pide {nombre}, que no está"


def test_con_la_huella_se_guarda_y_sale_comprimido(montar):
    cliente, *_ = montar()
    assert "menu.js" in NOMBRES and "base.css" in NOMBRES
    for nombre in NOMBRES:
        liso = cliente.get(f"/static/{nombre}")
        assert liso.status_code == 200 and "Content-Encoding" not in liso.headers, nombre
        url = f"/static/{nombre}?v={_huella(liso.data)}"
        r = cliente.get(url, headers={"Accept-Encoding": "gzip, br"})
        assert r.headers["Cache-Control"] == GUARDAR, nombre
        assert r.headers["Content-Encoding"] == "gzip" and r.headers["Vary"] == "Accept-Encoding", nombre
        assert gzip.decompress(r.data) == liso.data, nombre
        assert r.mimetype == ("text/css" if nombre.endswith(".css") else "text/javascript"), nombre
        assert cliente.get(url, headers={"Accept-Encoding": "gzip;q=0"}).data == liso.data, nombre


def test_sin_la_huella_de_este_contenido_no_se_guarda(montar):
    cliente, *_ = montar()
    for url in ("/static/menu.js", "/static/menu.js?v=0000000000", "/static/base.css?v="):
        assert cliente.get(url).headers["Cache-Control"] == NO_GUARDAR, url


def test_los_scripts_de_la_pagina_van_con_huella_y_la_pagina_no_se_guarda(montar):
    cliente, *_ = montar()
    for ruta in ("/", "/privacidad"):
        pagina = cliente.get(ruta, headers={"Accept-Encoding": "gzip"})
        assert pagina.headers["Cache-Control"] == NO_GUARDAR and "Content-Encoding" not in pagina.headers, ruta
        urls = re.findall(r'(?:src|href)="(/static/[^"]+\.(?:js|css)[^"]*)"', pagina.get_data(as_text=True))
        assert urls, ruta
        for url in urls:
            assert cliente.get(url).headers["Cache-Control"] == GUARDAR, url

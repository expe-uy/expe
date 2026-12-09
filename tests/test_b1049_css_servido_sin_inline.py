"""B1049: el estilo vive en `web/static/base.css` y la CSP no pide `'unsafe-inline'`."""
import pathlib
import re

from tests.test_alta import montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_ninguna_plantilla_ni_modulo_web_trae_style_en_linea():
    archivos = sorted((RAIZ / "web" / "plantillas").glob("*.html")) + sorted((RAIZ / "web").glob("*.py"))
    assert archivos
    for a in archivos:
        t = a.read_text(encoding="utf-8")
        if a.suffix == ".html":
            t = re.sub(r"\{#.*?#\}|<!--.*?-->", "", t, flags=re.S)
        assert not re.search(r"<style\b", t, re.I), f"{a.name}: vuelve un <style> en línea"
        assert not re.search(r"\sstyle\s*=", t, re.I), f"{a.name}: vuelve un atributo style="


def test_el_css_responde_200_como_text_css_y_la_csp_no_dice_unsafe_inline(montar):
    cliente, *_ = montar()
    r = cliente.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in csp and "style-src 'self'" in csp
    url = re.search(r'<link rel="stylesheet" href="(/static/base\.css\?v=[0-9a-f]{10})"', r.get_data(as_text=True)).group(1)
    css = cliente.get(url)
    assert css.status_code == 200 and css.mimetype == "text/css" and "--t-base" in css.get_data(as_text=True)
    assert "unsafe-inline" not in cliente.get("/privacidad").headers["Content-Security-Policy"]


def test_la_url_cambia_con_el_contenido(montar, monkeypatch):
    cliente, *_ = montar()
    v = re.search(r"base\.css\?v=([0-9a-f]+)", cliente.get("/").get_data(as_text=True)).group(1)
    import hashlib
    assert v == hashlib.sha256(cliente.get(f"/static/base.css?v={v}").data).hexdigest()[:10]

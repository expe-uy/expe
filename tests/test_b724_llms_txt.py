"""`/llms.txt`: qué es expe para un asistente de IA, de las mismas constantes que la portada y la misma
lista que el sitemap (bandeja 21/11/2026 12:58)."""
import re

import textos
from tests.test_web import fila, montar  # noqa: F401
from web import app as mod_app


def _get(cliente, ruta):
    r = cliente.get(ruta)
    return r, r.get_data(as_text=True)


def test_sale_en_texto_plano_y_nombra_cada_pagina_del_sitemap(montar):
    cliente, _ = montar(fila())
    r, cuerpo = _get(cliente, "/llms.txt")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/plain")
    assert cuerpo.startswith(f"# {textos.NOMBRE}\n")
    _, xml = _get(cliente, "/sitemap.xml")
    sitemap = re.findall(r"<loc>(.*?)</loc>", xml)
    assert sitemap and all(f"]({u}):" in cuerpo for u in sitemap)
    assert len(re.findall(r"^- \[", cuerpo, flags=re.M)) == len(sitemap), "una línea por página, ni más ni menos"


def test_no_nombra_ninguna_ruta_que_robots_txt_bloquea(montar):
    cliente, _ = montar(fila())
    _, robots = _get(cliente, "/robots.txt")
    _, cuerpo = _get(cliente, "/llms.txt")
    bloqueadas = [linea.split(":", 1)[1].strip() for linea in robots.splitlines() if linea.startswith("Disallow:")]
    enlaces = re.findall(r"\]\((?:https?://[^/)]+)?(/[^)]*)\)", cuerpo)
    assert bloqueadas and enlaces
    for ruta in enlaces:
        assert not any(ruta.startswith(b) for b in bloqueadas if b not in ("", "/")), ruta


def test_dice_que_hace_para_quien_y_que_no(montar):
    cliente, _ = montar(fila())
    _, cuerpo = _get(cliente, "/llms.txt")
    assert textos.LLMS_QUE_HACE in cuerpo and textos.LLMS_PARA_QUIEN in cuerpo
    assert "- No da asesoramiento legal" in cuerpo
    assert "- No busca expedientes por el nombre" in cuerpo


def test_las_metas_y_llms_salen_de_la_misma_tabla():
    assert set(mod_app.paginas_indexables()) == set(mod_app.INDEXABLES)

"""B457 (22/10/2026): lo técnico de las páginas públicas, recorrido desde
`INDEXABLES`. Una página que entra a la lista blanca tiene que traer todo esto
o el test falla: la lista es la fuente, este archivo no copia ninguna otra."""

import json
import re
import urllib.robotparser

import pytest

from tests.test_web import fila, montar  # noqa: F401  (fixture)
from web import app as mod_app

BASE = "https://ej.uy"
ROBOTS = ["Googlebot", "Bingbot", "OAI-SearchBot", "PerplexityBot",
          "Claude-SearchBot"]
IUE = re.compile(r"\b\d{1,4} *- *\d{1,6} */ *\d{4}\b")
# R5: el único ejemplo permitido en textos de usuario.
IUE_EJEMPLO = "1-12345/2025"


def _rutas(cliente):
    return {e: r.rule for r in cliente.application.url_map.iter_rules()
            for e in [r.endpoint] if e in mod_app.INDEXABLES}


def _paginas(montar):
    cliente, _ = montar(fila())
    rutas = _rutas(cliente)
    assert set(rutas) == set(mod_app.INDEXABLES)
    return cliente, rutas


def test_robots_no_bloquea_lo_indexable_a_ningun_buscador(montar):
    cliente, rutas = _paginas(montar)
    cuerpo = cliente.get("/robots.txt").get_data(as_text=True)
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(cuerpo.splitlines())
    for robot in ROBOTS:
        for ruta in rutas.values():
            assert rp.can_fetch(robot, ruta), (robot, ruta)
    # sin reglas nuevas por robot
    assert cuerpo.count("User-agent:") == 1


def test_cada_indexable_trae_lo_que_un_buscador_necesita(montar):
    cliente, rutas = _paginas(montar)
    descripciones = {}
    sitemap = cliente.get("/sitemap.xml").get_data(as_text=True)
    for endpoint, ruta in rutas.items():
        r = cliente.get(ruta)
        html = r.get_data(as_text=True)
        assert r.status_code == 200, ruta
        assert r.headers["X-Robots-Tag"] == "index, follow", ruta
        assert 'name="robots" content="index, follow"' in html, ruta
        canonical = re.findall(r'<link rel="canonical" href="([^"]+)"', html)
        assert canonical == [BASE + ruta], ruta
        assert f"<loc>{BASE}{ruta}</loc>" in sitemap, ruta
        desc = re.findall(r'<meta name="description" content="([^"]+)"', html)
        assert len(desc) == 1 and desc[0].strip(), ruta
        assert f'<meta property="og:description" content="{desc[0]}">' in html
        assert f'<meta property="og:url" content="{BASE}{ruta}">' in html
        assert 'property="og:title"' in html
        descripciones[ruta] = desc[0]
        assert len(re.findall(r"<h1[ >]", html)) == 1, ruta
        texto = re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", "", html))
        assert len(texto.split()) > 20, f"{ruta}: el texto tiene que estar en el HTML"
        assert "/v/" not in html.replace("/v/<", ""), f"{ruta}: lleva un token"
        for iue in IUE.findall(texto):
            assert iue.replace(" ", "") == IUE_EJEMPLO, (ruta, iue)
    assert len(set(descripciones.values())) == len(descripciones), descripciones


def test_las_indexables_llevan_la_imagen_para_compartir_con_url_absoluta(montar):
    """25/10/2026: sin `og:image` el enlace por WhatsApp o Telegram sale sin vista previa. Las cinco etiquetas, en todas."""
    cliente, rutas = _paginas(montar)
    imagen = f"{BASE}/static/compartir-1200x630.png"
    for ruta in rutas.values():
        html = cliente.get(ruta).get_data(as_text=True)
        desc = re.findall(r'<meta name="description" content="([^"]+)"', html)[0]
        assert f'<meta property="og:image" content="{imagen}">' in html, ruta
        assert '<meta property="og:image:width" content="1200">' in html, ruta
        assert '<meta property="og:image:height" content="630">' in html, ruta
        assert f'<meta property="og:image:alt" content="{desc}">' in html, ruta
        assert '<meta name="twitter:card" content="summary_large_image">' in html, ruta
    r = cliente.get("/static/compartir-1200x630.png")
    assert r.status_code == 200 and len(r.get_data()) < 300_000
    assert r.get_data()[:8] == b"\x89PNG\r\n\x1a\n"
    ancho, alto = int.from_bytes(r.get_data()[16:20], "big"), int.from_bytes(r.get_data()[20:24], "big")
    assert (ancho, alto) == (1200, 630)


def test_la_imagen_para_compartir_sale_de_la_portada_real_y_lleva_solo_el_isologo():
    """B487 (25/10/2026): la primera versión dibujaba «expe» aparte y salió fina (el peso se lo da el `h1`); el responsable pidió además
    SOLO el isologo, sin la frase larga. El generador abre la portada y deja el enlace de inicio de la barra (`.px-inicio`, B603): ningún estilo propio."""
    import pathlib
    fuente = (pathlib.Path(__file__).resolve().parent.parent / "scripts" / "generar_imagen_compartir.py").read_text(encoding="utf8")
    recorte = fuente.split('RECORTE = """')[1].split('"""')[0]
    assert "body.portada > :not(header)" in recorte and ".px-inicio" in recorte, "se queda con el isologo de la barra"
    assert "px-bajada" not in recorte, "sin la frase larga de abajo"
    assert "font-family" not in recorte and "font-weight" not in recorte and "fill" not in recorte, "el estilo es el de la portada"
    png = (pathlib.Path(__file__).resolve().parent.parent / "web" / "static" / "compartir-1200x630.png").read_bytes()
    assert len(png) < 300_000 and (int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")) == (1200, 630)


def test_lo_que_no_es_indexable_no_lleva_imagen_para_compartir(montar):
    cliente, _ = montar(fila())
    html = cliente.get("/v/tokenfalso/faqs").get_data(as_text=True)
    assert "og:image" not in html and "twitter:card" not in html


def test_lo_que_no_es_indexable_no_lleva_canonical_ni_descripcion(montar):
    cliente, _ = montar(fila())
    html = cliente.get("/v/tokenfalso/faqs").get_data(as_text=True)
    assert 'rel="canonical"' not in html
    assert 'name="description"' not in html


def test_json_ld_de_la_portada_coincide_con_el_texto_visible(montar):
    cliente, _ = montar(fila())
    html = cliente.get("/").get_data(as_text=True)
    bloques = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert len(bloques) == 1
    grafo = json.loads(bloques[0])["@graph"]
    tipos = {n["@type"]: n for n in grafo}
    assert set(tipos) == {"Organization", "WebSite"}
    org = tipos["Organization"]
    import textos
    assert org["name"] == textos.NOMBRE
    assert org["url"] == BASE + "/"
    assert org["logo"] == BASE + "/static/icono-512.png"
    # La descripción para buscadores es otra que la frase visible (que no cambia); el WebSite se llama como el sitio.
    assert org["description"] == textos.PORTADA_DESCRIPCION
    assert textos.PORTADA_BAJADA in html, "la frase visible bajo el isologo sigue en la página"
    assert tipos["WebSite"]["name"] == textos.NOMBRE and tipos["WebSite"]["description"] == textos.PORTADA_DESCRIPCION
    import politicas
    esperado = ([politicas.CODIGO_URL] if politicas.CODIGO_URL else []) + (
        [textos.BOT_TELEGRAM_URL] if politicas.BOT_PUBLICO else [])
    assert org.get("sameAs", []) == esperado, "sameAs sale de las mismas constantes que los botones"
    assert cliente.get("/static/icono-512.png").status_code == 200


def test_la_frase_del_defensor_de_oficio_sale_de_una_sola_constante_y_esta_en_la_faq_y_en_edictos(montar):
    """El responsable, 23/10/2026 19:34: «y el juzgado te nombra un defensor de oficio», sin aclaración extra. Una sola fuente
    (`textos.EDICTO_CITADO_FRASE`) para la pregunta frecuente y la página `/edictos` (14.4)."""
    import textos
    frase = textos.EDICTO_CITADO_FRASE
    assert frase.endswith("el juicio sigue adelante igual y el juzgado te nombra un defensor de oficio")
    respuestas = [" ".join(r.split()) for _, r in textos.FAQ_CON_EDICTOS]
    assert sum(frase in r for r in respuestas) == 1, "la pregunta frecuente de edictos la trae"
    cliente, _ = montar(fila())
    html = " ".join(cliente.get("/edictos").get_data(as_text=True).split())
    assert frase in html
    # y la cola vieja ya no existe en ningún texto
    for nombre in dir(textos):
        valor = getattr(textos, nombre)
        if isinstance(valor, str):
            assert "por ejemplo nombrándote un defensor" not in " ".join(valor.split()), nombre


def test_el_icono_del_sitio_esta_en_todas_las_paginas_y_en_favicon_ico(montar):
    """B489 (el responsable, 25/10/2026): en Google el sitio salía con un globo genérico: no había `<link rel="icon">` ni `/favicon.ico`."""
    cliente, rutas = _paginas(montar)
    paginas = [*rutas.values(), "/v/tokenfalso/faqs"]
    for ruta in paginas:
        html = cliente.get(ruta).get_data(as_text=True)
        assert '<link rel="icon" href="/static/icono-48.png" sizes="48x48" type="image/png">' in html, ruta
        assert '<link rel="icon" href="/static/icono-192.png" sizes="192x192" type="image/png">' in html, ruta
    r = cliente.get("/favicon.ico")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("image/png")
    assert r.get_data()[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(r.get_data()[16:20], "big") == 48
    robots = cliente.get("/robots.txt").get_data(as_text=True)
    assert "/favicon.ico" not in robots and "/static" not in robots, "el robot tiene que poder pedir el ícono"
    assert cliente.get("/static/icono-48.png").status_code == 200


def test_la_portada_no_deja_que_google_use_el_isologo_ni_la_version_en_el_resultado(montar):
    """B489: el texto del resultado se armaba con «expe.» (el nombre del dibujo), «Versión beta.» y el primer punto de la
    lista. `data-nosnippet` en los dos primeros; el nombre accesible del `h1` queda como está (lectores de pantalla)."""
    cliente, _ = montar(fila())
    html = cliente.get("/").get_data(as_text=True)
    # B603: el nombre escrito de la barra, la etiqueta «Gratis y sin fines de lucro» y «Versión beta» no entran al resultado.
    assert '<span class="px-inicio__nombre" aria-hidden="true" data-nosnippet>' in html
    assert '<p class="px-sobre" data-nosnippet>' in html
    assert 'aria-label="expe, inicio"' in html, "el nombre accesible del isologo no se toca"
    assert html.count("data-nosnippet") == 2



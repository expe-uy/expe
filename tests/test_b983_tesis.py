"""B983: «¿Por qué expe explica con palabras simples?», con la tesis de Miller Genta.

El texto es el del responsable (bandeja, 29/11/2026 10:57). La pregunta queda apagada detrás de `politicas.TESIS_EN_FAQ` hasta
que el responsable diga que le avisó a la autora. Prendida se prueba en un proceso aparte: `textos` arma la lista de preguntas al
importarse, y recargarlo acá dejaría a los demás módulos con la lista vieja.
"""
import json
import os
import subprocess
import sys

import politicas
import textos
from tests.test_web import montar  # noqa: F401  (fixture)

PREGUNTA = "¿Por qué expe explica con palabras simples?"  # escritas acá: el test no lee la constante para compararlas
RESPUESTA = ("Porque entender lo que pasa en tu juicio no debería depender de saber Derecho. Escribimos siguiendo las "
             "pautas de lenguaje claro, inspirados en la tesis «El derecho a comprender», de María Emilia Miller Genta "
             "(Universidad de la República, 2025).")
URL = "https://www.colibri.udelar.edu.uy/items/50d2b82e-c3b1-440e-8694-864efae53151"
ENLACE = f'<a href="{URL}" rel="noreferrer">El derecho a comprender</a>'
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_el_texto_es_el_del_responsable_con_el_titulo_como_enlace():
    assert textos.PREGUNTA_TESIS == PREGUNTA
    assert textos.sin_enlaces(textos.RESPUESTA_TESIS).replace(f": {URL}", "") == RESPUESTA
    assert f"«[El derecho a comprender]({URL})»" in textos.RESPUESTA_TESIS


def test_apagada_por_defecto_y_no_se_ve(montar):
    assert politicas.TESIS_EN_FAQ is False
    for faq in (textos.FAQ, textos.FAQ_CON_EDICTOS, textos.FAQ_SIN_EDICTOS):
        assert PREGUNTA not in dict(faq)
    cliente, *_ = montar()
    for ruta in ("/faqs", "/faqs?todas=1"):
        html = cliente.get(ruta).get_data(as_text=True)
        assert PREGUNTA not in html and "Miller Genta" not in html and URL not in html


_PRENDIDA = """
import json, politicas
politicas.TESIS_EN_FAQ = True
import textos
from web.app import crear_app
from sender import transporte
app = crear_app(dsn="postgresql://falso", sesion_pj=object(), transporte=transporte.TransporteFalso(),
                remitente="avisos@ej.uy", base_url="https://ej.uy")
html = app.test_client().get("/faqs?todas=1").get_data(as_text=True)
print(json.dumps({"html": html, "grupos": {g: [p for p, _ in ps] for g, ps in textos.FAQ_AGRUPADA},
                  "sin_edictos": [p for p, _ in textos.FAQ_SIN_EDICTOS]}))
"""


def test_prendida_se_ve_con_el_enlace_con_nombre():
    salida = subprocess.run([sys.executable, "-c", _PRENDIDA], cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert salida.returncode == 0, salida.stderr[-2000:]
    datos = json.loads(salida.stdout.strip().splitlines()[-1])
    assert PREGUNTA in datos["grupos"]["Tus datos y contacto"]
    assert PREGUNTA in datos["sin_edictos"]
    html = datos["html"]
    assert f"<h3>{PREGUNTA}</h3>" in html
    # El nombre accesible del enlace es el título de la tesis, no la dirección.
    assert f"«{ENLACE}»" in html
    # En el JSON-LD la respuesta va sin la forma del enlace.
    assert f"[El derecho a comprender]({URL})" not in html

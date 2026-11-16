"""Lo que la auditoría de accesibilidad mide, sostenido por tests (B99).

LA AUDITORÍA NO ES EL TEST. `scripts/auditar_accesibilidad.py` lee las
plantillas y escribe un reporte; esto exige que lo medido no vuelva atrás. Un
reporte que hay que acordarse de correr no frena nada.

Y LO QUE SE VERIFICA ES EL RENDER, NO LA PLANTILLA (16/09/2026). Es la lección
del 4.1.3: el chequeo buscaba el texto en el fuente de la plantilla, y en las
páginas de estado llega por variable, así que la página de errores figuraba sin
errores. Un título que Jinja resuelve a vacío se lee igual de bien en el
fuente.
"""

import pathlib
import re

import pytest

import textos

PLANTILLAS = pathlib.Path("web/plantillas")


@pytest.fixture
def cliente_web(monkeypatch):
    """La app real, con la base y el Poder Judicial sustituidos. Lo que se
    ejerce es el render, que es donde el título puede quedar vacío."""
    from sender import transporte
    from tests import dobles
    from tests.test_web import RepoFalso, fila
    from web import app as mod_app
    # Sin fila: las rutas con token contestan "no encontramos este enlace", que
    # es una de las páginas de estado que interesan acá.
    repo = RepoFalso(fila(tipo="b"), (), None, ())
    monkeypatch.setattr(mod_app, "repo", repo)
    monkeypatch.setattr(mod_app, "bot_repo", repo)
    monkeypatch.setattr(repo, "edicto_token", lambda conn, token: None,
                        raising=False)
    monkeypatch.setattr(mod_app.psycopg, "connect",
                        lambda *a, **k: dobles.ConexionFalsa())
    app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(),
                            transporte=transporte.TransporteFalso(),
                            remitente="avisos@ej.uy", base_url="https://ej.uy")
    app.config["TESTING"] = True
    return app.test_client()

# Las páginas que la persona ve. Los parciales (`_algo.html`) se renderizan
# adentro de estas y no tienen `<title>` propio.
PAGINAS = sorted(p.name for p in PLANTILLAS.glob("*.html")
                 if not p.name.startswith("_") and p.name != "base.html")


def test_cada_pagina_declara_su_propio_titulo():
    """2.4.2 Título de página, NIVEL A.

    LAS ONCE DECLARABAN el mismo `<title>` (16/09/2026). Al cargar una
    página, lo primero que anuncia un lector de pantalla es el título: con uno
    solo para todas, quien no ve la pantalla se entera de que llegó a expe y
    no de si el enlace venció o si el alta quedó hecha. Y con varias pestañas
    abiertas, nadie distingue una de otra.

    Sin este test vuelve solo: una plantilla nueva hereda el de `base.html` y
    **no falla nada**.
    """
    sin_titulo = [n for n in PAGINAS
                  if "{% block titulo %}" not in
                  (PLANTILLAS / n).read_text(encoding="utf-8")]
    assert sin_titulo == [], (
        "páginas sin título propio: %s. Heredan el de base.html y quedan las "
        "dos con el mismo (2.4.2, nivel A)." % sin_titulo)


def test_ningun_titulo_lleva_nada_del_caso():
    """EL TÍTULO DESCRIBE LA PANTALLA, NUNCA EL CASO, y es lo que resuelve la
    tensión con R1: el título se hizo neutral a propósito (sección 0) porque se
    ve en la pestaña y en el historial de cualquiera que mire la máquina.

    El `h1` de tres de estas páginas es **el alias que puso la persona**, que
    puede decir "divorcio". Es justo el que la tentación pone en el título,
    porque es el que ya está arriba.
    """
    prohibido = re.compile(
        r"\{\{[^}]*\b(alias|iue|caratula|sede|fecha|email|nombre|apellidos)\b",
        re.I)
    culpables = []
    for n in PAGINAS:
        s = (PLANTILLAS / n).read_text(encoding="utf-8")
        m = re.search(r"\{% block titulo %\}(.*?)\{% endblock %\}", s, re.S)
        if m and prohibido.search(m.group(1)):
            culpables.append((n, m.group(1).strip()))
    assert culpables == [], (
        "títulos con datos del caso, que se ven en la pestaña (R1): %s" % culpables)


def test_el_titulo_de_edictos_no_dice_edicto():
    """R8: el aviso que trae a la persona hasta acá no dice de qué se trata,
    justamente porque se lee en la pantalla bloqueada. El título de la pestaña
    se ve igual, y en la misma máquina."""
    assert "edicto" not in textos.TITULO_EDICTO.lower()


def test_el_titulo_SALE_DISTINTO_POR_HTTP(cliente_web):
    """Y acá se verifica el RENDER y no la plantilla.

    Un título que Jinja resuelve a **vacío** —porque la ruta no pasó lo que la
    plantilla nombra— se ve idéntico en el fuente y solo aparece en el render.

    LO QUE ESTE TEST NO CUBRE, y hay que decirlo cada vez que se reporta (14.3):
    **que `textos` esté en los globals**. Sacándolo, este test sigue verde,
    porque las rutas que prueba lo pasan igual por su cuenta. El global es
    prudencia para la ruta que se agregue mañana, y eso no lo ejerce nada.
    """
    # TRES PANTALLAS DISTINTAS. `/e/no-existe` va aparte a propósito: contesta
    # el MISMO mensaje que `/v/no-existe` —las dos son un enlace que no
    # existe— y exigir que difieran sería exigir algo falso. Lo que se verifica
    # en ella es que el título no quede vacío.
    vistos = {}
    # `/alta` salió el 20/09/2026: redirige a la portada, así que no es una
    # página con título sino una que manda a la que sí lo tiene (`/`).
    for ruta in ("/", "/faqs", "/b/tok"):
        html = cliente_web.get(ruta).get_data(as_text=True)
        m = re.search(r"<title>(.*?)</title>", html, re.S)
        assert m, "%s no trajo <title>" % ruta
        titulo = m.group(1).strip()
        assert titulo and not titulo.startswith("·"), (
            "%s: el título quedó vacío -> %r" % (ruta, titulo))
        assert textos.TITULO_SITIO in titulo, (
            "%s: el título no nombra al sistema (sección 0) -> %r" % (ruta, titulo))
        vistos[ruta] = titulo
    assert len(set(vistos.values())) == len(vistos), (
        "dos pantallas distintas con el mismo título: %s" % vistos)
    otro = cliente_web.get("/e/no-existe").get_data(as_text=True)
    m = re.search(r"<title>(.*?)</title>", otro, re.S)
    assert m and m.group(1).strip() and not m.group(1).strip().startswith("·")

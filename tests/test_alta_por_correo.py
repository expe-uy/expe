"""Alta por correo: el error de formato, el número que no aparece, el canal elegido, el correo que no salió y la línea de la IP. Se
afirma contra la página, con los textos escritos acá.
"""
import re

import pytest

import politicas
from tests._base_css import con_hojas
import textos
from sender import transporte
from tests.test_alta import montar, IUE  # noqa: F401 (fixture)

BUSCAR = {"iue": IUE, "desde": "0"}


@pytest.fixture
def llave(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)


@pytest.fixture
def ambos(llave, monkeypatch):
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)


def _plano(html):
    """Lo que se lee: sin etiquetas y con los espacios normalizados."""
    sin_en_linea = re.sub(r"</?(?:span|a)\b[^>]*>", "", html)   # Las de adentro de una frase no la cortan
    return " ".join(re.sub(r"<[^>]+>", " ", sin_en_linea).split())


def test_el_error_de_formato_dice_de_que_partes_se_arma_y_el_ejemplo_no_se_parte(montar, llave):
    cliente, repo, *_ = montar()
    r = cliente.post("/alta/buscar", data={"iue": "999-99999/99", "desde": "0"})
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and repo.consultas == []
    assert ("Se arma con un número, un guion, otro número, una barra y el año, así: 1-12345/2025. "
            "Está arriba, en el papel del juzgado.") in _plano(html)
    # El ejemplo, en el error y en la ayuda del campo, dentro de un span que no se corta
    assert html.count('<span class="sin-corte">1-12345/2025</span>') == 2
    assert ".sin-corte { white-space: nowrap; }" in con_hojas(cliente, html)
    # El bot no cambia: sigue con su texto
    assert "Tiene que ser así" in textos.BOT_IUE_MAL_FORMADA


def test_el_formulario_de_siempre_usa_el_mismo_error_de_formato(montar, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    cliente, *_ = montar()
    r = cliente.post("/alta", data={"email": "a@b.uy", "iue": "999-99999/99", "desde": "0"})
    assert r.status_code == 400
    assert "Se arma con un número, un guion, otro número, una barra y el año" in _plano(r.get_data(as_text=True))


def test_sin_cortar_iue_no_toca_lo_de_adentro_de_una_etiqueta(montar):
    from markupsafe import Markup
    cliente, *_ = montar()
    filtro = cliente.application.jinja_env.filters["sin_cortar_iue"]
    salida = str(filtro(Markup('<a href="https://x.uy/1-12345/2025">ver 1-12345/2025</a> y 998-1/2099')))
    assert 'href="https://x.uy/1-12345/2025"' in salida
    assert 'ver <span class="sin-corte">1-12345/2025</span></a>' in salida
    assert '<span class="sin-corte">998-1/2099</span>' in salida
    # Un texto sin marcar se escapa antes: lo que escribió alguien no entra como HTML
    assert "&lt;b&gt;" in str(filtro("<b>1-12345/2025</b>"))


def test_el_numero_que_no_aparece_dice_las_dos_causas(montar, llave):
    cliente, repo, *_ = montar(estado="NO EXISTE")
    r = cliente.post("/alta/buscar", data=BUSCAR)
    assert r.status_code == 404
    plano = _plano(r.get_data(as_text=True))
    assert (f"No encontramos el expediente {IUE}. Puede haber un número mal escrito, o el juzgado todavía no lo "
            "cargó. Revisá el número; si está bien, probá de nuevo en unos días o buscalo en el sistema del Poder "
            "Judicial.") in plano
    assert repo.escrito == []


def test_el_resultado_llega_sin_nada_elegido(montar, ambos):
    """Primero se elige por dónde; el correo se pide recién al tocar «Por correo»."""
    cliente, *_ = montar()
    html = cliente.post("/alta/buscar", data=BUSCAR).get_data(as_text=True)
    assert '<div id="formulario-correo" class="formulario-correo" hidden>' in html and "medio-telegram" in html


def test_la_portada_del_alta_sigue_empezando_cerrada(montar, ambos):
    """La otra dirección: sin error y sin búsqueda previa, nada viene elegido."""
    cliente, *_ = montar()
    html = cliente.get("/alta").get_data(as_text=True)
    assert 'aria-pressed="true"' not in html
    assert 'id="iue"' in html and "medio-correo-boton" not in html  # Va directo el número; el canal se elige después


def test_el_correo_que_no_salio_va_sin_genero_y_ofrece_probar_de_nuevo(montar):
    cliente, repo, _, transp = montar()
    transp.falla_con = transporte.Resultado(ok=False, error="sin credenciales")
    r = cliente.post("/alta", data={"email": "a@ej.uy", "iue": IUE, "desde": "7"})
    html = r.get_data(as_text=True)
    plano = _plano(html)
    assert r.status_code == 502
    assert "Es un problema técnico de nuestro lado." in plano
    assert "Probá de nuevo en unos minutos." in plano
    assert "tranquilo" not in plano and "en un rato" not in plano
    # «Probar de nuevo» manda el mismo pedido, por POST, con lo que ya se escribió
    form = re.search(r'<form method="post" action="/alta" class="reintentar" data-prueba-de-trabajo>(.*?)</form>', html, re.S)
    assert form, "falta el botón de probar de nuevo"
    assert f'name="iue" value="{IUE}"' in form.group(1)
    assert 'name="email" value="a@ej.uy"' in form.group(1)
    assert 'name="desde" value="7"' in form.group(1)
    assert ">Probar de nuevo<" in form.group(1)
    assert ">Volver al inicio<" in html


def test_probar_de_nuevo_manda_el_correo(montar):
    """El botón no es decorativo: el mismo pedido, con el envío sano, sale."""
    cliente, repo, _, transp = montar()
    transp.falla_con = transporte.Resultado(ok=False, error="sin credenciales")
    html = cliente.post("/alta", data={"email": "a@ej.uy", "iue": IUE, "desde": "0"}).get_data(as_text=True)
    campos = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">',
                             re.search(r'class="reintentar"[^>]*>(.*?)</form>', html, re.S).group(1)))
    transp.falla_con = None
    r = cliente.post("/alta", data=campos)
    assert r.status_code == 200 and len(transp.enviados) == 1

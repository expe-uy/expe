"""B935 (26/11/2026, auditoría de la web con una usuaria externa, bandeja 14:50): el alta por correo, sus errores y el
canal que se eligió.

Qué se afirma, cada cosa contra la página que sale y no contra la constante sola:
  - el error de formato dice de qué partes se arma el número, y el ejemplo no se parte al final del renglón;
  - el número que no aparece dice las dos causas probables y qué hacer con cada una;
  - quien buscó «Por correo» llega al resultado con el correo abierto, no con Telegram marcado;
  - el resultado dice cómo va a reconocer que es el suyo (la carátula sale recién en la pantalla del enlace del correo);
  - el correo que no salió va sin género, dice «en unos minutos» y ofrece «Probar de nuevo» con lo ya escrito;
  - la línea de la dirección IP dice el mismo dato como medida de seguridad.
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import re

import pytest

import politicas
from tests._base_css import con_hojas
import textos
from sender import transporte
from tests.test_alta import montar, IUE  # noqa: F401  (fixture)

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
    sin_en_linea = re.sub(r"</?(?:span|a)\b[^>]*>", "", html)   # las de adentro de una frase no la cortan
    return " ".join(re.sub(r"<[^>]+>", " ", sin_en_linea).split())


def test_el_error_de_formato_dice_de_que_partes_se_arma_y_el_ejemplo_no_se_parte(montar, llave):
    cliente, repo, *_ = montar()
    r = cliente.post("/alta/buscar", data={"iue": "999-99999/99", "desde": "0"})
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and repo.consultas == []
    assert ("Se arma con un número, un guion, otro número, una barra y el año, así: 1-12345/2025. "
            "Está arriba, en el papel del juzgado.") in _plano(html)
    # el ejemplo, en el error y en la ayuda del campo, dentro de un span que no se corta
    assert html.count('<span class="sin-corte">1-12345/2025</span>') == 2
    assert ".sin-corte { white-space: nowrap; }" in con_hojas(cliente, html)
    # el bot no cambia: sigue con su texto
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
    # un texto sin marcar se escapa antes: lo que escribió alguien no entra como HTML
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


def test_el_resultado_llega_sin_nada_elegido_y_con_lo_que_se_guarda_a_la_vista(montar, ambos):
    """B1121 ampliada (el responsable, 04/12/2026 03:05): ninguno viene elegido, tampoco después de buscar desde «Por correo»."""
    cliente, *_ = montar()
    html = cliente.post("/alta/buscar", data=BUSCAR).get_data(as_text=True)
    assert 'aria-pressed="true"' not in html
    assert '<div id="formulario-correo" class="formulario-correo" hidden>' in html
    # el aviso de qué se guarda va fuera del formulario: se lee sin elegir nada
    assert "no guardamos lo que buscaste" in html[html.index("</section>"):]


def test_la_portada_del_alta_sigue_empezando_cerrada(montar, ambos):
    """La otra dirección: sin error y sin búsqueda previa, nada viene elegido."""
    cliente, *_ = montar()
    html = cliente.get("/alta").get_data(as_text=True)
    assert 'aria-pressed="true"' not in html
    assert '<div id="formulario-correo" class="formulario-correo" hidden>' in html


def test_el_resultado_dice_como_va_a_reconocer_que_es_el_suyo(montar, llave):
    cliente, *_ = montar(caratula="INVENTADA, ANA C/ EJEMPLO, LUIS - DAÑOS Y PERJUICIOS")
    html = cliente.post("/alta/buscar", data=BUSCAR).get_data(as_text=True)
    assert ("Cuando confirmes tu correo te mostramos el nombre del juicio, para que reconozcas que es el tuyo."
            in _plano(html))
    assert "INVENTADA" not in html, "R1: la carátula no sale en el resultado"


def test_lo_que_promete_el_resultado_lo_cumple_la_pantalla_del_enlace():
    """La pantalla a la que lleva el enlace del correo muestra la carátula (`info`, que arma `sesion.info_encontrado`)."""
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parent.parent
    plantilla = (raiz / "web" / "plantillas" / "alta_reconocer.html").read_text(encoding="utf-8")
    assert 'info.split("\\n\\n")' in plantilla
    codigo = (raiz / "web" / "alta.py").read_text(encoding="utf-8")
    assert '"alta_reconocer.html"' in codigo and "info_encontrado" in codigo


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
    form = re.search(r'<form method="post" action="/alta" class="reintentar">(.*?)</form>', html, re.S)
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
                             re.search(r'class="reintentar">(.*?)</form>', html, re.S).group(1)))
    transp.falla_con = None
    r = cliente.post("/alta", data=campos)
    assert r.status_code == 200 and len(transp.enviados) == 1


def test_la_linea_de_la_ip_dice_el_mismo_dato_como_medida_de_seguridad(montar, llave):
    h = politicas.HORAS_REGISTRO_BUSQUEDAS
    cliente, *_ = montar()
    plano = _plano(cliente.post("/alta/buscar", data=BUSCAR).get_data(as_text=True))
    assert (f"Por seguridad guardamos desde dónde se hizo la búsqueda (la dirección IP) y la hora, durante {h} "
            "horas. Si no dejás tu correo, no guardamos lo que buscaste. Más en las preguntas frecuentes.") in plano
    assert "para detectar abusos" not in plano

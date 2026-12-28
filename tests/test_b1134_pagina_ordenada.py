"""La página del expediente ordenada para quien no es abogado. Datos inventados enteros (R5)."""
import re
from datetime import date, datetime, time, timedelta

import dias
import politicas
import textos
from tests.test_web import fila, mov, montar  # noqa: F401
from web import glosario

DECRETOS = {"3031/2026": "Cítese a audiencia, oficiándose a ETEC.", "3032/2026": "Téngase presente y agréguese."}
MOVIMIENTOS = [mov("Decreto", "3031/2026"), mov("Decreto", "3032/2026"), mov("Mesa De Prueba")]


def _pagina(montar, f=None, movimientos=None):
    cliente, _ = montar(f or fila(), movimientos=movimientos or MOVIMIENTOS, decretos=DECRETOS)
    return cliente.get("/v/tok").get_data(as_text=True)


def _primera_tarjeta(html):
    desde = html.index('class="ficha')
    return html[desde:html.index('class="dia', desde)]


def test_lo_nuevo_va_antes_de_cualquier_texto_de_resolucion(montar):
    html = _pagina(montar)
    assert html.index(textos.LO_NUEVO_TITULO) < html.index('class="resolucion"')
    assert "Resolución:" in _primera_tarjeta(html)


def test_cada_resolucion_tiene_su_tarjeta_con_numero_y_fecha(montar):
    html = _pagina(montar)
    titulos = re.findall(r"<h2>(Resolución [^<]+)</h2>", html)
    assert sorted(t.split()[1] for t in titulos) == ["3031/2026", "3032/2026"]
    assert all(re.search(r" del \d\d/\d\d/\d{4}$", t) for t in titulos)
    assert html.count("bloque-resolucion") == 2 and html.count("data-plegar") == 2


def test_hay_un_solo_recorrido_y_sin_desplegables(montar):
    html = _pagina(montar, movimientos=[mov("Despacho Del Juez"), mov("Mesa De Prueba")])
    assert html.count(f"<h2>{textos.RECORRIDO_TITULO}</h2>") == 1
    assert textos.RECORRIDO_LINEA not in html and 'class="paso' not in html
    assert "Despacho del juez" in html and "Despacho Del Juez" not in html


def test_el_titulo_del_recorrido_dice_de_que_es_y_la_lista_va_a_la_vista(montar):
    """El título con sus dos puntos y debajo la lista, sin plegable."""
    html = _pagina(montar, movimientos=[mov("Despacho Del Juez"), mov("Mesa De Prueba")])
    assert "<h2>Por dónde pasó el expediente:</h2>" in html
    tarjeta = html[html.index('class="dia recorridos"'):html.index('id="recorrido-lista"')]
    assert "<details" not in tarjeta and "hidden" not in tarjeta


def test_la_primera_tarjeta_dice_donde_esta_y_no_explica_la_oficina(montar):
    primera = _primera_tarjeta(_pagina(montar, movimientos=[mov("Oficina Actuaria")]))
    explicacion = dias.explicacion_oficina("Oficina Actuaria")
    assert textos.LO_NUEVO_ESTA_EN in primera
    assert explicacion and explicacion not in primera
    assert f'href="#{dias.ancla_oficina("Oficina Actuaria")}"' in primera


def test_la_hora_de_la_consulta_va_al_pie(montar):
    html = _pagina(montar, f=fila(ultimo_chequeo_at=datetime.now(politicas.TZ) - timedelta(hours=2)))
    assert "Información actualizada al " in html
    assert "actualizada al " not in _primera_tarjeta(html)
    assert "No pudimos consultar" not in html


def test_con_mas_de_un_dia_sin_consultar_se_avisa_arriba(montar):
    html = _pagina(montar, f=fila(ultimo_chequeo_at=datetime.now(politicas.TZ) - timedelta(hours=30)))
    assert "No pudimos consultar el Poder Judicial desde el " in _primera_tarjeta(html)
    # El pie dice siempre de cuándo es la información (08:57), también atrasada.
    assert "Información actualizada al " in html


def test_etec_se_marca_dentro_de_una_resolucion():
    html, encontrados = glosario.resaltar("Oficiándose a ETEC.")
    assert re.search(r'<a class="termino" href="#[^"]+">ETEC</a>\.', html)
    assert [t.frase for _, t in encontrados] == ["ETEC"]


def test_las_oficinas_van_con_mayuscula_solo_al_principio():
    assert dias.oficinas_de(["Mesa De Prueba", "DESPACHO DEL JUEZ", "Casillero Solicitudes Etec"]) == [
        "Mesa de prueba", "Despacho del juez", "Casillero solicitudes ETEC"]


def test_las_siglas_no_se_vuelven_palabras():
    """En el aviso y en el bot «ALDE» no puede salir «Alde», esté o no en nuestra lista."""
    siglas = ["ALDE", "BADE", "CEPA", "NOTI", "OFAC", "PRES", "REMI", "TIMP", "ETEC", "DPS", "ITF", "ZZQ"]
    assert [dias.nombre_de_oficina(s) for s in siglas] == siglas
    assert dias.nombre_de_oficina("Alde") == "ALDE"


def test_los_textos_nuevos():
    assert textos.EXPLICACION_BOTON_IA == "Explicar esta resolución"
    assert textos.JUZGADO_MAS_INFO == "+ datos del Juzgado"
    assert textos.JUZGADO_MAS_INFO_NOMBRE == "Más datos del Juzgado"
    assert textos.audiencia_corta({"fecha": date(2026, 12, 15), "hora": time(10, 0)}).endswith(" a las 10:00")


def test_la_frase_del_proveedor_de_ia_no_pierde_espacios():
    """En /privacidad salía «resolución,le» y «apretás«Explicar»."""
    botones = f"«{textos.EXPLICACION_BOTON_IA}» o «{textos.EDICTO_LLANO_BOTON}»"
    assert f"apretás {botones}, el texto" in textos.LLANO_IA_PRIVACIDAD

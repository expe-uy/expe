"""B651 (el responsable, 10/11/2026): LA MAQUETA DE LOS 20 CORREOS Y EL TEXTO DE LOS TRES DE ALTA.

«Basta de botones gigantes.. y ese discurso miedoso». Los 20 correos que el sistema puede mandar (armados por `scripts/galeria.py::correos()` con los productores
reales y datos inventados) cumplen la maqueta de siempre de los correos HTML: columna de 560 a 600 px, cuerpo de 16 px con interlineado 1,5, título de 22 a 24 px,
texto chico de 13 a 14 px, y el botón del ancho de su texto, a la izquierda como el texto, nunca de lado a lado. Y los tres correos de alta llevan el texto del responsable, palabra por palabra.
"""
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import galeria            # noqa: E402
import textos             # noqa: E402
from sender import html_correo   # noqa: E402
from tests.taller_marca import solo_en_el_taller   # noqa: E402
from sender.transporte import con_marca


@pytest.fixture(scope="module")
def los_correos():
    return [(nombre, estado, galeria._html_de(msg), msg) for nombre, estado, msg, _ in galeria.correos() if msg is not None]


def _tamanos(html):
    return [int(n) for n in re.findall(r"font-size:(\d+)px", html)]


def test_la_columna_mide_entre_560_y_600_px():
    assert 560 <= html_correo.ANCHO_MAXIMO <= 600


def test_hay_los_20_correos(los_correos):
    assert len(los_correos) >= 20


def test_cada_correo_cumple_la_maqueta(los_correos):
    """B651 (chat de decisiones, 11/11/2026 22:55): LOS 20 SON LA MAQUETA QUE APROBÓ EL RESPONSABLE (`decisiones/maquetas/b651-correos.html`): fondo `#f4f2ec`, caja blanca de 12 px con 28 px por 24 px de relleno, sin
    línea debajo del logo, título de 21 px, cuerpo de 16 px a 1,55, botón ámbar `#e8c46a` con texto `#1a1606` de 12 px por 20 px y 15 px en 600, la firma sin la bajada, el enlace de respaldo DESPUÉS de la firma
    y el aviso legal fuera de la caja."""
    for nombre, estado, html, _ in los_correos:
        assert html, (nombre, estado)
        assert f"max-width:{html_correo.ANCHO_MAXIMO}px" in html, (nombre, estado)
        assert 'class="x-fondo" style="margin:0;padding:0;background:#f4f2ec"' in html, (nombre, estado, "fondo")
        assert re.search(r'<td class="x-tarjeta x-texto" style="background:#ffffff;border-radius:12px;padding:28px 24px;', html), (nombre, estado, "caja")
        assert "border-bottom" not in re.search(r'<p class="x-marca[^>]*>', html).group(0), (nombre, estado, "sin línea bajo el logo")
        titulo = re.search(r'<h1[^>]*font-size:(\d+)px', html)
        assert titulo and int(titulo.group(1)) == 21, (nombre, estado)
        tablas = re.findall(r'<table role="presentation" align="left"[^>]*>', html)
        assert len(tablas) >= len(re.findall(r'<td class="x-boton(?:-2)?" ', html)), (nombre, estado, "cada botón a la izquierda")
        for tabla in tablas:
            assert 'width="100%"' not in tabla, (nombre, estado)
        botones = re.findall(r'<a class="x-boton-a"[^>]*>', html)
        for boton in botones:
            assert "padding:12px 20px" in boton and "font-size:15px;font-weight:600" in boton and "color:#1a1606" in boton, (nombre, estado)
        for celda in re.findall(r'<td class="x-boton" [^>]*>', html):
            assert 'bgcolor="#e8c46a"' in celda and "border-radius:8px" in celda, (nombre, estado)
        for celda in re.findall(r'<td class="x-boton-2" style="[^"]*">', html):
            assert "border:1.5px solid #d6c9a4" in celda, (nombre, estado)
        # la firma sin la bajada, con 28 px de aire, y el respaldo DESPUÉS de ella
        assert re.search(r'margin:28px 0 0[^>]*>Muchas gracias,<br>expe<br><a href="https://expe.com.uy"[^>]*>expe.com.uy</a></p>', html), (nombre, estado, "firma")
        if botones:
            assert html.index("Muchas gracias,") < html.index(textos.CORREO_SI_EL_BOTON_NO_FUNCIONA), (nombre, estado, "el respaldo va después de la firma")
            assert 'border-top:1px solid #ece8de;font-size:13px' in html, (nombre, estado)
        # el aviso legal, FUERA de la caja y a la izquierda, en 12 px
        if "x-legal-fila" in html:
            caja, legal = html.split('class="x-legal-fila"')
            assert "</td></tr>" in caja.split('class="x-tarjeta')[1] and "font-size:12px" in legal.split("</td>")[0] and "text-align:left" in legal.split("</td>")[0], (nombre, estado)
            # el párrafo de adentro NO puede pisar los 12 px de la celda con los 16 px del cuerpo (chat de decisiones, 12/11/2026 00:05)
            for parrafo in re.findall(r'<p class="x-legal"[^>]*>', legal):
                assert "font-size:12px" in parrafo, (nombre, estado, "el aviso legal se ve en 12 px")
        # los correos de edictos: «Dejar de recibir estos avisos» es un BOTÓN secundario con borde, debajo de «Ver el edicto»
        if "/apagar" in html:
            boton = re.search(r'<td class="x-boton-2" [^>]*><a class="x-boton-2-a" href="[^"]*/apagar[^"]*"[^>]*>([^<]*)</a>', html)
            assert boton and boton.group(1) == textos.CORREO_ENLACE_APAGAR, (nombre, estado, "apagar como botón secundario")
            assert html.index('class="x-boton-a"') < boton.start(), (nombre, estado)
        # la escala de letra de la maqueta
        assert set(_tamanos(html)) <= {12, 13, 14, 15, 16, 18, 21}, (nombre, estado, sorted(set(_tamanos(html))))


def test_ninguna_captura_ni_correo_usa_divorcio_de_apodo(los_correos):
    """B651: el ejemplo no tiene que sugerir una materia sensible: el apodo de los correos de ejemplo es «expediente 1»."""
    for nombre, estado, html, msg in los_correos:
        assert "divorcio" not in html.lower() and "divorcio" not in msg.get_body(preferencelist=("plain",)).get_content().lower(), (nombre, estado)


def test_sin_modo_oscuro_forzado_el_cliente_decide(los_correos):
    for nombre, estado, html, _ in los_correos:
        assert 'name="color-scheme" content="light dark"' in html and "@media (prefers-color-scheme: dark)" in html, (nombre, estado)
        assert 'bgcolor="#12120e"' not in html, (nombre, estado)


def _correo(los_correos, asunto):
    for nombre, estado, html, msg in los_correos:
        if msg["Subject"] == con_marca(asunto):
            return html, msg.get_body(preferencelist=("plain",)).get_content()
    raise AssertionError(f"no hay un correo con el asunto {asunto!r}")


def test_la_confirmacion_de_alta_lleva_el_texto_del_responsable(los_correos):
    html, texto = _correo(los_correos, "Confirmá tu dirección para recibir nuestros avisos")
    plano = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "Hola, somos expe." in plano and "Confirmar dirección de correo" in plano
    assert textos.CORREO_SI_EL_BOTON_NO_FUNCIONA in plano
    assert "Si no lo pediste, ignorá este correo." in plano
    assert "Muchas gracias," in plano and 'href="https://expe.com.uy"' in html
    for fuera in ("Alguien pidió", "no se activa nada", "No somos el Poder Judicial"):
        assert fuera not in plano and fuera not in texto, fuera
    assert "1-12345/2025" not in html and "1-12345/2025" not in texto   # R1


def test_la_confirmacion_de_edictos_lleva_el_texto_del_responsable_y_no_el_nombre(los_correos):
    html, texto = _correo(los_correos, "Confirmá tu dirección para buscar edictos")
    plano = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    # B939 (bandeja 26/11/2026 15:10): «nombres» pasa a «tu nombre (o el que escribiste)».
    assert ("Te ayudamos a buscar tu nombre (o el que escribiste) en los edictos que publica el Poder Judicial y avisamos"
            " por correo si aparece alguno.") in plano
    assert "Confirmar dirección de correo" in plano and "Si no lo pediste, ignorá este correo." in plano
    assert "Inventado" not in html and "Ana" not in plano.replace("Anal", "")   # R8: el nombre buscado no viaja


def test_la_bienvenida_tiene_el_texto_del_responsable_y_dejar_de_seguir_es_un_boton_secundario(los_correos):
    html, texto = _correo(los_correos, "Ya estás siguiendo un expediente")
    plano = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert re.search(r"Listo: ya estás siguiendo un expediente, bajo el nombre «[^»]+»\.", plano)
    assert "Te escribimos cuando haya un movimiento nuevo en el expediente." in plano
    assert "Ver mi expediente" in plano
    secundario = re.search(r'<td class="x-boton-2" style="([^"]*)"><a class="x-boton-2-a[^"]*" href="[^"]*/b/[^"]*" style="([^"]*)">Dejar de seguirlo</a>', html)
    assert secundario, "«Dejar de seguirlo» tiene que ser un botón secundario"
    assert "border:1.5px solid #d6c9a4" in secundario.group(1) and "color:#1f1e1a" in secundario.group(2)   # B651: la maqueta aprobada
    assert html.index('<td class="x-boton-2"') > html.index('<td class="x-boton"'), "debajo del principal"
    assert re.search(r'<table role="presentation" align="left"[^>]*>(?=<tr><td class="x-boton-2")', html)


# --- B652: el logo de expe arriba de cada correo -----------------------------------------------------------------------------------------------------------

def test_los_20_correos_llevan_el_logo_de_expe_como_png_de_28_px_con_alt(los_correos):
    for nombre, estado, html, msg in los_correos:
        imgs = re.findall(r"<img [^>]*>", html)
        if not re.search(r"https?://", msg.get_body(preferencelist=("plain",)).get_content()):
            assert not imgs, (nombre, estado)   # B651: un correo sin ningún enlace (el de «ahora también miramos los edictos») no lleva la imagen
            continue
        assert len(imgs) == 1, (nombre, estado)
        img = imgs[0]
        assert 'alt="expe"' in img and 'width="28"' in img and 'height="28"' in img, (nombre, estado)
        # B941: el origen es el de expe, el del último enlace (el del pie), y no el del primero: en el recordatorio y el 17 el primero es el mapa
        # del juzgado (www.google.com) y el logo salía roto.
        origen = re.match(r"https?://[^/\s]+", re.findall(r"https?://\S+", msg.get_body(preferencelist=("plain",)).get_content())[-1]).group(0)
        assert "google" not in img, (nombre, estado)
        assert f'src="{origen}/static/correo-logo.png"' in img and f'srcset="{origen}/static/correo-logo-2x.png 2x"' in img, (nombre, estado)
        assert "?" not in img, "sin parámetros: no es rastreo"


def test_los_dos_png_existen_con_su_tamano():
    for nombre, lado in (("correo-logo.png", 28), ("correo-logo-2x.png", 56)):
        datos = (RAIZ / "web" / "static" / nombre).read_bytes()
        assert datos[:8] == b"\x89PNG\r\n\x1a\n", nombre
        ancho, alto = int.from_bytes(datos[16:20], "big"), int.from_bytes(datos[20:24], "big")
        assert (ancho, alto) == (lado, lado), nombre


@solo_en_el_taller
def test_el_logo_sale_de_los_mismos_hexagonos_que_la_web():
    import generar_logo_correo as g
    assert len(g.poligonos()) == 3
    assert g.COLOR == "#c28800"


def test_los_botones_del_aviso_son_cortos_apilados_y_sin_ancho_minimo_fijo(los_correos):
    """B651 (el responsable, 11/11/2026): «Ver movimientos» y «Dejar de seguir», uno debajo del otro; el ancho sale del texto más largo, nunca de un ancho mínimo fijo en ningún correo."""
    html, _ = _correo(los_correos, textos.ASUNTOS[textos.MOVIMIENTO])
    assert re.search(r'href="[^"]*/v/[^"/]+/actual"[^>]*>Ver movimientos</a>', html)
    assert re.search(r'href="[^"]*/b/[^"]*"[^>]*>Dejar de seguir</a>', html)
    assert html.index("Ver movimientos") < html.index(">Dejar de seguir<")
    assert html.count('<table role="presentation" align="left"') >= 2
    for _, _, h, _ in los_correos:
        assert "min-width" not in h, "ningún botón de correo lleva ancho mínimo fijo"


def test_el_aviso_de_novedad_titula_con_el_apodo_y_ningun_correo_lleva_emoji_ni_ver_todos_tus_expedientes(los_correos):
    """B651 (chat de decisiones con el criterio del responsable, 11/11/2026 21:10): el título del aviso de novedad es «Novedad en «apodo»» (la maqueta aprobada) y el asunto sigue sin el apodo (R1);
    ningún correo lleva emoji. B702 (17/11): el pie de la cuenta dice «Tus expedientes», y el aviso lo lleva."""
    html, texto = _correo(los_correos, textos.ASUNTOS[textos.MOVIMIENTO])
    assert re.search(r'<h1[^>]*>Novedad en «[^»]+»</h1>', html)
    assert "Novedad en «" not in re.sub(r"<h1.*?</h1>", "", html, flags=re.S), "el título no se repite como párrafo"
    for nombre, estado, h, msg in los_correos:
        plano = msg.get_body(preferencelist=("plain",)).get_content()
        assert not re.search("[\U0001F300-\U0001FAFF☀-➿]", h + plano), (nombre, "emoji")
        assert "Ver todos tus expedientes" not in h + plano, nombre
    assert "Tus expedientes" in html and "/m/" in html, "el aviso lleva la entrada a la página de la cuenta"

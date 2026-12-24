"""La parte HTML de cada correo (B445, 21/10/2026): dos partes, mismo contenido, sin nada de afuera."""
import re
from html.parser import HTMLParser

import pytest

from sender import html_correo, transporte
from tests.test_contraste import ratio

TEXTO = (
    "Hubo un movimiento en un expediente que seguís. Entrá al enlace para ver qué pasó, con una\n"
    "explicación de las palabras difíciles.\n\n"
    "Ver el expediente: https://ej.uy/v/tokenABC123.\n\n"
    "- Para dejar de recibir estos avisos: https://ej.uy/b/tokenXYZ\n"
    "- Para borrar todo: https://ej.uy/b/tokenXYZ/borrar\n\n"
    "expe no es el Poder Judicial ni un estudio jurídico.")
ASUNTO = "Hay novedades en tu expediente"


BLOQUES = {"p", "li", "ul", "br", "div", "h1", "h2", "body", "table", "tr", "td"}


class _Visible(HTMLParser):
    """El texto que lee el lector de pantalla: sin `<title>`, `<style>` ni el `<h1>` (que es el asunto), y SIN lo que está bajo `aria-hidden="true"` (la marca «expe»).

    Las tablas y las celdas separan como bloques (B394)."""

    def __init__(self):
        super().__init__()
        self.pila, self.partes = [], []

    def handle_starttag(self, tag, attrs):
        oculto = ("aria-hidden", "true") in attrs
        self.pila.append("oculto" if oculto else tag)
        if tag in BLOQUES:
            self.partes.append(" ")

    def handle_endtag(self, tag):
        if tag in BLOQUES:
            self.partes.append(" ")
        while self.pila:
            if self.pila.pop() in (tag, "oculto"):
                break

    def handle_data(self, data):
        if not set(self.pila) & {"title", "style", "h1", "head", "oculto"}:
            self.partes.append(data)


def visible(html):
    p = _Visible()
    p.feed(html)
    return " ".join("".join(p.partes).split())


def sin_viñetas(texto):
    """El texto sin el «- » de las listas: en la HTML lo pone el `<li>`."""
    return " ".join(re.sub(r"(?m)^\s*[-*] ", "", texto).split())


def comparable_texto(plano):
    """B642: el TEXTO PLANO sin lo que la HTML cambia a propósito: la frase corta que antecede a un enlace (se vuelve el texto del botón o del enlace), los enlaces secundarios y
    el «Ver la resolución: https://…» en un renglón, y las direcciones (que en la HTML siguen a la vista, pero con su línea de respaldo)."""
    import textos
    lineas, salida = plano.splitlines(), []
    for i, l in enumerate(lineas):
        siguiente = lineas[i + 1].strip() if i + 1 < len(lineas) else ""
        if l.rstrip().endswith(":") and re.fullmatch(r"https?://\S+", siguiente) and len(l.strip()) < 55:
            continue                                                  # la frase del botón o del enlace secundario
        if re.search(r"https?://\S+/(m|b)/\S+|/apagar", l) or re.fullmatch(r"\s*- (Para .*?): https?://\S+", l):
            continue                                                  # enlaces secundarios (la cuenta, la baja, apagar, borrar todo)
        if re.fullmatch(r"https?://\S*/(m|b)/\S+|https?://\S+/apagar", l.strip()):
            continue
        salida.append(l)
    return sin_viñetas(re.sub(r"https?://\S+", "", "\n".join(salida)).replace(textos.FIRMA_CORREO, "").replace("Muchas gracias,\nexpe\nexpe.com.uy", ""))


def comparable_html(html):
    """El texto visible de la HTML sin los textos nuevos de B642 (botones, enlaces con texto, la línea de respaldo) ni las direcciones."""
    import textos
    v = visible(html)
    for etiqueta in ([e for _, e in textos.CORREO_BOTONES] + [textos.CORREO_BOTON_POR_DEFECTO, textos.CORREO_ENLACE_CUENTA, textos.CUENTA_BOTON_MENOS, textos.CORREO_ENLACE_BAJA,
                                                              textos.CORREO_ENLACE_APAGAR, textos.CORREO_ENLACE_BORRAR, textos.CORREO_SI_EL_BOTON_NO_FUNCIONA,
                                                              textos.CORREO_BOTON_VER_MOVIMIENTOS, textos.CORREO_BOTON_DEJAR_DE_SEGUIRLO, textos.CORREO_BOTON_DEJAR_DE_SEGUIR]):
        v = v.replace(etiqueta, " ")
    v = v.replace("Muchas gracias, expe expe.com.uy", " ")   # B651: la firma es de la HTML y va siempre al final
    return " ".join(re.sub(r"https?://\S+", "", v).split())


def _partes(msg):
    plano = msg.get_body(preferencelist=("plain",))
    alt = msg.get_body(preferencelist=("html",))
    return plano.get_content(), alt.get_content()


@pytest.fixture(params=["aviso", "simple"])
def mensaje(request):
    if request.param == "aviso":
        return transporte.armar_mensaje("avisos@ej.uy", "p@ej.uy", ASUNTO, TEXTO, "https://ej.uy/b/tokenXYZ")
    return transporte.armar_mensaje_simple("avisos@ej.uy", "p@ej.uy", ASUNTO, TEXTO)


def test_cada_tipo_de_correo_sale_en_dos_partes_texto_primero(mensaje):
    assert mensaje.get_content_type() == "multipart/alternative"
    assert [p.get_content_type() for p in mensaje.iter_parts()] == ["text/plain", "text/html"]
    assert mensaje.get_content() == TEXTO + "\n", "`get_content()` sigue dando el texto, que es la fuente"


def test_el_texto_visible_de_la_html_equivale_al_de_texto(mensaje):
    plano, html = _partes(mensaje)
    assert comparable_html(html) == comparable_texto(plano)


def test_la_html_no_trae_nada_de_afuera_ni_rastreo(mensaje):
    _, html = _partes(mensaje)
    # B652: LA ÚNICA IMAGEN ES EL LOGO DE EXPE, del mismo origen que los enlaces del correo, con ruta fija y SIN parámetros ni token (no es rastreo)
    logos = re.findall(r'<img src="(https://ej\.uy/static/correo-logo\.png)" srcset="(https://ej\.uy/static/correo-logo-2x\.png) 2x" width="28" height="28" alt="expe"[^>]*>', html)
    assert len(logos) == 1, "el logo de expe, una vez"
    # se saca SOLO el logo (la forma exacta de arriba): cualquier otra imagen, como un pixel de rastreo, tiene que seguir frenando el test
    sin_logo = re.sub(r'<img src="https://ej\.uy/static/correo-logo\.png" srcset="https://ej\.uy/static/correo-logo-2x\.png 2x" width="28" height="28" alt="expe"[^>]*>', "", html)
    assert not re.search(r"<img|<link|<script|<iframe|@import|url\(|src=", sin_logo, re.I)
    # toda dirección está en un `href` que ya estaba en el texto, y nada más
    urls_html = set(re.findall(r'href="([^"]+)"', sin_logo)) - {"https://expe.com.uy"}   # B651: la firma lleva el enlace a expe.com.uy; el respaldo repite la del botón
    urls_texto = re.findall(r"https?://[^\s.,;:)»]+(?:\.[^\s.,;:)»]+)*", TEXTO)
    assert sorted(urls_html) == sorted(set(urls_texto))
    assert "http" not in re.sub(r'href="[^"]+"|>https?://[^<]+<', "", sin_logo), "sin imágenes ni recursos remotos que no sean el logo"


def test_la_html_es_accesible_y_de_una_columna(mensaje):
    _, html = _partes(mensaje)
    assert '<html lang="es">' in html
    assert f"<title>{ASUNTO}</title>" in html and html.count("<h1") == 1
    # B614 (bajo 11 de B617): el `<h1>` es el asunto del correo, ni más ni menos; `visible()` lo excluye a propósito, así que se compara acá.
    assert re.search(r'<h1[^>]*>' + re.escape(ASUNTO) + r'</h1>', html), "el título de la HTML tiene que ser el asunto del correo"
    assert "max-width:600px" in html and "prefers-color-scheme: dark" in html
    # el enlace se nombra con su propia dirección, nunca con «acá»
    assert ">acá<" not in html.lower() and ">aquí<" not in html.lower()


def test_todo_el_cuerpo_queda_dentro_de_una_sola_region_principal(mensaje):
    """B1197: el lector de pantalla salta al contenido; nada queda afuera, tampoco el aviso legal del pie."""
    _, html = _partes(mensaje)
    cuerpo = re.search(r"<body[^>]*>(.*)</body>", html, re.S).group(1).strip()
    assert html.count('role="main"') == 1
    assert cuerpo.startswith('<div role="main">') and cuerpo.endswith("</div>")
    # El `</div>` del final es el que cierra la región, no el de un bloque de adentro.
    nivel, vuelve_a_cero = 0, []
    for m in re.finditer(r"<(/?)div\b", cuerpo):
        nivel += -1 if m.group(1) else 1
        if nivel == 0:
            vuelve_a_cero.append(m.start())
    assert vuelve_a_cero == [len(cuerpo) - len("</div>")]


@pytest.mark.parametrize("tema", [html_correo.CLARO, html_correo.OSCURO], ids=["claro", "oscuro"])
def test_el_aviso_legal_llega_a_aa_sobre_el_fondo(tema):
    """B1199: el pie va fuera de la caja, así que se mide contra `fondo` y no contra la superficie."""
    assert ratio(tema["legal"], tema["fondo"]) >= 4.5


def test_la_puntuacion_final_no_entra_en_el_enlace():
    html = html_correo.a_html("Mirá https://ej.uy/v/abc.", "A")
    assert 'href="https://ej.uy/v/abc"' in html and ">https://ej.uy/v/abc</a>." in html


def test_lo_que_parece_html_se_escapa():
    html = html_correo.a_html("Hola <script>alert(1)</script> & chau", "A <b>")
    assert "<script>" not in html and "&lt;script&gt;" in html and "&amp;" in html
    assert "<title>A &lt;b&gt;</title>" in html


def test_las_lineas_cortadas_del_texto_se_juntan_y_las_cortas_no():
    largo = "x" * 60
    html = html_correo.a_html(f"{largo}\nresto de la frase\n\ncorta\notra corta", "A")
    assert f"{largo} resto de la frase" in html
    assert "corta<br>otra corta" in html


def test_los_correos_reales_del_recorrido_llevan_las_dos_partes_y_nunca_la_caratula(recorrido):
    from tests.test_recorrido_correo import EMAIL, IUE, _dar_de_alta
    cliente, falso, conn = recorrido
    _dar_de_alta(cliente, falso, conn)
    assert falso.enviados, "salió al menos el correo de verificación"
    for m in falso.enviados:
        assert m.get_content_type() == "multipart/alternative", m["Subject"]
        _, html = _partes(m)
        assert "PEREZ" not in html and "GOMEZ" not in html   # R1 sobre la HTML: la carátula nunca
        assert IUE not in m["Subject"] and IUE not in m.get_content().split("\n", 1)[0]   # B901: el número, solo en el cuerpo
        assert comparable_html(html) == comparable_texto(m.get_content())


from tests.test_recorrido_correo import base, recorrido  # noqa: E402,F401  (fixtures)


def test_B518_el_correo_va_en_la_letra_del_sitio_y_el_enlace_principal_es_un_boton_tocable():
    """Hallazgo 27 y B394: sans del sistema, no Georgia; el enlace principal solo en su renglón es el botón lleno del sitio (celda con `bgcolor`, `<a>` en bloque con 14px de relleno);
    el de la cuenta y el de la baja siguen como texto subrayado."""
    texto = ("Hay un movimiento.\n\nPara leerlo entero:\nhttps://ej.uy/v/tokenAAA\n\n"
             "Ver tus expedientes: https://ej.uy/m/tokenBBB\n\nPara dejar de seguir:\nhttps://ej.uy/b/tokenCCC")
    html = _html_de(texto)
    assert "Georgia" not in html and "-apple-system" in html and "system-ui" in html
    assert re.search(r'<td class="x-boton" bgcolor="#[0-9a-f]{6}"', html), "el botón es una celda con bgcolor (Outlook)"
    principal = re.search(r'<a class="x-boton-a" href="https://ej.uy/v/tokenAAA"[^>]*>', html).group(0)
    assert "display:block" in principal and "padding:12px 20px" in principal   # B651: el botón de la maqueta aprobada
    for secundario in ("https://ej.uy/m/tokenBBB", "https://ej.uy/b/tokenCCC"):
        a = re.search(rf'<a [^>]*href="{secundario}"[^>]*>', html).group(0)
        assert "x-boton" not in a and "text-decoration:underline" in a
    assert ">https://ej.uy/v/tokenAAA</a></p>" in html, "el texto de la dirección sigue a la vista (B651: al final de la caja, después de la firma)"


# --- B394: lo que sumó el rediseño ------------------------------------------------------------------------------------------

def _html_de(texto, asunto=ASUNTO):
    return transporte.armar_mensaje_simple("a@ej.uy", "p@ej.uy", asunto, texto).get_payload()[1].get_content()


def test_B394_el_renglon_corto_con_dos_puntos_entra_en_el_boton_y_le_da_nombre_y_el_que_no_termina_en_dos_puntos_no():
    corto = _html_de("Hola.\n\nPara leer la resolución completa, entrá acá:\nhttps://ej.uy/v/tokenAAA")
    # B642 (1): el botón dice la ACCIÓN («Leer la resolución») y la frase que lo precedía sale; nunca termina en dos puntos
    assert ">Leer la resolución</a>" in corto and "entrá acá:" not in corto
    # sin una frase corta terminada en dos puntos, el botón dice el texto por defecto y no queda vacío: la dirección sigue debajo
    sin_dos_puntos = _html_de("Hola.\n\nEste renglón no termina en dos puntos\nhttps://ej.uy/v/tokenAAA")
    assert ">Abrir el enlace</a>" in sin_dos_puntos and ">https://ej.uy/v/tokenAAA</a></p>" in sin_dos_puntos


def test_B394_el_pie_empieza_en_la_cuenta_o_en_el_pie_fijo_y_nada_de_antes_va_en_el_pie():
    import textos
    con_pie = _html_de(f"Hola.\n\nVer algo: https://ej.uy/v/tokenAAA\n\n{textos.PIE}")
    cuerpo, pie = con_pie.split('<td class="x-legal-fila"')   # B651: el aviso legal va FUERA de la caja, debajo, centrado
    assert "Hola." in cuerpo and "Hola." not in pie
    assert _normal_para_test(textos.PIE) in _normal_para_test(re.sub(r"<[^>]+>", " ", pie))
    sin_pie = _html_de("Hola.\n\nSolo esto.")
    assert 'class="x-legal-fila' not in sin_pie.split("</style>")[1], "la verificación, que no lleva el pie fijo, no tiene celda de aviso legal"


def _normal_para_test(s):
    return " ".join(s.split())


def test_B394_apagar_edictos_y_la_cuenta_no_son_boton_pero_ver_el_edicto_si():
    html = _html_de("Hola.\n\nVer el edicto:\nhttps://ej.uy/e/tokenAAA\n\nPara apagar edictos:\nhttps://ej.uy/e/tokenAAA/apagar\n\nTu cuenta: https://ej.uy/m/tokenBBB")
    assert html.count('class="x-boton-a"') == 1 and 'href="https://ej.uy/e/tokenAAA"' in html.split('class="x-boton-a"')[1].split("</a>")[0]
    # B651 (chat, 12/11): apagar edictos es un BOTÓN secundario con borde, debajo de «Ver el edicto»; la cuenta sigue siendo un enlace de texto
    assert 'class="x-boton-2-a" href="https://ej.uy/e/tokenAAA/apagar"' in html and html.index('class="x-boton-a"') < html.index('class="x-boton-2-a"')
    assert 'class="x-enlace" href="https://ej.uy/m/tokenBBB' in html


def test_B394_cada_dia_de_la_lista_lleva_la_fecha_en_negrita_y_sus_renglones_adentro_del_mismo_bloque():
    import textos
    dia = textos.LINEA_DIA.format(fecha="27/10/2026", titulo="Pase a despacho")
    html = _html_de(f"Hola.\n\n{dia}\n  segundo renglón del día\n{textos.LINEA_DIA.format(fecha='29/10/2026', titulo='Sentencia')}")
    assert html.count('class="x-dia"') == 2 and "<b " in html
    primero = html.split('class="x-dia"')[1].split("</div>")[0]
    assert "27/10/2026" in primero and "Pase a despacho" in primero and "segundo renglón del día" in primero   # B651: qué pasó en negrita, la fecha debajo


def test_B394_el_resumen_diario_conserva_las_columnas():
    texto = "Hola.\n\nENVÍOS\n  avisos enviados          12\n  avisos fallidos           0"
    html = _html_de(texto)
    assert html.count("<h2") == 1 and ">ENVÍOS</h2>" in html
    assert "white-space:pre-wrap" in html and "  avisos enviados          12" in html


def test_B394_la_marca_es_aria_hidden_y_es_la_unica_cosa_visible_fuera_del_texto():
    import textos
    html = _html_de("Hola, esto es todo.")
    assert html.count('aria-hidden="true"') == 1 and 'class="x-marca x-texto" aria-hidden="true"' in html
    assert visible(html) == f"Hola, esto es todo. Muchas gracias, expe expe.com.uy"   # B651: la firma, siempre


def test_B394_ningun_correo_pasa_de_los_600_px():
    html = _html_de("Hola.")
    assert 'width="600"' in html and "max-width:600px" in html
    assert "width:700" not in html and not re.search(r"max-width:(?!600px)\d{3,}px", html)


def test_B394_el_texto_del_correo_de_apagar_edictos_dice_boton_y_ahora_es_cierto():
    """Hallazgo de las notas: `EDICTOS_AVISO_NUEVO_NOMBRE` dice «Lo ves con el botón de abajo»; con el rediseño el correo SÍ tiene el botón (14.5)."""
    import textos
    assert "botón de abajo" in textos.EDICTOS_AVISO_NUEVO_NOMBRE
    html = _html_de("Hola.\n\nVer el edicto:\nhttps://ej.uy/e/tokenAAA")
    assert 'class="x-boton-a"' in html


def test_B642_el_boton_dice_la_accion_sin_dos_puntos_y_la_direccion_queda_debajo_legible_con_su_linea():
    """B642 (1): un lector de pantalla anunciaba el botón con los 43 caracteres del token (B617 (5)); ahora el `<a>` lleva solo la ACCIÓN y la dirección va debajo, a la vista, con
    «Si el botón no funciona, copiá este enlace:» y con el color de texto de apoyo (antes llevaba el de DENTRO del botón y casi no se veía)."""
    import re
    import textos
    from sender import html_correo
    html = _html_de("Hola.\n\nConfirmá tu dirección acá:\nhttps://ej.uy/v/tokenAAA")
    a = re.search(r'<a class="x-boton-a"[^>]*>(.*?)</a>', html, re.S).group(1)
    assert "https://" not in a and "Confirmar dirección de correo" in a and not re.sub(r"<[^>]+>", "", a).strip().endswith(":")
    assert textos.CORREO_SI_EL_BOTON_NO_FUNCIONA in html and ">https://ej.uy/v/tokenAAA</a></p>" in html
    direccion = re.search(r'<p class="x-resp" style="([^"]*)">' + re.escape(textos.CORREO_SI_EL_BOTON_NO_FUNCIONA), html).group(1)
    assert f'color:{html_correo.CLARO["resp"]}' in direccion and "word-break:break-all" in direccion, "el color de apoyo y cortada en cualquier carácter"


def test_B642_la_direccion_de_respaldo_tiene_un_contraste_de_4_5_o_mas_en_los_dos_temas():
    """El color de apoyo sobre la superficie de la tarjeta: WCAG 1.4.3, calculado y no a ojo."""
    from sender import html_correo

    def luminancia(hex_):
        c = [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    for nombre, tema in (("claro", html_correo.CLARO), ("oscuro", html_correo.OSCURO)):
        a, b = sorted((luminancia(tema["apoyo"]), luminancia(tema["superficie"])), reverse=True)
        assert (a + 0.05) / (b + 0.05) >= 4.5, nombre


def test_B642_ningun_boton_de_correo_termina_en_dos_puntos_ni_queda_con_el_texto_por_defecto_en_los_correos_reales(correos_de_la_galeria):
    import re
    import textos
    for nombre, estado, msg in correos_de_la_galeria:
        html = msg.get_body(preferencelist=("html",)).get_content()
        for etiqueta in re.findall(r'class="x-sobre"[^>]*>(.*?)</span>', html):
            assert not etiqueta.strip().endswith(":"), (nombre, etiqueta)
            assert etiqueta != textos.CORREO_BOTON_POR_DEFECTO, (nombre, estado)


def test_B642_los_enlaces_secundarios_son_enlaces_con_texto_y_borrar_todo_no_se_confunde_con_la_baja():
    import textos
    html = _html_de("Hola.\n\nPara dejar de seguir este expediente:\nhttps://ej.uy/b/tokBAJA\n\nVer todos tus expedientes: https://ej.uy/m/tokCTA\n\n"
                    "Para borrar todo:\nhttps://ej.uy/b/tokBAJA/borrar")
    assert f">{textos.CORREO_ENLACE_BAJA}</a>" in html and f">{textos.CORREO_ENLACE_CUENTA}</a>" in html and f">{textos.CORREO_ENLACE_BORRAR}</a>" in html
    assert ">https://ej.uy/b/tokBAJA<" not in html and "Para dejar de seguir este expediente:" not in html
    assert 'href="https://ej.uy/b/tokBAJA/borrar"' in html


def test_B642_ningun_correo_nombra_un_comando_del_bot(correos_de_la_galeria):
    """Por correo no hay comandos: una barra seguida de una palabra («/buscar_edictos») es un comando de Telegram. Se miran los dos cuerpos, el de texto y el HTML."""
    import re
    for nombre, estado, msg in correos_de_la_galeria:
        for parte in ("plain", "html"):
            cuerpo = msg.get_body(preferencelist=(parte,)).get_content()
            sin_direcciones = re.sub(r"https?://\S+", "", cuerpo)
            sin_etiquetas = re.sub(r"<[^>]+>", " ", sin_direcciones) if parte == "html" else sin_direcciones
            assert not re.search(r"(?<![\w/:.<])/[a-z_]{3,}\b", sin_etiquetas), (nombre, estado, parte, re.findall(r"(?<![\w/:.<])/[a-z_]{3,}\b", sin_etiquetas))


@pytest.fixture(scope="module")
def correos_de_la_galeria():
    """Todos los correos que arma `scripts/galeria.py` (la lista sale de los productores reales)."""
    import sys
    sys.path.insert(0, "scripts")
    import galeria
    return [(n, e, m) for n, e, m, motivo in galeria.correos() if m is not None]


def test_B617_las_seis_invitaciones_son_un_renglon_corto_terminado_en_dos_puntos_justo_antes_del_enlace():
    import textos
    from sender import html_correo
    cuerpos = (textos.CUERPO_VERIFICACION_EDICTOS, textos.CUERPO_VERIFICACION_EDICTOS_RP,
               textos.CUERPO_RENOVACION, textos.CUERPO_BORRAR)
    for c in cuerpos:
        lineas = c.split("{link}")[0].rstrip("\n").split("\n")
        previa = lineas[-1]
        assert previa.rstrip().endswith(":") and (len(previa.strip()) < html_correo.LARGO_DE_CORTE or "/verificar" not in previa and previa.startswith("Para empezar a recibir")), previa


# --- B941: el logo sale del origen de expe, nunca del primer enlace si ese es de afuera ---------------------------------

MAPA = "https://www.google.com/maps/search/?api=1&query=Calle+Inventada+123%2C+Villa+Inventada%2C+Uruguay"


def _origen_del_logo(html):
    return re.findall(r'<img src="(https?://[^/"]+)/static/correo-logo\.png" srcset="(https?://[^/"]+)/static/correo-logo-2x\.png 2x"', html)


def test_el_logo_no_sale_del_mapa_del_juzgado_que_va_antes_del_boton():
    """El recordatorio de audiencia y el edicto de un expediente seguido traen la ficha del juzgado, con el mapa, ANTES del enlace
    principal: el logo se pedía a www.google.com y salía roto (B941)."""
    texto = f"Tenés una audiencia.\n\nJuzgado Letrado de Ejemplo\nVer en el mapa: {MAPA}\n\nVer el expediente:\nhttps://ej.uy/v/tokvista\n\nPara dejar de seguirlo:\nhttps://ej.uy/b/tokbaja"
    assert _origen_del_logo(html_correo.a_html(texto, "Recordatorio de una audiencia")) == [("https://ej.uy", "https://ej.uy")]


def test_sin_boton_el_logo_sale_del_ultimo_enlace_que_es_el_del_pie():
    texto = f"Juzgado Letrado de Ejemplo\nVer en el mapa: {MAPA}\n\nTus expedientes: https://ej.uy/m/tokcuenta"
    assert _origen_del_logo(html_correo.a_html(texto, "A")) == [("https://ej.uy", "https://ej.uy")]


def test_el_enlace_para_entrar_dice_entrar_a_expe_y_no_tus_expedientes():
    """quien solo busca edictos también recibe este enlace; no es «Tus expedientes»."""
    import textos
    html = html_correo.a_html(textos.CUERPO_VERIFICACION_YA_TENES_CUENTA.format(link="https://ej.uy/m/abc"), "Entrar")
    assert ">Entrar a expe</a>" in html and ">Tus expedientes</a>" not in html
    # En el pie de un aviso sigue siendo «Tus expedientes».
    assert ">Tus expedientes</a>" in html_correo.a_html("Hola.\n\nhttps://ej.uy/m/abc", "A")


def test_el_correo_de_entrar_muestra_la_direccion_completa_y_clickeable_sin_boton():
    """el enlace de acceso va como dirección completa a la vista y con enlace, no como botón."""
    import textos
    url = "https://ej.uy/m/abcdefghijklmnopqrstuvwxyz0123456789"
    html = html_correo.a_html(textos.CUERPO_ENTRAR.format(link=url), textos.ASUNTO_ENTRAR)
    assert f'href="{url}"' in html and f">{url}</a>" in html
    assert 'class="x-boton-a"' not in html.split("</style>")[-1] and textos.CORREO_SI_EL_BOTON_NO_FUNCIONA not in html
    assert "Este es tu enlace de acceso a expe:" in html

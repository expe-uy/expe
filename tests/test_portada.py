"""
La portada provisoria (B198, 20/09/2026, decidida por el responsable).

REEMPLAZA A `test_la_portada_lleva_al_alta`, que vivía en `tests/test_alta.py`
y exigía que `/` redirigiera al formulario. Lo que ese test protegía era que la
raíz llevara a algún lado, porque daba el 404 en inglés de Flask en el dominio
principal; eso sigue protegido acá. Lo que cambió es a dónde lleva: la web se
paró como puerta de entrada (sección 16), así que lo primero que ve quien entra
a expe.com.uy no puede ser el alta. Sin eso no se manda el Correo 1.

LO QUE ESTE ARCHIVO NO PUEDE VERIFICAR, y por eso la portada se aprueba
mirándola: que se vea bien (14.3, lo visual no se aprueba leyendo). Acá está lo
que sí se puede afirmar: qué piezas tiene, que no tiene las que no queremos,
que no depende de JavaScript y que el negro no cambia con el tema.
"""

import pytest

import json
import re

import pathlib

import politicas
import textos
from web import app as mod_app
from tests.test_alta import montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _html(cliente):
    r = cliente.get("/")
    assert r.status_code == 200, "la raíz sigue sin llevar a ningún lado"
    return r.get_data(as_text=True)


def test_la_portada_es_una_pagina_y_no_una_redireccion(montar):
    cliente, *_ = montar()
    html = _html(cliente)
    assert textos.PORTADA_BAJADA in html
    assert "<h1" in html, "la página necesita su encabezado (1.3.1)"



def test_la_bajada_es_la_que_escribio_el_responsable(montar):
    """10/10/2026 (B198): la bajada es la frase que él escribió y sale en el párrafo de la portada. B603: la portada nueva
    le suma «Te explicamos las palabras raras.» (maqueta aprobada). EL VALOR ESPERADO SE ESCRIBE ACÁ y no se lee de
    `textos` (14.3)."""
    esperada = "Seguimiento de edictos y expedientes judiciales para gente de a pie de todo Uruguay."
    cliente, *_ = montar()
    html = _html(cliente)
    assert textos.PORTADA_BAJADA == esperada
    assert f'<p class="px-bajada">{esperada} Te explicamos las palabras raras.' in html



def test_el_nombre_es_el_isologo_y_aparece_UNA_sola_vez(montar):
    """B603 (31/10/2026): EL `h1` DEJÓ DE SER EL ISOLOGO (el isologo pasó a la barra, B430). Lo que se sostiene ahora:

    1. UN SOLO `h1`, y es la frase («Enterate cuando se mueve tu expediente.»), sin dibujo adentro;
    2. el enlace de inicio de la barra se llama «expe, inicio» por `aria-label`, con el dibujo y el nombre escrito
       `aria-hidden` (si no, el árbol de accesibilidad lo daba como «expeexpe», B430);
    3. el encabezado `h2` y `h3` van en orden, sin saltos (1.3.1)."""
    cliente, *_ = montar()
    cuerpo = _html(cliente)
    cuerpo = cuerpo[cuerpo.index("<body"):]
    h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", cuerpo, re.S)
    assert h1 == ["Enterate cuando se mueve tu expediente."], h1
    inicio = re.search(r'<a class="px-inicio" href="/" aria-label="([^"]+)">(.*?)</a>', cuerpo, re.S)
    assert inicio and inicio.group(1) == "expe, inicio"
    assert 'aria-hidden="true"' in inicio.group(2) and 'role="img"' not in inicio.group(2) and "<title>" not in inicio.group(2)
    niveles = [int(n) for n in re.findall(r"<h([1-6])\b", cuerpo)]
    assert niveles[0] == 1 and all(b - a <= 1 for a, b in zip(niveles, niveles[1:])), niveles


def test_el_isologo_no_trae_fondo_propio(montar):
    """SE USA LO DE ADENTRO DEL CÍRCULO, que es lo que indicó el responsable.

    El archivo original viene sobre un círculo negro, y un fondo propio se
    recortaría contra el de la página: hoy es negra, y mañana es lo que decida
    quien la mire. Sin fondo, el isologo se apoya en el que haya.
    """
    cliente, *_ = montar()
    cuerpo = _html(cliente)
    cuerpo = cuerpo[cuerpo.index("<body"):]
    svg = re.search(r"<svg.*?</svg>", cuerpo, re.S).group(0)
    assert "<circle" not in svg and "<rect" not in svg, svg
    assert "background" not in svg and "fill=" not in svg, \
        "el color lo pone la clase, no el SVG"



@pytest.mark.usefixtures("llaves_apagadas")
def test_lleva_solo_a_las_preguntas_frecuentes_y_el_bot_dice_proximamente(montar):
    """B603: con las puertas apagadas no hay NINGÚN camino al alta: los enlaces son el inicio, el ancla «Cómo funciona» y
    las preguntas frecuentes (barra y pie), y en lugar de los botones queda el «Próximamente» apagado."""
    cliente, *_ = montar()
    html = _html(cliente)
    cuerpo = html[html.index("<body"):]
    assert textos.BOT_TELEGRAM_URL not in cuerpo, "el bot no se ofrece todavía"
    assert textos.PORTADA_PROXIMAMENTE in cuerpo
    destinos = set(re.findall(r'href="([^"]+)"', cuerpo))
    # B620: la barra lleva «Preguntas frecuentes», «Sobre expe» y «Contacto»; el pie ya no lleva el enlace a las preguntas frecuentes.
    assert destinos == {"/", "#como", "/faqs", "/sobre-expe", "/contacto", "/privacidad"}, destinos  # B636: «Privacidad» en el pie
    assert not destinos & {"/como-ver-un-expediente", "/edictos"}



@pytest.mark.usefixtures("llaves_apagadas")
def test_no_tiene_alta_ni_formulario_ni_menu(montar):
    """Sin formulario ni campos y, con las llaves apagadas, sin enlace al alta. B603: hay dos `nav` rotulados (la barra y el
    pie), y ningún menú desplegable."""
    cliente, *_ = montar()
    html = _html(cliente)
    cuerpo = html[html.index("<body"):]
    assert "<form" not in cuerpo and "<input" not in cuerpo
    assert "/alta" not in cuerpo
    assert re.findall(r'<nav[^>]*aria-label="([^"]+)"', cuerpo) == ["Principal"]   # B620: el pie ya no lleva el enlace a las preguntas frecuentes, así que no hay nav de pie
    assert "<details" not in cuerpo and "<summary" not in cuerpo, "ya no hay desplegables (B603)"


def test_la_portada_solo_registra_el_service_worker(montar):
    """Como todo el sitio salvo la página del edicto (6.3), que tiene su
    decisión escrita y su permiso acotado a esa ruta."""
    cliente, *_ = montar()
    r = cliente.get("/")
    cuerpo = r.get_data(as_text=True)
    cuerpo = cuerpo[cuerpo.index("<body"):]
    # B319: un solo script propio, el que registra el service worker.
    # B626: y el del menú de la barra (`menu.js`), que está en todas las páginas.
    assert re.findall(r"<script[^>]*>", cuerpo) == ['<script src="/static/registro.js" defer>', '<script src="/static/menu.js" defer>']
    assert "onclick" not in cuerpo
    assert "connect-src" not in r.headers.get("Content-Security-Policy", "")


def test_es_negra_siempre_y_no_sigue_el_tema_del_navegador(montar):
    """LA ÚNICA PÁGINA DEL SITIO QUE NO SIGUE EL TEMA, y por eso tiene test: si
    alguien la "arregla" para que se adapte, deshace una decisión.

    Se verifica por lo que la hace independiente del tema: el cuerpo lleva su
    clase, y esa clase redefine los tokens con su propio negro en vez de
    heredar los de `:root`, que son los que la media query cambia.
    """
    cliente, *_ = montar()
    html = _html(cliente)
    assert 'class="portada"' in html
    bloque = html[html.index("body.portada {"):]
    bloque = bloque[:bloque.index("}")]
    assert "--fondo: #000000;" in bloque
    assert "color-scheme: dark;" in bloque


def test_el_isologo_esta_escrito_en_un_solo_lugar(montar):
    """El mismo dibujo en dos archivos es el mismo hecho en dos lugares (14.4):
    el día que cambie uno, cambia la mitad de las pantallas. La portada y la
    cabecera incluyen el mismo parcial y solo cambian de clase."""
    from pathlib import Path
    cliente, *_ = montar()
    assert 'class="px-iso"' in _html(cliente)
    plantillas = Path("web/plantillas")
    con_poligonos = [f.name for f in plantillas.glob("*.html")
                     if "<polygon" in f.read_text(encoding="utf-8")]
    assert con_poligonos == ["_isologo.html"], con_poligonos



@pytest.mark.usefixtures("llaves_apagadas")
def test_lo_unico_que_se_toca_se_toca_con_el_pulgar_y_proximamente_es_un_boton_apagado(montar):
    """44px de alto en angosto (6.2) y «Próximamente» como botón apagado (B473): `aria-disabled="true"`, sin enlace, sin
    `disabled` para que el teclado lo alcance."""
    cliente, *_ = montar()
    html = _html(cliente)
    cuerpo = html[html.index("<body"):]
    assert 'class="px-boton px-boton--pri"' not in cuerpo, "ningún botón activo con las llaves apagadas"
    boton = re.search(r"<button\b[^>]*>\s*" + textos.PORTADA_PROXIMAMENTE + r"\s*</button>", cuerpo)
    assert boton, "«Próximamente» tiene que ser un <button>"
    etiqueta = boton.group(0)
    assert 'aria-disabled="true"' in etiqueta and "href" not in etiqueta and 'type="button"' in etiqueta
    # B653: el botón de la portada es el único de la web (40 px), sin medida propia en angosto
    assert "min-height: 2.75rem" in html[html.index(".px-nav__enlace {"):].split("}")[0]
    assert "min-height: 2.75rem" in html[html.index(".px-pie__nav a {"):].split("}")[0]



def test_los_seis_puntos_son_tarjetas_abiertas_con_el_texto_del_responsable(montar):
    """B603 (el responsable, 31/10/2026): los puntos de «¿Por qué expe?» son SEIS TARJETAS ABIERTAS, sin desplegables, con el texto
    literal de `textos.PORTADA_PUNTOS`. LOS VALORES SE ESCRIBEN ACÁ y no se leen de `textos` (14.3)."""
    cuerpo = _html(montar()[0])
    items = re.findall(r'<article class="px-punto">.*?<h3 class="px-h3">(.*?)</h3>\s*<p>(.*?)</p>\s*</article>', cuerpo, re.S)
    assert [r for r, _ in items] == [
        "Alertas automáticas", "Cero jerga técnica", "Privacidad desde el diseño",
        "Multicanal y accesible", "Audiencias y calendario", "Proyecto independiente y sin fines de lucro"]
    # Con el código sin publicar (`EXPE_CODIGO_PUBLICADO` apagado); prendido, el título es el de `textos._textos_codigo`.
    assert "<details" not in cuerpo
    frases = [f for _, f in items]
    assert all(f[0].isupper() for f in frases), "empiezan con mayúscula"
    assert "últimos 12 meses" in frases[0], "el número sale de la constante del archivo"
    assert frases[2] == textos.PRIVACIDAD_FRASE          # B597: la frase de B587 con su plazo, de la constante
    assert "Solo guardamos" not in cuerpo, "la segunda oración de «Privacidad» salió"
    assert cuerpo.count('aria-hidden="true"><svg viewBox="0 0 24 24"') == 6, "los íconos son decoración"



def test_el_titulo_por_que_expe_va_despues_de_como_funciona_y_antes_de_las_tarjetas(montar):
    """B603: `h2` «¿Por qué expe?» exacto, después de «Cómo funciona» y antes de la primera tarjeta."""
    cuerpo = _html(montar()[0])
    assert '<h2 id="porque" class="px-h2">¿Por qué expe?</h2>' in cuerpo
    assert cuerpo.index('id="como"') < cuerpo.index('id="porque"') < cuerpo.index('<article class="px-punto">')



def test_el_boton_de_la_portada_es_el_unico_de_la_web(montar):
    """B653 REHECHA (el responsable, 11/11/2026): el botón de la portada es el MISMO que el del resto de la web (maqueta aprobada): 40 px, 16 px de relleno, esquinas de 8 px, letra de 16 px en
    seminegrita; el principal con los tokens del botón único y el secundario con borde de 1,5 px."""
    html = _html(montar()[0])
    boton = html[html.index(".px-boton {"):].split("}")[0]
    assert "min-height: var(--btn-alto)" in boton and "padding: 0 1rem" in boton and "border-radius: var(--radio-chico)" in boton
    assert "font-weight: 600" in boton and "font-size: var(--btn-letra)" in boton
    assert "999px" not in boton, "nada de píldora"
    assert "background: var(--btn-lleno); color: var(--btn-sobre)" in html[html.index(".px-boton--pri {"):].split("}")[0]
    assert "border: 1.5px solid var(--btn-borde)" in html[html.index(".px-boton--sec {"):].split("}")[0]


def test_el_acento_de_la_portada_es_el_de_las_faq(montar):
    """25/10/2026 (el responsable): el amarillo de la portada es el MISMO token que el de los títulos de las FAQ (`--acento`), no otro
    hex: la portada solo redefine el valor del token, y el botón principal lo usa."""
    html = _html(montar()[0])
    estilo = open(RAIZ / "web" / "plantillas" / "base.html", encoding="utf8").read()
    assert "color: var(--acento)" in re.search(r"\.faq-grupo \{[^}]*\}", estilo).group(0)
    assert "--acento: #e8c46a;" in html[html.index("body.portada {"):].split("}")[0]
    # (el botón principal ya no usa `--acento` sino los tokens del botón único: B653)



@pytest.mark.usefixtures("llaves_apagadas")
def test_con_las_puertas_prendidas_no_hay_proximamente_y_los_dos_botones_van_juntos(montar, monkeypatch):
    """B603 (el responsable, 31/10/2026): con la web prendida desaparece «Próximamente» y quedan los DOS botones, «Seguir un
    expediente» (lleno) y «Buscar un edicto» (borde), arriba y, repetidos, en el cierre, donde el segundo dice «Vigilar
    edictos». LOS TEXTOS SE ESCRIBEN ACÁ (14.3)."""
    cliente, *_ = montar()
    apagada = cliente.get("/").get_data(as_text=True)
    assert textos.PORTADA_PROXIMAMENTE in apagada
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    html = cliente.get("/").get_data(as_text=True)
    cuerpo = html[html.index("<body"):]
    assert "Próximamente" not in cuerpo and "px-boton--apagado" not in cuerpo
    filas = re.findall(r'<div class="px-botones">(.*?)</div>', cuerpo, re.S)
    assert len(filas) == 2
    pares = [re.findall(r'<a class="px-boton (px-boton--(?:pri|sec))" href="([^"]+)">([^<]+)</a>', f) for f in filas]
    assert pares[0] == [("px-boton--pri", "/alta", "Seguir un expediente"), ("px-boton--sec", "/edictos/alta", "Buscar un edicto")]
    assert pares[1] == [("px-boton--pri", "/alta", "Seguir un expediente"), ("px-boton--sec", "/edictos/alta", "Vigilar edictos")]


def test_la_portada_y_la_pregunta_frecuente_dicen_lo_mismo_de_lo_que_guardamos(montar):
    """B479: la frase de privacidad sale de UNA constante (14.4) y la oración vieja no queda en ningún texto."""
    frase = ("No guardamos los nombres de las partes ni el texto de las resoluciones. Solo si una conexión choca con los límites de búsqueda, "
             f"guardamos cifrado lo que buscó, por {politicas.ATAQUES_DIAS_DE_VIDA} días y para frenar abusos.")
    cliente, *_ = montar()
    assert textos.PRIVACIDAD_FRASE == frase
    assert frase in " ".join(cliente.get("/").get_data(as_text=True).split())
    pregunta = next(r for p, r in textos.FAQ if p == "¿Hay personas leyendo mi expediente o guardando mis datos?")
    assert frase in " ".join(pregunta.split())
    assert "No almacenamos nombres de las partes" not in " ".join(pregunta.split()), "la frase vieja no queda en ningún texto"
    assert " ".join(textos.PORTADA_PUNTOS[2][1].split()) == textos.PRIVACIDAD_FRASE, "el punto de la portada es la misma constante"



@pytest.mark.usefixtures("llaves_apagadas")
def test_el_orden_de_la_portada_es_el_decidido(montar):
    """B603: barra, etiqueta, `h1`, bajada, lo que se puede hacer (hoy «Próximamente»), la nota de privacidad, el ejemplo de
    aviso, «Cómo funciona», «¿Por qué expe?», el cierre y el pie."""
    cuerpo = _html(montar()[0])
    cuerpo = cuerpo[cuerpo.index("<body"):]
    orden = [cuerpo.index(x) for x in (
        'class="px-barra"', 'class="px-sobre"', "<h1", 'class="px-bajada"', "px-boton--apagado", 'class="px-nota"',
        'class="px-telefono"', 'id="como"', 'id="porque"', 'id="px-final"', 'class="px-pie"')]
    assert orden == sorted(orden), orden


def test_la_portada_no_lleva_la_linea_de_instalar(montar):
    """B480: hoy no hay nada que instalar que sirva. La pregunta frecuente sobre cómo instalarlo sigue existiendo."""
    cliente, *_ = montar()
    cuerpo = _html(cliente)
    assert "Instalá expe en tu celular" not in cuerpo and "portada__instalar-pie" not in cuerpo
    assert "/faqs?abrir=instalar" not in cuerpo
    assert textos.PREGUNTA_INSTALAR in cliente.get("/faqs").get_data(as_text=True)


def test_la_portada_no_enlaza_a_las_tres_paginas_y_faqs_si(montar):
    cliente, *_ = montar()
    portada = _html(cliente)
    faqs = cliente.get("/faqs").get_data(as_text=True)
    # B620: la barra de la portada lleva «Sobre expe» (y las preguntas frecuentes); las otras dos páginas públicas quedan DENTRO de las preguntas.
    for ruta, *_ in mod_app.PAGINAS_PUBLICAS.values():
        assert (f'href="{ruta}"' in portada) == (ruta == "/sobre-expe"), ruta
    assert 'href="/como-ver-un-expediente"' in faqs and 'href="/sobre-expe"' in faqs
    assert "portada__guias" not in portada


def test_cada_enlace_de_instalar_cae_en_el_parrafo_de_su_aparato(montar):
    """Las anclas van EN el párrafo y no en el título de la pregunta."""
    cliente, *_ = montar()
    html = cliente.get("/faqs?abrir=instalar").get_data(as_text=True)
    assert re.search(r'<p id="android">En Android:', html)
    assert re.search(r'<p id="iphone">En iPhone:', html)
    assert 'id="instalar"' in html and html.count('id="android"') == 1 and html.count('id="iphone"') == 1


def test_sobre_expe_tiene_el_titulo_que_coincide_con_su_subtitulo(montar):
    cliente, *_ = montar()
    html = cliente.get("/sobre-expe").get_data(as_text=True)
    titulo = "Sobre expe: por qué existe y de dónde salen los datos"
    assert f"<h1>{titulo}</h1>" in html and f"<title>{titulo} · " in html
    assert "<h2>¿Por qué existe?</h2>" in html


def test_ningun_texto_afirma_que_cumple_wcag():
    """T3, regla del 23/10/2026: la accesibilidad se NOMBRA como objetivo («se construye siguiendo las pautas»);
    afirmar que se cumple sigue prohibido hasta que la revisión esté cerrada (B99)."""
    import tests.test_textos as tt
    prohibido = re.compile(r"\b(cumple|cumplimos|cumplen|es accesible|conforme|certificad|garantiza)\w*", re.I)
    for nombre, texto in tt.textos_de_usuario():
        if re.search(r"WCAG|accesib", texto, re.I):
            assert not prohibido.search(texto), f"{nombre}: {texto[:100]!r}"
    assert "se construye siguiendo" in " ".join(f for _, f in textos.PORTADA_PUNTOS)


def test_titulo_y_descripcion_de_la_portada_son_los_textos_literales_de_responsable(montar):
    """B491 (bandeja `ac69d3b`, el responsable 25/10/2026 05:41): el título es EXACTAMENTE «expe: Seguí tus expedientes judiciales y edictos»,
    sin el sufijo « · expe» de las demás páginas, y `og:title` y el `name` del `WebSite` lo siguen. La descripción (agregado del
    chat, para revisar) está en la meta, en `og:description`, en `og:image:alt` y en el JSON-LD. LOS VALORES SE ESCRIBEN ACÁ (14.3)."""
    titulo = "expe: Seguí tus expedientes judiciales y edictos"
    descripcion = ("Seguí tus expedientes judiciales y los edictos del Poder Judicial de Uruguay, explicados sin jerga. "
                   "Proyecto abierto, independiente y sin fines de lucro.")
    cliente, *_ = montar()
    html = _html(cliente)
    cabeza = html[:html.index("</head>")]
    assert f"<title>{titulo}</title>" in cabeza
    assert f'<meta property="og:title" content="{titulo}">' in cabeza
    assert f'<meta name="description" content="{descripcion}">' in cabeza
    assert f'<meta property="og:description" content="{descripcion}">' in cabeza
    assert f'<meta property="og:image:alt" content="{descripcion}">' in cabeza
    assert html.count(descripcion) >= 4, "meta, og:description, og:image:alt y el JSON-LD (dos veces)"
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))["@graph"]
    sitio = {n["@type"]: n for n in ld}
    assert sitio["WebSite"]["name"] == titulo and sitio["Organization"]["name"] == "expe"
    assert sitio["WebSite"]["description"] == descripcion and sitio["Organization"]["description"] == descripcion
    assert textos.PORTADA_BAJADA == "Seguimiento de edictos y expedientes judiciales para gente de a pie de todo Uruguay.", "la frase visible es la del responsable (B616)"
    assert "<title>" in html and " · expe</title>" not in cabeza.split("</title>")[0].split("<title>")[1] + "</title>"


def test_las_otras_paginas_siguen_con_su_sufijo_en_el_titulo(montar):
    """B491: solo la portada reemplaza el título entero; el resto conserva «Nombre de la página · expe»."""
    cliente, *_ = montar()
    for ruta in ("/faqs", "/sobre-expe", "/edictos"):
        html = cliente.get(ruta).get_data(as_text=True)
        titulo = html[html.index("<title>") + 7:html.index("</title>")]
        assert titulo.endswith(" · expe") and not titulo.startswith("expe: "), (ruta, titulo)


# ----------------------------------------------------------------------
# LAS DOS PUERTAS (B186 (2), 03/10/2026, opción (c) del responsable).
# ----------------------------------------------------------------------

@pytest.mark.usefixtures("llaves_apagadas")
def test_con_los_interruptores_apagados_la_portada_NO_CAMBIA(montar):
    """LA CONDICIÓN DE LA OPCIÓN (c), y es lo único que este archivo puede
    afirmar de verdad sobre las puertas: hoy la portada es exactamente la de
    siempre.

    `ALTA_WEB_ACTIVA` está apagado porque la web está parada como puerta de
    entrada (sección 16), así que ninguna de las dos se ve. Sin este test,
    construirlas podría haber cambiado la pantalla que ya está en producción y
    nadie lo vería hasta mirarla (14.3).
    """
    import politicas
    assert politicas.ALTA_WEB_ACTIVA is False, "el interruptor se prendió"
    cuerpo = _html(montar()[0])
    assert 'href="/alta"' not in cuerpo
    assert 'href="/edictos/alta"' not in cuerpo
    assert textos.PORTADA_PUERTA_EXPEDIENTES not in cuerpo


def test_prendida_el_alta_web_aparece_la_puerta_de_expedientes_y_no_la_de_edictos(
        montar, monkeypatch):
    """CADA PUERTA CUELGA DEL MISMO INTERRUPTOR QUE SU RUTA, y la de edictos
    necesita los dos: con `ALTA_WEB_ACTIVA` sola, ofrecerla llevaría a una ruta
    que redirige a la portada, o sea un botón que vuelve al mismo lugar (14.5).
    """
    import politicas
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    cuerpo = _html(montar()[0])
    assert 'href="/alta"' in cuerpo
    assert textos.PORTADA_PUERTA_EXPEDIENTES in cuerpo
    assert 'href="/edictos/alta"' not in cuerpo


def test_con_los_dos_prendidos_aparecen_las_dos_puertas(montar, monkeypatch):
    """Y EL BOTÓN DE LA PORTADA YA NO ES EL TÍTULO DE SU PÁGINA (B479, `b62cbf2`): el responsable decidió textos propios de la
    portada para los botones; el título de la página queda como estaba."""
    import politicas
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    cuerpo = _html(montar()[0])
    assert 'href="/alta"' in cuerpo and 'href="/edictos/alta"' in cuerpo
    # B479: el botón de la portada NO es el título de su página (`b62cbf2`); el título de `/edictos/alta` no cambia.
    assert textos.PORTADA_PUERTA_EDICTOS == "Buscar un edicto" and textos.EDICTOS_WEB_TITULO == "Buscar edictos con tu nombre"
    assert textos.PORTADA_PUERTA_EDICTOS in cuerpo and textos.EDICTOS_WEB_TITULO not in cuerpo
    # B603: los botones de la portada llevan su propia clase (`px-boton`), con el foco del sitio.
    assert cuerpo.count('class="px-boton px-boton--pri"') == 2


def test_privacidad_no_aparece_en_el_pie_mientras_no_exista_la_pagina(montar):
    """B603 (14.5): un enlace a «Privacidad» antes de que la página exista diría lo que no es. Cuando exista una ruta con ese
    nombre, este test obliga a decidir el enlace en vez de olvidarlo."""
    cliente = montar()[0]
    rutas = {str(r.rule) for r in cliente.application.url_map.iter_rules()}
    cuerpo = _html(cliente)
    pie = cuerpo[cuerpo.index('class="px-pie"'):]
    if not any("privacidad" in r for r in rutas):
        assert "Privacidad" not in pie and "privacidad" not in pie.lower()


def test_el_ejemplo_de_aviso_sale_del_cuerpo_real_con_datos_inventados(montar):
    """B603: el ejemplo del teléfono se arma con `CUERPO_MOVIMIENTO`, el alias va entre comillas «», sin corchetes ni IUE (R1,
    R5), y está rotulado como ejemplo."""
    cuerpo = _html(montar()[0])
    assert "Ejemplo de aviso" in cuerpo
    assert "Hubo novedades en un expediente que seguís." in cuerpo and "Lo seguís como «Juicio de la casa»." in cuerpo
    burbuja = cuerpo[cuerpo.index('class="px-chat__burbuja"'):cuerpo.index('class="px-chat__hora"')]
    assert "[" not in burbuja and "{" not in burbuja
    assert not re.search(r"\d+\s*-\s*\d+\s*/\s*\d{4}", burbuja), "ninguna IUE en el ejemplo"


def test_ningun_var_de_la_portada_apunta_a_un_token_que_no_existe():
    """B603: el CSS de la portada vive en su propia plantilla (`{% block estilo_pagina %}`), y `tests/test_estilo.py` solo mira
    el bloque de `base.html`. Un `var()` sin valor no falla: la propiedad se descarta (14.1). Acá se mira el de la portada."""
    base = open(RAIZ / "web" / "plantillas" / "base.html", encoding="utf8").read()
    portada = open(RAIZ / "web" / "plantillas" / "portada.html", encoding="utf8").read()
    propio = portada[portada.index("{% block estilo_pagina %}"):]
    definidos = set(re.findall(r"(--[a-z0-9-]+)\s*:", base)) | set(re.findall(r"(--[a-z0-9-]+)\s*:", propio))
    usados = set(re.findall(r"var\((--[a-z0-9-]+)\s*[,)]", propio))
    assert not sorted(usados - definidos), sorted(usados - definidos)
    assert len(usados) >= 5, "el barrido tiene que estar mirando algo"


def test_el_pie_enlaza_al_codigo_solo_cuando_esta_publicado(montar, monkeypatch):
    """Sin `EXPE_CODIGO_PUBLICADO` no hay destino que enlazar; con él, el pie lleva al repositorio."""
    cliente, *_ = montar()
    assert textos.CODIGO_ENLACE not in _html(cliente)
    monkeypatch.setattr(politicas, "CODIGO_URL", "https://ejemplo.org/expe")
    cliente, *_ = montar()
    pie = _html(cliente).split('class="px-pie"')[1]
    assert f'<a href="https://ejemplo.org/expe">{textos.CODIGO_ENLACE}</a>' in pie

"""
Las preguntas frecuentes en `/faqs` (B235, 21/09/2026, pedido del responsable).

La página era `/que-es`. Pasa a `/faqs`, y la dirección vieja redirige de forma
permanente sin perder el ancla de cada pregunta: el fragmento no llega al
servidor, así que lo que lo sostiene es que `/faqs` declare cada ancla vieja
dentro de la pregunta a la que apuntaba.
"""

import _base_css
import pathlib
import re
import unicodedata

import pytest

import politicas
import textos
from tests.test_web import fila, montar  # noqa: F401  (fixture)
from web import app as mod_app

RAIZ = pathlib.Path(__file__).resolve().parent.parent

# LAS DOS ÚNICAS LÍNEAS QUE PUEDEN NOMBRAR LA DIRECCIÓN VIEJA: las rutas que
# redirigen. Cualquier otra es un enlace nuevo a una página que ya no está.
RUTAS_VIEJAS = {'@app.get("/que-es")', '@app.get("/v/<token>/que-es")'}
_ENLACE_VIEJO = re.compile(r"""["'][^"'\n]*/que-es(?![a-z0-9_-])""")


def _fuentes():
    for ruta in [*RAIZ.glob("*.py"), *RAIZ.glob("*/*.py"),
                 *RAIZ.glob("web/plantillas/*.html"), *RAIZ.glob("despliegue/**/*")]:
        if ".venv" in ruta.parts or "tests" in ruta.parts or not ruta.is_file():
            continue
        if ruta.name == "mutaciones.py":
            continue  # sus patrones rompen el código a propósito
        yield ruta


def test_ningun_enlace_nuevo_a_la_direccion_vieja():
    """Todo lo que apuntaba a `/que-es` apunta a `/faqs`: la portada, el alta,
    las cabeceras de las páginas con token, el bot y el sitemap. Un enlace nuevo
    a la vieja andaría —redirige— y por eso no fallaría nunca: lo agarra esto."""
    viejos = []
    for ruta in _fuentes():
        for n, linea in enumerate(ruta.read_text(errors="ignore").splitlines(), 1):
            if _ENLACE_VIEJO.search(linea) and linea.strip() not in RUTAS_VIEJAS:
                viejos.append(f"{ruta.relative_to(RAIZ)}:{n}: {linea.strip()}")
    assert not viejos, "enlaces a /que-es:\n" + "\n".join(viejos)


def test_la_busqueda_de_enlaces_viejos_encuentra_uno():
    """Que el instrumento vea algo (14.3): las rutas que redirigen tienen la
    forma que busca, y sin esto un patrón que no encuentra nada daría verde."""
    fuente = (RAIZ / "web" / "app.py").read_text()
    assert sum(1 for l in fuente.splitlines() if _ENLACE_VIEJO.search(l)) == 2


@pytest.mark.parametrize("vieja, nueva", [
    ("/que-es", "/faqs"),
    ("/v/tok/que-es", "/v/tok/faqs"),
    ("/que-es?utm=x", "/faqs?utm=x"),
])
def test_la_direccion_vieja_redirige_para_siempre_y_sin_tocar_el_ancla(montar, vieja, nueva):
    """301 y no 302: le dice al buscador que cambie la dirección. Y el
    `Location` NO lleva fragmento: si lo llevara, pisaría el que trae el
    navegador (`/que-es#p22` → `/faqs#p22`)."""
    cliente, _ = montar(fila())
    r = cliente.get(vieja)
    assert r.status_code == 301
    assert r.headers["Location"].endswith(nueva)
    assert "#" not in r.headers["Location"]
    assert cliente.get(nueva.split("?")[0]).status_code == 200


def _seccion_de(html, ancla):
    """La pregunta (el `<details>`) que contiene el `id`, o None.

    Desde B249 cada pregunta es un acordeón, y las anclas viejas van adentro
    del `summary`: o sea en la parte que se ve TAMBIÉN con la pregunta cerrada,
    que es lo que hace que un enlace guardado siga cayendo en su pregunta.
    """
    for m in re.finditer(r'<details class="faq" id="[^"]+">.*?</details>', html, re.S):
        if f'id="{ancla}"' in m.group(0):
            return m.group(0)
    return None


@pytest.mark.parametrize("version", ["con", "sin"])
def test_cada_ancla_vieja_cae_en_su_pregunta(montar, monkeypatch, version):
    """`/que-es#p22` → `/faqs#p22`, y `p22` está ADENTRO de la pregunta a la
    que apuntaba en producción. Con edictos, las 34; sin edictos, las que
    apuntan a una pregunta que se publica. Y ningún `id` se repite."""
    agrupada = (textos.FAQ_CON_EDICTOS_AGRUPADA if version == "con"
                else textos.FAQ_SIN_EDICTOS_AGRUPADA)
    monkeypatch.setattr(mod_app.textos, "FAQ_AGRUPADA", agrupada)
    cliente, _ = montar(fila())
    html = cliente.get("/faqs").get_data(as_text=True)
    publicadas = {p for _, pares in agrupada for p, _ in pares}
    vistas = 0
    # CINCO ANCLAS VIEJAS SE QUEDAN SIN DESTINO MIENTRAS EL BOT NO SEA PÚBLICO
    # (B214, 27/09/2026), Y ES UN COSTO ASUMIDO, NO UN HUECO: un `/que-es#p3` ya
    # publicado abre la página y no cae en ninguna sección, porque la pregunta que
    # ese ancla nombraba no se publica. **La página abre igual**, así que lo que se
    # pierde es el salto y no el contenido; y se recupera solo el día que se
    # prenda `BOT_PUBLICO`, sin tocar nada. Se acepta acá por la lista declarada,
    # para que el ancla de una pregunta que desaparezca **sin decisión** siga
    # poniendo esto en rojo.
    for ancla, pregunta in textos.ANCLAS_ANTERIORES.items():
        hoy = textos.titulo_de_hoy(pregunta)
        titulos = {hoy, textos._SIN_EDICTOS.get(hoy, (hoy,))[0]} & publicadas
        if not titulos:
            assert version == "sin" or hoy in textos._TAPADAS_SIN_BOT, \
                f"{ancla}: {pregunta!r} no se publica"
            continue
        seccion = _seccion_de(html, ancla)
        assert seccion and titulos.pop() in seccion, f"{ancla} no cae en {pregunta!r}"
        vistas += 1
    # EL NÚMERO SE DERIVA, no se escribe: con las tapadas a mano habría que editar
    # este test cada vez que se tapa o se destapa una.
    esperadas = sum(1 for _, pregunta in textos.ANCLAS_ANTERIORES.items()
                    if textos.titulo_de_hoy(pregunta) in publicadas)
    assert vistas == esperadas and vistas >= (29 if version == "con" else 20)
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids)), "un ancla repetida lleva a la primera"


def test_la_pregunta_dada_de_baja_lleva_a_la_que_la_reemplaza():
    """La 23 era «¿Qué pasa con los datos de la otra parte?», que no se publica
    más (B235): su ancla lleva a «¿Cómo cuidan mis datos?», que cuenta lo mismo."""
    assert textos.ANCLAS_ANTERIORES["p23"] == "¿Cómo cuidan mis datos?"
    # Y desde B397 esa pregunta tampoco se publica con ese título: el ancla cae
    # en la que cuenta qué se guarda.
    assert textos.titulo_de_hoy("¿Cómo cuidan mis datos?") in dict(textos.FAQ_CON_EDICTOS)
    todas = {p for p, _ in textos.FAQ_CON_EDICTOS}
    assert "¿Qué pasa con los datos de la otra parte?" not in todas


def test_el_ancla_sale_del_titulo_y_no_se_corre():
    """Agregar una pregunta no mueve las demás: el ancla es el título."""
    assert textos.ancla_faq("¿Cómo borro todo?") == "como-borro-todo"
    anclas = [textos.ancla_faq(p) for p, _ in textos.FAQ_CON_EDICTOS]
    assert len(anclas) == len(set(anclas))
    assert not set(anclas) & set(textos.ANCLAS_ANTERIORES), "choca con una vieja"


# --- el enlace al bot, apagado ----------------------------------------------------

@pytest.mark.usefixtures("llaves_apagadas")
def test_probalo_aca_solo_con_el_bot_publico():
    base = "No. Alcanza con escribirle al bot."
    assert textos._probalo(base, False) == base
    prendido = textos._probalo(base, True)
    assert prendido.endswith(f"Probalo [acá]({textos.BOT_TELEGRAM_URL}).")
    assert politicas.BOT_PUBLICO is False
    # SOBRE EL CATÁLOGO (B214): esa pregunta está tapada mientras el bot no sea
    # público, y lo que este test cuida es que su versión NO lleve el enlace.
    assert textos.BOT_TELEGRAM_URL not in " ".join(r for _, r in textos._CON_EDICTOS_PLANA)


def test_el_enlace_del_texto_se_convierte_despues_de_escapar(montar, monkeypatch):
    """La forma `[texto](https://…)` pasa a enlace; el resto del texto sigue
    escapado, y una dirección que no es https queda como texto."""
    texto = textos._probalo("Hola <b>.", True) + "\n\nOtro [x](javascript:alert(1))."
    monkeypatch.setattr(mod_app.textos, "FAQ_AGRUPADA", (("Grupo", (("¿P?", texto),)),))
    monkeypatch.setattr(mod_app.textos, "FAQ", (("¿P?", texto),))
    cliente, _ = montar(fila())  # el JSON-LD se arma al montar la app
    html = cliente.get("/faqs").get_data(as_text=True)
    assert f'<a href="{textos.BOT_TELEGRAM_URL}" rel="noreferrer">acá</a>' in html
    assert "&lt;b&gt;" in html and 'href="javascript' not in html
    jsonld = html.split('application/ld+json">')[1]
    assert f"acá: {textos.BOT_TELEGRAM_URL}" in jsonld and "[acá]" not in jsonld


@pytest.mark.usefixtures("llaves_apagadas")
def test_la_portada_con_el_bot_publico_ofrece_las_puertas_y_no_el_bot(montar, monkeypatch):
    """B481 (bandeja `2e48f15`): Telegram es un MEDIO y no un destino. Con `BOT_PUBLICO` prendido la portada ofrece las
    dos puertas de acción y la línea de «por ahora», pero NO el botón del bot ni su texto: el bot se elige en la página de
    acción. Lo que se mira es el ENLACE: la dirección sí va en el `sameAs` del JSON-LD, que no se toca ni se ve."""
    cliente, _ = montar(fila())
    assert f'href="{textos.BOT_TELEGRAM_URL}' not in cliente.get("/").get_data(as_text=True)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    html = cliente.get("/").get_data(as_text=True)
    assert f'href="{textos.BOT_TELEGRAM_URL}' not in html and "Abrir expe bot en Telegram" not in html
    assert "Si no tenés Telegram, instalalo" not in html and "¿No tenés Telegram?" not in html
    assert 'href="/alta"' in html and textos.PORTADA_PUERTA_EXPEDIENTES in html
    assert textos.PORTADA_PROXIMAMENTE not in html
    # B412: la frase de «por ahora» solo cuando el bot es público (y solo Telegram: sin el correo prometido).
    assert textos.PORTADA_POR_AHORA in html
    assert "/faqs" in html


def test_la_portada_sin_bot_publico_no_dice_que_funciona_por_telegram(montar, monkeypatch):
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    cliente, _ = montar(fila())
    html = cliente.get("/").get_data(as_text=True)
    assert textos.PORTADA_POR_AHORA not in html


def test_la_portada_no_dice_version_beta_y_no_lleva_el_que_es(montar):
    cliente, _ = montar(fila())
    html = cliente.get("/").get_data(as_text=True)
    assert "beta" not in html.lower()   # B653 (el responsable, 11/11/2026): se fue «Versión beta»
    assert "portada__que-es" not in html


def test_las_anclas_de_instalar_siguen_en_la_pregunta_aunque_la_portada_ya_no_la_enlace(montar):
    """B480: la portada ya no lleva la línea de instalar, pero la pregunta y sus anclas siguen (las usa B481)."""
    cliente, _ = montar(fila())
    faqs = cliente.get("/faqs").get_data(as_text=True)
    assert all(f'id="{a}"' in faqs for a in ("instalar", "android", "iphone"))
    assert textos.PREGUNTA_INSTALAR in faqs


def test_faqs_abrir_despliega_solo_la_pregunta_pedida(montar):
    cliente, _ = montar(fila())

    def abiertas(ruta):
        html = cliente.get(ruta).get_data(as_text=True)
        return re.findall(r'<details class="faq" id="[^"]*" open>', html)

    assert abiertas("/faqs") == []
    assert len(abiertas("/faqs?abrir=instalar")) == 1
    assert abiertas("/faqs?abrir=cualquier-cosa") == []
    html = cliente.get("/faqs?abrir=instalar").get_data(as_text=True)
    assert re.search(r'<details class="faq" id="[^"]*" open>\s*<summary>(?:<span id="[^"]*"></span>)*<h3>'
                     + re.escape(textos.PREGUNTA_INSTALAR), html)
    assert "Añadir app a la pantalla de inicio" in html


def test_las_anclas_vacias_del_summary_no_son_items_del_flex():
    """21/10/2026: cada `<span id>` vacío del summary era un ítem flex y sumaba
    un gap; la sangría dependía de cuántas anclas viejas tenía cada pregunta."""
    css = _base_css.leer(pathlib.Path(__file__).parent.parent / "web/plantillas/base.html")
    assert re.search(r"details\.faq > summary > span\[id\]:empty \{ position: absolute; \}", css)


def test_la_portada_no_lleva_el_cierre_de_B324(montar):
    """Su enlace vive en el CUERPO y es una decisión escrita (sección 8): es lo
    que alguien quiere mirar antes de poner sus datos. B324 mueve el de la
    cabecera de las otras cinco páginas y **la portada no se toca**.

    Y es la dirección que nadie mira: el cierre sale solo donde hay un
    `faqs_href`, así que una página que no lo pone no lo muestra, y eso no
    falla en ningún lado si algún día se le agrega sin querer.
    """
    cliente, *_ = montar()
    html = cliente.get("/").get_data(as_text=True)
    assert 'class="pie-faqs"' not in html, "la portada no lleva el cierre"
    # B620: el enlace a las preguntas frecuentes del final de las páginas SALE (queda en la barra); la portada no lleva nav de pie.
    # B636: con UNA excepción, el enlace a «Privacidad» (la ley pide que se encuentre; va en el pie de todas las páginas, la portada incluida).
    assert '<span class="px-pie__nav"><a href="/privacidad">' in html and html.count('class="px-pie__nav"') == 1
    assert 'class="px-nav__enlace" href="/faqs"' in html


@pytest.mark.parametrize("version", ["con", "sin"])
def test_cada_titulo_anterior_cae_en_la_pregunta_que_lo_reemplaza(montar, monkeypatch, version):
    """B397: los títulos cambiaron casi todos, y `/faqs#como-borro-todo` ya
    publicado tiene que seguir cayendo en su pregunta. El ancla vieja va
    adentro de la pregunta nueva, y ningún `id` se repite (lo cubre el test de
    arriba). Las de una pregunta que no se publica (las del bot, o las de
    edictos con el seguimiento apagado) se saltan por la lista, no en
    silencio: cada una tiene que ser tapada o del grupo de edictos."""
    agrupada = (textos.FAQ_CON_EDICTOS_AGRUPADA if version == "con"
                else textos.FAQ_SIN_EDICTOS_AGRUPADA)
    monkeypatch.setattr(mod_app.textos, "FAQ_AGRUPADA", agrupada)
    cliente, _ = montar(fila())
    html = cliente.get("/faqs").get_data(as_text=True)
    publicadas = {p for _, pares in agrupada for p, _ in pares}
    en_edictos = {p for g, p, _ in textos._FAQ if g == textos.GRUPO_EDICTOS}
    for viejo, hoy in textos.TITULOS_ANTERIORES.items():
        ancla = textos.ancla_faq(viejo)
        if hoy not in publicadas:
            assert hoy in textos._TAPADAS_SIN_BOT or hoy in en_edictos, hoy
            continue
        if ancla in {textos.ancla_faq(p) for p in publicadas}:
            continue  # el título viejo es hoy el de otra pregunta: gana la de hoy
        seccion = _seccion_de(html, ancla)
        assert seccion and hoy in seccion, f"{viejo!r} no cae en {hoy!r}"


def test_todo_titulo_de_ancla_vieja_tiene_destino():
    """Cada título al que apunta una `pN` está en el mapa de retítulos o es de
    hoy: sin esto una ancla vieja caería en una pregunta que no existe."""
    hoy = {p for _, p, _ in textos._FAQ} | {p for p, _ in textos.FAQ_SIN_EDICTOS}
    for ancla, titulo in textos.ANCLAS_ANTERIORES.items():
        assert textos.titulo_de_hoy(titulo) in hoy, f"{ancla}: {titulo!r}"
    for viejo, nuevo in textos.TITULOS_ANTERIORES.items():
        assert nuevo in hoy, f"{viejo!r} → {nuevo!r} no existe"


# --- las 39 de B397, contra el CSV aprobado ---------------------------------------

CSV_B397 = RAIZ / "datos" / "faqs-revisadas-2026-10-18.txt"

# LO QUE SE APARTA DEL CSV EN PALABRAS (no en puntuación, que la comparación
# ignora), cada cosa con su motivo, y NADA MÁS: es el contrato de la fila B397.
# (número de fila, lo que dice el CSV, lo que se publica)
RETOQUES_B397 = [
    # B584 (30/10/2026), decidido por el chat en modo sin el responsable (revisión de textos): «todos los días» sobre la cadencia es falso, el worker corre de lunes a
    # viernes (`politicas.DIAS_WORKER`); B606 (31/10/2026, el responsable) suma la corrida del sábado a la mañana. El CSV aprobado queda como está; esta es la diferencia, con su motivo.
    # B1021: el aviso deja de prometer «al instante»; dice «varias veces al día».
    (5, "avisarte al instante y sin costo", "avisarte sin costo, varias veces al día"),
    (10, "Apenas aparece ahí, lo detectamos y te avisamos.", "Revisamos varias veces al día; cuando aparece ahí, te avisamos."),
    (10, "todos los días", "de lunes a viernes y una vez el sábado a la mañana"),
    # El responsable, 23/10/2026 19:34: el defensor de oficio, sin aclaración extra. La frase sale de UNA constante que comparten
    # la pregunta y `/edictos` (`textos.EDICTO_CITADO_FRASE`).
    (19, "el juicio sigue adelante igual, por ejemplo nombrándote un defensor de oficio.",
     "el juicio sigue adelante igual y el juzgado te nombra un defensor de oficio."),
    # Lo que dice del código sale del interruptor de código publicado.
    (39, "en un expediente propio.", "en un expediente propio. " + textos.CODIGO_FRASE),
    # «IUE» tiene que ir con la palabra «número» al lado (test_claridad).
    (3, "Figura con la sigla IUE", "El número figura con la sigla IUE"),
    # El tope es por cuenta, y cada canal es una cuenta aparte (chat de decisiones, 17/11/2026 11:25). Sin nombrar el canal, para que no haga falta taparla.
    (18, "Hasta 3 a la vez.", "Hasta 3 a la vez por cuenta. Si te anotaste por dos canales, cada uno es una cuenta aparte, con su propio tope."),
    # Oraciones de más de 30 palabras partidas en dos (test_claridad).
    (11, "del aviso, porque ahí adentro es donde", "del aviso. Ahí adentro es donde"),
    (13, "consulta pública, y tampoco seguimos", "consulta pública. Tampoco seguimos"),
    (17, "suelen ser lentos y hay etapas", "suelen ser lentos. Hay etapas"),
    (19, "que publica un juzgado para hacer público", "que publica un juzgado. Sirve para hacer público"),
    (21, "figuran en el edicto, y acercate", "figuran en el edicto. Acercate"),
    (23, "persona fallecida, así que ese es el nombre", "persona fallecida. Ese es el nombre"),
    (37, "Facultad de Derecho) y preguntá", "Facultad de Derecho). Preguntá"),
    # Sin raya larga en los textos de usuario (B686, chat de decisiones 16/11/2026): el inciso pasa a «como».
    (12, "sensibles —familia, violencia doméstica, niñez y adolescencia, causas penales— el juzgado",
     "sensibles, como familia, violencia doméstica, niñez y adolescencia o causas penales, el juzgado"),
    (19, "un trámite —una sucesión, un remate, una prescripción— o para",
     "un trámite, como una sucesión, un remate o una prescripción, o para"),
    # Las siglas van definidas (test_claridad).
    (13, "ministerios, BPS, intendencias", "ministerios, BPS (Banco de Previsión Social), intendencias"),
    # El futuro va en sintético (B168).
    (12, "y vas a tener que consultar", "y tendrás que consultar"),
    (26, "no lo vamos a encontrar", "no lo encontraremos"),
    (28, "va a poder abrir", "podrá abrir"),
    (34, "te vamos a avisar por el mismo canal", "te avisaremos por el mismo canal"),
    # Sin nombrar el canal en una respuesta visible (B214).
    (29, "y tu cuenta de Telegram", "y tu forma de contacto"),
    # B592 (31/10/2026), revisión de textos: los avisos no muestran los nombres, pero la pantalla «¿Es tu expediente?» sí muestra 15 caracteres de la carátula (B582).
    (28, "los mensajes que te mandamos no muestran", "los avisos que te mandamos no muestran"),
    # El responsable, 24/10/2026 13:20 (bandeja `716b305`): la frase de privacidad de la portada, de una sola constante
    # (`textos.PRIVACIDAD_FRASE`). El valor se escribe acá, no se lee de `textos` (14.3).
    # B597 (31/10/2026, respuesta del chat a H12): el CSV decía otra cosa y la frase publicada suma la excepción de B587; el plazo sale de `politicas.ATAQUES_DIAS_DE_VIDA`.
    (29, "No guardamos los nombres de las partes ni el texto de las resoluciones",
     "No guardamos los nombres de las partes ni el texto de las resoluciones. Solo si una conexión choca con los límites de búsqueda, guardamos cifrado lo que buscó, "
     f"por {politicas.ATAQUES_DIAS_DE_VIDA} días y para frenar abusos"),
    # B592: la excepción de B587 (los nombres escritos por una conexión que chocó contra un tope, cifrados) no podía quedar fuera de «qué hacen con el nombre».
    (22, "con los nombres que aparecen en los edictos.",
     "con los nombres que aparecen en los edictos. Hay una excepción: si una conexión llega a los límites de la búsqueda, guardamos cifrado lo que escribió. "
     "Está explicado en la pregunta de la dirección IP."),
    # B592 (31/10/2026), revisión de textos P11: «lo mínimo» ya no era la lista (B580 guarda el día y la hora de la audiencia, B587 la dirección IP de cada búsqueda)
    # y «no quedan escritos en ningún lado» valía para el texto de las resoluciones (R2), no para la fecha que se saca de él.
    (29, "abusos: cuando abrís el enlace, los traemos del Poder Judicial en ese momento y no quedan escritos en ningún lado.",
     "abusos. Si abrís una resolución que cita una audiencia, guardamos su día y su hora hasta que pase, y los recordatorios que pidas. "
     f"De lo que buscás en la web guardamos solo tu dirección IP durante {politicas.HORAS_REGISTRO_BUSQUEDAS} horas (mirá la pregunta de la dirección IP). "
     "Cuando abrís el enlace, el texto de las resoluciones lo traemos del Poder Judicial en ese momento y no lo guardamos. "
     # B636 (el responsable, 03/11/2026: «sumá la frase de /privacidad al final de esa respuesta y cambiá «unas horas» por 48 horas»): la IP se guarda 48 horas
     # (`politicas.HORAS_REGISTRO_BUSQUEDAS`, 14.5) y la respuesta lleva a la página de privacidad. El CSV aprobado queda como está.
     "La lista completa, con cada plazo, está en la [página de privacidad](https://expe.com.uy/privacidad). "
     # B697 (bandeja 16/11/2026 16:10): la pregunta frecuente que habla de los datos también lleva a los términos de uso.
     "Cómo se usa expe y qué no hace está en los [términos de uso](https://expe.com.uy/terminos)."),
    # B901: el número y el juzgado van en el cuerpo del aviso, nunca en el asunto ni en la
    # primera línea; la carátula no va. La frase decía que no llevaba el número, y eso dejó de ser cierto.
    (28, "que te mandamos no muestran los nombres de las partes ni el número de expediente, solo el nombre con el que vos lo identificás.",
     "no muestran los nombres de las partes, y el número de expediente va adentro, no en el asunto ni en la primera línea."),
    # B936 (auditoría de la web, bandeja 26/11/2026 14:50): un comando no puede parecer algo que se escribe en la web. Con el
    # bot público cada uno va con «en Telegram» (lo mide `test_b936_paginas_fijas`); este test corre con el bot apagado,
    # donde una pregunta que no está tapada no nombra Telegram, así que el comando sale. La tapada (4) lo dice siempre.
    (3, "en los edictos con /buscar_edictos:", "en los edictos:"),
    (4, "y /borrar_todo borra todo en el acto.", "y si en Telegram escribís /borrar_todo, se borra todo en el acto."),
    (20, "Búsqueda (/buscar_edictos):", "Búsqueda:"),
    (20, "Vigilancia (/vigilar):", "Vigilancia:"),
    (22, "Cuando lo borrás (/borrar_nombre o /borrar_todo) desaparece", "Cuando lo borrás desaparece"),
    (25, "se puede cambiar desde /vigilar, hasta", "se puede cambiar hasta"),
    # B950 (reabre B704; la mitad de Telegram es la que el responsable aprobó para B704): la página es una sola y «en el
    # chat» no dice de qué chat. La tapada (6) nombra Telegram siempre; MENOS y MAS solo salen con el bot público, y
    # este test corre con el bot apagado.
    (6, "El bot te lo confirma en el momento", "En Telegram, el bot te lo confirma en el momento"),
    (9, " Si sentís que son demasiados mensajes, podés pedir solo lo más importante, como las resoluciones del juez: "
        "en el chat escribís MENOS, y si querés volver a recibir todo, MAS.", ""),
]
# B1100: las oraciones que se sacan por tono. Van al final porque se aplican en orden.
RETOQUES_B397 += [
    (8, "; preguntá antes si cumplís los requisitos.", "."),
    (10, " Revisamos varias veces al día; cuando aparece ahí, te avisamos.", ""),
    (11, " Para saber cómo impacta cada paso en tu trámite, apoyate en un abogado o consultá en el juzgado.", ""),
    (16, " Si estás esperando algo urgente, revisá la consulta oficial del Poder Judicial o preguntá en el juzgado.", ""),
    (17, "Los tiempos judiciales suelen ser lentos. Hay etapas", "Hay etapas"),
    (26, " Por eso, si sabés que está por salir un edicto importante, no dejes de revisar las publicaciones.", ""),
    (34, " Mientras tanto, no dependas solo de expe: seguí mirando tu expediente en el sistema del Poder Judicial o en "
         "el juzgado.", ""),
    (37, ". Preguntá si cumplís los requisitos de atención.", "."),
]
# Y el período de la búsqueda por nombre, que sigue a `politicas` (14.4): el CSV
# decía «seis meses» y desde el 13/10/2026 son doce.


def _palabras(texto):
    plano = unicodedata.normalize("NFC", texto.lower())
    return re.sub(r"[^\w/@.-]+|(?<=\w)[.](?=\s|$)|-(?=\s)", " ", plano).split()


@pytest.mark.usefixtures("textos_apagados")
def test_las_39_son_las_del_csv_aprobado():
    """B397: `/faqs` muestra las 39 con el texto del CSV, con las palabras que se
    apartan listadas arriba y los números que salen de `politicas`. Se compara
    pregunta por pregunta y por palabras (sin puntuación ni cortes de línea)."""
    import csv
    filas = list(csv.DictReader(CSV_B397.open(encoding="utf-8")))
    assert len(filas) == 39
    # Las posteriores al CSV (B412, 20/10/2026; B720, B721 y B722, 27/11/2026) se suman acá y no lo reescriben.
    _POSTERIORES = {textos.PREGUNTA_INSTALAR, textos.PREGUNTA_AUDIENCIAS, textos.PREGUNTA_ATAQUES,
                    textos.PREGUNTA_EXPE_MAS, textos.PREGUNTA_CONSULTA_AUDIENCIAS,
                    textos.PREGUNTA_EXPEDIENTE_POR_NOMBRE}
    publicadas = {p: r for p, r in textos._CON_EDICTOS_PLANA
                  if p not in _POSTERIORES}
    assert len(publicadas) == 39
    ventana = textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)
    for fila_ in filas:
        n = int(fila_["#"])
        pregunta, esperado = fila_["Pregunta (final)"], fila_["Respuesta final"]
        assert pregunta in publicadas, pregunta
        for m, viejo, nuevo in RETOQUES_B397:
            if m == n:
                assert viejo in esperado, (n, viejo)
                esperado = esperado.replace(viejo, nuevo)
        esperado = esperado.replace("de los últimos seis meses", ventana)
        if "hola@expe.com.uy" in esperado and not textos._HAY_HOLA:
            continue  # la dirección sale de `direcciones` y vence (sección 4)
        assert _palabras(publicadas[pregunta]) == _palabras(esperado), \
            f"{n} {pregunta}: no es el texto del CSV"
    # Y el orden y los grupos del CSV.
    orden_csv = [f["Pregunta (final)"] for f in filas]
    assert [p for _, p, _ in textos._FAQ if p not in _POSTERIORES] == orden_csv
    grupos_csv = [f["Sección"].split(". ", 1)[1] for f in filas]
    assert [g for g, p, _ in textos._FAQ if p not in _POSTERIORES] == grupos_csv


def test_el_icono_de_la_pantalla_de_inicio_es_dorado_como_la_portada():
    """21/10/2026: salía blanco. El color de los hexágonos es el `--acento` del modo
    oscuro de `base.html` (un solo valor, 14.4) y está escrito en los PNG."""
    import struct
    import zlib
    raiz = pathlib.Path(__file__).parent.parent
    css = _base_css.leer(raiz / "web/plantillas/base.html")
    oscuro = css[css.index("@media (prefers-color-scheme: dark)"):]
    hexa = re.search(r"--acento:\s*#([0-9a-f]{6})", oscuro).group(1)
    esperado = tuple(int(hexa[i:i + 2], 16) for i in (0, 2, 4))
    # y el generador pinta con ese mismo valor, para que regenerar no lo cambie
    fuente = (raiz / "scripts/generar_iconos.py").read_text(encoding="utf-8")
    assert f"TINTA = (0, 0, 0), (0x{esperado[0]:02x}, 0x{esperado[1]:02x}, 0x{esperado[2]:02x})" in fuente
    for nombre in ("icono-192.png", "icono-512.png", "apple-touch-icon.png"):
        datos = (raiz / "web/static" / nombre).read_bytes()
        ancho, alto = struct.unpack(">II", datos[16:24])
        i, idat = 8, b""
        while i < len(datos):
            largo = struct.unpack(">I", datos[i:i + 4])[0]
            if datos[i + 4:i + 8] == b"IDAT":
                idat += datos[i + 8:i + 8 + largo]
            i += 12 + largo
        crudo = zlib.decompress(idat)
        paso = 1 + ancho * 3
        pixeles = {tuple(crudo[f * paso + 1 + c * 3: f * paso + 4 + c * 3])
                   for f in range(alto) for c in range(ancho)}
        assert esperado in pixeles, f"{nombre} no tiene el dorado {hexa}"
        assert (242, 240, 234) not in pixeles, f"{nombre} sigue con el blanco"


def _css():
    return _base_css.leer(pathlib.Path(__file__).parent.parent / "web/plantillas/base.html")


def test_los_botones_toman_el_ancho_de_la_etiqueta_y_no_el_de_la_pantalla():
    """21/10/2026, pedido del responsable: en el teléfono parecían un bloque de
    punta a punta. El ancho lo da la etiqueta (`fit-content`, con tope en el 100%
    para que una larga parta en dos renglones) y un grupo toma el de la más larga
    con una grilla, nunca `width: 100%`. (B653: el grupo ahora es una fila que corta línea, a la izquierda, y el alto es de 42 px desde B765.)"""
    css = _css()
    accion = css[css.index(".boton-accion {"):]
    accion = accion[:accion.index("}")]
    assert "width: fit-content" in accion and "max-width: 100%" in accion
    assert "20rem" not in accion
    # ningún selector de `.acciones` vuelve a pedir el ancho entero
    for m in re.finditer(r"(\.acciones[^{]*)\{([^}]*)\}", css):
        assert not re.search(r"(?<![-\w])width: 100%", m.group(2)), m.group(0)
    grupo = css[css.index("\n.acciones {\n"):]
    grupo = grupo[:grupo.index("}")]
    assert "display: flex" in grupo and "flex-wrap: wrap" in grupo and "justify-content: flex-start" in grupo and "gap: 0.75rem" in grupo
    assert "min-height: var(--btn-alto)" in css and "--btn-alto: 2.625rem" in css

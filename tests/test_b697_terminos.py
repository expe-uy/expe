"""La página /terminos, con el texto aprobado tal cual.

El texto esperado está copiado acá tal cual de la bandeja, sin la negrita: la página tiene que decir exactamente eso,
sección por sección y en el mismo orden. La sección del código sale solo con `politicas.CODIGO_URL`.
"""
import pathlib
import re
import types

import politicas
import textos
from bot import comandos, sesion
from telegram import adaptador
from tests.test_web import montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
URL = "https://example.org/expe"

INTRO = ("Estos términos dicen qué podés esperar de expe y qué esperamos de vos. Usar expe es aceptarlos. "
         "Si algo no se entiende, escribinos a hola@expe.com.uy.")
CODIGO = ("El código y los textos",
          ["El código de expe es software libre bajo la licencia EUPL v1.2, y los textos se pueden reutilizar bajo "
           "CC BY 4.0. Los detalles están en el repositorio."])
SECCIONES = [
    ("Qué es expe",
     ["expe es un servicio gratuito que te avisa cuando se mueve un expediente judicial que seguís en Uruguay, y te "
      "explica en palabras simples qué pasó. También puede avisarte si aparece un edicto con tu nombre. Es un proyecto "
      "independiente y sin fines de lucro. No tiene relación con el Poder Judicial."]),
    ("Qué hace expe y qué no",
     ["expe lee lo mismo que publica el Poder Judicial en su consulta pública, y te avisa cuando aparece algo nuevo. "
      "Si el Poder Judicial tarda en cargar un movimiento, nosotros también nos enteramos tarde.",
      "Un aviso de expe no es una notificación judicial. No reemplaza las notificaciones del juzgado ni cambia los "
      "plazos. Los plazos corren según lo que dice la ley, no según cuándo te llegó nuestro aviso.",
      "expe no da asesoramiento legal. Las explicaciones son para ayudarte a entender qué pasó, no para decirte qué "
      "hacer. Para decidir algo sobre tu caso, consultá con un abogado o con la Defensoría.",
      "expe puede fallar. Puede no avisarte de un movimiento, avisarte tarde o explicarlo mal. Cuando algo importante "
      "esté en juego, mirá también tu expediente por otros medios.",
      "Solo vemos lo que el listado público muestra. Hay actuaciones que no aparecen ahí, y un mismo juicio puede "
      "tener expedientes separados que no están conectados entre sí."]),
    ("Cómo se usa bien",
     ["Seguí expedientes que te importan: los tuyos o los de alguien a quien estás ayudando.",
      "La búsqueda de edictos es para tu nombre o para el de alguien que te pidió que lo busques. No la uses para "
      "buscar a otras personas. Tiene topes a propósito, para que no sirva para eso.",
      "Un nombre no identifica a una persona con certeza: puede haber otra persona con tu mismo nombre. Si te aparece "
      "un edicto, fijate en el expediente si de verdad es tuyo.",
      "Los enlaces de los avisos abren la información de tu expediente. Si se los reenviás a alguien, esa persona "
      "puede verla."]),
    ("Qué no está permitido",
     ["Usar programas o scripts para consultar expe de forma automática.",
      "Intentar saltear los topes, entrar a datos de otras cuentas o atacar el servicio.",
      "Usar expe para vigilar o perseguir a una persona.",
      "Si vemos un uso así, podemos frenar las consultas de esa conexión o cerrar la cuenta. Lo que guardamos cuando "
      "detectamos un ataque está explicado en Privacidad."]),
    ("Gratis y sin publicidad",
     ["expe no cobra, no muestra publicidad y no vende datos."]),
    ("Disponibilidad",
     ["expe depende de que la consulta pública del Poder Judicial funcione. Cuando el Poder Judicial no responde o "
      "está en mantenimiento, expe no puede consultar. Podemos cambiar cómo funciona expe o dejar de ofrecerlo. Si "
      "expe se apaga, les avisamos antes a todas las cuentas y les explicamos cómo borrar sus datos."]),
    ("Responsabilidad",
     ["expe se ofrece gratis y tal como está. Hacemos lo posible para que los avisos lleguen a tiempo y digan lo "
      "correcto, pero no lo podemos garantizar. En la medida en que la ley lo permite, expe no responde por daños que "
      "vengan de un aviso que no llegó, llegó tarde o se entendió mal."]),
    ("Tus datos",
     ["Qué guardamos, para qué y cómo lo borrás está en Privacidad. Podés borrar todo en cualquier momento con "
      "/borrar_todo en el bot."]),
    ("Si estos términos cambian",
     ["Si en algún momento cambiamos algo de esta información, lo actualizaremos en esta página y te avisaremos por el mismo canal donde recibís los avisos antes de que el cambio "
      "empiece a regir."]),
    ("Ley aplicable",
     ["Estos términos se rigen por la ley de Uruguay."]),
    ("Contacto",
     ["hola@expe.com.uy"]),
]


def _plano(html):
    """El texto que se lee: las etiquetas en línea (enlace, negrita) no separan palabras; las de bloque sí."""
    sin_linea = re.sub(r"</?(a|strong)\b[^>]*>", "", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", sin_linea)).replace("&#39;", "'").strip()


def _con_codigo():
    i = [t for t, _ in SECCIONES].index("Tus datos") + 1
    return SECCIONES[:i] + [CODIGO] + SECCIONES[i:]


def _secciones_de(html):
    """(título, texto plano) de cada `<h2>` de la página, en orden."""
    cuerpo = html[html.index("<h1"):html.index("</main>")]
    partes = re.split(r"<h2[^>]*>(.*?)</h2>", cuerpo, flags=re.S)
    return [(_plano(partes[i]), _plano(partes[i + 1])) for i in range(1, len(partes), 2)]


def _esperado(secciones):
    return [(t, " ".join(bloques)) for t, bloques in secciones]


def test_responde_200_indexable_con_el_texto_exacto_seccion_por_seccion(montar):
    cliente, *_ = montar()
    r = cliente.get("/terminos")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and r.headers["X-Robots-Tag"] == "index, follow"
    assert textos.PAGINA_TERMINOS_TITULO == "Términos de uso" and "<h1>Términos de uso</h1>" in html
    assert INTRO in _plano(html)
    assert textos.TERMINOS_ACTUALIZADA in html and textos.TERMINOS_ACTUALIZADA.startswith("Última actualización: ")
    assert _secciones_de(html) == _esperado(SECCIONES)


def test_sin_la_variable_no_aparece_la_seccion_del_codigo(montar):
    cliente, *_ = montar()
    html = cliente.get("/terminos").get_data(as_text=True)
    assert "El código y los textos" not in html and "EUPL" not in html
    assert [t for t, _ in textos._secciones_terminos(None)] == [t for t, _ in SECCIONES]


def test_con_la_variable_aparece_la_seccion_del_codigo_con_el_enlace(montar, monkeypatch):
    monkeypatch.setattr(politicas, "CODIGO_URL", URL)
    monkeypatch.setattr(textos, "PAGINA_TERMINOS_SECCIONES", textos._secciones_terminos(URL))
    cliente, *_ = montar()
    html = cliente.get("/terminos").get_data(as_text=True)
    assert _secciones_de(html) == _esperado(_con_codigo())
    assert f'<a href="{URL}"' in html and "](" not in html


def test_otra_direccion_del_sitio_del_repo_no_pasa_a_enlace(montar, monkeypatch):
    """Solo la dirección exacta del repo es un enlace de afuera: un `[x](url)` a otro repo del mismo sitio queda como texto."""
    monkeypatch.setattr(politicas, "CODIGO_URL", URL)
    ajena = "https://example.org/otro"
    monkeypatch.setattr(textos, "PAGINA_TERMINOS_SECCIONES", (("Prueba", (textos.enlace("acá", ajena),)),))
    cliente, *_ = montar()
    html = cliente.get("/terminos").get_data(as_text=True)
    assert f"[acá]({ajena})" in html and f'href="{ajena}"' not in html


def test_privacidad_enlaza_a_la_pagina_de_privacidad(montar):
    cliente, *_ = montar()
    html = cliente.get("/terminos").get_data(as_text=True)
    assert html.count('href="https://expe.com.uy/privacidad"') == 2


def test_el_enlace_esta_en_el_pie_de_todas_las_paginas(montar):
    # Las dos plantillas que definen un pie: `base.html` (el de todas) y la portada (el suyo).
    for nombre in ("base.html", "portada.html"):
        assert 'href="/terminos"' in (RAIZ / "web" / "plantillas" / nombre).read_text(encoding="utf-8"), nombre
    duenas = sorted(p.name for p in (RAIZ / "web" / "plantillas").glob("*.html")
                    if "block pie_sitio" in p.read_text(encoding="utf-8"))
    assert duenas == ["base.html", "portada.html"], duenas
    cliente, *_ = montar()
    for ruta in ("/", "/faqs", "/privacidad", "/terminos", "/sobre-expe", "/contacto", "/no-existe"):
        assert 'href="/terminos"' in cliente.get(ruta).get_data(as_text=True), ruta
    assert "/terminos" in cliente.get("/sitemap.xml").get_data(as_text=True)


def test_privacidad_y_la_pregunta_de_los_datos_enlazan_a_los_terminos(montar):
    cliente, *_ = montar()
    assert 'href="https://expe.com.uy/terminos"' in cliente.get("/privacidad").get_data(as_text=True)
    assert 'href="https://expe.com.uy/terminos"' in cliente.get("/faqs?todas=1").get_data(as_text=True)


def test_el_bot_manda_el_enlace_con_terminos():
    assert comandos.parsear("terminos").nombre == comandos.TERMINOS
    assert comandos.parsear("términos").nombre == comandos.TERMINOS
    enlace = adaptador.enlace_terminos("https://ejemplo.uy/")
    assert enlace == "https://ejemplo.uy/terminos"
    con = sesion._atender_terminos(types.SimpleNamespace(enlace_terminos=enlace))
    assert f'href="{enlace}"' in con and textos.BOT_TERMINOS_ROTULO in con
    assert sesion._atender_terminos(types.SimpleNamespace(enlace_terminos=None)) == textos.BOT_TERMINOS_SIN_ENLACE
    assert adaptador.enlace_terminos(None) is None
    assert "/terminos - " in textos.BOT_COMANDOS
    assert "terminos" in [c["command"] for c in adaptador.comandos_del_menu()]

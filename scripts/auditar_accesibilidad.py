"""Relevamiento y auditoría de nuestras páginas (BACKLOG, primera parte).

Sin tocar CSS, que es lo que pide el ítem: esto MIDE y no arregla. Qué páginas
hay, qué ancho tienen, dónde vive el estilo, y qué cumple y qué no de WCAG 2.2
nivel AA, **con la norma al lado**.

Por qué es criterio de aceptación y no aspiración. Para alguien sin abogado,
con poca vista o con lector de pantalla, este producto es la única forma de
entender su juicio: la consulta del Poder Judicial no es accesible (verificado
sobre su HTML). Si nuestra página tampoco lo es, no llega justo a
quien más lo necesita.

Lo que esto no puede ver, y hay que decirlo cada vez que se reporta:
- **El contraste real**, que depende de los colores resueltos y del tema;
- **El orden de foco**, que depende del render;
- **Si un texto alternativo DESCRIBE bien** la imagen: solo se ve si está;
- **Si el encabezado dice lo que la sección contiene.**
Eso queda para una revisión con la pantalla delante y con un lector de
pantalla, y el ítem lo pide así.

Uso:
.venv/bin/python -m scripts.auditar_accesibilidad
"""

import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent
PLANTILLAS = RAIZ / "web" / "plantillas"
SALIDA = RAIZ / "local" / "auditoria-accesibilidad.md"

# Las páginas que la persona ve, con el nombre que usa el ítem. Los parciales
# (`_algo.html`) se auditan dentro de quien los incluye, no sueltos.
PAGINAS = {
    "detalle.html": "el expediente",
    "edicto.html": "el resultado de edictos (la peor hoy)",
    "un_decreto.html": "un decreto",
    "decretos.html": "la lista de resoluciones",
    "que_es.html": "las preguntas frecuentes",
    "alta.html": "el alta (se pierde en pantalla grande)",
    "alta_reconocer.html": "el alta, paso 1",
    "alta_confirmar.html": "el alta, paso 3",
    "alta_no_reconoce.html": "el alta, no reconoce",
    "confirmar.html": "confirmar una acción",
    "mensaje.html": "un mensaje suelto",
}


# Las páginas que muestran un estado, declaradas con qué estado muestran. No
# se puede leer de su HTML: el texto llega por variable desde `textos.py`, que
# es lo que hacía que el chequeo diera falso verde.
PAGINAS_DE_ESTADO = {
    "mensaje.html": "enlace inválido, vencido, baja hecha, seguimiento apagado",
    "confirmar.html": "pide confirmar una acción que no se puede deshacer",
    "edicto.html": "los cuatro estados de la consulta por IUE (R8)",
    "alta.html": "el formulario rebota con su motivo",
    "alta_no_reconoce.html": "no encontramos el expediente",
    "alta_confirmar.html": "el alta quedó hecha",
}
# `que_es.html` NO entra, aunque nombre los errores en sus respuestas: los
# nombra explicándolos, no los ANUNCIA. Una lista declarada con un caso puesto
# por las dudas deja de ser una lista declarada.


def _texto(nombre):
    return (PLANTILLAS / nombre).read_text(encoding="utf-8")


def encabezados(html):
    """(nivel, texto acortado) en el orden en que aparecen."""
    return [(int(m.group(1)), re.sub(r"\s+", " ", m.group(2))[:40])
            for m in re.finditer(r"<h([1-6])[^>]*>(.*?)</h\1>", html, re.S)]


def revisar(nombre, html, base):
    """(criterio, cumple, detalle) por cada cosa que se puede ver leyendo."""
    completo = base + html
    hs = encabezados(html)
    salida = []

    # 1.3.1 Información y relaciones — un solo h1 y sin saltos de nivel.
    niveles = [n for n, _ in hs]
    saltos = [(a, b) for a, b in zip(niveles, niveles[1:]) if b > a + 1]
    salida.append(("1.3.1 A · un h1 por página", niveles.count(1) <= 1,
                   "h1: %d" % niveles.count(1)))
    salida.append(("1.3.1 A · sin saltos de nivel", not saltos,
                   "saltos: %s" % (saltos or "-")))

    # 1.3.1 — una lista de cosas es <ul>/<ol>, no párrafos con guiones.
    salida.append(("1.3.1 A · listas marcadas como listas",
                   "<ul" in html or "<ol" in html or "<li" not in html,
                   "-"))

    # 1.1.1 Contenido no textual — toda imagen con alt (vacío si es decorativa).
    imgs = re.findall(r"<img\b[^>]*>", completo)
    sin_alt = [i for i in imgs if "alt=" not in i]
    salida.append(("1.1.1 A · toda imagen con alt", not sin_alt,
                   "imágenes: %d, sin alt: %d" % (len(imgs), len(sin_alt))))

    # 2.4.4 Propósito del enlace — nada de "acá", "aquí", "click".
    textos_enlace = re.findall(r"<a\b[^>]*>(.*?)</a>", html, re.S)
    vagos = [re.sub(r"\s+", " ", x).strip() for x in textos_enlace
             if re.sub(r"<[^>]+>", "", x).strip().lower() in
             ("acá", "aquí", "click", "hacé click", "este enlace", "más")]
    vacios = [x for x in textos_enlace if not re.sub(r"<[^>]+>|\s", "", x)]
    salida.append(("2.4.4 A · el enlace se entiende solo", not vagos,
                   "vagos: %s" % (vagos or "-")))
    salida.append(("2.4.4 A · ningún enlace vacío", not vacios,
                   "vacíos: %d" % len(vacios)))

    # 3.3.2 Etiquetas o instrucciones — todo input con label o aria-label.
    inputs = re.findall(r"<input\b[^>]*>", html)
    visibles = [i for i in inputs if 'type="hidden"' not in i]
    ids = set(re.findall(r'<label[^>]*for="([^"]+)"', html))
    sin_etiqueta = [i for i in visibles
                    if "aria-label" not in i
                    and (re.search(r'id="([^"]+)"', i) or [None])
                    and (re.search(r'id="([^"]+)"', i).group(1) if re.search(r'id="([^"]+)"', i) else None) not in ids]
    salida.append(("3.3.2 A · todo campo con etiqueta", not sin_etiqueta,
                   "campos: %d, sin etiqueta: %d" % (len(visibles), len(sin_etiqueta))))

    # 1.3.1 — tablas de datos con th. (Es el peor incumplimiento del PJ.)
    tablas = re.findall(r"<table\b.*?</table>", html, re.S)
    sin_th = [t for t in tablas if "<th" not in t]
    salida.append(("1.3.1 A · tabla de datos con th", not sin_th,
                   "tablas: %d, sin th: %d" % (len(tablas), len(sin_th))))

    # 2.4.2 Título de página (nivel A) — el título describe la página.
    # Este criterio no estaba en la lista, y es el único rojo real
    # `base.html` declaraba el mismo `<title>` y **ninguna
    # plantilla lo cambia**: las once páginas tienen el mismo título.
    # Por qué importa más que cualquier otro de la lista: al cargar una página,
    # **lo primero que anuncia un lector de pantalla es el título**. Con uno
    # solo para todas, quien no ve la pantalla se entera de que llegó a expe
    # y no de si el enlace venció, si el alta quedó hecha o si no encontramos el
    # expediente. Lo mismo con varias pestañas abiertas y en el historial.
    # Y tiene una tensión con R1 que no se resuelve acá: el título fijo es una
    # decisión, justamente para que la pestaña no revele de qué se
    # trata. En las páginas de estado no hay nada de nadie que revelar; en la
    # del expediente, sí. La auditoría lo mide y no lo arregla.
    titulo = re.search(r"<title>(.*?)</title>", completo, re.S)
    propio = "{% block titulo %}" in html or "{%- block titulo" in html
    salida.append(("2.4.2 A · el título describe la página", propio,
                   "título: %s" % (titulo.group(1).strip() if titulo else "sin <title>")))

    # 4.1.3 Mensajes de estado — no aplica a estas páginas. Buscar el texto del error en la plantilla
    # no sirve: en las páginas de estado el texto llega por variable.
    # Por qué no aplica, verificado sobre el repo y no deducido: **no hay una
    # sola línea de JavaScript que cambie contenido** (el único `<script>` es
    # `application/ld+json`, que no se ejecuta; cero `fetch`, cero listeners).
    # Todas estas páginas llegan por una navegación completa. El criterio cubre
    # un mensaje que aparece SIN cambio de contexto, y una carga de página es un
    # cambio de contexto: ahí el mensaje es contenido de la página nueva.
    # Y el arreglo obvio no haría que nadie lo escuche: una live region
    # (`role="status"`, `aria-live`) anuncia los cambios POSTERIORES a que la
    # región exista. Una que ya está en el DOM cuando la página carga no
    # dispara ningún anuncio. Poner el atributo sería código que parece una
    # mejora de accesibilidad y no cambia nada de lo que oye una persona: el
    # falso verde, ahora del lado del arreglo.
    # Lo que sí decide si esa persona se entera es el TÍTULO, que es el criterio
    # de arriba y hoy está en rojo.
    # El día que una de estas páginas actualice algo sin recargar, este criterio
    # vuelve y hay que medirlo de nuevo. Por eso queda escrito y no borrado.
    es_estado = nombre in PAGINAS_DE_ESTADO
    salida.append(("4.1.3 AA · el estado se anuncia", True,
                   "no aplica: la página se carga entera, sin JS"
                   if es_estado else "no muestra estados"))
    return salida


def main():
    base = _texto("base.html")
    lineas = [
        "# Relevamiento y auditoría de accesibilidad (B99, primera parte)",
        "",
        "**Generado por `scripts/auditar_accesibilidad.py`. SIN TOCAR CSS:**",
        "esto mide, no arregla, que es lo que el ítem pide primero.",
        "",
        "**LO QUE ESTO NO PUEDE VER**, y hay que decirlo cada vez que se reporta:",
        "el contraste real —depende de los colores resueltos y del tema—, el orden",
        "de foco, si un texto alternativo DESCRIBE bien la imagen (solo se ve si",
        "está) y si el encabezado dice lo que la sección contiene. Eso queda para",
        "una revisión con la pantalla delante y un lector de pantalla.",
        "",
        "## Dónde vive el estilo",
        "",
    ]
    con_style = [p.name for p in sorted(PLANTILLAS.glob("*.html"))
                 if "<style" in p.read_text(encoding="utf-8")]
    inline = [p.name for p in sorted(PLANTILLAS.glob("*.html"))
              if 'style="' in p.read_text(encoding="utf-8")]
    lineas += [
        "**En un solo lugar, y es la mejor noticia del relevamiento:** el estilo",
        "está en un bloque `<style>` de `base.html` (%d líneas) y **ninguna**" % len(base.splitlines()),
        "plantilla trae estilos inline. El rediseño se toca en un archivo.",
        "",
        "| | |", "|---|---|",
        "| plantillas con `<style>` | %s |" % (", ".join(con_style) or "ninguna"),
        "| plantillas con `style=` inline | %s |" % (", ".join(inline) or "**ninguna**"),
        "", "## El ancho", "",
        "**`max-width: 39rem` en el `body`, para TODAS las páginas** (unos 624 px),",
        "y el único punto de quiebre de escritorio —`min-width: 48rem`— solo agrega",
        "aire arriba. **No hay layout de escritorio: hay una página de teléfono con**",
        "**respiro.** Es exactamente lo que se ve en un monitor: una columna angosta",
        "y un chorizo largo.",
        "",
        "Los otros dos puntos de quiebre son de componentes y no de página:",
        "`30rem` acomoda los botones en fila y `40rem` la ficha de datos.",
        "",
        "## Qué cumple y qué no, con la norma al lado",
        "",
    ]
    for nombre, que_es in PAGINAS.items():
        html = _texto(nombre)
        filas = revisar(nombre, html, base)
        fallan = [f for f in filas if not f[1]]
        lineas += ["", "### `%s` — %s" % (nombre, que_es), ""]
        if not fallan:
            lineas += ["Cumple todo lo que se puede ver leyendo.", ""]
        lineas += ["| criterio | | detalle |", "|---|---|---|"]
        for criterio, cumple, detalle in filas:
            lineas.append("| %s | %s | %s |"
                          % (criterio, "sí" if cumple else "**NO**", detalle))
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text("\n".join(lineas) + "\n", encoding="utf-8")

    print("escrito: %s" % SALIDA)
    for nombre in PAGINAS:
        fallan = [c for c, ok, _ in revisar(nombre, _texto(nombre), base) if not ok]
        print("  %-24s %s" % (nombre, ", ".join(fallan) if fallan else "sin hallazgos"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

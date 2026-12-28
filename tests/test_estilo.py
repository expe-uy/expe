"""EL ANCHO, LOS QUIEBRES Y EL SISTEMA TIPOGRÁFICO.

El estilo vive en UN bloque de `base.html` y ninguna plantilla trae inline, así
que estas reglas se pueden leer del archivo. Lo que sostienen no es el diseño
(eso se mira, no se testea) sino las dos formas con las que ya nos tropezamos:
un quiebre que no aplica, y una garantía que se cumple por efecto lateral.
"""

import pathlib
import re

BASE = pathlib.Path("web/plantillas/base.html")
PLANTILLAS = sorted(pathlib.Path("web/plantillas").glob("*.html"))


def _estilo():
    return pathlib.Path("web/static/base.css").read_text(encoding="utf-8")


def _sin_quiebres(css):
    """La hoja sin los cuerpos de los `@media`, para mirar la cascada base."""
    salida, i = [], 0
    # `@container` TAMBIÉN ES UN QUIEBRE: el recorrido del día usa consultas de
    # contenedor y no de ventana, y dejarlo afuera hacía gritar al test por dos
    # propiedades que el quiebre existe para redefinir.
    for m in re.finditer(r"@(?:media|container|supports)[^{]*\{", css):
        if m.start() < i:
            continue
        salida.append(css[i:m.start()])
        j, nivel = m.end(), 1
        while nivel and j < len(css):
            nivel += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        i = j
    salida.append(css[i:])
    return "".join(salida)


def _bloques_media(css):
    """{ancho en rem: {(selector, propiedad): valor}} de cada `min-width`."""
    salida = {}
    for m in re.finditer(r"@media \(min-width: *([\d.]+)rem\) *\{", css):
        i, nivel = m.end(), 1
        while nivel and i < len(css):
            nivel += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        cuerpo = css[m.end():i - 1]
        reglas = {}
        for sel, decl in re.findall(r"([^{}]+)\{([^{}]*)\}", cuerpo):
            for par in decl.split(";"):
                if ":" in par:
                    prop, valor = par.split(":", 1)
                    reglas[(sel.strip(), prop.strip())] = valor.strip()
        salida[float(m.group(1))] = reglas
    return salida


def test_ningun_quiebre_repite_lo_que_ya_hizo_uno_mas_chico():
    """Dos quiebres no ponen la misma propiedad con el mismo valor en el mismo selector."""
    bloques = _bloques_media(_estilo())
    anchos = sorted(bloques)
    repetidas = [(chico, grande, clave)
                 for i, chico in enumerate(anchos)
                 for grande in anchos[i + 1:]
                 for clave, valor in bloques[grande].items()
                 if bloques[chico].get(clave) == valor]
    assert not repetidas, (
        "estos quiebres repiten lo que ya hizo uno más chico, así que no "
        "cambian nada: %s" % repetidas)


# Interlineados fuera de token, cada uno con su motivo en la hoja: solo el `inherit` de la fecha del decreto.
INTERLINEADO_A_MANO = {"inherit"}


def _a_mano(css, prop):
    return [m.group(1).strip() for m in re.finditer(rf"{prop}\s*:\s*([^;]+);", css)
            if "var(" not in m.group(1)]


def test_los_pesos_el_interlineado_y_los_radios_salen_de_un_token():
    """Pesos, interlineado y radios salen de tokens. No prueba que la jerarquía sea la correcta."""
    css = _estilo()
    assert not _a_mano(css, "font-weight"), \
        "pesos escritos a mano: %s" % _a_mano(css, "font-weight")
    assert not _a_mano(css, "border-radius"), \
        "radios escritos a mano: %s" % _a_mano(css, "border-radius")
    assert set(_a_mano(css, "line-height")) == INTERLINEADO_A_MANO, (
        "el interlineado a mano dejó de ser el declarado: %s. Si es un valor "
        "nuevo del sistema, va como token; si es una excepción, va acá con su "
        "motivo." % _a_mano(css, "line-height"))


# Los cinco pasos de la escala, más el tamaño del texto del juzgado, que no es
# un paso: tiene decisión propia en 6.2 y por eso se llama por lo que hace.
ESCALA = {"--t-xs", "--t-sm", "--t-base", "--t-lg", "--t-xl", "--t-decreto"}


def test_la_escala_son_cinco_pasos_mas_la_voz_del_juzgado():
    """La escala son cinco pasos más la voz del juzgado; ningún tamaño a mano y agregar uno cuesta esta línea."""
    css = _estilo()
    assert not _a_mano(css, "font-size"), \
        "tamaños escritos a mano: %s" % _a_mano(css, "font-size")
    raiz = re.search(r":root \{(.*?)\n\}", css, re.S).group(1)
    assert set(re.findall(r"(--t-[a-z]+):", raiz)) == ESCALA, \
        "la escala dejó de ser la declarada: %s" % sorted(set(re.findall(r"(--t-[a-z]+):", raiz)))


def test_el_sistema_declara_tres_pesos_y_dos_radios():
    """Tres pesos y dos radios: agregar un token es una decisión."""
    raiz = re.search(r":root \{(.*?)\n\}", _estilo(), re.S).group(1)
    pesos = re.findall(r"--peso-[a-z]+: *(\d+);", raiz)
    radios = re.findall(r"--radio(?:-[a-z]+)?: *([\d.]+rem);", raiz)
    assert len(pesos) == 3, "los pesos del sistema son tres: %s" % pesos
    assert len(radios) == 2, "los radios del sistema son dos: %s" % radios


def test_el_estilo_va_en_un_solo_bloque_y_ninguna_plantilla_trae_inline():
    """La condición de B99 para poder rediseñar tocando un archivo. Vale la pena
    sostenerla ahora y no el día que alguien agregue el primer `style=`."""
    _estilo()
    con_inline = [p.name for p in PLANTILLAS if re.search(r"\sstyle=", p.read_text())]
    assert not con_inline, con_inline
    otros = [p.name for p in PLANTILLAS
             if p != BASE and re.search(r"<style[ >]", p.read_text())]
    assert not otros, otros


def test_la_medida_de_lectura_la_ponen_los_bloques_y_no_el_contenedor():
    """La medida de lectura la ponen los bloques de texto y no el contenedor."""
    css = _estilo()
    assert re.search(r"main p \{[^}]*max-width: *var\(--medida\)", css), \
        "la prosa volvió a depender del ancho del contenedor"
    assert re.search(r"\.resolucion[^}]*max-width: *var\(--medida\)", css, re.S), \
        "el texto del juzgado dejó de llevar la medida"
    assert re.search(r"--medida: *[\d.]+rem", css), "la medida dejó de ser una constante"


def test_en_el_indice_de_la_faq_el_grupo_no_se_viste_de_enlace():
    """En el índice de preguntas el grupo no tiene el color de los enlaces."""
    css = _estilo()
    m = re.search(r"\.faq-indice > ol > li > a \{(.*?)\}", css, re.S)
    assert m, "el grupo del índice no tiene su regla"
    regla = m.group(1)
    assert "color: var(--texto-2)" in regla
    assert "var(--acento)" not in regla
    assert "text-transform: uppercase" in regla


def test_ningun_var_apunta_a_un_token_que_no_existe():
    """Ningún `var()` apunta a un token que no existe: la declaración se descartaría sin avisar."""
    css = _estilo()
    definidos = set(re.findall(r"(--[a-z0-9-]+)\s*:", css))
    usados = set(re.findall(r"var\((--[a-z0-9-]+)\s*[,)]", css))
    huerfanos = sorted(usados - definidos)
    assert not huerfanos, f"var() a tokens que nadie define: {huerfanos}"


def test_ningun_selector_se_declara_dos_veces_con_la_misma_propiedad():
    """Ningún selector declara dos veces la misma propiedad: gana la de abajo sin que nada falle."""
    import collections
    import re
    # SOLO LA CASCADA BASE: adentro de un quiebre, repetir una propiedad que la
    # base ya puso es para lo que el quiebre existe, y contarlo ahí haría gritar
    # al test por tres casos correctos (y una verificación que grita por nada se
    # deja de escuchar (14.3)).
    hoja = _sin_quiebres(_estilo())
    vistas = collections.defaultdict(collections.Counter)
    for bloque in re.finditer(r"([^{}@]+)\{([^{}]*)\}", hoja):
        selector = " ".join(bloque.group(1).split())
        if not selector or selector.startswith(("/*", "@")):
            continue
        for prop in re.findall(r"([a-z-]+)\s*:", bloque.group(2)):
            vistas[selector][prop] += 1
    repetidas = {s: [p for p, n in c.items() if n > 1] for s, c in vistas.items()}
    repetidas = {s: p for s, p in repetidas.items() if p}
    assert not repetidas, f"la misma propiedad dos veces: {repetidas}"


def test_el_titulo_de_una_tarjeta_nunca_es_menor_que_su_cuerpo():
    """LA REGLA FIJA DE LA ESPECIFICACIÓN, y es el defecto de fondo que se arrastró cinco vueltas: **los títulos
    quedaron en 15 y el cuerpo en 17**, o sea el encabezado más chico que lo que encabeza.

    Se verifica sobre los TOKENS y no sobre píxeles escritos a mano, que es lo
    que la escala existe para evitar: si alguien baja el título un paso sin
    bajar el cuerpo, esto se pone rojo."""
    import re
    hoja = _estilo()
    pasos = {m.group(1): float(m.group(2))
             for m in re.finditer(r"--(t-[a-z]+):\s*([\d.]+)rem", hoja)}

    def tamanio(selector):
        m = re.search(re.escape(selector) + r"[^{]*\{([^}]*)\}", hoja)
        assert m, f"no encontré {selector}"
        v = re.search(r"font-size:\s*var\(--(t-[a-z]+)\)", m.group(1))
        assert v, f"{selector} no toma el tamaño de un token"
        return pasos[v.group(1)]

    titulo = tamanio(".dia > h2")
    cuerpo = tamanio(".dia p, .dia li")
    assert titulo >= cuerpo, (
        f"el título de la tarjeta ({titulo}rem) es más chico que su cuerpo "
        f"({cuerpo}rem): es el defecto que la especificación del 06/10 arregló")


def _regla(css, selector):
    """El cuerpo de la regla `selector { ... }` (la primera, fuera de quiebres)."""
    m = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{(.*?)\}", _sin_quiebres(css), re.S)
    assert m, f"la regla {selector} no está en la hoja"
    return m.group(1)


def test_el_ultimo_movimiento_es_una_linea_de_la_ficha_y_no_una_tarjeta():
    """El último movimiento es una línea de la ficha, sin borde ni fondo, comparada con otras reglas."""
    css = _estilo()
    linea = _regla(css, ".ficha__estado")
    assert "font-size: var(--t-base)" in linea
    assert "border" not in linea and "background" not in linea
    peso = re.search(r"font-weight:\s*([^;]+);", _regla(css, ".ficha__estado strong")).group(1)
    assert peso == re.search(r"font-weight:\s*([^;]+);", _regla(css, ".dia > h2")).group(1)
    assert not re.search(r"(?m)^\.estado\b", _sin_quiebres(css)), "la tarjeta de antes no queda en la hoja"
    ficha = pathlib.Path("web/plantillas/_ficha.html").read_text()
    assert '<p class="ficha__estado"><strong>{{ textos.ESTADO_ROTULO }}</strong>' in ficha


def test_abajo_la_nota_va_sin_caja_y_el_glosario_plegado_sin_mayusculas():
    """Abajo, la nota sin caja, el glosario plegado sin mayúsculas, lo secundario en 16 px y 13 solo para el pie."""
    css = _estilo()
    nota = _regla(css, ".nota-abogado")
    assert "background" not in nota and "border-radius" not in nota
    assert "border-top: 1px solid var(--borde)" in nota
    resumen = _regla(css, "details.glosario > summary")
    assert "uppercase" not in resumen and "color: var(--texto-2)" in resumen
    assert "h2.glosario" not in css
    assert re.search(r"--t-sm:\s*1rem;", css), "lo secundario en 16 px"
    assert re.search(r"--t-xs:\s*0\.8125rem;", css), "13 px, el pie"
    assert "font-size: var(--t-xl)" in _regla(css, ".rotulo-pagina")


def test_el_enlace_al_poder_judicial_es_un_enlace_como_los_otros():
    """Decisión del responsable: el enlace al sistema del Poder Judicial lleva **el mismo estilo que todos los enlaces
    (15, peso 400, subrayado y el color de los enlaces), sin negrita y sin flecha**. Sigue siendo un botón de un
    `form` (el buscador es POST), así que la hoja tiene que dar todo eso y no el botón: lo que se compara es
    **contra la regla de los enlaces y contra los tokens, no contra números escritos acá**.

    LO QUE NO CUBRE: que se vea bien. Eso se mira en la captura (14.3)."""
    css = _estilo()
    regla = _regla(css, ".salida-pj button")
    enlace = _regla(css, "a")
    for propiedad in ("color", "text-underline-offset"):
        mio = re.search(propiedad + r":\s*([^;]+);", regla)
        suyo = re.search(propiedad + r":\s*([^;]+);", enlace)
        assert mio and suyo and mio.group(1) == suyo.group(1), (
            f"el enlace al Poder Judicial tiene que usar el mismo {propiedad} que "
            f"cualquier enlace: {mio and mio.group(1)} contra {suyo and suyo.group(1)}")
    assert "text-decoration: underline" in regla
    assert "font-weight: var(--peso-cuerpo)" in regla, "peso de cuerpo, no el de un botón"
    assert "font-size: var(--t-sm)" in regla
    # Sin flecha: ni la regla que la dibujaba ni el carácter en ningún lado de la hoja.
    assert ".salida-pj button::after" not in css
    assert "\\2197" not in css and "\u2197" not in css


def _reglas(css):
    """Todas las reglas de la hoja, en orden y fuera de quiebres: (selector, cuerpo)."""
    limpio = re.sub(r"/\*.*?\*/", "", _sin_quiebres(css), flags=re.S)
    return [(m.group(1).strip(), m.group(2))
            for m in re.finditer(r"([^{}@]+)\{([^{}]*)\}", limpio)]


def test_nada_mas_en_la_hoja_le_cambia_el_estilo_al_enlace_al_poder_judicial():
    """Ninguna otra regla cambia el estilo del enlace al Poder Judicial; no cubre un selector que no lo nombre."""
    reglas = _reglas(_estilo())
    mias = [cuerpo for selector, cuerpo in reglas if selector == ".salida-pj button"]
    assert len(mias) == 1, "la regla del enlace al Poder Judicial tiene que ser una sola"
    for propiedad in ("font-weight", "font-size", "text-decoration", "text-underline-offset"):
        assert mias[0].count(propiedad + ":") == 1, f"{propiedad} declarado más de una vez"
    permitidas = {".salida-pj button", ".salida-pj button:hover", "button", ".boton",
                  # En la página del expediente la salida es una pregunta con la letra del
                  # glosario; vive en `.pregunta-final`, que no toca al enlace de las otras páginas.
                  ".pregunta-final .verificar button", ".pregunta-final .verificar button:hover",
                  "button:hover", ".boton:hover",
                  # El botón LLENO (15 px, peso medio) y la excepción de la portada. Los dos excluyen
                  # `.secundario`, que es la clase del enlace al PJ, o solo existen en la portada, que no lo lleva.
                  "button:not(.secundario):not(.como-enlace)", ".boton:not(.secundario)",
                  "body.portada button", "body.portada .boton",
                  # El botón de acción toma la forma de los de la portada (padding y letra); no es el enlace al Poder Judicial.
                  ".boton-accion", ".boton-accion:not(.secundario)",
                  # La letra del botón lleno de las pantallas del alta sigue siendo la del sitio (15 px, 600), porque dentro de `.pantalla-paso` el cuerpo es de 18 px; excluye `.secundario`.
                  ".pantalla-paso .boton-accion.boton-accion:not(.secundario)"}
    propiedades = ("font-weight", "font-size", "text-decoration", "text-underline-offset",
                   "filter")
    alcanza = re.compile(r"(?<![\w-])button(?![\w-])|\.secundario|\.boton|\.verificar")
    otras = [(item, [p for p in propiedades if p + ":" in cuerpo])
             for selector, cuerpo in reglas
             for item in (s.strip() for s in selector.split(","))
             if alcanza.search(item) and item not in permitidas
             and any(p + ":" in cuerpo for p in propiedades)]
    assert not otras, (
        f"una regla que alcanza al enlace al Poder Judicial le cambia el estilo: {otras}")
    hover = [cuerpo for selector, cuerpo in reglas if selector == ".salida-pj button:hover"]
    assert hover and "filter: none" in hover[0], (
        "`button:hover` aclara el botón lleno; el enlace no tiene que aclararse")


def _tamanio_en_rem(css, selector):
    """El tamaño de la regla `selector`, en rem, resolviendo el token."""
    pasos = {m.group(1): float(m.group(2))
             for m in re.finditer(r"--(t-[a-z]+):\s*([\d.]+)rem", css)}
    v = re.search(r"font-size:\s*var\(--(t-[a-z]+)\)", _regla(css, selector))
    assert v, f"{selector} no toma el tamaño de un token"
    return pasos[v.group(1)]


def test_no_queda_una_regla_huerfana_del_enlace_de_la_banda():
    """El enlace de la banda del hallazgo ya no existe, y su regla tampoco."""
    assert ".hallazgo .accion" not in _estilo()


def test_un_hecho_y_su_enlace_se_separan_igual_en_los_dos_lugares():
    """El mismo hecho se separa igual en la paginación y en el enlace del edicto, comparando las dos reglas."""
    css = _estilo()
    paginacion = _regla(css, ".paginacion p + p")
    enlace = _regla(css, ".accion-pie")
    token = "var(--e-2)"
    assert f"margin-top: {token}" in paginacion, paginacion
    assert f"margin-top: {token}" in enlace, enlace
    # Y EL MARGEN DE ARRIBA ANULADO, que es lo único que hace que esos 8 px se
    # vean: sin esto el colapso los tapa y la regla queda escrita sin efecto.
    assert "margin-bottom: 0" in _regla(css, "p:has(+ .accion-pie)")

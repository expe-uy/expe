"""EL ANCHO, LOS QUIEBRES (B112) Y EL SISTEMA TIPOGRÁFICO (B115).

El estilo vive en UN bloque de `base.html` y ninguna plantilla trae inline, así
que estas reglas se pueden leer del archivo. Lo que sostienen no es el diseño
—eso se mira, no se testea— sino las dos formas con las que ya nos tropezamos:
un quiebre que no aplica, y una garantía que se cumple por efecto lateral.
"""

import pathlib
import re

BASE = pathlib.Path("web/plantillas/base.html")
PLANTILLAS = sorted(pathlib.Path("web/plantillas").glob("*.html"))


def _estilo():
    m = re.search(r"<style>(.*?)</style>", BASE.read_text(), re.S)
    assert m, "el estilo dejó de estar en un solo bloque de base.html"
    return m.group(1)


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
    """UN QUIEBRE QUE NO APLICA ES PEOR QUE NO TENERLO (B112, 16/09/2026).

    Había dos de escritorio, 48rem y 40rem, y los dos ponían el MISMO
    `padding-top` en el `body`: todo lo que mide 48 mide también 40, así que el
    de 48 no cambiaba nada. Y tenía doce renglones de comentario explicando una
    decisión que el código aplicaba en el otro, que es el comentario que afirma
    una garantía (14.3).

    Lo que el test mira es lo que se puede mirar mecánicamente: que dos quiebres
    no pongan la misma propiedad con el mismo valor en el mismo selector. No
    dice que un quiebre sirva —eso se ve mirando la página— pero sí agarra el
    caso que ya pasó.
    """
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


# Los valores de interlineado que NO salen de un token, cada uno con su motivo
# escrito donde está: hoy solo el `inherit` de la fecha del decreto, que es la
# decisión de no cambiar el del renglón donde flota. El 1.4 del chip de la IUE
# va dentro del shorthand `font:` y por eso no aparece acá.
#
# EL `1` SE FUE CON EL ISOTIPO (19/09/2026): era el de la inicial en un
# cuadrado, que centraba un glifo en vez de separar renglones. El isotipo nuevo
# son tres hexágonos en SVG y no tiene texto adentro.
INTERLINEADO_A_MANO = {"inherit"}


def _a_mano(css, prop):
    return [m.group(1).strip() for m in re.finditer(rf"{prop}\s*:\s*([^;]+);", css)
            if "var(" not in m.group(1)]


def test_los_pesos_el_interlineado_y_los_radios_salen_de_un_token():
    """EL SISTEMA EXISTÍA PARA COLOR Y ESPACIO Y NO PARA TIPOGRAFÍA (B115).

    Medido el 16/09/2026 sobre este mismo archivo: color 46 de 46 desde token,
    espacio 81 de 82, y tipografía 31 de 52 — con los CATORCE pesos y los CINCO
    interlineados escritos a mano. Eso es justo lo que el responsable veía: letras grandes
    y chicas sin criterio. Un valor a mano no es un error en sí; lo que no hay
    con catorce es forma de saber si 650 y 600 son dos niveles o el mismo dicho
    de dos maneras.

    LO QUE ESTE TEST NO CUBRE, y es la parte que importa: que la jerarquía sea
    la correcta. Un peso que sale de un token puede estar puesto en el elemento
    equivocado, y eso se ve mirando la página, no leyendo el archivo (14.3, lo
    visual no se aprueba leyendo). Lo que sostiene es más chico y es lo que se
    puede sostener: que los valores tengan un solo dueño.
    """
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
    """SIETE TAMAÑOS NO SON UNA ESCALA (B115, 16/09/2026).

    Había 13, 15, 17, 19, 22, 26 y un 32 escrito a mano en el único quiebre de
    escritorio, y el 19 con dos usos: el texto del decreto, que tiene decisión
    escrita (6.2), y la entradilla de la portada, que no tenía ninguna. Un
    tamaño que se usa para dos cosas distintas deja de decir cuál es cuál, y el
    32 era además el único valor a mano que quedaba de toda la tipografía.

    El test exige las dos mitades: que ningún tamaño se escriba a mano, y que
    los tokens sean estos y no uno más. Agregar un paso tiene que costar esta
    línea, que es donde alguien va a leer por qué son cinco.

    LO QUE NO CUBRE, igual que el de los pesos: que cada elemento tenga el paso
    que le corresponde. Eso se mira.
    """
    css = _estilo()
    assert not _a_mano(css, "font-size"), \
        "tamaños escritos a mano: %s" % _a_mano(css, "font-size")
    raiz = re.search(r":root \{(.*?)\n\}", css, re.S).group(1)
    assert set(re.findall(r"(--t-[a-z]+):", raiz)) == ESCALA, \
        "la escala dejó de ser la declarada: %s" % sorted(set(re.findall(r"(--t-[a-z]+):", raiz)))


def test_el_sistema_declara_tres_pesos_y_dos_radios():
    """Y EL NÚMERO ES PARTE DEL SISTEMA, no solo de dónde sale cada valor.

    Pasar los catorce pesos a token no alcanza si los tokens son cinco: 600 y
    650 no se distinguen en pantalla, así que un token más es un nivel que la
    persona no puede ver y que quien escriba la próxima regla va a tener que
    elegir igual. Este test se pone rojo cuando se agrega uno, para que agregar
    un nivel sea una decisión con su motivo y no el camino de menor esfuerzo.
    """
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
    """UNA GARANTÍA QUE EXISTE POR EFECTO LATERAL NO ES UNA GARANTÍA (14.3).

    La prosa se leía angosta porque el `body` estaba topado, no porque alguien
    lo hubiera decidido: el día que la página se ensanche —que es justo lo que
    B112 propone— la prosa se iría con ella sin que nada falle. El tope tiene
    que vivir donde vive la decisión, que es el bloque de texto.

    Lo que el test exige es eso y no un número: que la prosa lleve la medida, y
    que la medida sea LA MISMA constante que declara la sección 6.2, no un valor
    escrito al lado (14.4).
    """
    css = _estilo()
    assert re.search(r"main p \{[^}]*max-width: *var\(--medida\)", css), \
        "la prosa volvió a depender del ancho del contenedor"
    assert re.search(r"\.resolucion[^}]*max-width: *var\(--medida\)", css, re.S), \
        "el texto del juzgado dejó de llevar la medida"
    assert re.search(r"--medida: *[\d.]+rem", css), "la medida dejó de ser una constante"


def test_la_hoja_de_escritorio_no_abre_una_segunda_columna():
    """B112, variante A (aprobada el 17/09/2026): en pantalla grande cambia el
    fondo de alrededor y el contenido no se mueve.

    La pieza 3 —la ficha al costado— se construyó, se miró y se revirtió (14.3),
    y el vacío que la motivó sigue a la vista: es exactamente lo que alguien va
    a volver a proponer. Este test agarra la forma mecánica de eso, que el
    quiebre de escritorio arme una grilla o columnas. No dice que la hoja se vea
    bien: eso se mira."""
    escritorio = _bloques_media(_estilo())[72.0]
    columnas = [(sel, prop) for (sel, prop), valor in escritorio.items()
                if prop in ("display", "grid-template-columns", "columns",
                            "grid-column", "float")
                and not (prop == "display" and valor in ("block", "none"))]
    assert not columnas, f"el quiebre de escritorio arma columnas: {columnas}"
    assert escritorio[("html", "background")] == "var(--alrededor)"


def test_la_mesa_tiene_su_valor_en_oscuro():
    """Un color que se define solo en claro deja en oscuro una mesa clara
    alrededor de una hoja oscura. Pasó en la primera captura del 17/09/2026, y
    ahí era un error de la herramienta de captura y no del estilo: este test es
    para que no pueda serlo del estilo."""
    css = _estilo()
    claro, oscuro = css.split("@media (prefers-color-scheme: dark)", 1)
    for token in ("--alrededor", "--sombra-hoja"):
        assert f"{token}:" in claro, f"{token} no está en :root"
        assert f"{token}:" in oscuro.split("}")[0], f"{token} no se redefine en oscuro"


def test_en_el_indice_de_la_faq_el_grupo_no_se_viste_de_enlace():
    """"TODO EN EL MISMO COLOR CONFUNDE" (19/09/2026, el responsable, sobre
    una captura). El grupo y las preguntas iban en dorado, que es el color de
    los enlaces (6.2), y el índice se leía como una sola lista. Eligió la
    variante B mirándola en claro y en oscuro: el grupo en el gris de apoyo,
    chico y en mayúsculas; las preguntas siguen doradas.

    LO QUE NO CUBRE: que se VEA bien. Esto mira cómo está declarado, y lo
    visual se aprueba con la pantalla delante (14.3)."""
    css = _estilo()
    m = re.search(r"\.faq-indice > ol > li > a \{(.*?)\}", css, re.S)
    assert m, "el grupo del índice no tiene su regla"
    regla = m.group(1)
    assert "color: var(--texto-2)" in regla
    assert "var(--acento)" not in regla
    assert "text-transform: uppercase" in regla


def test_ningun_var_apunta_a_un_token_que_no_existe():
    """UNA VARIABLE QUE NO EXISTE NO FALLA: LA PROPIEDAD SE DESCARTA (B198,
    20/09/2026, y lo encontró la pantalla, no la lectura).

    La portada se escribió con `margin-top: var(--e-10)`, y la escala de
    espacio va 1, 2, 3, 4, 6, 8, 12, 16: el 10 no existe. El CSS no avisa
    —`var()` sin valor y sin respaldo vuelve la declaración inválida y el
    elemento se queda con el valor inicial, o sea cero— así que el botón quedó
    pegado al texto y nada dijo nada. Es la 14.1 en la hoja de estilo: el modo
    degradado se ve como una decisión de diseño.

    LO QUE NO CUBRE: un token que existe pero con el valor equivocado. Eso se
    mira (14.3).
    """
    css = _estilo()
    definidos = set(re.findall(r"(--[a-z0-9-]+)\s*:", css))
    usados = set(re.findall(r"var\((--[a-z0-9-]+)\s*[,)]", css))
    huerfanos = sorted(usados - definidos)
    assert not huerfanos, f"var() a tokens que nadie define: {huerfanos}"


def test_ningun_selector_se_declara_dos_veces_con_la_misma_propiedad():
    """LA COLISIÓN DE CASCADA, QUE NO FALLA: GANA LA DE ABAJO (06/10/2026).

    El caso: dos reglas `.dia > h2`, una con el peso del cuerpo y otra con el
    medio. La hoja es válida, la regla que uno acaba de escribir está ahí, y el
    navegador aplica la otra. **Y se verificó leyendo el archivo**, que es
    justamente lo que no alcanza: lo visual no se aprueba leyendo (14.3).

    LO QUE MIRA: que ningún selector declare DOS VECES la misma propiedad. Un
    selector repetido con propiedades distintas es normal —así se arma un estado
    o un quiebre—, y repetir la misma es o un resto o una pelea.
    """
    import collections
    import re
    # SOLO LA CASCADA BASE: adentro de un quiebre, repetir una propiedad que la
    # base ya puso es para lo que el quiebre existe, y contarlo ahí haría gritar
    # al test por tres casos correctos —y una verificación que grita por nada se
    # deja de escuchar (14.3)—.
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
    """LA REGLA FIJA DE LA ESPECIFICACIÓN DEL 06/10/2026, y es el defecto de
    fondo que se arrastró cinco vueltas: **los títulos quedaron en 15 y el
    cuerpo en 17**, o sea el encabezado más chico que lo que encabeza.

    Se verifica sobre los TOKENS y no sobre píxeles escritos a mano, que es lo
    que la escala existe para evitar: si alguien baja el título un paso sin
    bajar el cuerpo, esto se pone rojo.
    """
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


def test_el_rotulo_de_la_tarjeta_va_subrayado_sin_ser_un_enlace():
    """B326, decisión del responsable: «Último movimiento:» va **subrayado en el
    color del texto, en 17 y peso 600 —el mismo token que los títulos de las
    otras tarjetas—**, y NO es un enlace. La primera versión lo puso en 15 y el
    responsable lo corrigió mirando la captura: el 15 era un error de la
    especificación. Lo que lo separa de un enlace está en la hoja y no se ve
    leyendo la plantilla:

    - subrayado con `text-decoration`, **no `border-bottom`**: el borde no sigue
      el texto cuando envuelve y se vería como una línea suelta;
    - color del TEXTO, no el acento: los enlaces van subrayados en dorado, y un
      rótulo dorado se leería como uno;
    - nada interactivo: ni `cursor` ni `pointer`.

    **EL TAMAÑO SE COMPARA CONTRA EL TÍTULO DE LA TARJETA, no contra un número
    escrito acá**: si alguien cambia el token de `.dia > h2`, el rótulo tiene que
    seguirlo, y un `17` en este test lo dejaría atrás sin avisar.

    LO QUE NO CUBRE: que se vea bien. Eso se mira en la captura (14.3).
    """
    css = _estilo()
    regla = _regla(css, ".estado__rotulo")
    assert "text-decoration: underline" in regla
    assert "border-bottom" not in regla and "cursor" not in regla
    assert "color: var(--texto);" in regla, "el rótulo va en el color del texto"
    assert "var(--acento)" not in regla and "var(--realce)" not in regla
    titulo = _regla(css, ".dia > h2")
    for propiedad in ("font-size", "font-weight"):
        mio = re.search(propiedad + r":\s*([^;]+);", regla)
        suyo = re.search(propiedad + r":\s*([^;]+);", titulo)
        assert mio and suyo and mio.group(1) == suyo.group(1), (
            f"el rótulo tiene que usar el mismo {propiedad} que el título de una "
            f"tarjeta: {mio and mio.group(1)} contra {suyo and suyo.group(1)}")
    # Y la plantilla no lo vuelve un enlace.
    ficha = pathlib.Path("web/plantillas/_ficha.html").read_text()
    assert re.search(r'<h2 class="estado__rotulo">[^<]*</h2>', ficha), (
        "el rótulo es un encabezado sin enlace adentro")


def test_el_enlace_al_poder_judicial_es_un_enlace_como_los_otros():
    """B329, decisión del responsable (07/10/2026): el enlace al sistema del Poder
    Judicial lleva **el mismo estilo que todos los enlaces —15, peso 400,
    subrayado y el color de los enlaces—, sin negrita y sin flecha**. Sigue
    siendo un botón de un `form` (el buscador es POST), así que la hoja tiene
    que dar todo eso y no el botón: lo que se compara es **contra la regla de
    los enlaces y contra los tokens, no contra números escritos acá**.

    LO QUE NO CUBRE: que se vea bien. Eso se mira en la captura (14.3).
    """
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
    """La revisión independiente de B329 (07/10/2026) encontró que el test de arriba
    mira UNA regla, no el estilo efectivo: el botón tiene `class="secundario"`, así
    que una regla de `button.secundario` que fijara el peso le devolvía la negrita
    y el test seguía en verde. Acá se mira la hoja entera.

    LO QUE EXIGE: que ninguna regla fuera de la lista de abajo, con un selector que
    pueda alcanzar al botón, toque lo que lo hace parecer un enlace; que su regla
    sea una sola; y que su hover cancele el `filter` del botón lleno, que un enlace
    no tiene. La lista son las reglas que ya existen y no le ganan: `button` y
    `.boton` valen menos que `.salida-pj button`.

    LO QUE NO CUBRE: un selector que alcance al botón sin nombrarlo (`form >
    :last-child`). Eso se mira en la captura.
    """
    reglas = _reglas(_estilo())
    mias = [cuerpo for selector, cuerpo in reglas if selector == ".salida-pj button"]
    assert len(mias) == 1, "la regla del enlace al Poder Judicial tiene que ser una sola"
    for propiedad in ("font-weight", "font-size", "text-decoration", "text-underline-offset"):
        assert mias[0].count(propiedad + ":") == 1, f"{propiedad} declarado más de una vez"
    permitidas = {".salida-pj button", ".salida-pj button:hover", "button", ".boton",
                  "button:hover", ".boton:hover",
                  # B517: el botón LLENO (15 px, peso medio) y la excepción de la portada. Los dos excluyen
                  # `.secundario`, que es la clase del enlace al PJ, o solo existen en la portada, que no lo lleva.
                  "button:not(.secundario):not(.como-enlace)", ".boton:not(.secundario)",
                  "body.portada button", "body.portada .boton",
                  # B620 (5): el botón de acción toma la forma de los de la portada (padding y letra); no es el enlace al Poder Judicial.
                  ".boton-accion", ".boton-accion:not(.secundario)",
                  # B653: la letra del botón lleno de las pantallas del alta sigue siendo la del sitio (15 px, 600), porque dentro de `.pantalla-paso` el cuerpo es de 18 px; excluye `.secundario`.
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


def test_la_frase_de_la_tarjeta_va_en_cuerpo_para_que_el_titulo_sea_el_rotulo():
    """B326: la frase baja a 15/400. **El título de la tarjeta es el rótulo, no la
    frase**, y con los dos en peso 600 seguidos no se distinguen cuál es cuál.

    **LAS TRES RELACIONES QUE IMPORTAN SE COMPARAN ENTRE REGLAS, no contra un
    número escrito acá** (la primera versión de este docstring decía que se
    comparaba contra `.dia p` y el código solo buscaba dos cadenas: lo encontró la
    revisión del tercer cierre, 14.3):

    - el rótulo es MÁS GRANDE que la frase, que es el punto de la corrección: con
      los dos en el mismo tamaño pasa exactamente lo que el responsable corrigió;
    - la frase es del tamaño del cuerpo de una tarjeta (`.dia p, .dia li`);
    - el rótulo pesa más que la frase.

    LO QUE NO CUBRE: un override de estas reglas dentro de un `@media`, porque
    `_regla` mira la hoja base. Hoy ninguno las toca.
    """
    css = _estilo()
    rotulo = _tamanio_en_rem(css, ".estado__rotulo")
    frase = _tamanio_en_rem(css, ".estado__linea")
    cuerpo = _tamanio_en_rem(css, ".dia p, .dia li")
    assert rotulo > frase, (
        f"el rótulo ({rotulo}rem) tiene que ser más grande que la frase "
        f"({frase}rem): es el título de la tarjeta")
    assert frase == cuerpo, (
        f"la frase ({frase}rem) es cuerpo y tiene que medir lo que el cuerpo de "
        f"una tarjeta ({cuerpo}rem)")
    assert "font-weight: var(--peso-cuerpo)" in _regla(css, ".estado__linea")
    assert "font-weight: var(--peso-medio)" in _regla(css, ".estado__rotulo")
    # Y no queda una regla huérfana del enlace de la banda, que ya no existe.
    assert ".hallazgo .accion" not in css


def test_un_hecho_y_su_enlace_se_separan_igual_en_los_dos_lugares():
    """B330 (f), decidido por el responsable el 08/10/2026: 8 px en los dos.

    EL CRITERIO 6 DE 6.2 pide el mismo espacio para lo mismo, y eran **4 px en
    la paginación contra 16 efectivos en el enlace del edicto**. Los 16 no
    estaban escritos en ningún lado: los 12 de `.accion-pie` **colapsaban**
    contra el margen inferior del párrafo de arriba, y el colapso toma el máximo.
    Por eso no alcanzaba con bajar ese margen.

    COMPARA LAS DOS REGLAS ENTRE SÍ y no contra un número copiado: un literal
    deja de ser cierto cuando cambia la escala, y el test no se entera.
    """
    css = _estilo()
    paginacion = _regla(css, ".paginacion p + p")
    enlace = _regla(css, ".accion-pie")
    token = "var(--e-2)"
    assert f"margin-top: {token}" in paginacion, paginacion
    assert f"margin-top: {token}" in enlace, enlace
    # Y EL MARGEN DE ARRIBA ANULADO, que es lo único que hace que esos 8 px se
    # vean: sin esto el colapso los tapa y la regla queda escrita sin efecto.
    assert "margin-bottom: 0" in _regla(css, "p:has(+ .accion-pie)")

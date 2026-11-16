"""EL INSTRUMENTO DE LA CASCADA, PROBADO EN LAS DOS DIRECCIONES (B310-b, 08/10/2026).

`tests/cascada.py` calcula qué `content` gana para un pseudoelemento, y con eso
`test_web.py` decide si el «+ Info» del juzgado dibuja un signo. Un resolvedor
que da siempre «ninguno» pasaría ese test aunque el «−» siguiera ahí, así que
**el instrumento tiene sus propios casos con hojas de juguete**: cada uno tiene
que dar el ganador correcto Y el incorrecto tiene que perder (14.3: un
instrumento que se corrige sigue siendo un instrumento sin verificar).

Lo que NO prueba, escrito: que coincida con un navegador en toda hoja posible.
Se contrastó a mano con el `content` computado de Chrome en la hoja real
(B310-b), en abierto y cerrado.
"""
import pytest

import cascada as c


def _gana(css, html, pseudo="before", donde=None):
    """El `Ganador` del primer nodo que cumple `donde` (por defecto, el primer
    <summary>), o `None` si nada declara `content` para él."""
    raiz = c.arbol(html)
    nodo = next(n for n in c.recorrer(raiz)
                if (donde(n) if donde else n.tag == "summary"))
    return c.ganador(c.hoja(css), nodo, pseudo)


PAGINA = ('<div class="ficha"><details class="oficina juzgado" open>'
          '<summary>Info</summary></details></div>')


# --- quién gana -------------------------------------------------------------

def test_con_igual_especificidad_gana_la_regla_que_va_despues():
    """El bug original: la regla general iba DESPUÉS de la del juzgado con la
    misma especificidad, y por eso ganaba."""
    css = ('details summary::before { content: "A"; }\n'
           'details summary::before { content: "B"; }')
    assert _gana(css, PAGINA).valor == '"B"'


def test_con_mas_especificidad_gana_aunque_vaya_antes():
    css = ('details.oficina summary::before { content: "ALTA"; }\n'
           'details summary::before { content: "BAJA"; }')
    g = _gana(css, PAGINA)
    assert g.valor == '"ALTA"'
    assert [v for v, *_ in g.candidatos] == ['"ALTA"', '"BAJA"'], "los candidatos van de mayor a menor"


def test_un_atributo_suma_especificidad_como_una_clase():
    css = ('details.oficina[open] summary::before { content: "ABIERTO"; }\n'
           'details.oficina.juzgado summary::before { content: "DOS CLASES"; }\n')
    # [open] + .oficina = 2 vs .oficina + .juzgado = 2: empatan y gana la última
    assert _gana(css, PAGINA).valor == '"DOS CLASES"'
    # y con el orden dado vuelta gana la otra: el empate se resuelve por orden
    css2 = ('details.oficina.juzgado summary::before { content: "DOS CLASES"; }\n'
            'details.oficina[open] summary::before { content: "ABIERTO"; }')
    assert _gana(css2, PAGINA).valor == '"ABIERTO"'


def test_important_le_gana_a_la_especificidad():
    css = ('summary::before { content: "CHICA"; }\n'
           '.ficha details.oficina.juzgado summary::before { content: "GRANDE"; }\n')
    assert _gana(css, PAGINA).valor == '"GRANDE"'
    css2 = ('summary::before { content: "CHICA" !important; }\n'
            '.ficha details.oficina.juzgado summary::before { content: "GRANDE"; }')
    g = _gana(css2, PAGINA)
    assert g.valor == '"CHICA"' and g.importante


def test_la_ultima_declaracion_de_la_misma_regla_gana():
    css = 'summary::before { content: "A"; content: "B"; }'
    assert _gana(css, PAGINA).valor == '"B"'


def test_una_regla_de_after_no_toca_el_before_y_al_reves():
    css = ('summary::after { content: "DESPUES"; }\n'
           'summary::before { content: "ANTES"; }')
    assert _gana(css, PAGINA, "before").valor == '"ANTES"'
    assert _gana(css, PAGINA, "after").valor == '"DESPUES"'


def test_sin_ninguna_regla_aplicable_no_hay_ganador():
    assert _gana('span::before { content: "X"; }', PAGINA) is None
    assert _gana('summary { color: red; }', PAGINA) is None


# --- el arbol y los selectores ---------------------------------------------

def test_un_atributo_solo_cuenta_si_el_nodo_lo_tiene():
    css = ('summary::before { content: "BASE"; }\n'
           'details[open] summary::before { content: "ABIERTO"; }')
    abierto = PAGINA
    cerrado = PAGINA.replace(" open>", ">")
    assert _gana(css, abierto).valor == '"ABIERTO"'
    assert _gana(css, cerrado).valor == '"BASE"'


def test_hijo_directo_no_es_lo_mismo_que_descendiente():
    html = '<details><div><summary>x</summary></div></details>'
    assert _gana('details > summary::before { content: "HIJO"; }', html) is None
    assert _gana('details summary::before { content: "DESC"; }', html).valor == '"DESC"'


def test_el_descendiente_retrocede_si_el_primer_ancestro_no_alcanza():
    """`.a .b > summary`: el `.b` puede ser un ancestro más lejano y el camino
    por el más cercano no servir."""
    html = ('<div class="a"><div class="b"><div class="b">'
            '<details><summary>x</summary></details></div></div></div>')
    css = '.a .b > details > summary::before { content: "OK"; }'
    assert _gana(css, html).valor == '"OK"'


def test_las_etiquetas_sin_cierre_no_rompen_el_arbol():
    html = ('<details><summary>a<br>b<input type="text"></summary>'
            '<p>x</details><span>fuera</span>')
    raiz = c.arbol(html)
    tags = [n.tag for n in c.recorrer(raiz)]
    assert "summary" in tags and "span" in tags
    # el <span> quedó fuera del <details>, no adentro del <p> sin cerrar
    span = next(n for n in c.recorrer(raiz) if n.tag == "span")
    assert span.padre is raiz


@pytest.mark.parametrize("selector,esperada", [
    ("summary", (0, 0, 1)),
    ("details summary", (0, 0, 2)),
    (".a summary", (0, 1, 1)),
    ("details.a[open] summary", (0, 2, 2)),
    ("#x .a summary", (1, 1, 1)),
    ("*", (0, 0, 0)),
])
def test_la_especificidad_de_un_selector(selector, esperada):
    a, b, cc = c.especificidad(c.partes_de(selector), pseudoelemento=False)
    assert (a, b, cc) == esperada


def test_el_pseudoelemento_suma_a_la_especificidad():
    sin = c.especificidad(c.partes_de("summary"), pseudoelemento=False)
    con = c.especificidad(c.partes_de("summary"), pseudoelemento=True)
    assert con == (sin[0], sin[1], sin[2] + 1)


# --- las hojas --------------------------------------------------------------

def test_un_media_se_aplana_y_se_trata_como_si_siempre_aplicara():
    """Es el peor caso: una regla que reintroduce el signo solo en escritorio es
    un error igual."""
    css = ('summary::before { content: "BASE"; }\n'
           '@media (min-width: 72rem) { details summary::before { content: "ANCHO"; } }')
    g = _gana(css, PAGINA)
    assert g.valor == '"ANCHO"', "el @media no se aplanó"


def test_lo_que_no_es_una_regla_no_se_confunde_con_una():
    css = ('@keyframes x { from { content: "K"; } to { content: "K"; } }\n'
           '@font-face { content: "F"; }\n'
           'summary::before { content: "R"; }')
    assert _gana(css, PAGINA).valor == '"R"'


def test_los_comentarios_no_declaran_nada():
    css = '/* summary::before { content: "COMENTADO"; } */ summary::before { content: "REAL"; }'
    assert _gana(css, PAGINA).valor == '"REAL"'


def test_una_lista_de_selectores_se_reparte_en_reglas():
    css = 'span::before, details summary::before { content: "LISTA"; }'
    assert _gana(css, PAGINA).valor == '"LISTA"'


# --- lo que no entiende, lo dice --------------------------------------------

@pytest.mark.parametrize("selector", [
    "details:not([open]) summary",
    "summary:nth-child(2)",
    "details + summary",
    "details ~ summary",
    "summary[class^=a]",
    "details:is(.a, .b) summary",
])
def test_un_selector_que_no_entiende_y_declara_content_levanta(selector):
    """Un resolvedor que IGNORA lo que no entiende da verde justo cuando alguien
    escribió algo nuevo, que es el caso que existe para atajar."""
    css = f'{selector}::before {{ content: "X"; }}'
    with pytest.raises(c.NoSoportado):
        _gana(css, PAGINA)


def test_un_selector_que_no_entiende_pero_no_declara_content_no_estorba():
    """Sería ruido: la hoja real tiene cientos de reglas con `:not()` que no
    tocan `content`, y solo importan las que sí."""
    css = ('details:not([open]) summary { color: red; }\n'
           'summary::before { content: "R"; }')
    assert _gana(css, PAGINA).valor == '"R"'


# --- que dibuje o no --------------------------------------------------------

@pytest.mark.parametrize("valor,dibuja", [
    ('"+"', True), ('"\\2212"', True), ('"▸ "', True),
    ("none", False), ("normal", False), ('""', False), ("''", False),
    (None, False),
])
def test_que_valores_de_content_ponen_algo_en_pantalla(valor, dibuja):
    assert c.dibuja_texto(valor) is dibuja


# --- las at-reglas que el módulo no conoce (B331) ---------------------------

def test_una_at_regla_desconocida_levanta_en_vez_de_ignorarse():
    """LA CONDICIÓN QUE EL RESPONSABLE PUSO AL ACEPTAR ESTE MÓDULO: el día que
    alguien le agregue a la hoja algo que no soporta, el test tiene que ponerse
    ROJO y no verde (CLAUDE.md 14.3).

    Se medía solo para los SELECTORES. Para los bloques de at-reglas, `hoja()`
    se saltaba con `continue` todo lo que no fuera `@media`, `@container`,
    `@supports` o `@layer`: las reglas de adentro no entraban, el resolvedor
    contestaba «ninguna declara content» y el test pasaba **porque no había
    mirado** (14.1, en el instrumento).
    """
    for at in ("@scope (.ficha)", "@starting-style", "@document url(x)"):
        with pytest.raises(c.NoSoportado):
            c.hoja(at + " { a::before { content: \"x\" } }")


def test_las_at_reglas_que_no_declaran_reglas_se_siguen_ignorando():
    """LA OTRA DIRECCIÓN, y por eso la lista es cerrada y no un patrón: lo que
    no puede declarar `content` de un pseudoelemento se ignora sin ruido, porque
    ignorarlo no cambia ninguna respuesta de este módulo. Una regla que grita
    por nada se deja de escuchar (14.3)."""
    css = """
    @keyframes girar { from { content: "no" } to { content: "tampoco" } }
    @font-face { font-family: X; src: url(x.woff2) }
    a::before { content: "sí" }
    """
    reglas = c.hoja(css)
    assert [r.selector for r in reglas] == ["a::before"]


def test_los_envoltorios_conocidos_se_siguen_aplanando():
    """El control: `@media` y los suyos entran, que es para lo que existen."""
    css = '@media (min-width: 1px) { a::before { content: "sí" } }'
    assert len(c.hoja(css)) == 1

"""LA CASCADA DE UN PSEUDOELEMENTO, CALCULADA SOBRE EL HTML QUE SALE DE VERDAD (B310-b, 08/10/2026).

EXISTE PORQUE UN «−» SUELTO SE VIO MIRANDO Y NO LEYENDO. Con «+ Info» abierto,
el nombre del juzgado terminaba en un «−» que ponía `details.oficina[open]
summary::before`: una regla general con la MISMA especificidad que la del
juzgado y MÁS ABAJO en la hoja, o sea que ganaba por orden. Ninguna lectura del
CSS lo mostraba, y el arreglo (`content: none` con más especificidad) lo
sostenía solo el comentario que lo explicaba (14.3).

LA PREGUNTA QUE CONTESTA ES LA DEL EFECTO, NO LA DE LA FORMA: no «¿está
declarada la regla que lo apaga?», que se puede cumplir con una regla que no
gana, sino **«¿qué `content` gana para ESTE elemento en la cascada?»**. Un test
que mira cómo se declara algo puede dar falso verde; uno que calcula qué pasa,
no (14.3).

QUÉ HACE, en tres pasos:

1. `arbol(html)` arma el árbol del HTML servido, con las clases y los atributos
   reales. Los ancestros importan: `.ficha__juzgado details > summary` se
   cumple o no según lo que la plantilla de verdad pone alrededor.
2. `hoja(css)` lista las reglas EN EL ORDEN en que están escritas. Los `@media`,
   `@container` y `@supports` se APLANAN y se tratan como si siempre
   aplicaran: es el peor caso, y una regla que reintroduce el signo solo en
   escritorio es un error igual.
3. `ganador(hoja, nodo, pseudo)` filtra las reglas que declaran `content` sobre
   ese pseudoelemento y se aplican al nodo, y elige la que gana: `!important`,
   después especificidad, después orden. **No se aplicaron `ids` ni otras
   propiedades: solo `content`**, que es lo que decide si se dibuja algo.

LO QUE NO SABE, Y LO DICE EN VEZ DE CALLAR: un selector con sintaxis que este
módulo no entiende (`:not()`, `:nth-child()`, `+`, `~`, `[a^=b]`…) que declare
`content` sobre el pseudoelemento pedido **levanta `NoSoportado`**. Un resolvedor
que ignora lo que no entiende da verde justo cuando alguien escribió algo
nuevo, que es el caso que existe para atajar.

LO QUE NO CUBRE (escrito porque es lo que pide la 14.8):
- la hoja del NAVEGADOR (la del agente de usuario): ninguna regla suya pone
  `content` en `::before` de un `summary`, pero no está verificado por código;
- `::marker`, `list-style` y el triángulo nativo de `details`: es otro modo de
  dibujar un signo, y la hoja ya lo apaga con `list-style: none` y
  `::-webkit-details-marker`;
- que `display` o el tamaño de un pseudoelemento con `content: none` importen:
  sin contenido no se genera caja;
- los estados dinámicos (`:hover`, `:focus`…): se tratan como si aplicaran.
La verificación contra un navegador de verdad es de `scripts/capturar.sh` y se
hizo a mano (B310-b): este módulo se contrastó con el `content` computado de
Chrome en los estados abierto y cerrado.
"""

import re
from collections import namedtuple
from html.parser import HTMLParser


# LAS AT-REGLAS QUE NO PUEDEN DECLARAR `content` DE UN PSEUDOELEMENTO, o sea las
# que ignorarlas no cambia ninguna respuesta de este módulo (B331). **Es una
# lista CERRADA a propósito**: lo que no está acá ni es un envoltorio conocido
# levanta, que es lo contrario de saltarse lo desconocido. `@keyframes` declara
# fotogramas, `@font-face` y `@property` descriptores, y las demás no tienen
# cuerpo de reglas de estilo.
SIN_REGLAS_PROPIAS = (r"@(keyframes|font-face|property|counter-style|page|"
                      r"import|charset|namespace|viewport|font-feature-values)\b")


class NoSoportado(Exception):
    """Un selector con sintaxis que este módulo no sabe evaluar."""


# --- el árbol ---------------------------------------------------------------

VACIOS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
          "meta", "param", "source", "track", "wbr"}


class Nodo:
    __slots__ = ("tag", "attrs", "padre", "hijos")

    def __init__(self, tag, attrs, padre):
        self.tag, self.attrs, self.padre, self.hijos = tag, attrs, padre, []

    @property
    def clases(self):
        return set((self.attrs.get("class") or "").split())

    def __repr__(self):
        clases = "." + ".".join(sorted(self.clases)) if self.clases else ""
        return f"<{self.tag}{clases}>"


class _Armador(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.raiz = Nodo("#raiz", {}, None)
        self.actual = self.raiz

    def handle_starttag(self, tag, attrs):
        nodo = Nodo(tag, {k: ("" if v is None else v) for k, v in attrs}, self.actual)
        self.actual.hijos.append(nodo)
        if tag not in VACIOS:
            self.actual = nodo

    def handle_endtag(self, tag):
        # Tolerante: sube hasta el que se cierra y, si no hay, no mueve nada.
        n = self.actual
        while n is not self.raiz and n.tag != tag:
            n = n.padre
        if n is not self.raiz:
            self.actual = n.padre


def arbol(html):
    armador = _Armador()
    armador.feed(html)
    armador.close()
    return armador.raiz


def recorrer(nodo):
    """Todos los descendientes, en orden de documento."""
    for hijo in nodo.hijos:
        yield hijo
        yield from recorrer(hijo)


# --- la hoja ----------------------------------------------------------------

def _bloques(css):
    """(cabecera, cuerpo) de cada bloque `{...}` de primer nivel."""
    i, n = 0, len(css)
    while True:
        j = css.find("{", i)
        if j < 0:
            return
        nivel, k = 1, j + 1
        while nivel and k < n:
            nivel += (css[k] == "{") - (css[k] == "}")
            k += 1
        yield css[i:j].strip(), css[j + 1:k - 1]
        i = k


def _separar_por_comas(texto):
    """Parte por comas de primer nivel (no las de adentro de `()` ni de `[]`)."""
    partes, actual, hondo = [], [], 0
    for c in texto:
        hondo += (c in "([") - (c in ")]")
        if c == "," and not hondo:
            partes.append("".join(actual))
            actual = []
        else:
            actual.append(c)
    partes.append("".join(actual))
    return [p.strip() for p in partes if p.strip()]


_DECL = re.compile(r"""([\w-]+)\s*:\s*((?:"[^"]*"|'[^']*'|[^;"'])*)""")


def _declaraciones(cuerpo):
    """{propiedad: (valor, importante)}: la última declaración de cada una gana."""
    salida = {}
    for prop, valor in _DECL.findall(cuerpo):
        valor = valor.strip()
        importante = bool(re.search(r"!\s*important\s*$", valor, re.I))
        valor = re.sub(r"\s*!\s*important\s*$", "", valor, flags=re.I)
        salida[prop.lower()] = (valor, importante)
    return salida


Regla = namedtuple("Regla", "selector declaraciones orden")


def hoja(css):
    """Las reglas en el orden en que están escritas, con los `@media` aplanados."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    reglas, orden = [], [0]

    def recorrer_bloques(texto):
        for cabecera, cuerpo in _bloques(texto):
            if cabecera.startswith("@"):
                if re.match(r"@(media|container|supports|layer)\b", cabecera):
                    recorrer_bloques(cuerpo)
                elif not re.match(SIN_REGLAS_PROPIAS, cabecera):
                    # NI SE APLANA NI SE IGNORA: LEVANTA (B331, 14/10/2026).
                    # Saltarse en silencio todo lo que no se reconoce es lo que
                    # dejaba `@scope` en verde: sus reglas no entraban, el
                    # resolvedor contestaba «ninguna declara content» y el test
                    # pasaba **porque no había mirado** (14.1). Lo midió la
                    # condición que el responsable puso al aceptar este módulo.
                    raise NoSoportado(f"at-regla «{cabecera[:40]}»: puede traer "
                                      "reglas y este módulo no sabe aplanarla")
                continue
            if "{" in cuerpo:
                raise NoSoportado(f"anidado dentro de «{cabecera[:60]}»")
            decl = _declaraciones(cuerpo)
            for selector in _separar_por_comas(cabecera):
                reglas.append(Regla(selector, decl, orden[0]))
            orden[0] += 1

    recorrer_bloques(css)
    return reglas


# --- los selectores ---------------------------------------------------------

DINAMICAS = {"hover", "focus", "focus-visible", "focus-within", "active",
             "visited", "link", "any-link", "target"}

_PIEZA = re.compile(r"""
    (?P<tipo>\*|[a-zA-Z][\w-]*)
  | \#(?P<id>[\w-]+)
  | \.(?P<clase>[\w-]+)
  | \[\s*(?P<attr>[\w-]+)\s*
      (?:(?P<op>[~|^$*]?=)\s*(?P<val>"[^"]*"|'[^']*'|[^\]\s]+)\s*)?\]
  | :(?P<dos>:)?(?P<pseudo>[\w-]+)(?P<args>\([^)]*\))?
""", re.X)
_COMBINADOR = re.compile(r"\s*[>+~]\s*|\s+")

Compuesto = namedtuple("Compuesto", "tipo id clases attrs pseudoclases")


def _compuesto(s, i):
    tipo, id_, clases, attrs, pseudos = None, None, [], [], []
    n0 = i
    while i < len(s):
        m = _PIEZA.match(s, i)
        if not m:
            break
        if m.group("tipo"):
            if i != n0:
                raise NoSoportado(f"tipo en medio de un compuesto: «{s}»")
            tipo = m.group("tipo")
        elif m.group("id"):
            id_ = m.group("id")
        elif m.group("clase"):
            clases.append(m.group("clase"))
        elif m.group("attr"):
            op, val = m.group("op"), m.group("val")
            if op not in (None, "="):
                raise NoSoportado(f"operador de atributo «{op}»: «{s}»")
            attrs.append((m.group("attr"), None if val is None else val.strip("\"'")))
        else:
            nombre = m.group("pseudo").lower()
            if m.group("dos") or nombre in ("before", "after"):
                raise NoSoportado(f"pseudoelemento donde no se esperaba: «{s}»")
            if m.group("args") or (nombre not in DINAMICAS and nombre != "root"):
                raise NoSoportado(f"pseudoclase «:{nombre}»: «{s}»")
            pseudos.append(nombre)
        i = m.end()
    if i == n0:
        raise NoSoportado(f"compuesto vacío o ilegible en «{s}»")
    return Compuesto(tipo, id_, clases, attrs, pseudos), i


def partes_de(selector):
    """[(compuesto, combinador con el anterior)] de un selector complejo."""
    s = selector.strip()
    partes, comb, i = [], "", 0
    while i < len(s):
        comp, i = _compuesto(s, i)
        partes.append((comp, comb))
        if i >= len(s):
            break
        m = _COMBINADOR.match(s, i)
        if not m:
            raise NoSoportado(f"no se entiende «{s[i:i + 20]}» en «{s}»")
        comb = m.group(0).strip() or " "
        i = m.end()
        if i >= len(s):
            raise NoSoportado(f"combinador al final de «{s}»")
    if not partes:
        raise NoSoportado("selector vacío")
    return partes


def especificidad(partes, pseudoelemento=True):
    a = b = c = 0
    for comp, _ in partes:
        a += 1 if comp.id else 0
        b += len(comp.clases) + len(comp.attrs) + len(comp.pseudoclases)
        c += 1 if comp.tipo and comp.tipo != "*" else 0
    return (a, b, c + (1 if pseudoelemento else 0))


def _compuesto_coincide(comp, nodo):
    if nodo.tag == "#raiz":
        return False
    if comp.tipo and comp.tipo != "*" and comp.tipo.lower() != nodo.tag:
        return False
    if comp.id and nodo.attrs.get("id") != comp.id:
        return False
    if not set(comp.clases) <= nodo.clases:
        return False
    for nombre, valor in comp.attrs:
        if nombre not in nodo.attrs:
            return False
        if valor is not None and nodo.attrs[nombre] != valor:
            return False
    if "root" in comp.pseudoclases and nodo.tag != "html":
        return False
    return True


def _coincide(partes, i, nodo):
    comp, comb = partes[i]
    if not _compuesto_coincide(comp, nodo):
        return False
    if i == 0:
        return True
    if comb == ">":
        return nodo.padre is not None and _coincide(partes, i - 1, nodo.padre)
    if comb == " ":
        p = nodo.padre
        while p is not None:
            if _coincide(partes, i - 1, p):
                return True
            p = p.padre
        return False
    raise NoSoportado(f"combinador «{comb}»")


# --- la cascada -------------------------------------------------------------

Ganador = namedtuple("Ganador", "valor selector especificidad importante orden candidatos")

_TERMINA_EN_PSEUDO = re.compile(r"::?(before|after)\s*$", re.I)
_VACIOS = {"none", "normal", '""', "''"}


def ganador(reglas, nodo, pseudo="before", propiedad="content"):
    """El valor de `propiedad` del `::pseudo` de `nodo`, y quién lo pone.

    Devuelve `None` si ninguna regla lo declara para ese nodo. Los candidatos
    vienen en `Ganador.candidatos`, de mayor a menor peso, para que un mensaje de
    error pueda mostrar a quién le ganó.
    """
    candidatos = []
    for r in reglas:
        if propiedad not in r.declaraciones:
            continue
        m = _TERMINA_EN_PSEUDO.search(r.selector)
        if not m or m.group(1).lower() != pseudo:
            continue
        resto = r.selector[:m.start()].strip()
        partes = partes_de(resto) if resto else partes_de("*")
        if not _coincide(partes, len(partes) - 1, nodo):
            continue
        valor, importante = r.declaraciones[propiedad]
        candidatos.append(((importante, especificidad(partes), r.orden),
                           valor, r.selector, especificidad(partes), importante, r.orden))
    if not candidatos:
        return None
    candidatos.sort(key=lambda c: c[0], reverse=True)
    peso, valor, selector, espec, importante, orden = candidatos[0]
    return Ganador(valor, " ".join(selector.split()), espec, importante, orden,
                   [(c[1], " ".join(c[2].split()), c[3], c[5]) for c in candidatos])


def dibuja_texto(valor):
    """¿Ese valor de `content` pone algo en pantalla? (`none`, `normal` y `""` no)."""
    return valor is not None and valor.strip() not in _VACIOS

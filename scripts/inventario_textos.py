"""El inventario de TODOS los textos que ve un usuario (BACKLOG).

Por qué existe: el registro de los textos tiende a ser demasiado
informal, y hablarle a alguien sin abogado no es hablarle como a un chico.
Quiere verlos **todos juntos** para decidir el tono de una vez, no de a uno
cuando aparecen.

No cambia nada. Es un inventario, no una reescritura: lee `textos.py` y el
resto del repo, y escribe un archivo. Ninguna constante se toca.

Va a `local/`, fuera del repo. Son los textos tal como están, y el archivo se
regenera: versionarlo sería una segunda copia que diverge de la primera.

Cómo se decide dónde se ve cada uno: buscando quién lo nombra en el árbol, no
por el prefijo del nombre. `BOT_` lo usa el bot casi siempre, pero "casi
siempre" es justo lo que produce un inventario que se lee bien y está mal
. Si nadie lo nombra, se dice: un texto que nadie emite es un hallazgo,
y ya hay un test que los busca.

Dos ejes, no uno: si un texto está revisado y si hoy se publica son dos\npreguntas distintas, y en una sola columna la segunda tapaba a la primera.\n\nLA salvedad de la partición, que va escrita en el archivo: `dias.py` y las
páginas comparten constantes, así que un texto puede verse en más de un canal.
**Lo compartido va en su propia sección y no repetido en cada canal**, para que
revisar una copia no deje la otra vieja.

Uso:
.venv/bin/python -m scripts.inventario_textos
"""

import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "local" / "inventario-textos.md"

# Qué canal ve cada archivo. El orden importa: el primero que coincide gana, y
# por eso `sender/edictos.py` va antes que `sender/`.
CANALES = [
    ("telegram/", "bot"),
    ("bot/", "bot"),
    ("web/plantillas/", "web"),
    ("web/", "web"),
    ("sender/edictos.py", "correo y bot"),   # B9: los avisos de edictos van por los dos
    ("sender/", "correo"),
    ("resumen/", "administración"),
    ("dias.py", "compartido"),
    # Los de la raíz que sirven a una pantalla. Caían en "otro",
    # que no le dice nada a quien revisa el tono: los tres arman lo que se ve en
    # la página del edicto o en la ficha del juzgado, que es web.
    ("resultado_edictos.py", "web"),
    ("consulta_edictos.py", "web"),
    ("juzgados.py", "web y bot"),
    ("textos.py", "compartido"),
]
# Lo que NO ve un usuario. Se excluye con su motivo y no con un filtro mudo.
NO_ES_DE_USUARIO = {
    "administración": "el resumen diario va a administración, no a una persona",
}

FUERA = {".venv", ".git", "local", "node_modules", "__pycache__", "tests"}


def textos_de(mod):
    """(nombre mostrable, texto) de TODO lo que ve un usuario, no solo los `str`.

    Con un filtro `isinstance(..., str)` quedarían afuera las FAQ, los asuntos y
    cuerpos de los correos, los títulos de la ayuda y los pies por canal. El
    archivo existe para **leer el tono de todos juntos**, y eso es lo más largo.

    Es la lista escrita a mano otra vez, adentro del instrumento: el
    filtro enumeraba una forma de guardar un texto en vez de preguntar qué es
    un texto. Ahora entra todo lo que sea `str` adentro de una tupla o de un
    diccionario, con su lugar en el nombre (`FAQ[3]`, `ASUNTOS[movimiento]`),
    que es como se lo encuentra en el archivo.
    """
    for nombre in vars(mod):
        # `EMOJIS_PERMITIDOS` no es un texto: es la lista de lo que se
        # puede usar, y su clave es el emoji. Contarla como texto la deja para
        # siempre como huérfana, porque nadie la emite.
        if not nombre.isupper() or nombre.startswith("_") or nombre in ("EMOJIS_PERMITIDOS", "SIMBOLOS_DE_MENU"):
            continue
        valor = getattr(mod, nombre)
        if isinstance(valor, str):
            yield nombre, valor
        elif isinstance(valor, tuple):
            for i, x in enumerate(valor):
                # Una FAQ es (pregunta, respuesta): las dos se revisan.
                partes = x if isinstance(x, tuple) else (x,)
                for j, parte in enumerate(partes):
                    if isinstance(parte, str):
                        suf = "[%d]" % i if len(partes) == 1 else "[%d][%d]" % (i, j)
                        yield nombre + suf, parte
        elif isinstance(valor, dict):
            for k, x in valor.items():
                if isinstance(x, str):
                    yield "%s[%s]" % (nombre, k), x


def _canal(ruta):
    rel = str(ruta.relative_to(RAIZ))
    for prefijo, canal in CANALES:
        if rel.startswith(prefijo) or rel == prefijo:
            return canal
    return "otro"


def _fuentes():
    for p in sorted(RAIZ.rglob("*.py")):
        if not FUERA & set(p.relative_to(RAIZ).parts):
            yield p
    yield from sorted((RAIZ / "web" / "plantillas").rglob("*.html"))


def secciones():
    """(línea donde arranca, título) de cada sección de `textos.py`.

    El detector se enganchaba a cualquier comentario. Tomaba como título "la línea siguiente a un separador si
    empieza con #", y un separador de CIERRE tiene debajo cualquier cosa: el
    resultado eran fragmentos truncados a mitad de frase ("Es el canal de
    entrada de la fase email: sin esto el sistema hace todo menos") y **80 filas
    diciendo lo mismo**, porque una vez enganchado no soltaba hasta el
    siguiente. Una columna que parece informativa y no lo es es peor que una
    vacía.

    La forma de un encabezado en `textos.py`, que es lo que se reconoce ahora:
    el SÁNDWICH EXACTO de separador, una línea de comentario, separador. Un
    comentario largo envuelto en separadores no es un encabezado y no entra,
    aunque empiece igual. Más `# --- Título ---`, que es la otra forma.

    Si una constante no tiene ninguna sección arriba, la columna dice "-": no
    se inventa el título de la sección anterior.
    """
    fuente = (RAIZ / "textos.py").read_text(encoding="utf-8").splitlines()
    sep = re.compile(r"^# -{10,}$")
    marcas = []
    for i, linea in enumerate(fuente, 1):
        m = re.match(r"^# --- (.+?) -*$", linea)
        if m:
            marcas.append((i, m.group(1).strip()))
            continue
        # El sándwich: esta línea es separador, la de abajo un comentario, y la
        # de más abajo otro separador. Sin la tercera condición entra cualquier
        # comentario que siga a un cierre.
        if (sep.match(linea) and i + 1 < len(fuente)
                and fuente[i].startswith("# ")
                and sep.match(fuente[i + 1])):
            # Un encabezado puede traer su motivo en la misma línea ("Asuntos.
            # Ninguno identifica el expediente..."): el título es la primera
            # oración, que es lo que sirve como columna.
            marcas.append((i, fuente[i][2:].strip().split(". ")[0].rstrip(".")))
    return marcas


def comentario_de(fuente_textos, nombre):
    """Las líneas de comentario CONTIGUAS de arriba de la asignación, y de
    ellas solo el ÚLTIMO PÁRRAFO (el bloque tras la última línea `#` vacía).

    La ventana ciega de 400 caracteres fallaba en las dos direcciones: cruzaba
    hacia el comentario de la constante anterior (`EDICTOS_MEDIO_PJ` figuraba
    pendiente por la marca de `EDICTOS_PAGINA_LIMITE_PDF`) y se quedaba corta
    con un comentario largo (`EDICTOS_AVISO_ULTIMA_LEIDA`, que sí lo es, no
    figuraba). El bloque contiguo es el que le pertenece.
    """
    # El nombre entero, no un prefijo: `find("\n" + nombre)` también
    # encuentra `ASUNTO_VERIFICACION_EDICTOS` cuando se busca `ASUNTO_VERIFICACION`, y se leía
    # el comentario del que aparece primero. El carácter que sigue al nombre no puede ser parte
    # de otro identificador.
    m = re.search(r"\n%s(?![A-Za-z0-9_])" % re.escape(nombre), fuente_textos)
    if m is None:
        return ""
    i = m.start()
    previas = fuente_textos[:i].splitlines()
    bloque = []
    for linea in reversed(previas):
        if linea.startswith("#"):
            bloque.append(linea)
        elif linea.strip() == "" and not bloque:
            continue
        else:
            break
    bloque.reverse()
    # Solo el último párrafo (variante (a)): lo que viene después de la
    # última línea `#` vacía. Lo de arriba es el encabezado de sección o una
    # nota general, y una marca ahí no describe a ESTA constante.
    vacias = [i for i, linea in enumerate(bloque) if linea.strip() == "#"]
    if vacias:
        bloque = bloque[vacias[-1] + 1:]
    return "\n".join(bloque)


def donde_aparece(nombre, usos):
    """Los canales que nombran esa constante, sin repetir."""
    canales = sorted({c for c, _ in usos.get(nombre, [])})
    return canales


def revision(nombre, comentario):
    """Aprobado o pendiente de revisión. Es un eje, no el mismo que publicarse.

    DOS FUENTES, y la primera manda porque está declarada en el código:
    `textos.PENDIENTE_REVISION`, que existía y este inventario ignoraba (14.4:
    el mismo hecho en dos lugares, y el instrumento leyendo el equivocado), más
    la marca en el comentario de la constante.
    """
    import textos
    if nombre in getattr(textos, "PENDIENTE_REVISION", ()):
        return "PENDIENTE DE REVISIÓN"
    if "PENDIENTE DE REVISIÓN" in comentario:
        return "PENDIENTE DE REVISIÓN"
    return "aprobado"


def publicacion(nombre):
    """Si hoy se ve o está detrás de un interruptor. NO es lo mismo que si está
    revisado, y meterlos en una columna era la 14.5 adentro del instrumento:
    "apagado" tapaba a los cinco textos de edictos marcados pendientes, porque
    el eje que ganaba era el que iba primero en el `if`. Un texto puede estar
    apagado Y sin revisar, y las dos cosas hay que verlas."""
    if nombre.startswith("FAQ_CON_EDICTOS") or "EDICTOS" in nombre:
        return "apagado (EDICTOS_ACTIVO)"
    return "activo"


def main():
    import textos

    fuente_textos = (RAIZ / "textos.py").read_text(encoding="utf-8")
    todos = dict(textos_de(textos))
    nombres = list(todos)

    # Quién nombra a cada constante, en todo el árbol.
    usos = {}
    for archivo in _fuentes():
        contenido = archivo.read_text(encoding="utf-8")
        canal = _canal(archivo)
        for nombre in nombres:
            base = nombre.split("[")[0]
            if not re.search(r"\b%s\b" % re.escape(base), contenido):
                continue
            if archivo.name == "textos.py":
                # La definición no es un uso, pero componerlo sí.
                # `textos.py` arma varios textos con otros —`CUERPO_MOVIMIENTO`
                # lo compone una función del propio archivo, no lo nombra el
                # sender—, y contarlos como huérfanos sería un hallazgo falso
                # justo en la columna que existe para marcar problemas. Se
                # cuenta como uso solo si aparece más de una vez: la primera es
                # la definición.
                if len(re.findall(r"\b%s\b" % re.escape(base), contenido)) > 1:
                    usos.setdefault(nombre, []).append(
                        ("pieza de otro texto", "textos.py"))
                continue
            usos.setdefault(nombre, []).append((canal, str(archivo.relative_to(RAIZ))))

    # El orden del archivo, que es el del recorrido.
    orden = {n: fuente_textos.find("\n%s" % n.split("[")[0]) for n in nombres}
    # CUÁNDO APARECE: la sección de `textos.py` en la que vive, que sigue el
    # recorrido de la persona. Sale del archivo y no de una lista escrita.
    marcas = secciones()
    lineas_de = {n: fuente_textos[:orden[n]].count("\n") + 1 for n in nombres
                 if orden.get(n, -1) >= 0}
    cuando = {}
    for nombre, linea in lineas_de.items():
        previas = [tit for ln, tit in marcas if ln <= linea]
        cuando[nombre] = previas[-1] if previas else "-"
    por_canal = {}
    huerfanos = []
    for nombre in sorted(nombres, key=lambda n: orden.get(n, 10 ** 9)):
        canales = donde_aparece(nombre, usos)
        if not canales:
            huerfanos.append(nombre)
            continue
        clave = ("compartido" if len(canales) > 1 else canales[0])
        por_canal.setdefault(clave, []).append((nombre, canales))

    lineas = [
        "# Inventario de textos de cara al usuario",
        "",
        "**Generado por `scripts/inventario_textos.py` (B98). NO SE EDITA A MANO:**",
        "se regenera, y una copia editada diverge de `textos.py` sin que nada falle",
        "(14.4). Lo que hay que anotar va en la última columna.",
        "",
        "**Es un inventario, no una reescritura.** Ningún texto se tocó.",
        "",
        "**LA PARTICIÓN NO ES LIMPIA, y hay que saberlo antes de leerlo:** `dias.py`",
        "y las páginas comparten constantes, así que un texto puede verse en más de un",
        "canal. **Lo compartido va en su propia sección** y no repetido en cada canal,",
        "para que revisar una copia no deje la otra vieja.",
        "",
        "Las variables van **sin interpolar**, con sus llaves: es como está escrito.",
        "",
        "**REVISIÓN Y PUBLICACIÓN SON DOS COLUMNAS, no una.** Un texto puede estar",
        "apagado detrás de `EDICTOS_ACTIVO` **y** sin revisar, y las dos cosas hay que",
        "verlas: juntas en una sola columna, \"apagado\" tapaba a los cinco textos de",
        "edictos marcados pendientes (14.5).",
        "",
        "**La sección sale del encabezado de `textos.py` que está ARRIBA de cada",
        "constante**, y dice `-` cuando no hay ninguno. No se hereda el de más arriba:",
        "esa columna decía cualquier cosa hasta el 16/09/2026.",
        "",
    ]
    total = sum(len(v) for v in por_canal.values())
    lineas += ["| | |", "|---|---|",
               "| constantes de cara al usuario | **%d** |" % total,
               "| canales | %s |" % ", ".join(sorted(por_canal)),
               "| sin ningún uso encontrado | %d |" % len(huerfanos), ""]

    for canal in sorted(por_canal, key=lambda c: (c == "compartido", c)):
        motivo = NO_ES_DE_USUARIO.get(canal)
        lineas += ["", "## %s%s" % (canal, " — %s" % motivo if motivo else ""), ""]
        # En dos formas, y no es capricho: un párrafo de ocho líneas metido en
        # una celda con `<br>` no se puede leer, y esto existe justamente para
        # LEER el tono de todos juntos. Los de una línea —rótulos, títulos,
        # botones— entran en la tabla, que es donde se comparan bien entre sí;
        # los párrafos van en bloque, con los mismos campos.
        cortos = [(n, c) for n, c in por_canal[canal]
                  if "\n" not in todos[n] and len(todos[n]) <= 90]
        largos = [(n, c) for n, c in por_canal[canal] if (n, c) not in cortos]

        if cortos:
            lineas += ["", "### De una línea", "",
                       "| constante | sección | dónde se ve | texto | revisión | hoy | a revisar |",
                       "|---|---|---|---|---|---|---|"]
            for nombre, _ in cortos:
                texto = todos[nombre]
                donde = ", ".join(sorted({a for _, a in usos[nombre]}))
                lineas.append("| `%s` | %s | %s | %s | %s | %s | |"
                              % (nombre, cuando.get(nombre, "-"), donde,
                                 texto.replace("|", "\\|"),
                                 revision(nombre.split('[')[0], comentario_de(fuente_textos, nombre.split('[')[0])),
                                 publicacion(nombre.split('[')[0])))
        if largos:
            lineas += ["", "### Párrafos", ""]
            for nombre, _ in largos:
                texto = todos[nombre]
                donde = ", ".join(sorted({a for _, a in usos[nombre]}))
                lineas += [
                    "**`%s`** — %s · %s · **%s** · *%s*" % (
                        nombre, cuando.get(nombre, "-"), donde,
                        revision(nombre.split('[')[0], comentario_de(fuente_textos, nombre.split('[')[0])),
                        publicacion(nombre.split('[')[0])),
                    "",
                    "```",
                    texto,
                    "```",
                    "_A revisar:_",
                    "",
                ]

    if huerfanos:
        lineas += ["", "## Sin ningún uso encontrado", "",
                   "**Un texto que nadie emite es un hallazgo**, no una fila más:",
                   "hay un test que los busca (`test_no_hay_textos_que_nadie_use`),",
                   "así que si aparece alguno acá es que el test lo dejó pasar.", ""]
        lineas += ["- `%s`" % n for n in huerfanos]

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print("escrito: %s" % SALIDA)
    print("  constantes de cara al usuario: %d" % total)
    for canal in sorted(por_canal):
        print("    %-16s %d" % (canal, len(por_canal[canal])))
    print("  sin uso encontrado: %d" % len(huerfanos))
    pend = sorted({n.split("[")[0] for n in nombres
                   if revision(n.split("[")[0],
                               comentario_de(fuente_textos, n.split("[")[0]))
                   != "aprobado"})
    print("  PENDIENTES DE REVISIÓN: %d" % len(pend))
    for n in pend:
        print("    %s" % n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

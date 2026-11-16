"""La lista plana de los textos pendiente de revisión: el literal y dónde se ve.

«Dónde» es la pantalla del banco, no el archivo: la lista existe para mirarlos
en el teléfono y en la web.
"""
import ast, importlib.util, pathlib, re, subprocess, sys
sys.path.insert(0, ".")
# Con una ruta lee ESE archivo. Los tests prueban la agrupación sobre un `textos.py`
# inventado, porque el real no tiene marcas pendientes y la lista vacía no ejerce nada.
RUTA = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path("textos.py")
if len(sys.argv) > 1:
    _spec = importlib.util.spec_from_file_location("textos_probado", RUTA)
    textos = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(textos)
else:
    import textos

fuente = RUTA.read_text().splitlines()
arbol = ast.parse("\n".join(fuente))
asigs = [(n.lineno, [t.id for t in n.targets if isinstance(t, ast.Name)])
         for n in arbol.body if isinstance(n, ast.Assign)
         and any(isinstance(t, ast.Name) for t in n.targets)]

marcas = [i for i, l in enumerate(fuente, 1)
          if l.lstrip().startswith("#") and "PENDIENTE DE REVISIÓN" in l]
bloques = []
for m in marcas:
    i = m
    while i <= len(fuente) and (fuente[i - 1].lstrip().startswith("#")
                                or not fuente[i - 1].strip()):
        i += 1
    cons = [(ln, ns) for ln, ns in asigs if ln >= i]
    if not cons:
        continue
    # La marca gobierna la primera asignación, y además las que siguen sin
    # comentario en el medio solo si son el mismo texto —el nombre de la
    # primera es prefijo del suyo, como `X` y `X_BOTON`—. Agrupar por «no hay
    # comentario en el medio» metía adentro cinco constantes ajenas (medido:
    # BOT_DESCARTADO y las tres de la lista cuelgan de `BOT_ALTA_ULTIMOS`), y
    # una lista que pide revisar textos finales se descarta entera.
    k = 0
    grupo, ln = list(cons[0][1]), cons[0][0]
    primera = grupo[0]
    while k + 1 < len(cons):
        ln2, ns2 = cons[k + 1]
        if any(fuente[j - 1].lstrip().startswith("#") for j in range(ln + 1, ln2)):
            break
        if not all(n.startswith(primera) for n in ns2):
            break
        grupo += ns2; ln = ln2; k += 1
    bloques.append((m, grupo))

# Dónde se busca al emisor. `dias.py` entró: arma los textos que
# comparten la página, el correo y el bot, y sin él sus constantes salían como
# «nadie lo emite», que es otra cosa —un texto muerto— y manda a revisar mal.
ARCHIVOS = ["bot", "web", "telegram", "sender", "worker", "resumen",
            "textos.py", "dias.py", "edictos.py", "juzgados.py", "recursos.py"]

def emisores(nombre):
    r = subprocess.run(["grep", "-rn", rf"\b{nombre}\b"] + ARCHIVOS,
                       capture_output=True, text=True)
    # En `textos.py` la línea de la DEFINICIÓN no cuenta como emisor; las
    # otras sí: `CUERPO_MOVIMIENTO` lo emite una tabla del propio archivo.
    return [l for l in r.stdout.splitlines()
            if not (l.startswith("textos.py:")
                    and re.match(rf"textos\.py:\d+:{nombre}\s*=", l))]

def ruta_web(linea_grep):
    """La ruta de Flask más cercana arriba del uso, para saber qué abrir."""
    try:
        archivo, n, _ = linea_grep.split(":", 2)
    except ValueError:
        return None
    if not archivo.endswith(".py"):
        return archivo
    lineas = pathlib.Path(archivo).read_text().splitlines()
    for i in range(int(n) - 1, 0, -1):
        m = re.search(r'@\w+\.(?:route|get|post)\("([^"]+)"', lineas[i - 1])
        if m:
            return m[1]
    return archivo

def donde(nombre):
    ems = emisores(nombre)
    sitios = []
    for e in ems:
        a = e.split(":", 1)[0]
        if a.startswith("web/plantillas"):
            sitios.append(f"plantilla {pathlib.Path(a).name}")
        elif a == "web/app.py":
            r = ruta_web(e)
            sitios.append(f"web {r}" if r and r.startswith("/") else "web")
        elif a.startswith("bot/") or a.startswith("telegram/"):
            sitios.append("bot de prueba")
        elif a.startswith("sender/"):
            sitios.append("mensaje/correo que manda el sender")
        elif a in ("textos.py", "dias.py"):
            sitios.append(f"lo arma una función de {a}")
        else:
            sitios.append(a)
    # Sin repetir, en orden
    vistos, out = set(), []
    for s in sitios:
        if s not in vistos:
            vistos.add(s); out.append(s)
    return out

print("# Textos PENDIENTE DE REVISIÓN — la lista plana\n")
print("Generada desde `textos.py` con `scripts/textos_pendientes.py`: no se edita")
print("a mano, se regenera. **Dónde** es la pantalla donde se ve, no el archivo.\n")
print("Para verlos en el banco: el bot de prueba, y la web de prueba en el")
print("`BASE_URL` de `local/prueba.env`, que el arranque deriva solo.\n")
# Acá decía que los de edictos no los leía nadie, y era falso.
# Decía «`EDICTOS_ACTIVO` está en False en producción —verificado —, así que los 16 de edictos viven detrás del interruptor y hoy no
# los lee nadie». **Edictos está PRENDIDO en producción **
# (`EDICTOS_ACTIVO_PRODUCCION=2026-09-21` en `/etc/expe/env`), y 
# el camino por IUE mandó dos avisos reales, uno de ellos con su enlace abierto.
# Es la afirmación negativa que envejece: la escribió quien miró el
# interruptor, dejó de valer el día que alguien lo prendió, y nadie vuelve a la
# línea que dice que algo está apagado. **Y acá costaba más que en otros
# lugares: este encabezado decide el orden de la revisión**, así que mandaba a
# dejar para después textos que ya le llegan a una persona.
# Y el número se va con ella: «los 16 de edictos» era de cuando la lista tenía
# 18 constantes y hoy tiene 60, o sea un número escrito a mano sobre un total
# que se mueve. Lo que queda es el hecho, con su fecha.
print("**TODOS PUEDEN LLEGARLE A ALGUIEN.** Edictos está **prendido** en")
print("producción desde el 21/09/2026, así que ya no hay un grupo que viva detrás")
print("del interruptor: los dos cuerpos de correo salen en cada aviso de")
print("movimiento, y los de edictos salen cuando hay una búsqueda o un edicto de")
print("un expediente seguido. La regla dice que lo que ya está publicado se revisa")
print("ANTES, y hoy eso no distingue a ninguno: la lista va en el orden del")
print("archivo.\n")
print("---\n")
n, vistos = 0, set()
for m, grupo in bloques:
    for c in grupo:
        if c in vistos or c.startswith("_"):
            continue
        vistos.add(c)
        v = getattr(textos, c, None)
        if not isinstance(v, str):
            continue
        n += 1
        d = donde(c)
        print(f"## {n}. `{c}`")
        print(f"\n`textos.py:{m}` · **dónde:** {'; '.join(d) if d else 'NADIE LO EMITE'}\n")
        print("```")
        print(v)
        print("```\n")
print(f"<!-- {n} constantes en {len(bloques)} bloques -->")

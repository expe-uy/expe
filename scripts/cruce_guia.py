"""El cruce de la guía de oficinas contra la tabla de sedes: llena solo los campos vacíos; lo que difiere va a un reporte y no se
toca. Las dos fuentes son del Poder Judicial.
Para emparejar: cada ficha se expande a un nombre por turno; la cabeza del título es lo anterior al primer ordinal; los turnos
se leen hasta «Turnos» (con o sin ordinal); se igualan grafías («Sección» y «Sec.», «de la Costa»). La reescritura vive acá
porque cambiarla en `sedes_pj` cambia lo que encuentra el producto.
El correo se asigna por turno solo si es de ese turno y de ningún otro. Sin personas. No escribe en la base: genera planillas.
"""
import json, pathlib, sys, collections, re
RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import psycopg, psycopg.rows, sedes as S
from scripts import sedes_pj as P
from scripts.diccionario_a_xlsx import escribir

DIA = "2026-09-19"
# La ruta sale del repo y no de la mac. Estaba escrita a
# mano con `/home/usuario/expe`, así que en el servidor `completar_sedes` no
# encontraba la guía y las 19 marcas no se podían aplicar, sin que nada
# fallara a la vista. `completar_sedes --guia` la cambia sin tocar esto.
GUIA = RAIZ / "local" / "guia" / f"guia-{DIA}.json"
CAMPOS = ("direccion", "telefono", "mail")

ORDINALES = re.compile(r"(\d+)\s*[ºo°]")
FIN_TURNOS = re.compile(r"\bTurnos?\b", re.I)


def turnos_de(titulo):
    """(nombre, turno) por cada turno de la ficha. Sin ordinales, el título."""
    m = ORDINALES.search(titulo)
    if not m:
        return [(titulo, None)]
    cabeza = re.sub(r"\s+de$", "", titulo[:m.start()].strip().rstrip(",")).strip()
    corte = FIN_TURNOS.search(titulo[m.start():])
    tramo = titulo[m.start():m.start() + corte.end()] if corte else titulo[m.start():]
    return [(f"{cabeza} de {n}º Turno", n)
            for n in dict.fromkeys(re.findall(r"\d+", tramo))]


PLURALES = ((" Juzgados Letrados ", " Juzgado Letrado "),
            ("Juzgados Letrados ", "Juzgado Letrado "),
            ("Juzgados de Paz ", "Juzgado de Paz "),
            ("Tribunales de Apelaciones ", "Tribunal de Apelaciones "),
            ("Juzgados de Familia ", "Juzgado de Familia "),
            ("Juzgados de Conciliación ", "Juzgado de Conciliación "),
            ("Juzgados de Faltas ", "Juzgado de Faltas "))


def singular(nombre):
    for pl, sg in PLURALES:
        if pl in nombre:
            return nombre.replace(pl, sg, 1)
    return nombre


# La misma sede escrita de dos formas. Se aplica a los DOS lados, así que no
# decide a favor de ninguna fuente: solo hace comparable lo que ya era lo mismo.
IGUALES = ((r"Secci[oó]n", "Sec."),
           (r"Ciudad\s+la\s+Costa", "Ciudad de la Costa"),
           (r"Paso\s+los\s+Toros", "Paso de los Toros"))


def equivalente(nombre):
    for viejo, nuevo in IGUALES:
        nombre = re.sub(viejo, nuevo, nombre, flags=re.I)
    return nombre


# Lo que no tiene lugar ni materia conocida. `clave_estructura` devuelve None
# sin lugar, y con razón: «letrado 2 turno» sin lugar son decenas de juzgados.
# Pero «Ejecución y Vigilancia 2º Turno» o «Faltas 1º Turno» sí identifican uno
# solo, y sin esto quedaban 109 sedes sin par. Se usa SOLO en este reporte, que
# lo mira una persona antes de cargar nada; el producto sigue con la regla
# estricta. Medido: con esta clave, ninguna estructura de las 384 sedes se
# repite.
MATERIAS_DEL_REPORTE = (("EJECVIG", r"EJEC\w*\s+Y\s+VIG"),
                        ("FALTAS", r"\bFALTAS\b"),
                        ("CONCILIACION", r"CONCILIAC"),
                        ("ADOLESCENTES", r"ADOLESCENT"),
                        ("CRIMENORG", r"CRIMEN\s+ORGANIZADO"),
                        ("MENORES", r"\bMENORES\b"),
                        ("VBG", r"VBG|VIOLENCIA"))


def estructura(nombre):
    nombre = equivalente(nombre)
    e = S.clave_estructura(nombre)
    if e:
        return e
    tipo, _lugar, numero = P.clasificar(nombre)
    if tipo == "otra":
        return None
    p = P.normalizar(nombre)
    materia = next((m for m, rx in MATERIAS_DEL_REPORTE if re.search(rx, p)), None)
    if not materia:
        return None
    return f"{tipo}|{materia}|{'' if numero is None else numero}"


def aislado(n, texto):
    """El número como turno y no como pedazo de otro: el 2 de `jpenalejec2` y
    no el de `jpenalejec10`."""
    return re.search(rf"(?<!\d){n}(?!\d)", texto) is not None


def correo_del_turno(f, turno):
    """El correo de ese turno o ninguno: con varias oficinas, el que lleva su número y no el de otro. No se reparte por orden."""
    correos = [c.strip() for c in (f.get("correo_electronico") or []) if c.strip()]
    turnos = [t for _n, t in turnos_de(f["titulo"]) if t]
    if len(turnos) <= 1:
        return correos[0] if len(correos) == 1 else None
    if turno is None:
        return None
    otros = [t for t in turnos if t != turno]
    suyos = [c for c in correos
             if aislado(turno, c.split("@")[0])
             and not any(aislado(t, c.split("@")[0]) for t in otros)]
    return suyos[0] if len(suyos) == 1 else None


def de_la_guia(f, turno):
    return {"direccion": (f.get("direccion") or "").strip() or None,
            # El teléfono va entero, con sus internos por turno: es la misma
            # forma que ya tiene la tabla cargada del PDF, y `juzgados.py` la
            # filtra por turno al mostrarla.
            "telefono": (f.get("telefono") or "").strip() or None,
            "mail": correo_del_turno(f, turno)}


def fichas(ruta=None):
    """Las fichas de la guía, tal como se bajaron. `ruta` reemplaza a `GUIA`."""
    return json.loads(pathlib.Path(ruta or GUIA).read_text(encoding="utf-8"))["fichas"]


def indices(fichas):
    """Los dos índices con que se busca una sede: por nombre y por estructura.

    Una sola definición del emparejamiento. La usan el reporte y
    `completar_sedes.py`: dos copias dan dos resultados el día que una cambie,
    y una de ellas escribiría en la tabla.
    """
    por_clave, por_estr = {}, collections.defaultdict(list)
    for f in fichas:
        pares = turnos_de(f["titulo"])
        for nombre, turno in pares + [(singular(n), t) for n, t in pares]:
            por_clave.setdefault(S.clave(equivalente(nombre)), (f, turno))
            e = estructura(nombre)
            if e:
                por_estr[e].append((f, turno))
    # Una estructura que apunta a dos fichas distintas no se usa: es el mismo
    # criterio con que se cargó la tabla desde el PDF.
    unicas = {e: p[0] for e, p in por_estr.items() if len({id(x[0]) for x in p}) == 1}
    return por_clave, unicas


def par_de(sede, por_clave, unicas):
    """(ficha, turno) de esa sede, o None. Primero por nombre, después por
    estructura, que es el orden de `sedes.datos_de`."""
    clave = S.clave(equivalente(sede["nombre"]))
    if clave in por_clave:
        return por_clave[clave]
    e = estructura(sede["nombre"])
    return unicas.get(e) if e else None


def main():
    lista = fichas()
    con = psycopg.connect("postgresql:///expe", row_factory=psycopg.rows.dict_row)
    filas = con.execute("select * from sedes order by nombre").fetchall()

    por_clave, unicas = indices(lista)
    expandidas = sum(len(turnos_de(f["titulo"])) - 1 for f in lista)
    usadas = set()

    completar, difieren, sin_par = [], [], []
    for s in filas:
        par = par_de(s, por_clave, unicas)
        if not par:
            sin_par.append(s)
            continue
        f, turno = par
        usadas.add(id(f))
        clave = S.clave(equivalente(s["nombre"]))
        g = de_la_guia(f, turno)
        como = "nombre" if clave in por_clave else "estructura"
        for campo in CAMPOS:
            nuevo, viejo = g[campo], s[campo]
            if not nuevo or (viejo or "") == nuevo:
                continue
            (completar if not viejo else difieren).append(
                {"sede": s["nombre"], "ficha": f["titulo"], "cruce": como,
                 "campo": campo, "viejo": viejo, "nuevo": nuevo})

    huerfanas = [f for f in lista if id(f) not in usadas]

    # (Título, ancho), que es lo que espera el escritor del repo.
    COLS = [("sede", 46), ("ficha de la guía", 52), ("cómo cruzó", 12),
            ("campo", 12), ("valor de hoy", 40), ("valor de la guía", 40)]
    fila = lambda r: [r["sede"], r["ficha"], r["cruce"], r["campo"],
                      r.get("viejo") or "", r["nuevo"]]

    salidas = {}
    for nombre, datos, cols, hoja in (
            ("completar", [fila(r) for r in completar], COLS, "Completar"),
            ("difieren", [fila(r) for r in difieren], COLS, "Difieren"),
            ("sin-par", [[s["nombre"], s["tipo_juzgado"] or "", s["localidad"] or "",
                          s["direccion"] or "", s["telefono"] or "", s["mail"] or ""]
                         for s in sin_par],
             [("sede de la tabla", 52), ("tipo", 40), ("localidad", 22),
              ("dirección", 40), ("teléfono", 26), ("correo", 30)], "Sin par"),
            ("fichas-sin-sede", [[f["titulo"], f.get("direccion") or "",
                                  f.get("telefono") or "",
                                  "; ".join(f.get("correo_electronico") or [])]
                                 for f in huerfanas],
             [("ficha de la guía", 64), ("dirección", 40), ("teléfono", 26),
              ("correos", 40)], "Fichas sin sede")):
        p = GUIA.parent / f"guia-{nombre}-{DIA}.xlsx"
        escribir(p, datos, cols, nombre_hoja=hoja)
        salidas[nombre] = p

    vacios = collections.Counter(c for s in filas for c in CAMPOS if not s[c])
    print(f"sedes: {len(filas)}   fichas: {len(lista)}   "
          f"turnos expandidos: +{expandidas}")
    print("huecos de hoy en la tabla:", dict(vacios) or "ninguno")
    print(f"COMPLETA       : {len(completar):4} "
          f"({len({r['sede'] for r in completar})} sedes)")
    print(f"DIFIEREN       : {len(difieren):4} "
          f"({len({r['sede'] for r in difieren})} sedes)")
    print(f"SEDES SIN PAR  : {len(sin_par):4}")
    print(f"FICHAS SIN SEDE: {len(huerfanas):4} "
          f"(de {len(lista)}; suprimidas: "
          f"{sum(1 for f in huerfanas if 'uprimid' in f['titulo'])})")
    print("difieren por campo:",
          dict(collections.Counter(r["campo"] for r in difieren)))
    print("sin par por tipo:",
          collections.Counter(s["tipo_juzgado"] or "(sin tipo)"
                              for s in sin_par).most_common())
    for p in salidas.values():
        print("->", p)


if __name__ == "__main__":
    main()

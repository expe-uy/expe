#!/usr/bin/env python3
"""
Las defensorías públicas, extraídas de las dos fuentes de ADEPU.

QUÉ ES: los datos de contacto de la Defensoría y de los consultorios
jurídicos para el pie, verificados. **Esto cubre la Defensoría; los consultorios
de Facultad NO están en ninguna de las dos fuentes**, así que no cierra con
esto y el reporte lo dice.

Las dos fuentes, y cuál manda:

- **La página** `adepu.uy/servicio-de-la-defensoria-publica-en-el-uruguay/`, que
  es la mejor: trae el correo propio de cada defensoría, los cargos con sus
  nombres, y **las tres formas de pedir hora**, una de ellas la Agenda Web del
  Poder Judicial. No tiene fecha.
- **El PDF** `Lista-de-Defensores-actualizada.pdf`, embebido en
  `adepu.uy/oficinas-y-defensorias-2/` por el visor de Google. **Sí tiene fecha**
  en sus metadatos (23/04/2025) y no tiene correos. Sirve para cruzar.

La fuente es adepu, la asociación de defensores, no el poder judicial. El
contenido es del dominio `poderjudicial.gub.uy` —los correos lo son— así que el
dato es oficial aunque quien lo publica no lo sea. **Lo que se cargue lleva fecha
de verificación nuestra**, no la de la fuente: la fecha dice hasta cuándo alguien
verificó (el corolario de la vigencia).

Los nombres de los defensores se extraen, por
son funcionarios públicos en un directorio público y **sí son a
quien consultar**, a diferencia del actuario. Lo que queda por decidir es qué se
MUESTRA, y hasta entonces esto escribe a `local/`, fuera del repo.

No se imprimen nombres en la salida de consola, y no es privacidad: son
trescientos y no le sirven a nadie en una terminal. Van al archivo; la consola
lleva conteos y una muestra de oficinas.

Uso:
    python3 scripts/extraer_defensorias.py -> local/defensorias/
    python3 scripts/extraer_defensorias.py -d /tmp/x
"""

import argparse
import html
import json
import pathlib
import re
import sys
import unicodedata

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from scripts.diccionario_a_xlsx import escribir            # noqa: E402

PAGINA = "https://adepu.uy/servicio-de-la-defensoria-publica-en-el-uruguay/"
PDF = "http://adepu.uy/wp-content/uploads/2025/04/Lista-de-Defensores-actualizada.pdf"

# La lista de lo que pasa, declarada antes de leer. Lo que no cae en
# ninguna de estas formas se cuenta y no entra.
TITULO_OFICINA = re.compile(r"^(Defensor[ií]a|DINADEF|Consultorio)\b", re.I)
ENCABEZADO = re.compile(r"^(DEPARTAMENTO DE |[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ .]{3,}$)")
# Qué encabezado cambia el lugar: solo el que nombra un departamento. `ENCABEZADO` reconoce cualquier línea en mayúsculas, y la página
# tiene 26 de ésas pero **solo 20 nombran un departamento**: las otras seis son
# secciones. Una de ellas, «división recursos humanos», viene DESPUÉS del
# encabezado de Montevideo: si cambiara el lugar, **las diez oficinas de la capital
# quedarían con «División Recursos Humanos» como su lugar**, y eso manda a alguien a un lugar que no existe.
# Por eso el filtro mira el HECHO —que nombre un departamento— y no la FORMA de la línea.
DEPARTAMENTOS = (
    "ARTIGAS", "CANELONES", "CERRO LARGO", "COLONIA", "DURAZNO", "FLORES",
    "FLORIDA", "LAVALLEJA", "MALDONADO", "MONTEVIDEO", "PAYSANDU", "PAYSANDÚ",
    "RIO NEGRO", "RÍO NEGRO", "RIVERA", "ROCHA", "SALTO", "SAN JOSE",
    "SAN JOSÉ", "SORIANO", "TACUAREMBO", "TACUAREMBÓ", "TREINTA Y TRES",
)
# El correo pegado al nombre de la oficina: tres títulos de la
# página traen el correo adentro —uno lo trae dos veces— y así entraban al
# directorio. El nombre termina donde empieza el correo o los dos puntos.
NOMBRE_HASTA = re.compile(r"\s*:?\s*[\w.+-]+@.*$")


def departamento_de(linea):
    """El departamento que nombra ese encabezado, o None si es una sección.

    Una sola función para las dos cosas —si el encabezado cambia el lugar, y
    cuál es ese lugar— porque son el mismo hecho. Y acepta las dos formas
    que trae la página: «DEPARTAMENTO DE X» y «DEPARTAMENTO X»; sin la segunda,
    «Departamento Treinta Y Tres» quedaría como nombre de lugar.
    """
    arriba = linea.upper().strip(" .")
    for prefijo in ("DEPARTAMENTO DE ", "DEPARTAMENTO "):
        if arriba.startswith(prefijo):
            arriba = arriba[len(prefijo):].strip()
            break
    return arriba.title() if arriba in DEPARTAMENTOS else None
TELEFONO = re.compile(r"^Tel\.?:\s*(.+)$", re.I)
CORREO = re.compile(r"([\w.+-]+)@poderjudicial\.gub\.uy")
# La parte local decide si un correo es de oficina, nunca el dominio (la
# quinta vez): `secdorismorales@poderjudicial.gub.uy` es de una persona y
# `defcivilmontevideo@` es de una oficina, con el mismo dominio.
# Los prefijos son los de las dos fuentes, y cada uno nombra una función. Los
# de mediación entraron con la guía del Poder Judicial:
# `centrodemediacion…`, `centromediacion…`, `c_mediacion…`, `contactomediacion`
# e `int_def…` son los 57 que trae la guía, y los 57 nombran una oficina o un
# servicio, ninguno una persona.
CORREO_DE_OFICINA = re.compile(
    r"^(def|dinadef|defensoria|centrodemediacion|centromediacion|c_mediacion"
    r"|contactomediacion|int_def)", re.I)
# Un cargo con su nombre: "Defensor Público de la Cap. Dr/a. APELLIDO, Nombre".
PERSONA = re.compile(
    r"^(?P<cargo>[A-ZÁÉÍÓÚ].*?)\s*"
    r"(?P<trato>Dr/a\.|Dra?\.|Esc\.|Cr\.|Ing\.)?\s*"
    r"(?P<nombre>[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ'\s]{2,},\s*[A-ZÁÉÍÓÚ][^()]*?)"
    r"(?:\s*\((?P<nota>[^)]+)\))?$")
DIRECCION = re.compile(r"^[A-ZÁÉÍÓÚ0-9]")
# Una dirección es una calle, no una persona. `DIRECCION`
# acepta cualquier línea que empiece con mayúscula o número, o sea que es el
# cajón donde cae lo que no matcheó nada: **una línea de persona cuyo cargo
# tiene un punto adentro —«Secretario II Abogado de Def. Públicas Dr/a. …»— se
# publicó como la dirección de una defensoría**. Es la 14.6 otra vez, en el
# campo donde más caro sale: el nombre de una persona impreso como un domicilio.
# Por qué se descarta por la forma de persona y no se acota la de calle: un
# nombre de calle lleva «Dr.» y un número igual que un cargo (es el caso que la
# 14.2 ya tiene catalogado con los juzgados de Las Piedras), así que la lista de
# lo que pasa no puede separarlos. Lo que sí es inequívoco es «APELLIDO, Nombre»
# —mayúsculas, coma, y un nombre— que ninguna calle tiene.
ES_PERSONA = re.compile(r"[A-ZÁÉÍÓÚÑ]{3,},\s*[A-ZÁÉÍÓÚ][a-záéíóúñ]")


def _descifrar_cfemail(hexa):
    """Un correo escondido por Cloudflare: `data-cfemail` en hexadecimal, con el
    primer byte de clave y el resto xor.

    Hace falta porque sin esto no hay ningún correo. La página los sirve
    ofuscados y **el navegador los muestra recién después de correr el JavaScript
    de Cloudflare**: bajada con `curl`, la página trae cero correos, y la primera
    extracción dio 0 de 35 sin que nada fallara. Descifrarlo acá es reproducible
    y no necesita navegador; leerlo del DOM sería depender de que ese script
    corra.
    """
    clave = int(hexa[:2], 16)
    return "".join(chr(int(hexa[i:i + 2], 16) ^ clave)
                   for i in range(2, len(hexa), 2))


def _lineas_de_la_pagina(ruta):
    crudo = ruta.read_text(encoding="utf-8", errors="replace")
    # Primero los correos, que vienen escondidos: se reemplazan por su valor
    # antes de sacar las etiquetas.
    # Los dos envoltorios que usa cloudflare en esta página, `<span>` y `<a>`:
    # con uno solo, el conteo de correos bajaría sin que nada falle.
    crudo = re.sub(r'<(a|span)[^>]*data-cfemail="([0-9a-f]+)"[^>]*>.*?</\1>',
                   lambda m: " " + _descifrar_cfemail(m.group(2)) + " ",
                   crudo, flags=re.S | re.I)
    crudo = re.sub(r'\[email&#160;protected\]|\[email\s*protected\]', " ", crudo, flags=re.I)
    cuerpo = re.search(r'<div class="entry-content(.*?)<footer', crudo, re.S)
    trozo = cuerpo.group(1) if cuerpo else crudo
    trozo = re.sub(r"<(script|style)\b.*?</\1>", " ", trozo, flags=re.S | re.I)
    trozo = re.sub(r"<br\s*/?>|</p>|</h\d>|</div>|</li>", "\n", trozo, flags=re.I)
    trozo = re.sub(r"<[^>]+>", " ", trozo)
    return [re.sub(r"\s+", " ", html.unescape(l)).strip()
            for l in trozo.split("\n") if l.strip()]


def extraer(lineas):
    """Las oficinas, en orden, con su lugar, contacto y personas."""
    oficinas, lugar, actual, sueltas = [], None, None, 0
    for linea in lineas:
        if TITULO_OFICINA.match(linea):
            actual = {"oficina": NOMBRE_HASTA.sub("", linea).strip(" :-"),
                      "lugar": lugar, "direccion": None,
                      "telefono": None, "correos": [], "personas": []}
            oficinas.append(actual)
            continue
        if not actual:
            if ENCABEZADO.match(linea):
                lugar = departamento_de(linea) or lugar
            continue
        if ENCABEZADO.match(linea) and not CORREO.search(linea):
            lugar = departamento_de(linea) or lugar
            continue
        tel = TELEFONO.match(linea)
        if tel:
            actual["telefono"] = actual["telefono"] or tel.group(1).strip(" -")
            continue
        correos = [m.group(0) for m in CORREO.finditer(linea)
                   if CORREO_DE_OFICINA.match(m.group(1))]
        if correos:
            actual["correos"] += [c for c in correos if c not in actual["correos"]]
            continue
        if "@" in linea:
            continue  # Correo de persona: no entra
        quien = PERSONA.match(linea)
        if quien:
            actual["personas"].append({
                "cargo": quien.group("cargo").strip(),
                "nombre": re.sub(r"\s+", " ", quien.group("nombre")).strip(),
                "nota": (quien.group("nota") or "").strip()})
            continue
        if (actual["direccion"] is None and DIRECCION.match(linea)
                and not ES_PERSONA.search(linea)):
            actual["direccion"] = linea
            continue
        sueltas += 1
    return oficinas, sueltas


def _clave(nombre):
    """Para cruzar las dos fuentes: sin tildes, sin abreviaturas ni puntuación."""
    plano = unicodedata.normalize("NFKD", nombre.lower())
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    plano = plano.replace("publica", "").replace("pub.", "").replace("púb.", "")
    return re.sub(r"[^a-z0-9]+", " ", plano).strip()


def del_pdf(ruta):
    """El PDF, solo para cruzar: oficina, dirección y teléfono."""
    if not ruta.exists():
        return []
    from pypdf import PdfReader
    texto = "\n".join(p.extract_text() or "" for p in PdfReader(ruta).pages)
    lineas = [re.sub(r"\s+", " ", l).strip() for l in texto.split("\n") if l.strip()]
    salida, actual = [], None
    for linea in lineas:
        if TITULO_OFICINA.match(linea):
            actual = {"oficina": linea, "direccion": None, "telefono": None}
            salida.append(actual)
        elif actual and actual["direccion"] is None and re.search(r"Tel\.?:?|int", linea, re.I):
            m = re.search(r"\bTel\.?:?\s*(.+)$", linea, re.I)
            actual["telefono"] = m.group(1).strip(" -") if m else None
            actual["direccion"] = (linea[:m.start()] if m else linea).strip()
    return salida


COLUMNAS = [
    ("Oficina", 46), ("Departamento o ciudad", 22), ("Dirección", 40),
    ("Teléfono", 26), ("Correo de la oficina", 38), ("Personas", 8),
    ("Cargos y nombres", 70), ("¿Está en el PDF?", 16),
]


# --- La clave estable y el diff -------------------------------------------------
# que el diff sea legible es el objetivo de la pieza, y lo que lo decide no es
# comparar dos JSON —eso es trivial— sino **con qué clave se comparan**. Por
# nombre no se puede: el cruce entre la página y el PDF dio 22 de 39, porque la
# fuente abrevia distinto («Defensoría Púb. Familia»). Sin clave estable, un
# refresco diría «17 nuevas y 17 que desaparecieron» y nadie lo podría leer.
# La clave: el correo de la oficina, que es único y
# no cambia con la redacción, para las 35 que lo tienen; y compuesta por lugar +
# materia para las 11 que no.

def materia_de(nombre):
    """La materia o la localidad que distingue a una oficina de otra del mismo
    lugar: lo que queda del nombre después de sacar lo que todas comparten."""
    plano = _clave(nombre)
    for relleno in ("defensoria", "de oficio", "de la", "de los", "en lo", "de"):
        plano = re.sub(rf"\b{relleno}\b", " ", plano)
    return re.sub(r"\s+", " ", plano).strip()


def clave_de(oficina):
    """(clave, es_por_correo). La compuesta es la de respaldo."""
    correo = next((c for c in oficina.get("correos") or () if c), None)
    if correo:
        return correo.lower(), True
    lugar = _clave(oficina.get("lugar") or "")
    return f"{lugar}|{materia_de(oficina['oficina'])}", False


def comparar(publicado, nuevo):
    """Qué cambió entre el directorio publicado y el recién extraído.

    El caso que la propia clave crea, resuelto de antemano por: **si una oficina cambia de correo, la clave por correo la leería
    como una que desaparece y una nueva.** Cuando un alta y una baja comparten su
    clave compuesta —el mismo lugar y la misma materia— se presentan como
    «posible cambio de correo» y no como dos movimientos.

    Y el caso que eso deja, que tampoco se resuelve solo: si DOS oficinas del
    mismo lugar y la misma materia cambian de correo a la vez, el apareo es
    ambiguo. Ahí se dicen como ambiguas y las mira una persona, en vez de elegir
    una al azar, que es lo que el resto del proyecto hace cuando la estructura no
    alcanza (la coincidencia por estructura de `cargar_sedes.py`).
    """
    viejas = {clave_de(o)[0]: o for o in publicado}
    nuevas = {clave_de(o)[0]: o for o in nuevo}
    altas = [nuevas[k] for k in nuevas.keys() - viejas.keys()]
    bajas = [viejas[k] for k in viejas.keys() - nuevas.keys()]
    cambios = []
    for k in nuevas.keys() & viejas.keys():
        antes, ahora = viejas[k], nuevas[k]
        distinto = {c: (antes.get(c), ahora.get(c))
                    for c in ("oficina", "lugar", "direccion", "telefono")
                    if (antes.get(c) or "") != (ahora.get(c) or "")}
        if distinto:
            cambios.append((k, distinto))

    # El apareo por la clave compuesta, sobre lo que quedó como alta y baja.
    def compuesta(o):
        return f"{_clave(o.get('lugar') or '')}|{materia_de(o['oficina'])}"

    posibles, ambiguos = [], []
    for c in {compuesta(o) for o in altas} & {compuesta(o) for o in bajas}:
        a = [o for o in altas if compuesta(o) == c]
        b = [o for o in bajas if compuesta(o) == c]
        if len(a) == 1 and len(b) == 1:
            posibles.append((b[0], a[0]))
        else:
            ambiguos.append((c, len(b), len(a)))
    apareadas = {id(o) for par in posibles for o in par}
    return {"altas": [o for o in altas if id(o) not in apareadas],
            "bajas": [o for o in bajas if id(o) not in apareadas],
            "cambios": cambios,
            "posible_cambio_de_correo": posibles,
            "apareo_ambiguo": ambiguos}


def imprimir_diff(d):
    hubo = False
    for nombre, filas in (("altas", d["altas"]), ("bajas", d["bajas"])):
        for o in filas:
            hubo = True
            print(f"  {nombre.upper()[:-1]}: {o['oficina'][:70]}")
    for clave, distinto in d["cambios"]:
        hubo = True
        print(f"  CAMBIO en {clave[:44]}:")
        for campo, (antes, ahora) in distinto.items():
            print(f"      {campo}: {antes!r} -> {ahora!r}")
    for antes, ahora in d["posible_cambio_de_correo"]:
        hubo = True
        print(f"  POSIBLE CAMBIO DE CORREO: {antes['oficina'][:46]}")
        print(f"      {(antes.get('correos') or ['—'])[0]} -> "
              f"{(ahora.get('correos') or ['—'])[0]}")
    for clave, cuantas_bajas, cuantas_altas in d["apareo_ambiguo"]:
        hubo = True
        print(f"  APAREO AMBIGUO en {clave}: {cuantas_bajas} bajas y "
              f"{cuantas_altas} altas con el mismo lugar y materia. "
              "Lo mira una persona: no se elige al azar.")
    if not hubo:
        print("  sin cambios")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-d", "--directorio", default="local/defensorias")
    # Las fuentes bajadas viven en `local/`, no en `/tmp`: `/tmp` se vacía con un reinicio, y `local/` es el
    # lugar del proyecto para lo que vive fuera del repo y no se puede perder. Y
    # el que se perdía sin ruido no era el script —ese se reescribe— sino **el
    # resultado de la extracción**, porque el valor por defecto decía `local/` y
    # la corrida lo había escrito en otro lado.
    ap.add_argument("--pagina", default="local/defensorias/adepu-servicio.html")
    ap.add_argument("--pdf", default="local/defensorias/defensores.pdf")
    ap.add_argument("--comparar", metavar="JSON",
                    help="el directorio publicado: imprime el diff y no escribe")
    args = ap.parse_args()

    oficinas, sueltas = extraer(_lineas_de_la_pagina(pathlib.Path(args.pagina)))
    pdf = {_clave(o["oficina"]): o for o in del_pdf(pathlib.Path(args.pdf))}

    if args.comparar:
        # No escribe nada: comparar es para mirar antes de decidir, igual que el
        # reporte de `cargar_sedes.py` antes de `--aplicar`.
        publicado = json.loads(pathlib.Path(args.comparar).read_text(encoding="utf-8"))
        print(f"diff contra {args.comparar}:")
        imprimir_diff(comparar(publicado.get("oficinas")
                               or publicado.get("recursos") or [], oficinas))
        return 0

    destino = pathlib.Path(args.directorio)
    destino.mkdir(parents=True, exist_ok=True)
    for o in oficinas:
        o["en_pdf"] = _clave(o["oficina"]) in pdf
    (destino / "defensorias.json").write_text(
        json.dumps({"fuente_pagina": PAGINA, "fuente_pdf": PDF,
                    "oficinas": oficinas}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    escribir(destino / "defensorias.xlsx",
             [[o["oficina"], o["lugar"] or "", o["direccion"] or "",
               o["telefono"] or "", "\n".join(o["correos"]), str(len(o["personas"])),
               "\n".join(f"{p['cargo']} — {p['nombre']}"
                         f"{' (' + p['nota'] + ')' if p['nota'] else ''}"
                         for p in o["personas"]),
               "sí" if o["en_pdf"] else "no"] for o in oficinas],
             COLUMNAS, nombre_hoja="Defensorías")

    personas = sum(len(o["personas"]) for o in oficinas)
    print(f"{destino}/: {len(oficinas)} oficinas, {personas} personas")
    print(f"  con dirección y teléfono: "
          f"{sum(1 for o in oficinas if o['direccion'] and o['telefono'])}")
    print(f"  con correo de la oficina: {sum(1 for o in oficinas if o['correos'])}")
    print(f"  cruzan con el PDF del 23/04/2025: "
          f"{sum(1 for o in oficinas if o['en_pdf'])} de {len(pdf)} que trae el PDF")
    print(f"  consultorios jurídicos: "
          f"{sum(1 for o in oficinas if 'onsultorio' in o['oficina'].lower())}"
          "  <- B42 pide también estos, y no están en ninguna de las dos fuentes")
    print(f"  líneas que no entraron en ninguna forma declarada: {sueltas}")
    flojas = [o["oficina"] for o in oficinas if not (o["direccion"] and o["telefono"])]
    if flojas:
        print("  sin dirección o sin teléfono, para mirar a mano:")
        for x in flojas:
            print("   -", x[:70])
    return 0


if __name__ == "__main__":
    sys.exit(main())

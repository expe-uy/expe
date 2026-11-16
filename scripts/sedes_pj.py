"""
Dirección, teléfono y mail de las sedes judiciales, sacados del listado de
autoridades del Poder Judicial (`listaautoridades.pdf`).

No se carga nada desde acá. Esto extrae y marca; la tabla se revisa a mano
antes de usarse.

Tres reglas que no son de estilo:

1. Lista de lo que pasa, nunca de lo que se tapa. El PDF mezcla
   las sedes con nombres de jueces, actuarios y otros cargos. Solo pasan las
   líneas que tienen forma de localidad, título de grupo, dirección, `Tel:`,
   `Sede: mail` o nota administrativa. Todo lo demás se descarta sin mirar qué
   es. Un filtro que tapaba cargos dejó pasar a alguien cuyo título era "Psic.".

2. Lo que no se puede usar no está. Una sede suprimida queda sin dirección ni
   teléfono en la tabla, no con la dirección y una marca: una marca depende de
   que alguien la consulte, un campo vacío no se puede mostrar. Una suprimida
   que igual mostremos manda a alguien a un juzgado que no existe.

3. Un registro de prueba hace fallar la carga. Los sistemas del
   PJ traen sedes de prueba que nada distingue salvo el nombre. No se filtran
   en silencio: si una entra, `tabla` levanta `RegistroDePrueba`.
"""

import re
import sys
import unicodedata

# --------------------------------------------------------------------------
# Formas permitidas

ENCABEZADO = re.compile(r"^(\d{2}/\d{2}/\d{4}|\d+\s*P[aá]gina:|P[aá]gina:\s*\d*)$")
MAIL_SEDE = re.compile(r"^(?P<sede>[^@]{3,120}?):\s*(?P<mail>[\w.\-]+@poderjudicial\.gub\.uy)$", re.I)
MAIL_SOLO = re.compile(r"^[\w.\-]+@poderjudicial\.gub\.uy$", re.I)
TEL = re.compile(r"^Tel:\s*(?P<tel>.*)$", re.I)
NOTA = re.compile(r"^(Asumi[oó]|Conforma una comunidad|Suprimid[ao])", re.I)
TITULO = re.compile(
    r"^(Jdo\.|Jdos\.|Juzgado|Juzgados|Trib\.|Tribunal|Tribunales|Centro de Justicia|"
    r"Defensor[ií]a|Unidad|Centro|Oficina|Of\.|OFGECEN|Suprema Corte|Archivo|"
    r"Instituto|Mesa|Divisi[oó]n|Departamento|Servicio|Sede)\b", re.I)
# El edificio: "Centro de Justicia de X (sito en <dirección>)". Pegado a un
# título no es un grupo nuevo: es la dirección de ese grupo.
EDIFICIO = re.compile(r"^Centro de Justicia\b.*\(sito en (?P<dir>[^)]+)\)", re.I)
SITO = re.compile(r"\(sito en ([^)]+)\)", re.I)
# Solo para NO tomar una línea como título. Nunca decide qué pasa: eso lo
# decide la lista de formas de arriba.
MARCA_PERSONA = re.compile(r"Dr/?a?\.|\bDra?\.|Psic\.|Esc\.|Lic\.|\bCr\.|Ing\.|Arq\.|Proc\.|Mtr[oa]\.|\(Dr", re.I)
INDICE = re.compile(r"\s\d{1,3}$")  # Índice final: "Jdo.Paz 2a.Sec.X 99"
FORMA_CALLE = re.compile(
    r"(\d|s/n|\besq\b|\sy\s|^(Av|Avda|Avenida|Calle|Plaza|Ruta|Camino|Bvar|Bulevar|Rambla|Pje|Pasaje|Gral)\b)", re.I)
JUZGADO = re.compile(r"^(Jdo|Jdos|Juzgado|Trib)", re.I)
# Una calle puede llevar "Dr." en el nombre. La dirección de los juzgados de
# Las Piedras empieza como avenida y sigue con el nombre de un doctor, y la
# marca de persona la descartaba: tres juzgados letrados de una ciudad grande
# sin dirección. En posición de dirección, una línea que EMPIEZA como calle
# pasa aunque traiga una marca de persona; una que empieza con el título, no.
# Y una calle puede empezar con el título ("Dr. X 1234", "Ing. X esq. Y"). Ahí no
# alcanza el prefijo: pasa si trae un número de puerta de tres a cinco cifras,
# "s/n" o "esq.". Un número pegado a "º" o "T" es un turno, no una puerta, y
# un número de dos cifras no alcanza: una persona puede llevarlo.
CALLE_CON_TITULO = re.compile(
    r"^(Dr|Dra|Ing|Arq|Esc|Lic|Cr|Proc|Mtro|Mtra|Psic)\.\s*\S.*?"
    r"(\b\d{3,5}\b(?!\s*[º°ªT])|\bs/n\b|\besq\b)", re.I)
EMPIEZA_COMO_CALLE = re.compile(
    r"^(Av|Avda|Avenida|Calle|Plaza|Ruta|Camino|Bvar|Bulevar|Rambla|Pje|Pasaje|Gral)\b", re.I)

# --------------------------------------------------------------------------
# Registros de prueba

# Nombres concretos ya vistos en fuentes del PJ, normalizados.
EXCLUIDAS = frozenset({"JUZGADO TESTEO TECNOLOGIA"})
# Patrones de lo que parece de prueba. Cada coincidencia nueva se revisa a mano
# antes de agregarla a EXCLUIDAS: una sede real puede coincidir.
PATRON_PRUEBA = re.compile(r"\b(test\w*|prueba|demo|dummy)\b", re.I)


class RegistroDePrueba(ValueError):
    """Entró a la tabla algo que parece un registro de prueba."""


# --------------------------------------------------------------------------
# Normalización y clasificación

DEPARTAMENTOS = ["TREINTA Y TRES", "CERRO LARGO", "RIO NEGRO", "SAN JOSE", "MONTEVIDEO", "CANELONES",
                 "MALDONADO", "ROCHA", "RIVERA", "ARTIGAS", "SALTO", "PAYSANDU", "SORIANO", "COLONIA",
                 "FLORES", "FLORIDA", "DURAZNO", "LAVALLEJA", "TACUAREMBO"]
CIUDADES = ["LAS PIEDRAS", "PANDO", "CIUDAD DE LA COSTA", "ATLANTIDA", "TOLEDO", "BELLA UNION",
            "RIO BRANCO", "ROSARIO", "CARMELO", "SAN CARLOS", "FRAY BENTOS", "YOUNG", "CHUY",
            "MERCEDES", "DOLORES", "PASO DE LOS TOROS", "LIBERTAD",
            # El PDF escribe también sin "de": "Ciudad la Costa", "Paso los Toros".
            # Sin estas formas, esos juzgados del interior quedaban sin tipo.
            "CIUDAD LA COSTA", "PASO LOS TOROS"]
_LUGARES = sorted(DEPARTAMENTOS + CIUDADES, key=len, reverse=True)
MATERIAS = {"CIVIL": r"CIV", "FAMILIA": r"FAM|FLIA", "TRABAJO": r"TRAB|LABORAL",
            "PENAL": r"PEN", "CONTENCIOSO": r"CONT", "ADUANA": r"ADUANA", "CONCURSO": r"CONCURS",
            # Los cuatro de conciliación son de Montevideo y el nombre no lo
            # dice: sin esto no tenían estructura.
            "CONCILIACION": r"CONCILIACION"}
# El turno: "2 T", "2º Tº", "11° TURNO", "5to T", "2do. Turno".
_TURNO = re.compile(r"\b(\d{1,2})\s*(?:ER|RO|DO|TO|MO|VO|NO|O)?\s*(?:T|TO|TURNO)\b")
_SECCION = re.compile(r"\bPAZ\b.*?\b(\d{1,2})\s*A?\s*SECC?\b")


def normalizar(s):
    """Mayúsculas, sin tildes, sin `º°ª` ni puntuación, espacios colapsados."""
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).upper()
    return re.sub(r"\s+", " ", re.sub(r"[º°ª.\-()/,:]", " ", s)).strip()


# Las variantes que cambian de juzgado sin cambiar el lugar ni el número
# «Familia 1» y «Familia Especializado 1» son dos juzgados de
# Montevideo con dos direcciones; «Canelones 1» y «Ejecución y Vigilancia de
# Canelones 1», también. `clasificar` no los separaba, así que las dos quedaban
# con la misma estructura, la tabla no guardaba ninguna y la ficha no encontraba
# ninguna de las dos: 36 sedes. Y el caso peor, que no falla: si una de las dos
# faltara del listado, la otra se encontraba en su lugar. Una sola definición:
# `tipo_juzgado` usa las mismas expresiones.
VARIANTES = (("VBG", r"VBG|VIOLENCIA"),
             ("EJEC", r"EJEC\w*\s+Y\s+VIG"),
             ("FAMESP", r"\b(FAM|FLIA)\w*\s+ESP"))


def variante(nombre):
    """La variante del juzgado (`VARIANTES`), o "" si no tiene ninguna."""
    p = normalizar(nombre or "")
    return next((v for v, rx in VARIANTES if re.search(rx, p)), "")


def clasificar(nombre):
    """(tipo, lugar o materia, número de sección o turno).

    Tribunal solo si el nombre EMPIEZA como tribunal: buscar `TRIB` en
    cualquier lado atrapa "tributario", y así un nombre que no era tribunal
    terminó clasificado como uno.
    """
    p = normalizar(nombre)
    lugar = next((l for l in _LUGARES if re.search(rf"\b{l}\b", p)), None)
    materia = next((m for m, rx in MATERIAS.items() if re.search(rf"\b({rx})", p)), None)
    seccion = _SECCION.search(p)
    if seccion:
        return ("paz de sección", lugar, int(seccion.group(1)))
    turno = _TURNO.search(p)
    numero = int(turno.group(1)) if turno else None
    if re.match(r"(TRIB|TRIBUNAL|TA[CFTP])\b", p):
        return ("tribunal", materia, numero)
    if re.search(r"\bPAZ\b", p):
        # «Cap.» es montevideo. Los 23 de paz departamental de
        # la capital se escriben «Jdo.Paz Dptal. Cap. 3 T» en el listado y
        # «Juzgado Paz Dptal.Cap. 3o To» en el web service: sin lugar no había
        # estructura, el nombre normalizado no coincidía, y la ficha salía sin
        # dirección ni teléfono aunque la tabla los tuviera.
        if lugar is None and re.search(r"\bCAP\b|\bCAPITAL\b", p):
            lugar = "MONTEVIDEO"
        return ("paz departamental", lugar, numero)
    if re.search(r"\b(LDO|LETRADO|JDO|JUZGADO)\b", p):
        return ("letrado", lugar or materia, numero)
    return ("otra", lugar, numero)


# La instancia de una sede: primera instancia, tribunal de
# apelaciones o Suprema Corte. Pide decir dónde está y dónde estaba sin
# suponer un recorrido, y eso necesita distinguir los tres por el nombre.
# Verificado, no deducido, y con esto:
# - la Corte: "Suprema Corte de Justicia", 31 movimientos reales en la base de
# desarrollo, que `clasificar` daba como "otra";
# - el tribunal: la forma del listado de autoridades ("Trib.Apel. Civil 1 T",
# 18 sedes), que es la forma abreviada del web service. Ningún
# movimiento guardado, en desarrollo ni en producción, trae un tribunal: ese
# nombre del web service está visto en el listado y no en un expediente.
# Lo que no se reconoce devuelve None: ante la duda no se afirma una instancia.


def instancia(nombre):
    """"primera", "tribunal", "corte", o None si el nombre no alcanza."""
    p = normalizar(nombre or "")
    if re.match(r"SUPREMA CORTE\b", p):
        return "corte"
    tipo = clasificar(nombre or "")[0]
    if tipo == "tribunal":
        return "tribunal"
    if tipo in ("letrado", "paz departamental", "paz de sección"):
        return "primera"
    return None


# --------------------------------------------------------------------------
# Tipo de juzgado

# Los nombres son exactamente los títulos de los borradores de
# `consulta-3-juzgados.md` (no se publica), y un test los cruza: dos listas de tipos, una en el
# código y otra en el documento, divergen solas. La DESCRIPCIÓN
# de cada tipo no vive acá: queda vacía hasta que vuelva la consulta con el
# abogado, y entonces es cargar texto.
TIPOS_JUZGADO = (
    "Juzgado Letrado de Primera Instancia en lo Civil",
    "Juzgado Letrado de Familia",
    "Juzgado Letrado de Familia Especializado",
    "Juzgado Letrado del Trabajo",
    "Juzgado Letrado de Primera Instancia en lo Penal",
    "Juzgado Letrado de Primera Instancia de Menores",
    "Juzgado Letrado de Primera Instancia de Aduana",
    "Juzgado Letrado de Concurso",
    "Juzgado Letrado de lo Contencioso Administrativo",
    "Juzgado Letrado de Primera Instancia del Interior",
    "Juzgado de Paz Departamental de la Capital",
    "Juzgado de Paz Departamental del Interior",
    "Juzgado de Paz de ciudad, villa o pueblo",
    "Juzgado de Paz rural",
    "Tribunal de Apelaciones",
    "Juzgado de Faltas",
    "Juzgado Letrado Especializado en Violencia de Género, Doméstica y Sexual",
    "Juzgado Letrado de Ejecución y Vigilancia",
    "Juzgado de Conciliación",
)

# Sedes cuyo tipo NO está entre los borradores. Quedan sin tipo, a propósito.
_SIN_BORRADOR = re.compile(r"CRIMEN\s+ORGANIZADO")


def tipo_juzgado(nombre):
    """Uno de `TIPOS_JUZGADO`, o "" si el nombre no alcanza para saberlo.

    Vacío es una respuesta válida y es la que se da ante la duda: preferimos no
    describir un juzgado a describirlo mal.

    - Paz de sección: el nombre no dice si es de ciudad o rural.
    - Crimen organizado: no hay borrador.
    - En el interior, un juzgado letrado es "del interior" aunque el nombre
      traiga materias entre paréntesis; solo el de familia especializado
      cambia de tipo.
    """
    p = normalizar(nombre)
    tipo = clasificar(nombre)[0]
    # El lugar se busca acá y no se toma de `clasificar`: su segundo campo es
    # "lugar O materia", y en Montevideo trae la materia. Tomarlo como lugar
    # convertía un juzgado civil de la capital en uno "del interior".
    lugar = next((l for l in _LUGARES if re.search(rf"\b{l}\b", p)), None)
    if _SIN_BORRADOR.search(p) or tipo == "paz de sección":
        return ""
    # Los especializados van antes que todo: su nombre también trae un lugar
    # del interior o una materia, y sin esto caían en "del interior".
    var = variante(nombre)
    if var == "VBG":
        return "Juzgado Letrado Especializado en Violencia de Género, Doméstica y Sexual"
    if var == "EJEC":
        return "Juzgado Letrado de Ejecución y Vigilancia"
    if re.search(r"\bCONCILIACION\b", p):
        return "Juzgado de Conciliación"
    if tipo == "tribunal":
        return "Tribunal de Apelaciones"
    if tipo == "paz departamental":
        return ("Juzgado de Paz Departamental de la Capital" if re.search(r"\bCAP\b|CAPITAL|MONTEVIDEO", p)
                else "Juzgado de Paz Departamental del Interior")
    if re.search(r"\bFALTAS\b", p):
        return "Juzgado de Faltas"
    familia_esp = var == "FAMESP"
    if tipo == "letrado" and lugar and lugar != "MONTEVIDEO":
        return "Juzgado Letrado de Familia Especializado" if familia_esp else "Juzgado Letrado de Primera Instancia del Interior"
    if familia_esp:
        return "Juzgado Letrado de Familia Especializado"
    for patron, nombre_tipo in (
            (r"\b(FAMILIA|FLIA)\b", "Juzgado Letrado de Familia"),
            (r"TRABAJO|LABORAL", "Juzgado Letrado del Trabajo"),
            (r"\bPENAL\b", "Juzgado Letrado de Primera Instancia en lo Penal"),
            (r"MENORES|ADOLESC", "Juzgado Letrado de Primera Instancia de Menores"),
            (r"ADUANA", "Juzgado Letrado de Primera Instancia de Aduana"),
            (r"CONCURS", "Juzgado Letrado de Concurso"),
            (r"CONTENCIOSO|CONT\s+ADM", "Juzgado Letrado de lo Contencioso Administrativo"),
            (r"\bCIVIL\b", "Juzgado Letrado de Primera Instancia en lo Civil")):
        if re.search(patron, p):
            return nombre_tipo
    return ""


def es_de_prueba(nombre):
    return normalizar(nombre) in EXCLUIDAS or bool(PATRON_PRUEBA.search(nombre))


def verificar_sin_prueba(filas):
    """Falla si alguna fila parece de prueba. No filtra: falla."""
    malas = sorted({f["sede"] for f in filas if es_de_prueba(f["sede"]) or es_de_prueba(f["grupo"])})
    if malas:
        raise RegistroDePrueba(f"registros que parecen de prueba: {malas}")


# --------------------------------------------------------------------------
# Extracción

def _es_titulo(l):
    return bool(TITULO.match(l)) and "@" not in l and not MARCA_PERSONA.search(l) and not INDICE.search(l) and len(l) <= 90


def _es_localidad(l):
    return (len(l) <= 40 and not re.search(r"\d|@|:", l) and not TITULO.match(l)
            and re.match(r"^[A-ZÁÉÍÓÚÑ][\wáéíóúñü.\- ]+(\s*\([^)]*\))?$", l) is not None)


def _abre_grupo(l, sig):
    return (_es_titulo(l) and not MAIL_SEDE.match(l)
            and bool(TEL.match(sig) or NOTA.match(sig) or MAIL_SEDE.match(sig) or FORMA_CALLE.search(sig)
                     or EDIFICIO.match(sig) or not _es_titulo(sig)))


def extraer(lineas):
    """Grupos de sedes a partir de (página, línea). Solo lo permitido pasa."""
    limpias = [(n, re.sub(r"[ \t]+", " ", l).strip()) for n, l in lineas]
    limpias = [(n, l) for n, l in limpias if l and not ENCABEZADO.match(l)]
    grupos, actual = [], None
    for i, (n, l) in enumerate(limpias):
        if TITULO.match(l) and INDICE.search(l) and not MAIL_SEDE.match(l):
            actual = None  # Índice final del PDF
            continue
        edificio = EDIFICIO.match(l)
        if edificio and actual is not None and actual["_solo_titulo"]:
            actual["direccion"] = edificio.group("dir").strip()
            actual["origen_direccion"] = "edificio"
            continue
        sig = limpias[i + 1][1] if i + 1 < len(limpias) else ""
        if _abre_grupo(l, sig):
            anterior = limpias[i - 1][1] if i > 0 else ""
            sito = SITO.search(l)
            actual = {"titulo": l, "localidad": anterior if _es_localidad(anterior) else "",
                      "direccion": sito.group(1).strip() if sito else "",
                      "origen_direccion": "título" if sito else "",
                      "telefonos": [], "mails": [], "notas": [], "pagina": n,
                      "dir_no_reconocida": False, "_solo_titulo": True, "_vio_tel_o_mail": False}
            grupos.append(actual)
            continue
        if actual is None:
            continue
        m = MAIL_SEDE.match(l)
        if m:
            actual["mails"].append((m.group("sede").strip(), m.group("mail").lower()))
            actual["_solo_titulo"] = False; actual["_vio_tel_o_mail"] = True
            continue
        if MAIL_SOLO.match(l):
            continue
        t = TEL.match(l)
        if t:
            if t.group("tel").strip():
                actual["telefonos"].append(t.group("tel").strip())
            actual["_solo_titulo"] = False; actual["_vio_tel_o_mail"] = True
            continue
        if NOTA.match(l):
            actual["notas"].append(l); actual["_solo_titulo"] = False
            continue
        if not actual["_vio_tel_o_mail"] and not actual["direccion"]:
            # La posición de dirección: entre el título y el primer Tel o mail.
            # Solo pasa si tiene forma de calle; si no, no se copia la línea.
            if (FORMA_CALLE.search(l) and len(l) <= 80 and "@" not in l
                    and (not MARCA_PERSONA.search(l) or EMPIEZA_COMO_CALLE.match(l)
                         or CALLE_CON_TITULO.match(l))):
                actual["direccion"] = l; actual["origen_direccion"] = "línea de dirección"
                actual["_solo_titulo"] = False
            else:
                actual["dir_no_reconocida"] = True
            continue
        # Cualquier otra línea, personas incluidas, se descarta
    for g in grupos:
        g.pop("_solo_titulo"); g.pop("_vio_tel_o_mail")
    return grupos


_FAX = re.compile(r"\(?\bfax\b\)?[\s:]*[\d\s]*", re.I)


def limpiar_telefonos(lineas):
    """Los teléfonos de un grupo, sin lo que no sirve para llamar.

    Se le muestra a la persona, así que se saca: el fax, los separadores que
    quedan vacíos ("-") y los números repetidos. Lo que queda raro después (un
    teléfono con el turno escrito adentro, por ejemplo) no se inventa limpio:
    se cuenta en el reporte.
    """
    salida = []
    for linea in lineas:
        for parte in linea.split("|"):
            parte = _FAX.sub("", parte).strip(" -/|")
            if parte and re.search(r"\d", parte) and parte not in salida:
                salida.append(parte)
    return " | ".join(salida)


def limpiar_direccion(direccion):
    """Sin el guion o el punto final, y con el nombre del edificio al final.

    "(Palacio X) Calle 123.-" queda "Calle 123 (Palacio X)": la calle es lo
    que la persona necesita primero.
    """
    d = (direccion or "").strip()
    edificio = ""
    m = re.match(r"^\(([^)]+)\)\s*(.+)$", d)
    if m:
        edificio, d = m.group(1).strip(), m.group(2)
    d = re.sub(r"[\s.\-]+$", "", d)
    return f"{d} ({edificio})" if edificio and d else d


def _departamento(s):
    p = normalizar(s)
    return next((d for d in DEPARTAMENTOS if re.search(rf"\b{d}\b", p)), None)


def filas_de(grupos):
    """Una fila por sede de juzgado o tribunal, con estado y usabilidad."""
    filas = []
    for g in grupos:
        for sede, mail in (g["mails"] or [(g["titulo"], "")]):
            if not JUZGADO.match(sede):
                continue
            filas.append({"sede": sede, "mail": mail, "grupo": g["titulo"], "localidad": g["localidad"],
                          "direccion": limpiar_direccion(g["direccion"]), "origen_direccion": g["origen_direccion"],
                          "telefono": limpiar_telefonos(g["telefonos"]), "notas": " | ".join(g["notas"]),
                          "pagina": g["pagina"], "dir_no_reconocida": g["dir_no_reconocida"]})
    por_mail = {}
    for f in filas:
        if f["mail"]:
            por_mail.setdefault(f["mail"], set()).add(f["sede"])
    for f in filas:
        motivos = []
        if re.search(r"suprimid", f["notas"], re.I): motivos.append("suprimida")
        if re.search(r"asumi", f["notas"], re.I): motivos.append("nota «Asumió»")
        if re.search(r"conforma una comunidad", f["notas"], re.I) and "suprimida" not in motivos:
            motivos.append("comunidad geográfica")
        ds, dg = _departamento(f["sede"]), _departamento(f["grupo"])
        if ds and dg and ds != dg: motivos.append("sede de otro departamento en el grupo")
        f["estado"] = "suprimida" if "suprimida" in motivos else ("revisar" if motivos else "vigente")
        if f["estado"] == "suprimida":
            f["direccion"] = ""; f["telefono"] = ""; f["origen_direccion"] = ""
        f["usable_direccion"] = "sí" if f["estado"] == "vigente" and f["direccion"] else "no"
        f["mail_dudoso"] = "sí" if f["mail"] and len(por_mail[f["mail"]]) > 1 else ""
        f["motivos"] = " | ".join(motivos)
        f["tipo_juzgado"] = tipo_juzgado(f["sede"])
    return filas


def tabla(lineas):
    """Extrae, arma las filas y falla si entró un registro de prueba."""
    filas = filas_de(extraer(lineas))
    verificar_sin_prueba(filas)
    return filas


def lineas_de_pdf(ruta):
    import pypdf  # Solo para leer el PDF real
    return [(n, l) for n, pagina in enumerate(pypdf.PdfReader(ruta).pages, 1)
            for l in (pagina.extract_text() or "").splitlines()]


if __name__ == "__main__":
    import csv
    if len(sys.argv) != 3:
        sys.exit("uso: sedes_pj.py <listaautoridades.pdf> <salida.csv fuera del repo>")
    filas = tabla(lineas_de_pdf(sys.argv[1]))
    campos = ["sede", "tipo_juzgado", "mail", "mail_dudoso", "estado", "usable_direccion", "motivos", "grupo", "localidad",
              "direccion", "origen_direccion", "telefono", "notas", "pagina"]
    with open(sys.argv[2], "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=campos, extrasaction="ignore"); w.writeheader(); w.writerows(filas)
    usables = sum(1 for f in filas if f["usable_direccion"] == "sí")
    print(f"{len(filas)} filas · dirección usable {usables} · escrito en {sys.argv[2]}")

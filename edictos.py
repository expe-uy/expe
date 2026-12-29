"""El seguimiento de edictos: busca en la publicación diaria el nombre que la persona declaró para sí misma (R8).
No construye un índice de nombres ni anota qué coincidió. En disco queda solo la publicación (`archivo_edictos.py`), igual para
todos.
Coinciden todos los apellidos y al menos el primer nombre, como palabras enteras, sin tildes, dentro de una entrada, en la
carátula o a menos de `politicas.PALABRAS_ENTRE_PARTES_EDICTOS` palabras. Exigir todas las palabras perdería a la mayoría; el
resultado dice que el nombre coincide, nunca que el edicto sea de la persona.
"""

import hashlib
import io
import logging
import os
import re
import sys
import threading
from dataclasses import replace, dataclass, field
from datetime import timedelta

# Arriba: si falta la biblioteca el proceso muere al arrancar, en vez
# de leer cada publicación sin encontrar nada, que del lado de la persona se ve
# igual que una búsqueda sin edictos.
import pypdfium2
import politicas
from partes_edictos import grupos_del_cuerpo, partes, puede_ser_una_persona
from bot import comandos
from worker import reglas

# Cada entrada de la publicación termina en "Edicto Nro. N - Aviso Nro. M".
_CIERRE = re.compile(r"Edicto\s+Nro\.\s*(\d+)\s*-\s*Aviso\s+Nro\.\s*(\d+)")
_ULTIMA = re.compile(r"[ÚU]ltima\s+Publicaci[óo]n", re.I)
_PALABRA = re.compile(r"[A-Z]+")
# La primera publicación, igual que la última, se marca por entrada. El plazo de
# un edicto suele contarse desde la ÚLTIMA; la primera dice desde cuándo se publica.
_PRIMERA = re.compile(r"Primera\s+Publicaci[óo]n", re.I)

# El tipo de edicto es una imagen (un título naranja) que el texto extraído no trae. Se reconoce por la huella de sus píxeles y
# se marca en el texto; sin OCR. Una huella nueva no se adivina: ese grupo sale sin tipo y se cuenta (`titulos_desconocidos`).
ANCHO_TITULO, ALTO_TITULO = 1322, 128
TIPOS_DE_EDICTO = {
    "e09e123866": "APERTURA DE SUCESIONES - PROCESOS SUCESORIOS",
    "a8b9d39f36": "DIVORCIOS",
    "0401133959": "DISOLUCIÓN Y LIQUIDACIÓN DE SOCIEDADES CONYUGALES",
    "60bb7f8424": "EMPLAZAMIENTOS",
    "155153f4e1": "PRESCRIPCIONES",
    "d9376a6764": "REMATES",
    "72bc8fcfef": "INCAPACIDADES",
    "1f59b85b08": "RECTIFICACIONES DE PARTIDAS",
    "1babe7fcfe": "NIÑEZ Y ADOLESCENCIA",
    "6491533643": "PROCESOS CONCURSALES",
    "0a06da185a": "EXPROPIACIONES",
    "57578269b5": "VARIOS",
}
# Tiene el mismo tamaño y no es un título: una imagen gris que se repite.
NO_SON_TITULO = frozenset({"8fc96bfee7"})
_MARCA_TIPO = "\n§TIPO:{}§\n"
_RE_MARCA_TIPO = re.compile(r"\n?§TIPO:([0-9a-f]{10})§\n?")


@dataclass(frozen=True)
class Entrada:
    texto: str
    edicto: int
    aviso: int
    ultima: bool
    # Las palabras normalizadas de la entrada, calculadas una vez y guardadas en el precomputado. Calcularlas por cada nombre
    # buscado cuesta tiempo por nombre y por publicación.
    # No es un índice (R8): no hay nada que vaya de una palabra o un nombre a una entrada, ni nada que vincule usuarios con
    # nombres. Se guarda el documento entrada por entrada, en el orden de la publicación, y para saber si alguien aparece hay
    # que recorrerlo entero. El texto crudo ya está en disco, así que guardarlo así no cambia qué se puede saber: cambia
    # cuánto cuesta cada paso del recorrido.
    formas: frozenset = field(default=None, compare=False, repr=False)
    # Las páginas de la publicación donde está la entrada, desde y hasta, contadas
    # desde 0. Las pone `entradas_de_pdf`; None si no se pudo ubicar, y entonces
    # quien la lea lee la publicación entera.
    pagina_desde: int = field(default=None, compare=False)
    pagina_hasta: int = field(default=None, compare=False)
    # Las palabras de la carátula, o vacío si no se pudo ubicar. Es la
    # zona fuerte de la búsqueda: un nombre entero ahí es una parte del juicio.
    formas_caratula: frozenset = field(default=None, compare=False, repr=False)
    # EL TIPO, tal como lo escribe el título de su grupo, o None si no se supo
    # y si es primera publicación.
    tipo: str = field(default=None, compare=False)
    primera: bool = field(default=False, compare=False)
    # Las palabras del tramo donde el juzgado nombra a la persona del caso, o
    # vacío si ese tipo no tiene tramo o si no se pudo ubicar. Sale del
    # `tipo`, así que se calcula después de él.
    formas_tramo: frozenset = field(default=None, compare=False, repr=False)
    # El texto sobre el que se busca: el de la entrada sin la firma. Quien firma el edicto es una funcionaria
    # del juzgado y aparece al pie de todos los suyos: decirle «apareciste en 50
    # edictos» es falso y es justo lo que R8 no quiere construir. Cuando no hay
    # un corte confiable de la firma se busca sobre el texto entero.
    buscable: str = field(default=None, compare=False, repr=False)
    # En qué línea del precomputado está la entrada, para releerla sin volver a extraer el PDF. La ponen los dos buscadores; no
    # cuenta para la igualdad (`compare=False`).
    linea: int = field(default=None, compare=False)
    # Si la coincidencia es una persona o solo palabras cercanas. Lo pone
    # `buscar_varios` al encontrarla, igual que `linea`, y viaja con la entrada
    # por la misma razón: los buscadores devuelven entradas, y un segundo valor
    # de retorno obligaría a cambiar cada llamador. **El valor por defecto es
    # True y solo significa «no pasó por una búsqueda por nombre»**: una entrada
    # que nadie buscó no es una coincidencia débil de nada.
    fuerte: bool = field(default=True, compare=False)

    def __post_init__(self):
        if self.buscable is None:
            object.__setattr__(self, "buscable", cuerpo_sin_firma(self) or self.texto)
        if self.formas is None:
            object.__setattr__(self, "formas", frozenset(_formas(self.buscable)))
        if self.formas_caratula is None:
            object.__setattr__(self, "formas_caratula",
                               frozenset(_formas(caratula(self.buscable) or "")))
        if self.formas_tramo is None:
            object.__setattr__(self, "formas_tramo",
                               frozenset(_formas(tramo(self) or "")))


def _titulos(pagina):
    """{nombre del recurso: huella} de las imágenes con forma de título de la
    página. Las demás no se decodifican."""
    recursos = (pagina.get("/Resources") or {}).get("/XObject") or {}
    salida = {}
    for nombre, ref in recursos.items():
        imagen = ref.get_object()
        if imagen.get("/Width") == ANCHO_TITULO and imagen.get("/Height") == ALTO_TITULO:
            huella = hashlib.sha256(imagen.get_data()).hexdigest()[:10]
            if huella not in NO_SON_TITULO:
                salida[nombre] = huella
    return salida


def _texto_de_pagina(pagina):
    """El texto de la página, con una marca donde dibuja cada título. Sin títulos
    es la extracción de siempre."""
    titulos = _titulos(pagina)
    if not titulos:
        return pagina.extract_text() or ""
    trozos = []

    def antes(operador, argumentos, *_):
        if operador == b"Do" and argumentos and argumentos[0] in titulos:
            trozos.append(_MARCA_TIPO.format(titulos[argumentos[0]]))

    pagina.extract_text(visitor_operand_before=antes,
                        visitor_text=lambda texto, *_: trozos.append(texto))
    return "".join(trozos)


def _tipo_vigente(lector, pagina):
    """La marca del último título dibujado antes de esa página, o "". Así una
    lectura de pocas páginas sabe de qué grupo es la primera entrada. Solo
    se extrae el texto de la página que tiene el título."""
    for numero in range(pagina - 1, -1, -1):
        if _titulos(lector.pages[numero]):
            marcas = _RE_MARCA_TIPO.findall(_texto_de_pagina(lector.pages[numero]))
            if marcas:
                return _MARCA_TIPO.format(marcas[-1])
    return ""


# Pdfium no es seguro entre hilos: dos extracciones a la vez en el mismo proceso (la
# lectura en segundo plano de un aviso y un pedido con lectura en vivo) pueden matar
# al worker de la web con SIGSEGV dentro de `libpdfium.so`, y un worker que muere
# pierde las lecturas que tenía en memoria. Un solo hilo por proceso entra a PDFium;
# el costo es nulo porque la lectura es una a la vez de todos modos.
_PDFIUM = threading.Lock()


def _texto_con_pdfium(datos, rango):
    with _PDFIUM:
        return _texto_con_pdfium_sin_cerrojo(datos, rango)


def _texto_con_pdfium_sin_cerrojo(datos, rango):
    """{número de página: texto} con PDFium, varias veces más rápido que pypdf y con las mismas entradas. Las páginas con títulos,
    y las que PDFium no puede, se extraen con pypdf.
    """
    salida = {}
    try:
        documento = pypdfium2.PdfDocument(io.BytesIO(datos))
    except Exception:
        # Lo que PDFium no puede abrir lo intenta pypdf.
        return salida
    try:
        for i in rango:
            try:
                salida[i] = documento[i].get_textpage().get_text_range() or ""
            except Exception:
                pass
    finally:
        documento.close()
    return salida


def paginas_de_pdf(datos, solo=None):
    """(número de página, texto) de cada página, en memoria.
    En Linux corre en un hijo con techo de memoria (`pdf_hijo.py`): una bomba de descompresión da `PdfDemasiadoGrande` en vez de
    que el OOM mate al worker. En macOS no hay límite. `EXPE_PDF_SIN_HIJO=1` la deja en el proceso (tests).
    """
    if _extraer_en_hijo():
        return _paginas_en_hijo(datos, solo)
    return _paginas_de_pdf(datos, solo)


def _extraer_en_hijo():
    return sys.platform.startswith("linux") and not os.environ.get("EXPE_PDF_SIN_HIJO")


def _paginas_en_hijo(datos, solo):
    import json
    import subprocess
    import pdf_acotado
    try:
        r = subprocess.run(
            [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdf_hijo.py"),
             str(politicas.MAX_MEMORIA_EXTRACCION_PDF)],
            input=json.dumps({"solo": list(solo) if solo is not None else None}).encode("ascii") + b"\n" + datos,
            capture_output=True,
            timeout=politicas.SEGUNDOS_MAX_EXTRACCION_PDF)
    except subprocess.TimeoutExpired:
        raise pdf_acotado.PdfDemasiadoGrande("la extracción pasó el tiempo")
    if r.returncode in (3, -9, -11):
        # 3: MemoryError dentro del hijo (el límite funcionó); -9: SIGKILL (el sistema lo mató); -11: SIGSEGV.
        raise pdf_acotado.PdfDemasiadoGrande(f"el hijo salió con {r.returncode}")
    if r.returncode != 0:
        raise pdf_acotado.PdfDemasiadoGrande(f"el hijo salió con {r.returncode}")
    # JSON y no pickle: lo que sale del hijo vino de leer un PDF ajeno, y deserializarlo con pickle ejecutaría código de quien
    # logre explotar el lector.
    estado, valor = json.loads(r.stdout)
    if estado == "error":
        # Solo la CLASE del error que levantó el hijo (R8): nunca su mensaje.
        raise pdf_acotado.PdfDemasiadoGrande(f"la extracción falló: {valor}")
    return [(int(i), str(t)) for i, t in valor]


def _paginas_de_pdf(datos, solo=None):
    """La extracción en sí, en este proceso (la llama `paginas_de_pdf`, o el hijo `pdf_hijo.py`).

    `solo` es (desde, hasta), contadas desde 0 e inclusive, para leer solo esas
    páginas: extraer el texto es lo que cuesta, y la página del resultado necesita una o dos. Los
    títulos de grupo van marcados en el texto (el tipo de edicto), y con `solo`
    la primera página lleva la marca del título que venía de antes."""
    from pypdf import PdfReader
    lector = PdfReader(io.BytesIO(datos))
    total = len(lector.pages)
    # Techo de páginas: más del tope no es una publicación nuestra, y con `solo=None` se
    # extraería entera. Se trata como no leída.
    if total > politicas.MAX_PAGINAS_PDF_EDICTO:
        import pdf_acotado
        raise pdf_acotado.PdfDemasiadoGrande("la publicación pasa el tope de páginas")
    rango = range(total) if solo is None else range(max(0, solo[0]), min(total, solo[1] + 1))
    rapido = _texto_con_pdfium(datos, rango)
    salida = [(i, _texto_de_pagina(lector.pages[i])
               if (i not in rapido or _titulos(lector.pages[i])) else rapido[i])
              for i in rango]
    if salida and rango.start > 0:
        salida[0] = (salida[0][0], _tipo_vigente(lector, rango.start) + salida[0][1])
    return salida


log = logging.getLogger("edictos")


def titulos_desconocidos(datos):
    """Cuántas imágenes con forma de título de la publicación no son de ningún
    tipo conocido. La bajada lo cuenta: con una, ese grupo sale sin tipo.

    **None si el PDF no se pudo leer**, y NO 0. Devolver 0 diría «todos los títulos son conocidos» cuando no se miró ninguno: la misma respuesta que el caso normal.
    Quien llama cuenta la lectura fallida.
    """
    from pypdf import PdfReader
    try:
        lector = PdfReader(io.BytesIO(datos))
        vistas = {h for pagina in lector.pages for h in _titulos(pagina).values()}
    except Exception as e:
        log.warning("edictos: no se pudieron leer los títulos de la publicación: %s", type(e).__name__)
        return None
    return len(vistas - set(TIPOS_DE_EDICTO))


def texto_de_pdf(datos, solo=None):
    """El texto de una publicación (o de esas páginas), en memoria. No se guarda."""
    return "\n".join(t for _, t in paginas_de_pdf(datos, solo))


def con_paginas(lista, paginas):
    """Las entradas con su página de inicio y de fin, según dónde están su cierre y el anterior. Si un cierre no se encuentra,
    quedan sin página y se lee la publicación entera.
    """
    cierre_en = {}
    for numero, texto in paginas:
        for m in _CIERRE.finditer(texto):
            cierre_en.setdefault((int(m.group(1)), int(m.group(2))), numero)
    primera = paginas[0][0] if paginas else 0
    salida, anterior = [], primera
    for e in lista:
        hasta = cierre_en.get((e.edicto, e.aviso))
        desde = anterior
        salida.append(replace(e, pagina_desde=desde if hasta is not None else None,
                              pagina_hasta=hasta))
        anterior = hasta if hasta is not None else anterior
    return salida


def rango_de_paginas(lista):
    """(primera página, última página) que cubren esas entradas, o None si alguna
    no se pudo ubicar: entonces hay que leer la publicación entera."""
    if not lista or any(e.pagina_desde is None or e.pagina_hasta is None for e in lista):
        return None
    return (min(e.pagina_desde for e in lista), max(e.pagina_hasta for e in lista))


def entradas_de_pdf(datos):
    """Las entradas de una publicación, cada una con sus páginas."""
    return entradas_de_paginas(paginas_de_pdf(datos))


def entradas_de_paginas(paginas):
    """Las entradas de una publicación ya leída, cada una con sus páginas."""
    return con_paginas(entradas("\n".join(t for _, t in paginas)), paginas)


# El texto guardado al lado del PDF.
# Una página por bloque, separadas por un salto de página (`\f`), que no aparece
# en el texto del Poder Judicial. Se guarda CON las marcas de tipo, que es lo que
# hace que el tipo se siga sabiendo sin volver a abrir el PDF.
SEPARADOR_PAGINA = "\f"


def texto_guardable(paginas):
    """Lo que se guarda: las páginas en orden, separadas por `\f`."""
    return SEPARADOR_PAGINA.join(t for _, t in paginas)


def paginas_de_texto(texto, solo=None):
    """(número de página, texto) de un texto guardado, con la misma forma que
    `paginas_de_pdf`: así lo que lee una publicación no sabe de dónde salió.

    Con `solo` devuelve solo esas páginas, y la primera lleva la marca del tipo
    que venía de antes, igual que con el PDF.
    """
    todas = (texto or "").split(SEPARADOR_PAGINA)
    rango = range(len(todas)) if solo is None else range(
        max(0, solo[0]), min(len(todas), solo[1] + 1))
    salida = [(i, todas[i]) for i in rango]
    if salida and rango.start > 0:
        marcas = _RE_MARCA_TIPO.findall(SEPARADOR_PAGINA.join(todas[:rango.start]))
        if marcas:
            salida[0] = (salida[0][0], _MARCA_TIPO.format(marcas[-1]) + salida[0][1])
    return salida


# Lo que el PDF pone entre entradas (pie de página y preámbulo) se saca para que no se pegue a la siguiente. El encabezado de un
# grupo se queda, porque dice qué clase de edictos siguen.
_PIE = re.compile(r"^\s*N°\s*\d+\s*\|\s*\d{1,2} de [A-Za-zÁÉÍÓÚáéíóú]+ de \d{4}\s*$"
                  r"|^\s*\d+\s*página\s*de\s*\d*\s*$", re.M)
_PREAMBULO = re.compile(r"\A\s*Edictos en la\s*\n.*?basada en género\.[^\n]*\n?", re.S)


def sin_pies(texto):
    """El texto de la publicación sin el preámbulo ni los pies de página."""
    texto = _PREAMBULO.sub("", texto or "", count=1)
    return re.sub(r"\n{2,}", "\n", _PIE.sub("", texto))


def entradas(texto):
    """Las entradas de una publicación, en orden. Lo que queda después del
    último cierre no es una entrada. Sin el preámbulo ni los pies de página
    (`sin_pies`)."""
    texto = sin_pies(texto)
    salida, inicio, tipo = [], 0, None
    for m in _CIERRE.finditer(texto or ""):
        cuerpo = texto[inicio:m.end()]
        marcas = _RE_MARCA_TIPO.findall(cuerpo)
        if marcas:
            tipo = TIPOS_DE_EDICTO.get(marcas[-1])
            cuerpo = _RE_MARCA_TIPO.sub("\n", cuerpo)
        salida.append(Entrada(cuerpo, int(m.group(1)), int(m.group(2)),
                              bool(_ULTIMA.search(cuerpo)), tipo=tipo,
                              primera=bool(_PRIMERA.search(cuerpo))))
        inicio = m.end()
    return salida


def palabras(texto):
    """Las palabras sin tildes y en mayúsculas: "Rodríguez" y "RODRIGUEZ" son
    la misma. Enteras: "SILVA" no es parte de "SILVANA"."""
    return _PALABRA.findall(reglas.normalizar(texto or ""))


# Por qué no vale un nombre. Los textos de cara a la persona viven en `textos.py`.
SIN_APELLIDOS, SIN_NOMBRES = "sin_apellidos", "sin_nombres"
UN_SOLO_APELLIDO = "un_solo_apellido"
APELLIDO_INCOMPLETO = "apellido_incompleto"


def validar(apellidos, nombres):
    """(motivo de rechazo o None, advertencia o None).

    Hace falta al menos un apellido y un nombre: con uno solo de los dos, un
    apellido coincide con decenas de entradas por día. Con un solo
    apellido se acepta y se advierte que aparecen más personas con el mismo
    nombre.
    """
    if not palabras(apellidos):
        return SIN_APELLIDOS, None
    if not palabras(nombres):
        return SIN_NOMBRES, None
    if not apellido_buscable(apellidos):
        return APELLIDO_INCOMPLETO, None
    # La advertencia cuenta apellidos: "Di Marco" o "de la Fuente" son
    # uno solo, aunque sean dos o tres palabras.
    requeridos, _ = _apellidos(apellidos)
    return None, (UN_SOLO_APELLIDO if len(requeridos) < 2 else None)


# Las partículas son opcionales. Exigirlas como palabras perdería el
# edicto que las omite o las junta: "de la Fuente, Juan" no encontraría "FUENTE,
# JUAN". Tampoco se descartan: un edicto que las trae coincide MEJOR y va antes.
# Con las partículas opcionales no entra ninguna entrada de más.
PARTICULAS = frozenset({"DE", "DEL", "LA", "LAS", "LOS", "Y", "E", "DI", "DA", "VAN", "VON"})


def _apellidos(apellidos):
    """(requeridos, opcionales). Cada requerido es un conjunto de formas que
    valen igual: una letra suelta pegada al apellido que sigue ("D'Alessandro")
    vale escrita separada o junta. Las partículas y las letras sueltas que no
    preceden a un apellido van a opcionales."""
    pal = palabras(apellidos)
    requeridos, opcionales, i = [], [], 0
    while i < len(pal):
        w = pal[i]
        if len(w) == 1 and i + 1 < len(pal) and pal[i + 1] not in PARTICULAS:
            requeridos.append(frozenset({pal[i + 1], w + pal[i + 1]}))
            i += 2
            continue
        if w in PARTICULAS or len(w) == 1:
            opcionales.append(w)
        else:
            requeridos.append(frozenset({w}))
        i += 1
    return requeridos, opcionales


def apellido_buscable(apellidos):
    """False si solo hay letras sueltas o partículas: con eso no se busca a nadie, y aceptarlo haría decir «no lo encontramos»."""
    return bool(_apellidos(apellidos)[0])


def _formas(texto):
    """Las palabras de una entrada, más cada letra suelta pegada a la que sigue:
    "D ALESSANDRO" también es "DALESSANDRO"."""
    pal = palabras(texto)
    return set(pal) | {a + b for a, b in zip(pal, pal[1:]) if len(a) == 1}


def _pedido(apellidos, nombres):
    """(lo que tiene que estar, las partículas opcionales), o None si no alcanza
    para buscar. Se arma una vez por búsqueda, no una vez por entrada."""
    requeridos, opcionales = _apellidos(apellidos)
    nombre = palabras(nombres)[:1]
    pedidas = requeridos + [frozenset(nombre)] if nombre else requeridos
    return None if len(pedidas) < 2 else (pedidas, opcionales)


# Las tres zonas, en el orden del resultado: carátula (todas las partes del nombre ahí: es parte del juicio), nombrado (el tramo
# donde el juzgado nombra a la persona del caso, o un tutor o curador) y mencionado (en el texto, con las partes a menos de
# `PALABRAS_ENTRE_PARTES_EDICTOS`).
# La zona nombrado no cambia a quién se encuentra sino qué se le dice, y dentro del tramo no rige el tope de palabras.
CARATULA, NOMBRADO, MENCIONADO = 0, 1, 2

# Los cuatro tramos, con sus frases fijas. Un tipo que no está acá no
# tiene esta zona: el nombre cae en carátula o en mencionado.
TRAMOS = {
    "RECTIFICACIONES DE PARTIDAS": (r"rectificaci[oó]n de la partida",
                                    r"inscript[ao] el d[ií]a"),
    "NIÑEZ Y ADOLESCENCIA": (r"llama y emplaza", r"a fin de que"),
    "VARIOS": (r"notificar", r"de fecha"),
    "INCAPACIDADES": (r"de fecha", r"quien acept[oó]"),
}
_TRAMOS = {tipo: (re.compile(a, re.I), re.compile(b, re.I))
           for tipo, (a, b) in TRAMOS.items()}


def tramo(entrada):
    """El tramo donde el juzgado nombra a la persona del caso, o None si el tipo
    no tiene uno o si sus dos marcadores no están en orden. No todos los edictos
    de esos tipos lo traen."""
    par = _TRAMOS.get(entrada.tipo)
    if par is None:
        return None
    texto = " ".join((entrada.texto or "").split())
    desde = par[0].search(texto)
    if desde is None:
        return None
    hasta = par[1].search(texto, desde.end())
    return None if hasta is None else texto[desde.end():hasta.start()]


def palabras_entre(pal, pedidas):
    """Cuántas palabras hay entre las partes del nombre en el tramo más corto
    del texto que las contiene a todas (0 = juntas), o None si falta alguna.
    Una letra suelta pegada a la que sigue vale como en `_formas`."""
    marcas = []
    for i, w in enumerate(pal):
        sig = pal[i + 1] if i + 1 < len(pal) else ""
        formas = {w, w + sig} if sig and len(w) == 1 else {w}
        cuales = [k for k, f in enumerate(pedidas) if f & formas]
        if cuales:
            marcas.append((i, cuales))
    faltan, cuenta, izq, mejor = len(pedidas), [0] * len(pedidas), 0, None
    for der in range(len(marcas)):
        for k in marcas[der][1]:
            cuenta[k] += 1
            faltan -= cuenta[k] == 1
        while faltan == 0:
            ancho = marcas[der][0] - marcas[izq][0] + 1
            mejor = ancho if mejor is None else min(mejor, ancho)
            for k in marcas[izq][1]:
                cuenta[k] -= 1
                faltan += cuenta[k] == 0
            izq += 1
    return None if mejor is None else mejor - len(pedidas)


def _zona(entrada, pedidas):
    if all(forma & entrada.formas_caratula for forma in pedidas):
        return CARATULA
    if all(forma & entrada.formas_tramo for forma in pedidas):
        return NOMBRADO
    entre = palabras_entre(palabras(entrada.buscable), pedidas)
    if entre is not None and entre < politicas.PALABRAS_ENTRE_PARTES_EDICTOS:
        return MENCIONADO
    return None


# Una coincidencia es una persona y no dos palabras cercanas. Fuerte: todas las palabras buscadas caen en una misma parte
# delimitada (`partes_edictos`). En la carátula, una parte de seis o más palabras o con dos o más comas no alcanza por
# contención, porque puede contener dos personas; no bajar ese número rompe `APELLIDO1 APELLIDO2, Nombre`. La carátula no se
# juzga además como cuerpo.
def _es_fuerte(entrada, pedidas):
    c, antes, fin = _caratula_con_contexto(entrada.buscable)
    candidatas = list(partes(c)) if c else []
    tr = tramo(entrada)
    if tr:
        candidatas.append(tr)
    for parte in candidatas:
        if puede_ser_una_persona(parte):
            formas = _formas(parte)
            if all(forma & formas for forma in pedidas):
                return True
    # En el cuerpo casi ningún grupo tiene cinco palabras, así que fuerte es: todas en el mismo grupo entre barreras y a menos
    # de `PALABRAS_ENTRE_PARTES_EDICTOS`. Se acepta que una lista de hermanos salga fuerte de más, porque en un edicto el
    # silencio pesa más. Lo que va antes de la carátula se juzga igual.
    grupos = list(grupos_del_cuerpo(antes))
    grupos.extend(grupos_del_cuerpo(entrada.buscable[fin:] if c else entrada.buscable))
    for grupo in grupos:
        if all(forma & _formas(grupo) for forma in pedidas):
            entre = palabras_entre(palabras(grupo), pedidas)
            if entre is not None and politicas.PALABRAS_ENTRE_PARTES_EDICTOS > entre:
                return True
    return False


def _calidad_con(entrada, pedido):
    """None si no coincide; si coincide, (la zona, cuántas partículas declaradas
    faltan, si es una persona y no solo palabras cercanas:)."""
    pedidas, opcionales = pedido
    presentes = entrada.formas
    if not all(forma & presentes for forma in pedidas):
        return None
    zona = _zona(entrada, pedidas)
    if zona is None:
        return None
    return (zona, sum(1 for p in opcionales if p not in presentes),
            _es_fuerte(entrada, pedidas))


def _calidad(entrada, apellidos, nombres):
    pedido = _pedido(apellidos, nombres)
    return None if pedido is None else _calidad_con(entrada, pedido)


def coincide(entrada, apellidos, nombres):
    """Si en ESA entrada están los apellidos (sin contar partículas) y el primer
    nombre como una misma persona. Las palabras cercanas que no son una
    persona no coinciden: es la definición que usan los avisos."""
    calidad = _calidad(entrada, apellidos, nombres)
    return calidad is not None and calidad[2]


def zona(entrada, apellidos, nombres):
    """`CARATULA`, `NOMBRADO` o `MENCIONADO` para una entrada que coincide, o
    None. Con coincidencia fuerte o débil: la zona es dónde aparecieron las
    palabras, y a la débil también hay que mostrársela."""
    calidad = _calidad(entrada, apellidos, nombres)
    return None if calidad is None else calidad[0]


# --- Precisar el nombre ---------------------------------------------------------------------------------------------------
# La persona confirma su segundo nombre y apellido desde un edicto suyo, y se dejan afuera los que dicen otro. Ante la
# duda se avisa: en un edicto el silencio pesa más que un aviso de más.
def _llana(palabra):
    return "".join(palabras(palabra))


# Palabras con mayúscula que siguen a un nombre y no son parte de él.
_CONJ = {"Y", "E"}
_NO_ES_NOMBRE = frozenset("""CI CEDULA DNI OTRO OTRA OTROS OTRAS MONTEVIDEO ARTIGAS CANELONES CERRO LARGO COLONIA DURAZNO FLORES
FLORIDA LAVALLEJA MALDONADO PAYSANDU NEGRO RIVERA ROCHA SALTO JOSE SORIANO TACUAREMBO ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO
AGOSTO SETIEMBRE SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE IUE FICHA AUTOS SUCESION JUZGADO EDICTO AVISO QUE PARA CON POR EN
SE A EL SU SUS DON DONA SR SRA URUGUAYO URUGUAYA ORIENTAL MAYOR FALLECIDO FALLECIDA DOMICILIADO DOMICILIADA NACIDO NACIDA""".split())
_CORTE = re.compile(r"[.;:()\[\]\"“”«»/\d]|\s[-–—]\s")

def primero_y_resto(texto):
    """«de León Pérez» → («de León», «Pérez»): el primer nombre o apellido, con sus partículas, y lo que sigue."""
    partes = texto.split()
    i = 0
    while i < len(partes) - 1 and _llana(partes[i]) in PARTICULAS:
        i += 1
    return " ".join(partes[:i + 1]), " ".join(partes[i + 1:])


def apariciones(texto, apellidos, nombres):
    """Cada vez que el texto escribe el nombre: (segundos nombres, segundo apellido), como listas de palabras."""
    primero = _llana(nombres.split()[0])
    apes = [w for w in palabras(apellidos) if w not in PARTICULAS]
    s1 = apes[0]
    for trozo in _CORTE.split(" ".join((texto or "").split())):
        tok = re.findall(r"[^\W\d_]+|,", trozo)
        norm = [_llana(t) for t in tok]
        may = [t[:1].isupper() or _llana(t) in PARTICULAS for t in tok]
        def sigue(desde, tope):
            out = []
            for k in range(desde, min(len(tok), desde + tope)):
                if tok[k] == "," or not may[k] or norm[k] in _NO_ES_NOMBRE or norm[k] in _CONJ: break
                out.append(k)
            return out
        for i, w in enumerate(norm):
            if w != primero: continue
            # «Mario [Andrés] Sosa [Pérez]»
            for j in range(i + 1, min(len(norm), i + 5)):
                if tok[j] == "," or not may[j]: break
                if norm[j] == s1:
                    medio = [norm[k] for k in range(i + 1, j)]
                    if _CONJ & set(medio): break          # «Mario y Ana Sosa»: no se sabe
                    ult = j
                    while ult + 1 < len(norm) and norm[ult + 1] in apes: ult += 1
                    resto = [k for k in sigue(ult + 1, 3) if norm[k] not in PARTICULAS]
                    yield [m for m in medio if m not in PARTICULAS], [norm[k] for k in resto]
                    break
            # «SOSA [PÉREZ], Mario [Andrés]»
            if i >= 2 and tok[i - 1] == ",":
                k = i - 2
                antes = []
                while k >= 0 and tok[k] != "," and may[k] and len(antes) < 3:
                    antes.insert(0, k); k -= 1
                formas = [norm[x] for x in antes]
                if s1 in formas:
                    y = [f for f in formas[formas.index(s1) + 1:] if f not in PARTICULAS and f not in apes]
                    medio = [norm[x] for x in sigue(i + 1, 3) if norm[x] not in PARTICULAS]
                    yield medio, y

def _distinto(edicto, mio):
    """Dicen cosas distintas solo si los dos dicen algo y ninguno está contenido en el otro."""
    a, b = set(edicto), set(mio)
    return bool(a and b) and not (a <= b or b <= a)

def es_de_otro(texto, apellidos, nombres, segundo_nombre="", segundo_apellido=""):
    """True solo si el texto dice otro segundo nombre o apellido, y lo dice así todas las veces que lo dice. La mención corta
    (el nombre y el apellido a secas) después del nombre entero es la misma persona y no cuenta. Ante la duda, False: se avisa."""
    medio = [_llana(x) for x in segundo_nombre.split() if _llana(x) not in PARTICULAS]
    otro = [_llana(x) for x in segundo_apellido.split() if _llana(x) not in PARTICULAS]
    if not medio and not otro: return False
    vistas = list(apariciones(texto, apellidos, nombres))
    for dichos, mio in (([m for m, _ in vistas if m], medio), ([a for _, a in vistas if a], otro)):
        if mio and dichos and all(_distinto(d, mio) for d in dichos):
            return True
    return False


def buscar_varios(entradas, pedidos, con_debiles=False):
    """{clave: entradas que coinciden} para [(clave, apellidos, nombres)], en una sola pasada por publicación y con una sola
    entrada viva en memoria (el costo no crece con la gente, R8).
    Por defecto solo las fuertes, porque un aviso falso es el peor error; `con_debiles` suma las otras (`Entrada.fuerte`).
    Orden: fuertes, zona, partículas declaradas y orden de publicación.
    """
    armados = [(clave, p) for clave, apellidos, nombres in pedidos
               if (p := _pedido(apellidos, nombres)) is not None]
    hallados = {clave: [] for clave, _ in armados}
    for i, entrada in enumerate(entradas):
        for clave, pedido in armados:
            calidad = _calidad_con(entrada, pedido)
            if calidad is not None and (calidad[2] or con_debiles):
                hallados[clave].append((calidad, i, entrada))
    # La línea viaja con la entrada: `i` está acá para ordenar, y se devuelve en
    # vez de descartarla.
    # La clave del orden del docstring: fuerte, zona, partículas que faltan y posición.
    return {clave: [replace(e, linea=i, fuerte=c[2])
                    for c, i, e in sorted(v, key=lambda x: (not x[0][2], x[0][:2], x[1]))]
            for clave, v in hallados.items() if v}


def buscar(lista, apellidos, nombres, con_debiles=False):
    """Las entradas que coinciden con UN nombre, con el mismo orden.

    Es `buscar_varios` con un solo pedido: una sola definición de qué coincide y
    en qué orden."""
    return buscar_varios(lista, [(0, apellidos, nombres)], con_debiles).get(0, [])


# Los dos buscadores, por nombre y por IUE (la que la persona declaró). Los dos viven acá para que haya una sola definición de
# qué coincide y en qué orden.

class PorNombre:
    """El buscador de la búsqueda por nombre: `buscar` y `zona`.

    `buscar` es `buscar_varios` con un solo pedido, así que el orden es el suyo:
    con `con_debiles`, las fuertes primero; después la zona, las partículas que
    faltan y la posición en la publicación.
    """

    def __init__(self, apellidos, nombres):
        self.apellidos, self.nombres = apellidos, nombres

    def buscar(self, entradas, con_debiles=False):
        return buscar(entradas, self.apellidos, self.nombres, con_debiles)

    def zona(self, entrada):
        return zona(entrada, self.apellidos, self.nombres)


class PorIue:
    """El buscador por IUE. Compara con `clave_iue`, porque el PJ escribe la misma con y sin ceros. No hay zonas (una IUE no tiene
    homónimos) y el orden es el de la publicación. Una IUE ilegible no encuentra nada, en vez de coincidir con toda entrada sin
    IUE.
    """

    def __init__(self, iue):
        self.iue = iue
        self.clave = clave_iue(iue)

    def buscar(self, entradas, con_debiles=False):
        """`con_debiles` no cambia nada: un número de expediente no tiene
        «palabras cercanas», así que no existe una coincidencia débil por IUE.
        El parámetro está para que los dos buscadores se llamen igual."""
        if self.clave is None:
            return []
        return [e for e in entradas if clave_iue(iue_de(e.texto)) == self.clave]

    def zona(self, entrada):
        return None


# La carátula de una entrada: entre un marcador («autos caratulados:», «dictada en autos:», «Turno en autos:») y la IUE. Sin
# marcador (sucesiones, divorcios), lo que precede a la IUE solo si es corto. Sin carátula se busca igual, por cercanía.
_MARCADOR_CARATULA = re.compile(
    r"autos\s+caratulados\s*:?|dictada\s+en\s+autos\s*:?|Turno\s*,?\s+en\s+autos\s*:?", re.I)
_IUE_EN_TEXTO = re.compile(r"\(?\s*I\.?\s*U\.?\s*E\b")
# Cuánto puede haber entre el marcador y la IUE, y cuánto puede tener una
# carátula sin marcador: las de sucesiones tienen casi todas doce palabras o menos,
# y lo de antes de la IUE en los tipos con cuerpo largo, más.
MAX_CARACTERES_MARCADOR_IUE = 400
MAX_PALABRAS_CARATULA_SIN_MARCADOR = 12
MAX_LINEAS_CARATULA_SIN_MARCADOR = 3
_DEPARTAMENTOS = frozenset({
    "ARTIGAS", "CANELONES", "CERRO LARGO", "COLONIA", "DURAZNO", "FLORES", "FLORIDA",
    "LAVALLEJA", "MALDONADO", "MONTEVIDEO", "PAYSANDU", "RIO NEGRO", "RIVERA", "ROCHA",
    "SALTO", "SAN JOSE", "SORIANO", "TACUAREMBO", "TREINTA Y TRES"})


def _no_es_caratula(linea):
    """Las líneas que van antes de la carátula y no son de ella: el juzgado, el
    departamento, el rótulo y los encabezados de grupo."""
    s = reglas.normalizar(linea.strip())
    return (not s or "JUZGADO" in s or s in _DEPARTAMENTOS or "PUBLICACION" in s
            or s == "EDICTO" or "SENORES JUECES" in s or "HAN DISPUESTO" in s)


def caratula(texto):
    """La carátula de una entrada, o None si no se pudo ubicar."""
    return _caratula_con_contexto(texto)[0]


def _caratula_con_contexto(texto):
    """(la carátula, el texto que va ANTES de ella, dónde termina en el texto:
    donde empieza su IUE), o (None, "", 0). **una sola definición de dónde está
    la carátula**: la coincidencia fuerte necesita separar la
    carátula del texto anterior y del cuerpo, y ubicarla por otro camino sería
    una segunda idea de qué es la carátula."""
    texto = texto or ""
    marcador = _MARCADOR_CARATULA.search(texto)
    if marcador:
        iue = _IUE_EN_TEXTO.search(texto, marcador.end())
        if not iue or iue.start() - marcador.end() > MAX_CARACTERES_MARCADOR_IUE:
            return None, "", 0
        encontrada = texto[marcador.end():iue.start()].strip(" \"“”:\n,")
        antes = texto[:marcador.start()]
    else:
        iue = _IUE_EN_TEXTO.search(texto)
        if not iue:
            return None, "", 0
        tomadas = []
        lineas = texto[:iue.start()].splitlines()
        for linea in reversed(lineas):
            if _no_es_caratula(linea) or (linea.strip().endswith(".") and tomadas):
                break
            tomadas.insert(0, linea)
            if len(tomadas) >= MAX_LINEAS_CARATULA_SIN_MARCADOR:
                break
        encontrada = " ".join(tomadas).strip(" \"“”:(")
        if len(palabras(encontrada)) > MAX_PALABRAS_CARATULA_SIN_MARCADOR:
            return None, "", 0
        antes = "\n".join(lineas[:len(lineas) - len(tomadas)])
    if len(palabras(encontrada)) < 2:
        return None, "", 0
    return encontrada, antes, iue.start()


# El precomputado de una publicación: las entradas ya partidas, con sus palabras normalizadas y su texto, una línea por entrada
# con tabulador. No hay índice de palabra o nombre a entradas (R8).
# El texto va adentro y no como desplazamiento al `.txt`: con desplazamientos vencidos podría mostrarse la entrada de otra
# persona (R1, R8). Se genera y rota junto con el `.txt`.
_SEP, _NL = "\t", "\\n"
_CAMPOS = ("edicto", "aviso", "ultima", "tipo", "primera",
           "pagina_desde", "pagina_hasta")


def _escapar(texto):
    # Los retornos de carro del extractor se escapan como saltos de línea: un `\r` crudo partiría la entrada al leer en modo
    # texto. La otra defensa es `archivo.lineas_de`; hacen falta las dos.
    sin_cr = (texto or "").replace("\r\n", "\n").replace("\r", "\n")
    return sin_cr.replace("\t", " ").replace("\n", _NL)


def _desescapar(campo):
    return campo.replace(_NL, "\n")


def guardar_precomputado(entradas_de_la_publicacion):
    """El texto del precomputado de una publicación, listo para escribir."""
    lineas = []
    for e in entradas_de_la_publicacion:
        lineas.append(_SEP.join((
            str(e.edicto), str(e.aviso), "1" if e.ultima else "",
            _escapar(e.tipo), "1" if e.primera else "",
            "" if e.pagina_desde is None else str(e.pagina_desde),
            "" if e.pagina_hasta is None else str(e.pagina_hasta),
            " ".join(sorted(e.formas)),
            " ".join(sorted(e.formas_caratula)),
            " ".join(sorted(e.formas_tramo)),
            _escapar(e.buscable),
            _escapar(e.texto))))
    return "\n".join(lineas)


def leer_precomputado(lineas):
    """Va dando las entradas de un precomputado sin recalcular nada (se pasan todos los campos derivados). En stream: nunca hay más
    de una entrada viva, porque materializarlas todas manda a swap la máquina de 442 MB. Una línea mal formada lanza.
    """
    for linea in lineas:
        linea = linea.rstrip("\n")
        if not linea:
            continue
        c = linea.split(_SEP)
        if len(c) != 12:
            raise ValueError(
                f"precomputado con {len(c)} campos y no 12: está viejo o cortado")
        yield Entrada(
            texto=_desescapar(c[11]), edicto=int(c[0]), aviso=int(c[1]),
            ultima=bool(c[2]), tipo=_desescapar(c[3]) or None, primera=bool(c[4]),
            pagina_desde=int(c[5]) if c[5] else None,
            pagina_hasta=int(c[6]) if c[6] else None,
            formas=frozenset(c[7].split(" ")) if c[7] else frozenset(),
            formas_caratula=frozenset(c[8].split(" ")) if c[8] else frozenset(),
            formas_tramo=frozenset(c[9].split(" ")) if c[9] else frozenset(),
            buscable=_desescapar(c[10]))


# La IUE que declara una entrada: la que sigue al marcador «I.U.E.», no la primera del texto (algunos edictos nombran otro
# expediente). Qué es una IUE lo define `bot.comandos`.
MAX_CARACTERES_MARCADOR_NUMERO = 12


def iue_de(texto):
    """La IUE del edicto, canónica, o None si no la declara de forma legible."""
    texto = texto or ""
    m = _IUE_EN_TEXTO.search(texto)
    if not m:
        return None
    cerca = texto[m.end():m.end() + MAX_CARACTERES_MARCADOR_NUMERO + 20]
    hallada = comandos.RE_IUE_EN_TEXTO.search(cerca)
    if not hallada or hallada.start() > MAX_CARACTERES_MARCADOR_NUMERO:
        return None
    return comandos.canonizar_iue(hallada.group(0))


def guardar_indice_iue(entradas_de_la_publicacion):
    """El índice por IUE: una línea por entrada con la IUE y su línea en el `.pre`, sin ningún nombre (R8). Así el camino por
    expediente no lee los nombres de terceros.
    """
    lineas = []
    for n, e in enumerate(entradas_de_la_publicacion):
        iue = iue_de(e.texto)
        if iue:
            lineas.append(f"{iue}{_SEP}{n}")
    return "\n".join(lineas)


def huella_de(entrada):
    """El identificador de una entrada: número de edicto e IUE declarada, igual para todas sus publicaciones. Es un hash porque
    guardar la IUE junto a un nombre declarado está prohibido (R8, extensión). Con él se cuentan los edictos de un aviso y se
    detecta que una línea guardada apunte a otra entrada. Sin IUE legible alcanza el número.
    """
    return huella(entrada.edicto, iue_de(entrada.texto) or "")


def huella(edicto, iue):
    """La huella de (número de edicto, IUE), que es de donde sale la de arriba.

    Está separada porque la página la necesita sin tener la entrada:
    el ancla de cada bloque agrupado es su huella, y ahí lo que hay es el
    número de edicto y la IUE, no la entrada del precomputado. Dos definiciones
    del mismo hash serían dos anclas distintas para el mismo edicto.
    """
    return hashlib.sha256(f"{edicto}|{iue or ''}".encode()).hexdigest()[:16]


def entradas_por_linea(lineas, posiciones):
    """{línea: entrada} de las líneas pedidas del precomputado. Saltea sin parsear, así no lee entradas de terceros (R8), y corta
    cuando ya las tiene. Numera como `leer_precomputado` (sin las líneas vacías): es la única forma de leer una línea, porque
    otra numeración mostraría la entrada de otra persona.
    """
    quedan = {n for n in posiciones if n >= 0}
    if not quedan:
        return {}
    halladas, i = {}, 0
    for linea in lineas:
        if not linea.strip():
            continue
        if i in quedan:
            for entrada in leer_precomputado([linea]):
                halladas[i] = entrada
            quedan.discard(i)
            if not quedan:
                break
        i += 1
    return halladas


# La forma con la que se comparan dos IUE. Acepta cualquier cantidad de dígitos
# en la sede y en el número porque el formato del Poder Judicial es
# inconsistente entre sedes, y el año son cuatro exactos.
_RE_CLAVE_IUE = re.compile(r"^(\d{1,4})-(\d{1,6})/(\d{4})$")


def clave_iue(iue):
    """La forma con la que se comparan dos IUE (sin ceros a la izquierda en sede ni número), o None. El PJ las escribe de las dos
    maneras y un falso negativo puede ser un plazo corriendo. `canonizar_iue` y `variantes_iue` no sacan todos los ceros. Si
    otro camino necesita comparar IUE, esta función se mueve, no se copia.
    """
    m = _RE_CLAVE_IUE.match((iue or "").strip())
    if not m:
        return None
    return f"{int(m[1])}-{int(m[2])}/{m[3]}"


def buscar_iues(lineas_del_indice, iues):
    """{IUE como la pidieron: [líneas del precomputado]}. Cruza sobre el índice `.iue`, que no tiene nombres, y el `.pre` se abre
    solo en las líneas que coinciden (R8). El costo no crece con la lista de IUE.
    """
    pedidas = {}
    for iue in iues:
        clave = clave_iue(iue)
        if clave is not None:
            pedidas.setdefault(clave, iue)
    if not pedidas:
        return {}
    hallados = {}
    for linea in lineas_del_indice:
        linea = linea.rstrip("\n")
        if not linea:
            continue
        cruda, n = linea.split(_SEP)
        pedida = pedidas.get(clave_iue(cruda))
        if pedida is not None:
            hallados.setdefault(pedida, []).append(int(n))
    return hallados


def tramo_de_busquedas(edad_dias):
    """(techo, días de ventana) para una cuenta de esa edad, de `politicas.TRAMOS_BUSQUEDAS_EDICTOS`.

    La edad es en días desde la PRIMERA búsqueda hacia atrás, no desde el alta
    (`politicas.TRAMOS_BUSQUEDAS_EDICTOS` dice por qué, y es lo que se rompe en
    silencio si se implementa al revés)."""
    for hasta, techo, ventana in politicas.TRAMOS_BUSQUEDAS_EDICTOS:
        if hasta is None or edad_dias <= hasta:
            return techo, ventana
    raise AssertionError("la tabla de tramos tiene que terminar en None")


def busquedas_restantes(hechas, ahora):
    """(búsquedas hacia atrás que quedan, cuándo se libera una o None). `hechas` va de la más vieja a la más nueva. Con más que el
    techo (cambio de tramo) devuelve cero, nunca negativo. Una cuenta vieja cuya ventana se vació recupera el techo de su tramo,
    no el del primero.
    """
    if not hechas:
        techo, _ = tramo_de_busquedas(0)
        return techo, None
    techo, dias = tramo_de_busquedas((ahora - hechas[0]).days)
    ventana = timedelta(days=dias)
    en_ventana = [h for h in hechas if h > ahora - ventana]
    if len(en_ventana) < techo:
        return techo - len(en_ventana), None
    return 0, en_ventana[len(en_ventana) - techo] + ventana


def busquedas_del_dia(hechas, ahora):
    """Cuántas hizo hoy, para el límite de ráfaga.

    El tramo fija el promedio y el día fija la ráfaga: sin esto, el techo del
    primer tramo se gasta en una tarde (`politicas.MAX_BUSQUEDAS_EDICTOS_DIA`).
    Por día de calendario en la zona del proyecto, así que «mañana» es cierto.
    """
    hoy = ahora.astimezone(politicas.TZ).date()
    return sum(1 for h in hechas if h.astimezone(politicas.TZ).date() == hoy)


# El corte de la firma. El texto de la entrada es texto que
# extraemos nosotros, y termina en la firma del actuario: lo que redactamos no
# lo nombra. Casi todas las entradas terminan en
# "<lugar>, <día> de <mes> de <año>.", la firma y el cierre.
_FECHA_ESCRITA = re.compile(r"\b\d{1,2}\s+de\s+[a-záéíóú]+\s+de\s+\d{4}", re.I)
# Los cargos que firman: lo que empieza con «actuari» (actuario, actuaria) o es
# una palabra que empieza con «juez» (juez, jueza).
_MARCA_CARGO = re.compile(r"actuari|\bjuez", re.I)
# Una palabra que empieza con mayúscula. Sin ninguna, lo que se corta no puede
# traer un nombre: se evalúa en cada entrada, no con la lista de las formas vistas.
_MAYUSCULA_INICIAL = re.compile(r"\b[A-ZÁÉÍÓÚÑ]")
# Cuánto puede ocupar la firma después de la fecha: la marca cae casi siempre en la
# línea anterior al cierre, y en firmas partidas, una o dos más arriba.
MAX_LINEAS_FIRMA = 3


def _firma_confiable(firma):
    """Lo que viene después de la fecha es una firma que se puede cortar: trae
    la marca de un cargo que firma, o no trae ninguna palabra con mayúscula
    inicial."""
    if any(_MARCA_CARGO.search(l) for l in firma):
        return True
    return not any(_MAYUSCULA_INICIAL.search(l) for l in firma)


# Una línea que llega a esta fracción de la más larga de la entrada la cortó el
# ancho del PDF; una más corta es un corte real.
FRACCION_LINEA_LLENA = 0.75


def reflujo(texto):
    """El texto de una entrada sin los cortes del PDF: una línea casi llena se une con la siguiente y una corta queda. No separa
    palabras que la extracción pegó.
    """
    if not texto:
        return texto
    lineas = [l.strip() for l in texto.splitlines() if l.strip()]
    llena = max(len(l) for l in lineas) * FRACCION_LINEA_LLENA
    salida = [lineas[0]]
    for anterior, linea in zip(lineas, lineas[1:]):
        if len(anterior) >= llena:
            salida[-1] += " " + linea
        else:
            salida.append(linea)
    return "\n".join(salida)


# Lo que queda del PDF adentro de una entrada que cruza de página: la línea «página N de M» y, pegado a ella o
# al principio, el nombre de la sección. Solo para lo que se MUESTRA: lo que se busca y lo precomputado no cambian.
_RESTO_DE_PAGINA = re.compile(r"(?:\d+\s*)?página\s*(?:\d+\s*)?de\s*\d*", re.I)


def sin_restos_de_pdf(texto):
    """El texto de una entrada sin las líneas enteras «página N de M» ni el nombre de sección que las acompaña."""
    if not texto:
        return texto
    secciones = {reglas.normalizar(n) for n in TIPOS_DE_EDICTO.values()}
    lineas = [l for l in texto.splitlines() if l.strip()]
    paginas = {i for i, l in enumerate(lineas) if _RESTO_DE_PAGINA.fullmatch(l.strip())}
    sobran = set(paginas)
    for i in {0} | {p + d for p in paginas for d in (-1, 1)}:
        if 0 <= i < len(lineas) and reglas.normalizar(lineas[i].strip()) in secciones:
            sobran.add(i)
    return "\n".join(l for i, l in enumerate(lineas) if i not in sobran)


def cuerpo_sin_firma(entrada):
    """El texto sin la firma, o None si no hay un corte confiable: se corta en la última línea de fecha si lo que sigue es corto y
    es una firma (`_firma_confiable`). Ante la duda no se muestra, para no publicar el nombre de una funcionaria.
    """
    sin_cierre = _CIERRE.split(entrada.texto)[0]
    lineas = [l for l in sin_cierre.splitlines() if l.strip()]
    fechas = [i for i, l in enumerate(lineas) if _FECHA_ESCRITA.search(l)]
    if not fechas:
        return None
    ultima = fechas[-1]
    firma = lineas[ultima + 1:]
    if not firma or len(firma) > MAX_LINEAS_FIRMA:
        return None
    if not _firma_confiable(firma):
        return None
    return "\n".join(lineas[:ultima + 1]).strip()


_JUZGADO_DEL_TEXTO = re.compile(
    r"\b(?:juzgado|juez[a]?)\s+((?:letrado|de\s+paz|paz|ldo\.?)(?:(?!juzgado|edicto|autos|\bdra?\.)[^;:()\n]){0,90}?"
    r"(?:\bturno\b|\bsecci[oó]n(?:\s+(?:judicial\s+)?de\s+[A-ZÁÉÍÓÚÑa-záéíóúñ]+)?))", re.I)
_MINUSCULAS = frozenset("de la las los del y en e".split())


def juzgado_del_texto(texto):
    """El juzgado que el propio edicto nombra («Juzgado Letrado de Familia de 3º Turno»), o None. Para titular el edicto."""
    # El salto de página del boletín puede caer en medio del nombre del juzgado.
    limpio = re.sub(r"\bP[áa]gina\s+\d+\s+de\s+\d+\b", " ", texto or "", flags=re.I)
    m = _JUZGADO_DEL_TEXTO.search(" ".join(limpio.split()))
    if not m:
        return None
    frase = re.sub(r"\b(?:ldo|ltdo)\b\.?", "letrado", m.group(1).strip(" ,."), flags=re.I)
    palabras = [p.lower() if p.lower() in _MINUSCULAS else p.capitalize() for p in frase.split()]
    nombre = " ".join(palabras)
    nombre = nombre.replace("°", "º")
    if nombre.startswith("Paz"):
        nombre = "de " + nombre
    return "Juzgado " + (nombre if nombre.startswith("de ") else nombre[0].upper() + nombre[1:])

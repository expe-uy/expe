"""
El seguimiento de edictos: leer la publicación diaria y buscar el nombre que la
persona declaró para sí misma (R8).

No construye un índice de nombres. Buscar un nombre no escribe nada: ni qué
entradas coincidieron, ni un log con un nombre. Lo único que se busca es el
nombre de alguien con el seguimiento activo. Lo que sí queda en disco es la
publicación misma, guardada por `archivo_edictos.py` (el PDF, su texto, las
entradas ya partidas y un índice IUE→línea que no lleva ningún nombre), igual
para todas las personas y sin relación con ninguna.

La regla de coincidencia: TODOS los apellidos declarados y al menos el primer nombre, como palabras enteras, sin
tildes y dentro de UNA sola entrada; y, además, en la carátula o a menos de `politicas.PALABRAS_ENTRE_PARTES_EDICTOS`
palabras entre sí (las dos zonas, más abajo). Exigir todas las palabras no encontraría "inventado ejemplo, ana" para
"Ana Ficticia Inventado Ejemplo", que es como se escribe la mayoría. Más homónimos es el
costo, y el resultado dice que el nombre coincide, nunca que el edicto sea de la persona.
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

# Arriba a propósito: si falta la biblioteca el proceso muere al arrancar, en vez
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

# El tipo de edicto es una imagen. Cada grupo de la publicación abre con un título naranja
# —«apertura de sucesiones - procesos sucesorios», «divorcios»—, y es una imagen
# de 1322 x 128: el texto extraído no lo trae. Se reconoce por la HUELLA de la
# imagen (sha256 de sus píxeles, diez caracteres), que es la misma en todas las
# publicaciones, y se marca en el texto donde la página la dibuja. Sin
# OCR: no se lee la imagen, se la reconoce. Los nombres son los que dice cada
# imagen, tal como los escribe el Poder Judicial.
# Una imagen con forma de título y huella nueva no se adivina: los edictos de ese
# grupo salen sin tipo, y la bajada la cuenta para el resumen
# (`titulos_desconocidos`). Un tipo equivocado es peor que ninguno.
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
    # En qué línea del precomputado está. La ponen los dos
    # buscadores al encontrarla —`cruzar_iues_del_archivo` del índice por IUE y
    # `buscar_varios` del recorrido por nombre—, y con ella el aviso guarda dónde
    # volver a leerla sin extraer ninguna página ni parsear ninguna entrada de un
    # tercero.
    # Viaja con la entrada y no como un segundo valor de retorno: los dos
    # buscadores devuelven entradas, y con un `(posición, entrada)` cada llamador
    # tendría que emparejar por posición, con el riesgo de hacerlo contra una
    # lista de otro largo.
    # `compare=False` como los demás derivados: dos entradas son la misma por su
    # contenido, no por dónde las encontramos.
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
    """{número de página: texto} de esas páginas, con PDFium.

    Por qué otra biblioteca: extraer el texto es casi todo lo que tarda una
    búsqueda hacia atrás, y PDFium lo hace varias veces más rápido que pypdf y
    da **las mismas entradas y los mismos números de edicto** que pypdf.

    Los títulos siguen siendo de pypdf: el tipo se reconoce por la huella de una
    imagen y hay que saber DÓNDE la dibuja la página, así que esas páginas —las
    de título— se extraen con pypdf.

    Si PDFium no puede con una página, esa página vuelve por pypdf: un texto de
    menos es una entrada que no encontramos, que es la falla más cara.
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
    """(número de página, texto) de cada página, en memoria. No se guarda. **con techo de memoria en linux**.

    En Linux la extracción corre en un proceso hijo con `RLIMIT_AS` (`pdf_hijo.py`): una bomba de descompresión se vuelve
    `MemoryError` en el hijo —que sale con un código propio— y acá `PdfDemasiadoGrande`, que quien lee ya trata como una
    publicación no leída; sin eso, el OOM lo resuelve el sistema con SIGKILL sobre el worker y se lleva lo que tenía en memoria
    **EN macOS no hay límite** (`rlimit_as` no se aplica ahí) y la extracción corre en este
    proceso: es la máquina de trabajo, no el servidor. `EXPE_PDF_SIN_HIJO=1` la deja en el proceso también en Linux
    (los tests, que no tienen por qué lanzar un proceso por PDF de juguete).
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
    """Las entradas con la página donde empiezan y donde terminan.

    Una entrada termina en su cierre ("Edicto Nro. … - Aviso Nro. …") y empieza
    después del cierre de la anterior, así que su rango va de la página del
    cierre anterior a la del suyo. Si el cierre anterior es lo último de su
    página se lee una de más, que es el lado barato. Si un cierre no se
    encuentra en ninguna página —quedó partido en un salto—, la entrada queda sin
    página y se lee la publicación entera."""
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


# Lo que el PDF pone entre las entradas y no es de ninguna. Las
# entradas se cortan entre cierres, así que lo que cae en el medio entraría a la
# siguiente: el PIE de cada página ("N° 1133 | 14 de Septiembre de 2026" y
# "213página de1") y el PREÁMBULO de la publicación, que está una vez al
# principio. Sin sacarlos, el pie y el preámbulo se pegarían a la entrada y se
# verían en la página del resultado
# como si fueran parte del edicto. El encabezado de un GRUPO ("Los
# señores Jueces Letrados de Familia han dispuesto…") se queda: es texto del
# Poder Judicial que dice de qué clase son los edictos que siguen.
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
    # La advertencia cuenta apellidos de verdad: "Di Marco" o "de la Fuente" son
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


# Las tres zonas, en el orden del resultado: carátula, nombrado y mencionado. Un
# nombre coincide en la CARÁTULA si todas sus partes están ahí: es una parte del
# juicio. Coincide MENCIONADO si en el texto de la entrada las partes quedan a
# menos de `politicas.PALABRAS_ENTRE_PARTES_EDICTOS` palabras entre sí, en
# cualquier orden: es la persona a la que el juzgado busca notificar, que casi
# nunca está en la carátula. Así el apellido de una persona no se junta con el
# nombre de otra. En el medio va NOMBRADO, una zona donde hay otros nombres de
# personas que pueden estar interesadas en encontrarse (en una incapacidad, el
# tutor que se hace cargo). Es el tramo del edicto
# donde el juzgado nombra a la persona del caso, y en cuatro tipos empieza y
# termina en una frase fija.
# Qué agrega: casi todo nombre del tramo ya se encontraría —como mencionado o en la
# carátula— y unos pocos no. Así que la zona NO cambia a quién encontramos, cambia qué
# le decimos: a la curadora designada, «mencionado en el texto» no le explica por
# qué le llegó un edicto cuya carátula es de otra persona. Esos pocos los rescata
# que adentro del tramo no rija el tope de palabras entre las partes: el tramo es
# corto y es una sola frase del
# juzgado, así que dos partes del nombre ahí adentro son la misma persona.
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


# Una coincidencia es una persona, no dos palabras cercanas: un apellido que
# cierra un grupo de padrón y un nombre que abre el siguiente están cerca y no son
# la misma persona. **FUERTE: todas las palabras buscadas caen dentro de una
# misma parte que el texto delimita** (`partes_edictos`): una parte de la
# carátula, el tramo donde el juzgado nombra a la persona, o un grupo del cuerpo
# entre barreras. Sin etiquetar nombre contra apellido y sin mirar la caja.
# **Una parte de la carátula de seis o más
# palabras, o con dos o más comas, no alcanza por contención sola**: puede
# contener dos personas. **El cuerpo tiene otra regla (abajo).**
# la carátula se juzga por sus partes y no también por el cuerpo: el cuerpo se
# toma desde donde termina la carátula: con el texto entero, una sucesión de dos
# causantes unidos por «y» caería en un solo grupo corto (la «y» no corta en el
# cuerpo, donde une hermanos) y el nombre de uno con el apellido del otro saldría
# fuerte. N no se baja a 3 o 5: rompería `APELLIDO1 APELLIDO2, Nombre`, la forma
# normal de la carátula. La proximidad
# sigue decidiendo si algo coincide; esto decide si coincide COMO PERSONA.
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
    # El cuerpo se juzga distinto: un
    # grupo entre barreras casi nunca tiene cinco palabras o menos («cita y
    # emplaza por el término de treinta días a APELLIDO, NOMBRE» ya son más), y
    # con el corte de seis casi todas las personas nombradas ahí quedarían sin
    # aviso. **FUERTE: todas las palabras buscadas en el MISMO grupo entre
    # barreras Y a menos de `PALABRAS_ENTRE_PARTES_EDICTOS` palabras entre sí**,
    # la misma N de la proximidad. **lo que esto acepta a sabiendas: una
    # lista de hermanos dentro de un grupo —«Nombre1 APELLIDO1 y Nombre2
    # APELLIDO2»— sale fuerte aunque el nombre de uno y el apellido del otro no
    # sean una persona.** Entre los dos errores se eligió el aviso de más: en un
    # edicto el silencio pesa más. Un apellido de un padrón y el nombre del
    # siguiente lo resuelven las barreras.
    # Lo que va antes de la carátula también es candidato: el juzgado
    # nombra a veces a la persona antes de decir los autos. Se corta por las
    # mismas barreras que el cuerpo y se juzga con su misma regla.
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


def buscar_varios(entradas, pedidos, con_debiles=False):
    """{clave: las entradas que coinciden} para varios nombres, en una pasada.

    `pedidos` es [(clave, apellidos, nombres)]. Devuelve solo las claves que
    encontraron algo.

    Por qué por entrada y no por persona: con el precomputado leído en stream,
    un segundo recorrido por persona se encontraría un iterador agotado, así que
    se recorre por entrada, y adentro por pedido.

    Así se sostienen las dos propiedades a la vez: **una sola pasada** por
    publicación —que es lo que hace que el costo no crezca con la gente (R8)— y **una sola entrada viva**, que es lo que saca el paginado en
    una máquina de 442 MB. Lo único que queda en memoria son las coincidencias,
    que son decenas sobre cien mil.

    **Por defecto solo las coincidencias fuertes**: las que son una
    persona. Es el default a propósito: avisar es lo que hace todo el que llama
    sin pensar, y un aviso falso a quien busca su propio nombre es el peor error
    del producto; quien quiere mostrar también las débiles lo pide con
    `con_debiles` y las distingue por `Entrada.fuerte`.

    El orden de cada una: primero las fuertes (con `con_debiles`), después por zona (carátula, nombrado,
    mencionado), después las que traen más partículas declaradas, y al final en
    el orden de la publicación. Es lexicográfico: una de la zona nombrado a la
    que le falta una partícula va antes que una mencionada completa.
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


# --- Los dos buscadores --------------------------------------
# qué es un buscador: dado el conjunto de entradas de una publicación, dice
# cuáles son del que preguntó y, cuando eso significa algo, en qué zona
# apareció. Existe porque **no todo aviso de edictos viene de un nombre**: hay
# un segundo camino, la IUE del expediente que la propia persona declaró al
# darlo de alta, y `resultado_edictos.fichas` recibe un buscador y no un nombre.
# Los dos viven acá y no en la página, por lo mismo que `buscar` es
# `buscar_varios` con un solo pedido: **una sola definición de qué coincide y en
# qué orden**. Un buscador escrito en `resultado_edictos` sería una
# segunda idea de qué es una coincidencia, y la tanda y la página usarían cada
# una la suya.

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
    """El buscador por IUE.

    Compara por la clave y no por el texto, con la misma función que usa el
    índice (`clave_iue`): el formato de IUE es inconsistente entre sedes y el
    Poder Judicial escribe la misma con ceros a la izquierda y sin ellos
    así que comparar las cadenas perdería la mitad de las
    apariciones. Es la misma razón por la que existe `variantes_iue`.

    No hay zona, y no es un hueco que haya que llenar: la zona existe para que
    alguien pueda descartar un homónimo —si el nombre salió en la carátula, en
    el tramo donde el juzgado nombra a las partes, o de paso en el texto— y una
    IUE no tiene homónimos. Decir «apareció en la carátula» de un número de
    expediente no agrega nada y afirmaría que ese dato significa algo que no
    significa.

    El orden es el de la publicación, sin ordenar por calidad: sin zonas no hay
    nada que poner primero.

    Una IUE que no se puede leer no encuentra nada, en vez de encontrar todo:
    con la clave en `None` la comparación sería `None == None` para cada entrada
    sin IUE reconocible, y la página mostraría edictos de terceros. Lo sostiene
    un test.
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


# La carátula de una entrada.
# Va entre un marcador y la IUE. Los tres marcadores son los
# fijos, y valen en todos los tipos: «autos caratulados:»,
# «dictada en autos:» y «Turno en autos:». Con los dos primeros solos se perderían
# las incapacidades, que usan el tercero. SIN MARCADOR, la carátula es lo
# que queda justo antes de la IUE —así se escriben las sucesiones y los
# divorcios, y así salen las disoluciones de sociedades conyugales—, y se acepta
# solo si es corta: en los tipos con cuerpo largo, lo de antes de la IUE es
# texto, no una carátula. Casi todas las entradas tienen carátula. Una
# entrada sin carátula no se pierde: se busca igual, por cercanía.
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


# El precomputado de una publicación.
# Es el documento en forma más rápida: las entradas ya partidas, con sus palabras
# normalizadas y su texto, entrada por entrada y en el orden de la publicación.
# **No hay ninguna clave de palabra ni de nombre a entradas**: para saber si
# alguien aparece hay que recorrerlo todo. La nota de
# `Entrada.formas` tiene el argumento entero.
# Qué ahorra: partir en entradas y calcular las formas es la mayor parte de una
# búsqueda, y volver a tokenizar cada entrada al comparar es buena parte del resto;
# sin las dos, la búsqueda queda por debajo del objetivo de 30 a 40 s.
# El texto va adentro y no un desplazamiento al `.txt`, y el motivo es cómo falla
# cada forma: si el `.txt` se regenera y el precomputado no, con el texto adentro
# el peor caso es mostrar la extracción vieja **de esa misma entrada**
# —desactualizada y coherente—; con desplazamientos vencidos los saltos caen en
# cualquier lado y puede mostrarse **la entrada de otra persona**, que es
# exactamente lo que R1 y R8 existen para que no pase. Y sale más barato: leer no
# escala con los bytes sino con las entradas, así que el texto cuesta menos que el
# guardia de frescura que los desplazamientos necesitarían.
# Y no hay guardia por tamaño y fecha: es el mecanismo con el que Python decide si
# un `.pyc` sigue sirviendo, y falla en silencio cuando dos archivos coinciden en los dos.
# La duplicación del texto está gobernada, no tapada: el `.txt` y el precomputado
# se generan juntos en el mismo paso de la tanda y la rotación se los lleva
# juntos, como al `.txt` con su PDF. Y el consumidor caliente pasa
# a ser uno solo: la búsqueda no lee el `.txt`.
# Una línea por entrada, campos con tabulador. El formato es magro a propósito:
# con JSON el mismo contenido pesa más y se lee más lento.
_SEP, _NL = "\t", "\\n"
_CAMPOS = ("edicto", "aviso", "ultima", "tipo", "primera",
           "pagina_desde", "pagina_hasta")


def _escapar(texto):
    # Los retornos de carro se normalizan antes de escapar.
    # El extractor del servidor los produce, y un `\r` crudo en el archivo es
    # un fin de línea para Python en modo texto: la entrada se parte y el
    # precomputado revienta. Acá se normaliza porque un `\r` de un PDF ES un
    # salto de línea, así que lo cubre el escape de los saltos de línea.
    # Es una de dos defensas, y la otra es el lector (`archivo.lineas_de`): ésta evita
    # que el problema se escriba, y aquélla lee los archivos que ya están
    # escritos. Hacen falta las dos.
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
    """Va dando las entradas de un precomputado, sin volver a calcular nada.

    **En stream, y no es una optimización: es lo que saca el paginado por
    construcción**. La nano tiene 442 MB, y
    materializar las 105 mil entradas de la ventana empuja a swap:
    el primer recorrido paga las páginas y los siguientes no. Leyendo de a una, **nunca hay
    más de una entrada viva** y ese costo no existe.

    Y es posible porque la comparación no tiene estado entre entradas:
    `_calidad_con` mira una sola, y lo único que `buscar` ordena al final son las
    COINCIDENCIAS, que son decenas sobre cien mil. Si algún día algo necesita dos
    entradas a la vez, esto deja de valer y hay que decirlo.

    Lo que agrega para el año: el doble de publicaciones recorre el doble de
    líneas, **no ocupa el doble de memoria**, así que el costo pasa a depender
    solo del disco y de la CPU, que son lineales.

    Se pasan TODOS los campos derivados, así que `Entrada.__post_init__` no
    recalcula ninguno: ahí está el ahorro. Una línea que no tenga la forma
    esperada revienta, en vez de dar una entrada a medias que después se compara
    contra un nombre.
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


# La IUE que declara una entrada. Sale del mismo marcador
# «I.U.E.» que ubica la carátula, y de ahí se toma el número. **Casi todas las
# entradas la traen legible**, y algunas traen más de un número con forma de IUE —un edicto
# que nombra otro expediente—, así que se toma **el que sigue al marcador** y no
# el primero del texto: el marcador es lo que dice cuál es la del edicto.
# Qué es una IUE lo define `bot.comandos`, y no se reescribe acá: una segunda
# definición sería otra idea de la misma cosa, y la que decidiría sería la del
# taller y no la que la persona escribe.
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
    """El índice por IUE de una publicación, listo para escribir.

    Una línea por entrada que declara su IUE: la IUE y en qué línea del `.pre`
    está. **no lleva ningún nombre, y ese es el punto**: el camino por número de
    expediente —el que la propia persona declara— encuentra lo suyo sin leer los
    nombres de miles de terceros, que es lo que pasaría recorriendo el `.pre`.
    Es mucho más chico que el `.pre`.

    No es un índice por nombre y no se parece a uno: sin una IUE dada no se puede
    preguntar nada, igual que la búsqueda sin un nombre dado (R8).
    """
    lineas = []
    for n, e in enumerate(entradas_de_la_publicacion):
        iue = iue_de(e.texto)
        if iue:
            lineas.append(f"{iue}{_SEP}{n}")
    return "\n".join(lineas)


def huella_de(entrada):
    """El identificador de una entrada, para verificar una línea guardada.

    QUÉ IDENTIFICA: el número de edicto y la IUE que la entrada declara. Dos
    apariciones del MISMO edicto —que es lo normal, porque se publica diez días
    hábiles— dan la misma huella, y dos edictos distintos del mismo expediente
    dan huellas distintas. Es la misma unidad que agrupa `resultado_edictos`.

    **Es un hash y no el par en claro, y no es una formalidad:** para el camino
    por nombre, guardar la IUE al lado de un nombre declarado es exactamente lo
    que R8, extensión marca «NO, y no cambia». El hash no se puede invertir sin
    tener ya la entrada, o sea sin tener el archivo y la línea.

    **Y de acá sale el número sin ninguna columna más**: «cuántos edictos» son las huellas distintas del
    aviso, porque dos coincidencias del mismo edicto comparten la suya.

    Sin IUE legible la huella es solo del número de edicto, y alcanza: lo que
    tiene que detectar es que la línea guardada apunte a OTRA entrada, y el
    número de edicto ya lo hace dentro de una publicación. Son muy pocas
    entradas, y ninguna llega por el camino por IUE, que las encuentra
    justamente por la que declaran.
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
    """{línea: entrada} de las líneas pedidas del precomputado. Las que no
    llegan no están en el resultado.

    **Saltea sin parsear, y eso es la decisión**: cuenta líneas y parsea solo las
    pedidas, en vez de armar una `Entrada` por cada línea hasta la pedida (cientos
    de entradas de terceros para leer la del medio). Saltear es varias veces más
    rápido.

    Y el motivo no es la velocidad: es que no lee ni una entrada de un tercero, que es
    la propiedad por la que existe el índice por IUE (R8) y la que
    esto extiende al camino por nombre.

    **Es la única forma de leer una línea, a propósito**: dos formas de leer
    una línea son dos numeraciones que pueden derivar, y la del `.iue` ya
    guardado es esta.

    **La numeración es la de `leer_precomputado`, que saltea las vacías**, y por
    eso acá se saltean igual: contar líneas del archivo daría otra entrada, y
    mostrar la entrada de otra persona es exactamente lo que la huella existe
    para impedir.

    Una sola pasada para todas las pedidas, y corta cuando ya las tiene: pedir
    la entrada 2 de una publicación de ochocientas no lee las otras.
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
    """La forma con la que se comparan dos IUE, o None si no es una.

    **Sin los ceros a la izquierda de la sede ni del número**, porque el formato
    del Poder Judicial es inconsistente entre sedes: el mismo
    expediente puede venir `0002-088888/2088` en el edicto y `2-88888/2088` de
    boca de la persona, y un falso negativo en edictos puede ser un plazo
    corriendo.

    Quitar los ceros no une nada que la fuente tenga separado (ninguna clave tiene
    dos grafías distintas); lo que resuelve es el otro lado, el de la IUE
    que declara la persona. Y todas las líneas del índice matchean el patrón:
    ninguna queda afuera.

    Por qué no alcanzan las otras dos: `canonizar_iue` normaliza los espacios
    y no toca los ceros, y `variantes_iue` saca los de la SEDE y no los del
    número. Las dos siguen siendo lo que son —el parser y el cliente del web
    service—; esto es una tercera pregunta: si dos IUE son el mismo expediente.

    **Si otro camino necesita comparar dos IUE, esta función se mueve, no se
    copia**. Hoy la usa solo el cruce de edictos.
    """
    m = _RE_CLAVE_IUE.match((iue or "").strip())
    if not m:
        return None
    return f"{int(m[1])}-{int(m[2])}/{m[3]}"


def buscar_iues(lineas_del_indice, iues):
    """{la IUE como la pidieron: [líneas del precomputado]}, solo de las que están.

    La pieza que las dos fuentes de IUE necesitan igual: no depende de cuál
    de las dos las da.

    **Es el camino que no lee los nombres de miles de terceros** (R8). El `.iue` no trae un solo nombre y es mucho más chico que el `.pre` con
    todos, así que el cruce se hace sobre el índice y el `.pre` se abre solo en
    las líneas que coincidieron. Al revés que el texto y el precomputado, este
    derivado **reduce** lo que se lee.

    **No es un índice por nombre y no se parece a uno:** sin una IUE dada no se
    puede preguntar nada, y la IUE la declara la propia persona (R8).

    **Devuelve la IUE como la pidieron y no la clave**, para que quien llama no
    tenga que traducir de vuelta: la clave es de la comparación y no un dato que
    se le muestre a nadie.

    El costo es recorrer los índices y **no crece con la lista de IUE**, que
    es la propiedad que hace que esto no se pague por persona (R8). Crece con la IUE
    más repetida del año.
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
    """(cuántas búsquedas hacia atrás le quedan, cuándo se libera una).

    `hechas` son los momentos de las que ya hizo, de la más vieja a la más nueva.
    La fecha sale de lo guardado, igual que el tope de cambios de nombre: con N
    en la ventana y un techo de M, se vuelve a poder cuando sale de la ventana la
    número N-M+1 contando desde la más vieja. Es `None` cuando todavía quedan.

    Con el conteo por encima del techo —que pasa al cambiar de tramo— devuelve
    cero y su fecha, NUNCA un número negativo: la persona lee «no te quedan» con
    el día en que vuelve.

    Y un caso que se lee como bug y es diseño, con su test:
    una cuenta vieja cuya única búsqueda ya salió de la ventana **recupera el
    techo entero de SU tramo**, no el del primero. La edad sigue avanzando: que la
    ventana se vacíe devuelve el cupo, no la juventud de la cuenta. Quien vea «una
    cuenta de un año con el techo lleno de nuevo» está viendo esto, y el techo que
    recupera es el chico.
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
# ancho del PDF; una más corta es un corte de verdad.
FRACCION_LINEA_LLENA = 0.75


def reflujo(texto):
    """El texto de una entrada sin los cortes de la maquetación del PDF.

    Con los saltos del PDF, el navegador además envolvería cada línea y quedarían
    renglones partidos a la mitad. Esos saltos son del ANCHO de la columna del PDF, no del
    documento: una línea que viene casi llena se une con la siguiente, y una
    corta —el juzgado, "EDICTO", la línea de fecha— queda como está. Es la misma
    señal que usa `telegram.api.reflow` con los textos del correo.

    NO ARREGLA las palabras que la extracción pegó ("Prescripcióndel"): eso viene
    así del PDF, y separarlas sería adivinar.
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
    """El texto de la entrada sin la firma, o None si no hay un corte confiable.

    Se corta en la ÚLTIMA línea de fecha, que queda. Se acepta solo si lo que
    viene después es corto y es una firma confiable (`_firma_confiable`). Con
    cualquier otra forma (sin fecha, una firma larga, un texto con mayúsculas y
    sin cargo) devuelve None, y la página no muestra el texto: mostrar de menos
    es barato, mostrar el nombre de una funcionaria en una página nuestra, no.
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

"""B128: la página de cada coincidencia, y nada más que la página.

La página del resultado extraía las 213 páginas de cada publicación para
encontrar una entrada que está en una o dos. La tanda ahora guarda, por cada
publicación donde hubo coincidencia, la página donde empieza y la página donde
termina, y la página lee solo esas.

LO QUE ESTO NO PUEDE HACER es agregar un dato sobre la persona o sobre la
coincidencia (R8). Por eso la fila de `edictos_avisos` tiene una lista cerrada de
columnas, y lo que sale de la coincidencia son tres: publicación, fecha y página.
Textos inventados (R5).
"""

import io
import re
from pathlib import Path

import pytest

import edictos
import resultado_edictos

RAIZ = Path(__file__).resolve().parent.parent

# LAS COLUMNAS DE `edictos_avisos`, CADA UNA CON LO QUE ES. Una columna nueva pone
# rojo este test, y entrar a la lista es una decisión que se escribe acá.
COLUMNAS_PERMITIDAS = {
    # del aviso, no de la coincidencia
    "id": "identificador",
    "usuario_id": "a quién",
    "destino_id": "por dónde",
    # MIGRACIÓN 019 (26/09/2026): de qué expediente es este aviso, para poder
    # apagar los edictos por expediente. **ENTRA A LA LISTA CON SU MOTIVO Y
    # ACOTADA** (14.3: ampliar la lista de permitidos de un test de seguridad lo
    # desactiva sin que se note, así que lo nuevo entra con una aserción que lo
    # limite). Lo que dice es de qué expediente, **que la propia persona declaró
    # al darlo de alta**, y nada de la coincidencia: ni el nombre, ni la IUE del
    # edicto, ni qué entrada. Es nullable porque un aviso de una búsqueda POR
    # NOMBRE no es de ningún expediente, y ahí `null` es el dato correcto.
    # Que sea una referencia a `suscripciones` y no un texto es lo que hace que
    # no pueda cargar otra cosa: lo exige
    # `test_la_columna_del_expediente_no_puede_cargar_nada_mas`.
    "suscripcion_id": "de qué expediente, o null si es de una búsqueda por nombre",
    # MIGRACIÓN 027 (B269 etapa 5, 07/10/2026): de qué NOMBRE VIGILADO es este
    # aviso, la otra mitad de `suscripcion_id`. **ENTRA A LA LISTA CON SU MOTIVO
    # Y ACOTADA** (14.3), y el motivo lo da la decisión (5) del responsable:
    # con dos nombres por cuenta, la página del resultado tiene que saber cuál
    # buscar adentro de la publicación y borrar uno tiene que llevarse SUS
    # enlaces y no los del otro. **No guarda el nombre, ni la IUE, ni qué entrada
    # coincidió**: es un entero que referencia la fila que la persona declaró, y
    # la fila del aviso ya existe solo si hubo una coincidencia, así que el
    # número agrega cuál de sus dos nombres, no si la hubo. Lo exige
    # `test_la_columna_del_nombre_no_puede_cargar_nada_mas`.
    "seguimiento_id": "de qué nombre vigilado, o null si es de un expediente",
    "motivo": "rastreo o nuevo",
    "estado": "del envío",
    "intentos": "del envío",
    "proximo_intento_at": "del envío",
    "proveedor_id": "del envío",
    "error": "del envío",
    # B266 (24/09/2026): cuántas veces se volvió a mandar el enlace de ESTE
    # aviso. ES DEL ENVÍO Y NO DE LA COINCIDENCIA: un entero que cuenta mensajes
    # que salieron, y no dice nada de la persona ni de lo que se encontró. Hace
    # falta para que el mensaje del reenvío sea el del reenvío y no el de una
    # búsqueda que terminó (14.5), y para acotar cuántos salen.
    "reenvios": "del envío",
    "creado_at": "cuándo se creó",
    # de lo que cubrió la lectura, que no dice nada de ninguna entrada
    "publicacion_desde": "rango leído",
    "publicacion_hasta": "rango leído",
    "fecha_desde": "rango leído",
    "fecha_hasta": "rango leído",
    "dias_sin_leer": "rango leído",
    "publicaciones_leidas": "cuántas se leyeron",
    # LO QUE SALE DE LA COINCIDENCIA: publicación, fecha y página. Nada más.
    "publicaciones": "coincidencia: publicación",
    "fechas": "coincidencia: fecha",
    "paginas_desde": "coincidencia: página",
    "paginas_hasta": "coincidencia: página",
    # B307 (03/10/2026): la LÍNEA del precomputado y su HUELLA. Las dos son de la
    # coincidencia, así que entran acá y no entre las del aviso, y la ampliación
    # de esta lista va con lo que 14.3 exige: una aserción que acote lo nuevo.
    #
    # LA LÍNEA es la misma clase de dato que la página —una posición en un
    # documento público, sin ningún nombre— y el `.iue` ya la guarda en disco
    # desde el 27/09. LA HUELLA es un hash, y lo que la vuelve necesaria es que
    # una regeneración del `.pre` corre las líneas: sin verificar, una línea
    # corrida muestra la entrada de otra persona.
    "lineas": "coincidencia: línea",
    "huellas": "coincidencia: huella",
}
DE_LA_COINCIDENCIA = {c for c, que in COLUMNAS_PERMITIDAS.items()
                      if que.startswith("coincidencia:")}


def _columnas_del_esquema():
    texto = (RAIZ / "db" / "schema.sql").read_text(encoding="utf-8")
    bloque = re.search(r"create table edictos_avisos \((.*?)\n\);", texto, re.S).group(1)
    sin_comentarios = re.sub(r"--[^\n]*", "", bloque)
    # Una columna va con dos espacios de sangría; la continuación de un check, con más.
    return {m.group(1) for m in re.finditer(r"^ {2}([a-z_]+) ", sin_comentarios, re.M)
            if m.group(1) not in ("check", "constraint")}


def test_la_fila_del_aviso_no_tiene_ninguna_columna_fuera_de_la_lista():
    """Si en la fila aparece cualquier cosa que no sea publicación, fecha y
    página de la coincidencia —o lo que ya estaba del aviso—, esto se pone rojo."""
    assert _columnas_del_esquema() == set(COLUMNAS_PERMITIDAS)


def test_de_la_coincidencia_solo_salen_publicacion_fecha_pagina_y_la_linea():
    """LA LÍNEA Y LA HUELLA ENTRARON EL 03/10/2026 (B307), y ampliar una lista de
    permitidos la desactiva sin que se note (14.3), así que la ampliación va con
    las dos aserciones que acotan lo nuevo: `test_la_huella_es_un_hash_y_no_la_iue`
    y `test_la_linea_es_una_posicion_y_no_un_texto`, abajo."""
    assert {COLUMNAS_PERMITIDAS[c].split(": ")[1] for c in DE_LA_COINCIDENCIA} == {
        "publicación", "fecha", "página", "línea", "huella"}


def test_la_linea_es_una_posicion_y_no_un_texto():
    """LO QUE ACOTA LA COLUMNA NUEVA: `int[]`, así que no puede cargar el texto
    de la entrada ni un nombre. Es la misma aserción que sostiene a
    `paginas_desde` desde B128: el tipo es lo que impide que mañana alguien le
    asigne otra cosa (14.3)."""
    texto = (RAIZ / "db" / "schema.sql").read_text(encoding="utf-8")
    bloque = re.search(r"create table edictos_avisos \((.*?)\n\);", texto, re.S).group(1)
    assert re.search(r"^  lineas +int\[\],", bloque, re.M), (
        "la línea es un arreglo de enteros: una posición, no un texto")


def test_la_huella_es_un_hash_y_no_la_iue():
    """LO QUE ACOTA LA OTRA: el valor que se guarda sale de `edictos.huella_de`,
    que es un sha256 truncado. **Para el camino por nombre, la IUE al lado de un
    nombre declarado es lo que R8, extensión marca «NO, y no cambia»**, así que
    acá se ejerce que lo guardado no la contenga ni la deje leer.

    SE EJERCE EL EFECTO Y NO LA DECLARACIÓN (14.3): se calcula la huella de una
    entrada con una IUE conocida y se busca la IUE adentro."""
    import edictos

    iue = "999-99999/2099"
    e = edictos.Entrada(texto=f"Cítase. I.U.E. {iue} ANA INVENTADO", edicto=5,
                        aviso=1, ultima=False)
    h = edictos.huella_de(e)
    assert iue not in h and "99999" not in h and "INVENTADO" not in h.upper()
    assert re.fullmatch(r"[0-9a-f]{16}", h), "es un hash y no el par en claro"


def test_el_esquema_y_la_migracion_escriben_el_mismo_check():
    """El check de las páginas es el mismo en los dos lados: si divergen, una
    base nueva y una migrada aceptan filas distintas."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "m008", RAIZ / "db" / "migraciones" / "008_paginas_de_la_coincidencia.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    normal = lambda t: re.sub(r"\s+", " ", t).strip()
    check = normal(re.search(r"(check \(\(paginas_desde.*?\)\)\))", m.SENTENCIAS[-1],
                             re.S).group(1))
    esquema = normal((RAIZ / "db" / "schema.sql").read_text(encoding="utf-8"))
    assert check in esquema


# --- dónde está cada entrada ---------------------------------------------------

def _pagina(*partes):
    return "\n".join(partes)


PAGINAS = [
    (0, _pagina("Edictos en la", "texto de presentación basada en género.",
                "PEREZ INVENTADO, ANA. Emplázase. Edicto Nro. 11 - Aviso Nro. 1",
                "GOMEZ EJEMPLO, LUIS. Emplázase")),
    (1, _pagina("por el término de noventa días. Edicto Nro. 12 - Aviso Nro. 2",
                "SILVA FICTICIO, EVA. Emplázase. Edicto Nro. 13 - Aviso Nro. 3")),
    (2, _pagina("ROCHA INVENTADA, SARA. Emplázase. Edicto Nro. 14 - Aviso Nro. 4")),
]


def _con_paginas():
    lista = edictos.entradas("\n".join(t for _, t in PAGINAS))
    return {e.edicto: e for e in edictos.con_paginas(lista, PAGINAS)}


def test_cada_entrada_va_de_la_pagina_del_cierre_anterior_a_la_del_suyo():
    e = _con_paginas()
    assert (e[11].pagina_desde, e[11].pagina_hasta) == (0, 0)
    assert (e[12].pagina_desde, e[12].pagina_hasta) == (0, 1), "la que cruza el salto"
    assert (e[13].pagina_desde, e[13].pagina_hasta) == (1, 1)
    assert (e[14].pagina_desde, e[14].pagina_hasta) == (1, 2), \
        "si el cierre anterior es lo último de su página, se lee una de más"


def test_un_cierre_partido_por_el_salto_deja_la_entrada_sin_pagina():
    paginas = [(0, "PEREZ INVENTADO, ANA. Edicto Nro. 11 - Aviso"),
               (1, "Nro. 1\nGOMEZ EJEMPLO, LUIS. Edicto Nro. 12 - Aviso Nro. 2")]
    lista = edictos.entradas("\n".join(t for _, t in paginas))
    e = {x.edicto: x for x in edictos.con_paginas(lista, paginas)}
    assert e[11].pagina_desde is None and e[11].pagina_hasta is None
    assert (e[12].pagina_desde, e[12].pagina_hasta) == (0, 1)


def test_el_rango_cubre_todas_las_coincidencias_o_ninguna():
    e = _con_paginas()
    assert edictos.rango_de_paginas([e[12], e[14]]) == (0, 2)
    sin = edictos.Entrada("X. Edicto Nro. 9 - Aviso Nro. 9", 9, 9, False)
    assert edictos.rango_de_paginas([e[12], sin]) is None, \
        "una sin ubicar obliga a leer la publicación entera"
    assert edictos.rango_de_paginas([]) is None


def test_la_pagina_no_cambia_si_la_entrada_es_igual():
    """La página no entra en la igualdad de la entrada: dos lecturas de la misma
    publicación, una con páginas y otra sin, dan las mismas entradas."""
    e = _con_paginas()[13]
    assert e == edictos.Entrada(e.texto, e.edicto, e.aviso, e.ultima)


def test_leer_solo_esas_paginas_extrae_solo_esas():
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(6):
        w.add_blank_page(width=100, height=100)
    buf = io.BytesIO()
    w.write(buf)
    datos = buf.getvalue()
    assert [n for n, _ in edictos.paginas_de_pdf(datos)] == [0, 1, 2, 3, 4, 5]
    assert [n for n, _ in edictos.paginas_de_pdf(datos, solo=(2, 3))] == [2, 3]
    assert [n for n, _ in edictos.paginas_de_pdf(datos, solo=(4, 99))] == [4, 5]


# --- la página del resultado -------------------------------------------------------

def test_la_pagina_lee_solo_el_rango_guardado(monkeypatch):
    pedidas = []

    def texto(datos, solo=None):
        pedidas.append(solo)
        return "\n".join(t for n, t in PAGINAS if solo is None or solo[0] <= n <= solo[1])

    monkeypatch.setattr(edictos, "texto_de_pdf", texto)
    fichas, total = resultado_edictos.fichas(b"", None, 1, edictos.PorNombre("Silva Ficticio", "Eva"),
                                             paginas=(1, 1))
    assert pedidas == [(1, 1)] and total == 1 and fichas[0].edicto == 13


def test_si_en_el_rango_no_aparece_se_lee_la_publicacion_entera(monkeypatch):
    """Un rango equivocado no puede esconder un edicto (14.1)."""
    pedidas = []

    def texto(datos, solo=None):
        pedidas.append(solo)
        return "\n".join(t for n, t in PAGINAS if solo is None or solo[0] <= n <= solo[1])

    monkeypatch.setattr(edictos, "texto_de_pdf", texto)
    fichas, total = resultado_edictos.fichas(b"", None, 1, edictos.PorNombre("Rocha Inventada", "Sara"),
                                             paginas=(0, 0))
    assert pedidas == [(0, 0), None] and total == 1 and fichas[0].edicto == 14


def test_una_entrada_cortada_en_el_borde_no_coincide_de_mas():
    """El rango empieza en la página del cierre anterior, así que arriba queda la
    cola de otra entrada. Una cola tiene menos palabras que la entrada entera: si
    la entera no coincide, la cola tampoco."""
    solo_pagina_1 = PAGINAS[1][1]
    fichas, total = resultado_edictos.fichas_de_texto(solo_pagina_1, None, 1,
                                                      edictos.PorNombre("Gomez Ejemplo", "Luis"))
    assert total == 0, "la cola del 12 no trae el nombre, que quedó en la página anterior"


# EL TEXTO SALE DE PDFIUM Y LOS TÍTULOS DE pypdf (B248, 22/09/2026, decisión del
# responsable).
def test_el_texto_de_una_pagina_sale_del_extractor_rapido(monkeypatch):
    """Lo que la página trae es lo que devolvió PDFium: si esto se rompiera sin
    que nada falle, volveríamos a tardar cinco veces más sin enterarnos."""
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(width=100, height=100)
    buf = io.BytesIO()
    w.write(buf)
    datos = buf.getvalue()
    monkeypatch.setattr(edictos, "_texto_con_pdfium",
                        lambda d, r: {i: f"pagina {i}" for i in r})
    assert edictos.paginas_de_pdf(datos) == [(0, "pagina 0"), (1, "pagina 1"),
                                             (2, "pagina 2")]


def test_una_pagina_que_el_extractor_rapido_no_puede_leer_vuelve_por_pypdf(monkeypatch):
    """Un texto de menos es una entrada que no encontramos, que es la falla más
    cara (sección 5): la página que PDFium no devuelve se extrae como siempre."""
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(2):
        w.add_blank_page(width=100, height=100)
    buf = io.BytesIO()
    w.write(buf)
    datos = buf.getvalue()
    monkeypatch.setattr(edictos, "_texto_con_pdfium", lambda d, r: {0: "la rápida"})
    vistas = []
    monkeypatch.setattr(edictos, "_texto_de_pagina",
                        lambda p: vistas.append(p) or "la de siempre")
    assert edictos.paginas_de_pdf(datos) == [(0, "la rápida"), (1, "la de siempre")]
    assert len(vistas) == 1


def test_el_extractor_rapido_no_revienta_con_algo_que_no_es_un_pdf():
    assert edictos._texto_con_pdfium(b"esto no es un PDF", range(3)) == {}


def test_la_columna_del_nombre_no_puede_cargar_nada_mas():
    """La columna de la migración 027 entró a la lista cerrada, así que lleva su
    aserción que la limita (14.3), igual que la del expediente.

    Un `bigint` que referencia `edictos_seguimientos` **no puede cargar un nombre
    ni una IUE**, que es lo que R8 no deja guardar acá, y con `on delete cascade`
    borrar el nombre se lleva sus avisos: es lo que hace que «dejar de vigilar»
    cumpla lo que su texto dice. Si algún día alguien la cambia a `text` para
    «guardar el alias», este test se pone rojo.
    """
    sql = (RAIZ / "db" / "schema.sql").read_text(encoding="utf-8")
    bloque = sql.split("create table edictos_avisos")[1].split("\n);")[0]
    sin_comentarios = re.sub(r"--[^\n]*", "", bloque)
    columna = re.search(r"^ {2}seguimiento_id\s+(.*?),\n {2}\S", sin_comentarios + "\n  x",
                        re.S | re.M)
    assert columna, "la columna del nombre no está"
    definicion = " ".join(columna.group(1).split())
    assert definicion.startswith("bigint"), definicion
    assert "references edictos_seguimientos(id)" in definicion, definicion
    assert "on delete cascade" in definicion, (
        "un aviso de un nombre que ya no se vigila queda huérfano")


def test_la_columna_del_expediente_no_puede_cargar_nada_mas():
    """La columna de la migración 019 entró a la lista cerrada, así que lleva su
    aserción que la limita (14.3).

    Un `bigint` que referencia `suscripciones` **no puede cargar un nombre ni una
    IUE**, que es lo que R8 no deja guardar acá. Si algún día alguien la cambia a
    `text` para "guardar el alias", este test se pone rojo.
    """
    sql = (RAIZ / "db" / "schema.sql").read_text(encoding="utf-8")
    fila = [l for l in sql.splitlines() if l.strip().startswith("suscripcion_id")
            and "edictos" not in l]
    bloque = sql.split("create table edictos_avisos")[1].split(");")[0]
    linea = [l.strip() for l in bloque.splitlines()
             if l.strip().startswith("suscripcion_id")]
    assert len(linea) == 1, "la columna del expediente no está una sola vez"
    assert linea[0].startswith("suscripcion_id     bigint references suscripciones(id)"), linea[0]
    assert "on delete cascade" in linea[0], "un aviso de un expediente que ya no se sigue queda huérfano"


def test_pdfium_nunca_corre_en_dos_hilos_a_la_vez(monkeypatch):
    """B403 (18/10/2026): PDFium no es seguro entre hilos y un worker de producción murió con
    SIGSEGV en `libpdfium.so`. Con un PDFium falso que cuenta cuántos hilos hay adentro, dos
    lecturas simultáneas no pueden coincidir."""
    import threading
    import time

    adentro, maximo, cerrojo = [0], [0], threading.Lock()

    class Pagina:
        def get_textpage(self):
            return self

        def get_text_range(self):
            with cerrojo:
                adentro[0] += 1
                maximo[0] = max(maximo[0], adentro[0])
            time.sleep(0.05)
            with cerrojo:
                adentro[0] -= 1
            return "texto"

    class Documento:
        def __init__(self, datos):
            pass

        def __getitem__(self, i):
            return Pagina()

        def close(self):
            pass

    monkeypatch.setattr(edictos.pypdfium2, "PdfDocument", Documento)
    hilos = [threading.Thread(target=edictos._texto_con_pdfium, args=(b"x", range(2))) for _ in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(10)
    assert maximo[0] == 1, f"{maximo[0]} hilos a la vez dentro de PDFium"

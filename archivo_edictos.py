"""El archivo de publicaciones de edictos (R8).
Baja la publicación diaria del Poder Judicial y guarda el PDF con tres derivados: su texto, las entradas partidas y un índice
IUE→línea sin nombres. R8 prohíbe indexar por nombre, no archivar, y así no se piden los mismos PDF todos los días. El mismo
proceso reintenta los días que fallaron y rota lo viejo.
Cada día queda, según lo que contestó el Poder Judicial (hay publicaciones en feria), como sin publicación, leída o no leída (el
único hueco). El número correlativo y el calendario son controles que solo se cuentan para el resumen.
El llenado inicial (`python -m archivo_edictos llenar`) lo ejecuta una persona, fuera del horario judicial, en tandas de
`politicas.MAX_PUBLICACIONES_LLENADO_POR_NOCHE`, de lo nuevo a lo viejo; mientras falte, la tanda no da ningún rastreo por
hecho.
No corre con la ventana sin fijar (`politicas.VENTANA_EDICTOS_FIJADA`). Lo lanzan `expe-edictos.timer` y
`expe-edictos-noche.timer`. La bajada, la rotación y la tanda comparten un candado de Postgres.
"""

import argparse
import io
import json
import logging
import os
import re
import sys
import time
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import calendario
import fuentes_pj
import lenguaje
import genexus
import maquina
import edictos
import pdf_acotado
import metricas
import politicas
from scripts import consulta_expedientes as pj

log = logging.getLogger("archivo_edictos")

URL = "https://edictos.poderjudicial.gub.uy/edictos/servlet/edictos.frontend.verpublicaciones"
URL_PDF = "https://sigesartools.poderjudicial.gub.uy/getPDFCEVU.php?id="

SIN_PUBLICACION, LEIDA, NO_LEIDA = "sin_publicacion", "leida", "no_leida"
_METRICA = {LEIDA: metricas.EDICTOS_LEIDAS,
            SIN_PUBLICACION: metricas.EDICTOS_SIN_PUBLICACION,
            NO_LEIDA: metricas.EDICTOS_NO_LEIDAS}

_ENLACE = re.compile(r"getPDFCEVU\.php\?id=([A-Za-z0-9%=_\-]+)")
_NUMERO = re.compile(r"Publicacion_(\d+)")
_ARCHIVO = re.compile(r"^(\d{4}-\d{2}-\d{2})\.(pdf|txt|pre|iue)$")


def directorio():
    """Dónde van los PDF. Fuera del repo: `local/` no se sube ni se despliega."""
    return Path(os.environ.get("EDICTOS_ARCHIVO", "local/edictos"))


def inicio_ventana(hoy, dias_ventana=None):
    """El primer día de una ventana (por defecto, la del archivo). Va como parámetro porque quien lee por nombre pasa
    `politicas.DIAS_NOMBRE_EDICTOS` y la bajada usa `DIAS_ARCHIVO_EDICTOS`.
    """
    return hoy - timedelta(days=politicas.DIAS_ARCHIVO_EDICTOS
                           if dias_ventana is None else dias_ventana)


def ventana_cubierta(dias, hoy, dias_ventana=None):
    """Si cada día de la ventana hasta anteayer tiene su estado en `dias`. La usan la tanda y el bot, para que haya una sola idea
    de «completo». Hasta anteayer porque un día sin publicación no se registra hasta que termina.
    """
    desde = inicio_ventana(hoy, dias_ventana)
    ayer = hoy - timedelta(days=1)
    return all(desde + timedelta(days=i) in dias for i in range((ayer - desde).days))


def ruta(carpeta, fecha):
    return Path(carpeta) / f"{fecha:%Y-%m-%d}.pdf"


def ruta_texto(carpeta, fecha):
    """El texto ya extraído de esa publicación. Vive al lado del PDF y se borra con él."""
    return Path(carpeta) / f"{fecha:%Y-%m-%d}.txt"


def ruta_precomputado(carpeta, fecha):
    """Las entradas ya partidas y con sus formas.

    Vive al lado del PDF y del texto, y se borra con ellos: los tres se generan
    en la misma corrida y la rotación se los lleva juntos, que es lo que hace que
    la duplicación del texto no pueda divergir. Sin él, la búsqueda sobre el
    archivo completo tarda decenas de segundos; con él, uno o dos.
    """
    return Path(carpeta) / f"{fecha:%Y-%m-%d}.pre"


def ruta_indice_iue(carpeta, fecha):
    """Qué IUE declara cada entrada, y en qué línea del precomputado está.

    El cuarto archivo de la misma corrida, y se va con los otros tres. Existe
    para que el camino por número de expediente no tenga que recorrer el `.pre`,
    que lleva los nombres: es mucho más chico y no tiene ninguno.
    """
    return Path(carpeta) / f"{fecha:%Y-%m-%d}.iue"


class Cliente:
    """La consulta por fecha de la página de publicaciones. Nunca lanza.

    Es el evento AJAX de GeneXus, con `X-GXAUTH-TOKEN`. La marca de la dirección
    va sin cifrar, que anda igual y ahorra la dependencia.
    """

    def __init__(self, session, pausa=politicas.SEGUNDOS_PAUSA_EDICTOS,
                 dormir=time.sleep):
        self.session, self.pausa, self.dormir = session, pausa, dormir
        self._estado = None
        # Cuántos pedidos le hizo este cliente al poder judicial.
        # Lo cuenta él y no una constante de quien llama, porque el número varía:
        # la página del estado se pide una sola vez por cliente, y un día sin
        # publicación no pide el PDF. Un número supuesto sería otra métrica que
        # mide otra cosa.
        self.pedidos = 0
        # De qué tipo fue la última falla (`fuentes_pj`), para quien registra el estado.
        self.ultimo_tipo = None

    def _falla(self, tipo):
        self.ultimo_tipo = tipo
        return NO_LEIDA, None, None

    def _pedir(self, metodo, *args, **kw):
        self.pedidos += 1
        return metodo(*args, **kw)

    def _encabezados(self):
        return {"User-Agent": pj.HEADERS_BASE["User-Agent"]}

    def publicacion(self, fecha):
        """(estado, número de publicación, bytes del PDF)."""
        self.ultimo_tipo = None  # La falla de ESTA consulta, no la de una anterior
        try:
            if self._estado is None:
                pagina = self._pedir(self.session.get, URL,
                                     headers=self._encabezados(), timeout=30)
                self._estado = genexus.estado_de(pagina.text)
                if self._estado is None:
                    log.warning("edictos: la página de publicaciones no trajo estado")
                    return self._falla(fuentes_pj.desde_texto(pagina.text))
                self.dormir(self.pausa)
            encabezados = dict(self._encabezados(), **{
                "GxAjaxRequest": "1", "Content-Type": "application/json",
                "AJAX_SECURITY_TOKEN": self._estado.get("AJAX_SECURITY_TOKEN", ""),
                "X-GXAUTH-TOKEN": self._estado.get("GX_AUTH_FRONTEND.VERPUBLICACIONES", ""),
                "Referer": URL})
            cuerpo = {"MPage": False, "cmpCtx": "",
                      "parms": [f"{fecha:%Y/%m/%d} 00:00:00"], "hsh": [],
                      "objClass": "frontend.verpublicaciones", "pkgName": "edictos",
                      "events": ["VFECHAFILTRO.ISVALID"], "grids": {}}
            r = self._pedir(
                self.session.post,
                f"{URL}?gxfullajaxEvt,gx-no-cache={int(time.time() * 1000)}",
                data=json.dumps(cuerpo), headers=encabezados, timeout=30)
            if r.status_code != 200:
                # Una sesión vencida contesta 401: la próxima vuelve a cargar la página.
                self._estado = None
                log.warning("edictos: la consulta del %s contestó %s", fecha, r.status_code)
                return self._falla(fuentes_pj.desde_texto(r.text))
            # "Sin publicación" solo con una respuesta que se reconoce. Una página
            # de error con 200 no trae el enlace, y tomarla por "no hubo" taparía
            # el hueco.
            try:
                respuesta = r.json()
            except ValueError:
                log.warning("edictos: la consulta del %s no devolvió lo esperado", fecha)
                return self._falla(fuentes_pj.desde_texto(r.text))
            if not isinstance(respuesta, dict) or "gxProps" not in respuesta:
                log.warning("edictos: la consulta del %s no devolvió lo esperado", fecha)
                return self._falla(fuentes_pj.ERROR)
            enlaces = _ENLACE.findall(r.text)
            if not enlaces:
                return SIN_PUBLICACION, None, None
            self.dormir(self.pausa)
            # CON TECHO: `stream=True` y `contenido_acotado`, que corta al pasar `MAX_BYTES_PDF_EDICTO`. Pasarse levanta
            # `PdfDemasiadoGrande`, que el `except` de abajo trata como una publicación no leída (log de clase, sin contenido).
            pdf = self._pedir(self.session.get, URL_PDF + enlaces[0],
                              headers=self._encabezados(), timeout=90, stream=True)
            contenido = pdf_acotado.contenido_acotado(pdf) if pdf.status_code == 200 else b""
            if pdf.status_code != 200 or not contenido.startswith(b"%PDF"):
                log.warning("edictos: el PDF del %s no se pudo bajar", fecha)
                return self._falla(fuentes_pj.ERROR)
            m = _NUMERO.search(pdf.headers.get("Content-Disposition", ""))
            return LEIDA, (int(m.group(1)) if m else None), contenido
        except Exception as e:
            log.warning("edictos: no se pudo leer la publicación del %s: %s",
                        fecha, type(e).__name__)
            return self._falla(fuentes_pj.clasificar_excepcion(e))


def se_puede_abrir(datos):
    """Si el PDF abre y tiene páginas. Un PDF que no abre es un día sin leer."""
    try:
        from pypdf import PdfReader
        # Y no más del techo de páginas: una publicación con más no es de las nuestras y se lee como un día sin leer.
        return 0 < len(PdfReader(io.BytesIO(datos)).pages) <= politicas.MAX_PAGINAS_PDF_EDICTO
    except Exception:
        return False


# --- La base: qué pasó con cada día ----------------------------------------------

def dias(conn, desde):
    return {fila[0]: {"estado": fila[1], "numero": fila[2], "intentos": fila[3]}
            for fila in conn.execute(
                "select fecha, estado, numero, intentos from edictos_dias"
                " where fecha >= %s", (desde,)).fetchall()}


def _registrar(conn, fecha, estado, numero=None, tamano=None, cuenta_intento=True):
    """`cuenta_intento=False` NO suma un intento a un día no leído: si el Poder Judicial dijo que
    está en mantenimiento, el día no falló por su culpa, y los `politicas.INTENTOS_DIA_EDICTOS` intentos son lo que lo da por
    perdido para siempre (`sin_reintentos`)."""
    falla = estado == "no_leida" and cuenta_intento
    conn.execute(
        """
        insert into edictos_dias (fecha, estado, numero, bytes, intentos)
        values (%s, %s, %s, %s, case when %s then 1 else 0 end)
        on conflict (fecha) do update
           set estado = excluded.estado, numero = excluded.numero,
               bytes = excluded.bytes,
               intentos = case when %s
                               then edictos_dias.intentos + 1
                               else edictos_dias.intentos end,
               actualizado_at = now()
        """, (fecha, estado, numero, tamano, falla, falla))


def _guardar(carpeta, fecha, datos):
    """El PDF tal como vino, escrito de una vez y legible solo por el proceso."""
    c = Path(carpeta)
    c.mkdir(parents=True, exist_ok=True)
    _escribir(ruta(c, fecha), datos)


def _escribir(final, datos):
    """De una vez y legible solo por el proceso: se escribe al lado y se mueve,
    así nadie lee un archivo a medias."""
    temporal = final.with_name(final.name + ".tmp")
    if isinstance(datos, str):
        # UTF-8 declarado y no el del ambiente: `write_text` sin `encoding` usa
        # `locale.getencoding`, y con el locale `C` pelado la misma línea revienta
        # con `UnicodeEncodeError` sobre cualquier ñ. El formato del archivo no
        # puede depender de la máquina.
        temporal.write_text(datos, encoding="utf-8")
    else:
        temporal.write_bytes(datos)
    os.chmod(temporal, 0o600)
    os.replace(temporal, final)


def guardar_texto(carpeta, fecha, datos, conn=None):
    """Guarda el texto extraído al lado del PDF, porque extraerlo es casi todo lo que tarda una búsqueda hacia atrás. No contradice
    R8 (los nombres ya están en el PDF); lo prohibido es el índice por nombre.
    Si extraer falla no guarda nada y devuelve False: `bajar_dia` registra el día como `no_leida` y no escribe el PDF.
    """
    try:
        paginas = edictos.paginas_de_pdf(datos)
    except Exception as e:
        log.warning("edictos: no se pudo extraer el texto del %s: %s",
                    fecha, type(e).__name__)
        return False
    c = Path(carpeta)
    c.mkdir(parents=True, exist_ok=True)
    _escribir(ruta_texto(c, fecha), edictos.texto_guardable(paginas))
    # Y los dos derivados, de las mismas páginas y en la misma corrida, por el
    # único escritor que hay.
    escribir_derivados(c, fecha, paginas, conn=conn)
    return True


def escribir_derivados(carpeta, fecha, paginas, conn=None):
    """El único escritor del `.pre` y del `.iue`. Lo usan la bajada diaria y `scripts/precomputar_edictos.py`: con dos escritores
    los archivos divergen sin que nada falle. Los dos salen de la misma lista de entradas, así la línea del índice coincide con
    la posición en el precomputado.
    """
    c = Path(carpeta)
    c.mkdir(parents=True, exist_ok=True)
    entradas = list(edictos.entradas_de_paginas(paginas))
    _escribir(ruta_precomputado(c, fecha), edictos.guardar_precomputado(entradas))
    _escribir(ruta_indice_iue(c, fecha), edictos.guardar_indice_iue(entradas))
    # El conteo del lenguaje, una vez por publicación nueva. Sin `conn` no cuenta: los scripts que regeneran derivados
    # (`precomputar_edictos.py`) no pueden contar dos veces la misma publicación. Con el interruptor apagado `registrar_seguro` no hace nada.
    if conn is not None:
        lenguaje.registrar_seguro(conn, "\n".join(e.texto for e in entradas), "edictos", True, hoy=fecha)
    return len(entradas)


_ANTERIOR = ("select fecha, numero from edictos_dias where fecha < %s and estado = 'leida'"
             " and numero is not null order by fecha desc limit 1")
_SIGUIENTE = ("select fecha, numero from edictos_dias where fecha > %s and estado = 'leida'"
              " and numero is not null order by fecha limit 1")


def _controlar_numero(conn, fecha, numero, hoy):
    """Un salto de número entre dos leídas es una publicación perdida. Se compara con las dos vecinas (el llenado va de lo nuevo a
    lo viejo) y solo cuando todos los días del medio tienen estado. Si un día sin leer del medio se lee más tarde, el salto se
    puede contar de nuevo.
    """
    if numero is None:
        return
    perdidas = 0
    for consulta, hacia in ((_ANTERIOR, 1), (_SIGUIENTE, -1)):
        vecina = conn.execute(consulta, (fecha,)).fetchone()
        if not vecina:
            continue
        desde, hasta = sorted((vecina[0], fecha))
        conocidos, sin_leer = conn.execute(
            "select count(*), count(*) filter (where estado = 'no_leida')"
            " from edictos_dias where fecha > %s and fecha < %s", (desde, hasta)).fetchone()
        if conocidos < (hasta - desde).days - 1:
            continue
        salto = (numero - vecina[1]) * hacia - 1 - sin_leer
        if salto > 0:
            log.warning("edictos: faltan %s publicaciones entre el %s y el %s",
                        salto, desde, hasta)
            perdidas += salto
    if perdidas:
        metricas.contar(conn, hoy, metricas.EDICTOS_PUBLICACIONES_PERDIDAS, perdidas)


def _comparar_calendario(conn, fecha, estado, hoy):
    """El calendario describe la actividad judicial, no la publicación: se compara
    y se cuenta, no decide."""
    if not calendario.hay_calendario(fecha):
        return
    habil = calendario.es_habil(fecha)
    if habil and estado == SIN_PUBLICACION:
        metricas.contar(conn, hoy, metricas.EDICTOS_HABIL_SIN_PUBLICACION)
    elif not habil and estado == LEIDA:
        metricas.contar(conn, hoy, metricas.EDICTOS_INHABIL_CON_PUBLICACION)


def bajar_dia(conn, cliente, carpeta, fecha, hoy):
    """Un día. Devuelve el estado registrado, o None si hoy todavía no terminó.

    Cada pedido al Poder Judicial se cuenta: la línea del resumen dice cuántos
    le hicimos, y la bajada y el llenado pasan por acá. Se cuenta acá y no en
    quien llama porque acá está el número real del cliente.
    """
    antes = cliente.pedidos
    estado, numero, datos = cliente.publicacion(fecha)
    if cliente.pedidos > antes:
        metricas.contar(conn, hoy, metricas.PEDIDOS_PJ, cliente.pedidos - antes)
        # El estado de la fuente. Solo si se le pidió algo (un doble o un día ya resuelto no
        # consulta), y `no_leida` es una falla con el tipo que anotó el cliente.
        fuentes_pj.registrar_si_puede(
            conn, fuentes_pj.EDICTOS,
            fuentes_pj.OK if estado in (LEIDA, SIN_PUBLICACION)
            else (getattr(cliente, "ultimo_tipo", None) or fuentes_pj.ERROR))
    if estado == LEIDA and not se_puede_abrir(datos):
        estado = NO_LEIDA
    # Hoy sin publicación no es "sin publicación": puede no haber salido todavía.
    # Se vuelve a mirar en la corrida siguiente, y el día se cierra mañana.
    if estado == SIN_PUBLICACION and fecha >= hoy:
        return None
    sin_extraer = False
    if estado == LEIDA:
        # Solo una publicación que todavía no estaba leída cuenta para el lenguaje; una que se vuelve a bajar no suma dos veces.
        ya_leida = conn.execute("select 1 from edictos_dias where fecha = %s and estado = 'leida'", (fecha,)).fetchone()
        # El texto, para no extraerlo en cada búsqueda. Primero el texto y después el PDF. Una extracción que
        # falla (el hijo con techo de memoria o de tiempo, que `se_puede_abrir` no ve) es un día SIN LEER: entra en
        # los reintentos, en `dias_por_releer` y en la cuenta de no leídas del resumen. Registrado `leida`, la tanda
        # por nombre reventaba con `FileNotFoundError` para todos, todas las noches. Y sin el PDF en disco: un PDF
        # sin su `.pre` es lo que `tanda_edictos.leer_del_archivo` trata como archivo inconsistente.
        if not guardar_texto(carpeta, fecha, datos, conn=None if ya_leida else conn):
            log.warning("edictos: el %s queda sin leer porque no se pudo extraer el texto", fecha)
            estado, sin_extraer = NO_LEIDA, True
    if estado == LEIDA:
        _guardar(carpeta, fecha, datos)
        _registrar(conn, fecha, LEIDA, numero, len(datos))
        _controlar_numero(conn, fecha, numero, hoy)
        # Un título de grupo que no conocemos: esos edictos salen sin
        # tipo, y el resumen lo dice. Se mira una vez, al bajar la publicación.
        desconocidos = edictos.titulos_desconocidos(datos)
        if desconocidos is None:
            # El PDF no se pudo leer para mirar los títulos; no es «todos conocidos». Se cuenta como lectura fallida y se ve en el resumen.
            metricas.contar(conn, hoy, metricas.EDICTOS_LECTURA_FALLIDA)
        elif desconocidos:
            log.warning("edictos: %s títulos de grupo sin tipo conocido el %s",
                        desconocidos, fecha)
            metricas.contar(conn, hoy, metricas.EDICTOS_TITULOS_DESCONOCIDOS, desconocidos)
        # Cuántas entradas se pueden cortar en la firma. Se cuenta acá, una
        # vez por publicación, aprovechando que ya está leída: la página no
        # muestra el texto de una entrada sin corte, y la búsqueda de esa
        # entrada mira también la firma.
        try:
            lista = edictos.entradas_de_pdf(datos)
        except Exception as e:
            # La publicación ya quedó guardada y registrada: lo único que se
            # pierde es la cuenta de este día, y se dice en el log.
            log.warning("edictos: no se pudieron contar las entradas del %s: %s",
                        fecha, type(e).__name__)
            lista = None
        if lista is not None:
            sin_corte = sum(1 for e in lista if edictos.cuerpo_sin_firma(e) is None)
            metricas.contar(conn, hoy, metricas.EDICTOS_ENTRADAS, len(lista))
            if sin_corte:
                metricas.contar(conn, hoy, metricas.EDICTOS_SIN_CORTE_FIRMA, sin_corte)
    else:
        # En mantenimiento no se gasta un intento: el día se recupera cuando el servicio vuelve. Una extracción que
        # falló sí lo gasta: el Poder Judicial respondió, y el tipo del cliente es de otro pedido.
        _registrar(conn, fecha, estado, cuenta_intento=sin_extraer or (
            getattr(cliente, "ultimo_tipo", None) != fuentes_pj.MANTENIMIENTO))
    metricas.contar(conn, hoy, _METRICA[estado])
    _comparar_calendario(conn, fecha, estado, hoy)
    return estado


def rotar(conn, carpeta, desde):
    """Borra lo que quedó fuera de la ventana, archivos y filas. Devuelve cuántos
    PDF borró."""
    borrados = 0
    c = Path(carpeta)
    if c.exists():
        for p in c.iterdir():
            m = _ARCHIVO.match(p.name)
            if m and date.fromisoformat(m.group(1)) < desde:
                p.unlink()
                # El texto se va con su PDF y no se cuenta aparte: lo
                # que el resumen mide son publicaciones, no archivos.
                borrados += m.group(2) == "pdf"
    conn.execute("delete from edictos_dias where fecha < %s", (desde,))
    return borrados


def bajar(conn, cliente, carpeta, hoy):
    """La corrida diaria: lo nuevo, los reintentos y la rotación.

    Sin nada registrado mira solo hoy: llenar la ventana es otro paso. Si la
    bajada no corrió unos días, recupera hasta `DIAS_PONERSE_AL_DIA_EDICTOS`.
    """
    desde = inicio_ventana(hoy)
    conocidos = dias(conn, desde)
    ultimo = max(conocidos) if conocidos else None
    if ultimo is None:
        arranque = hoy
    else:
        arranque = max(ultimo + timedelta(days=1),
                       hoy - timedelta(days=politicas.DIAS_PONERSE_AL_DIA_EDICTOS))
    pendientes = {arranque + timedelta(days=i) for i in range((hoy - arranque).days + 1)}
    pendientes |= {f for f, x in conocidos.items()
                   if x["estado"] == NO_LEIDA and x["intentos"] < politicas.INTENTOS_DIA_EDICTOS}
    cuenta = Counter()
    for fecha in sorted(pendientes):
        estado = bajar_dia(conn, cliente, carpeta, fecha, hoy)
        if estado:
            cuenta[estado] += 1
    cuenta["borrados"] = rotar(conn, carpeta, desde)
    return dict(cuenta)


def llenar(conn, cliente, carpeta, hoy, maximo=None):
    """Una corrida del llenado inicial, anotada. Lo ejecuta alguien.

    PARTIDO: baja hasta `maximo` publicaciones y para. Va de lo más nuevo a lo
    más viejo, así la rotación nunca descarta lo que llenó una noche anterior.
    Devuelve las cuentas y cuántos días de la ventana quedan sin cerrar.
    """
    maximo = politicas.MAX_PUBLICACIONES_LLENADO_POR_NOCHE if maximo is None else maximo
    desde = inicio_ventana(hoy)
    conocidos = dias(conn, desde)
    faltantes = [f for f in (hoy - timedelta(days=i) for i in range(1, (hoy - desde).days + 1))
                 if (conocidos.get(f) or {}).get("estado") not in (LEIDA, SIN_PUBLICACION)]
    cuenta, consultadas = Counter(), []
    for fecha in faltantes:
        if cuenta[LEIDA] >= maximo:
            break
        estado = bajar_dia(conn, cliente, carpeta, fecha, hoy)
        consultadas.append(fecha)
        if estado:
            cuenta[estado] += 1
    if consultadas:
        numeros = conn.execute(
            "select min(numero), max(numero) from edictos_dias"
            " where fecha between %s and %s and estado = 'leida'",
            (min(consultadas), max(consultadas))).fetchone()
        conn.execute(
            "insert into edictos_llenados (desde, hasta, numero_desde, numero_hasta,"
            " leidas, sin_publicacion, no_leidas) values (%s, %s, %s, %s, %s, %s, %s)",
            (min(consultadas), max(consultadas), numeros[0], numeros[1], cuenta[LEIDA],
             cuenta[SIN_PUBLICACION], cuenta[NO_LEIDA]))
    resultado = dict(cuenta)
    resultado["faltan"] = len(faltantes) - len(consultadas) + cuenta[NO_LEIDA]
    return resultado


def estado_archivo(carpeta=None):
    """Cuántas publicaciones hay y cuánto ocupan, para el resumen.

    Cuenta publicaciones y no archivos: una
    publicación son cuatro archivos (el PDF, el texto, el precomputado y el índice), y contar archivos
    daría el cuádruple sin que nada fallara: el número se ve preciso, nadie lo cruza con nada, y se
    decide con él.
    """
    c = Path(carpeta or directorio())
    try:
        fechas, total = [], 0
        if c.exists():
            for p in c.iterdir():
                m = _ARCHIVO.match(p.name)
                if m:
                    fechas.append(date.fromisoformat(m.group(1)))
                    total += p.stat().st_size
        return {"publicaciones": len(set(fechas)), "bytes": total,
                "mas_vieja": min(fechas) if fechas else None,
                "mas_nueva": max(fechas) if fechas else None}
    except OSError as e:
        return {"error": type(e).__name__}


@contextmanager
def lineas_de(ruta):
    r"""Las líneas de un derivado, partidas solo en «\n», leyendo en binario.
    El texto de `pypdfium2` en el servidor trae retornos de carro: en modo texto (también con `newline=""`) Python los toma como
    fin de línea, una entrada se parte en varias y el precomputado falla.
    """
    with open(ruta, "rb") as fh:
        yield (linea.decode("utf-8") for linea in fh)


@contextmanager
def candado(conn):
    """El candado que comparten la bajada, la rotación y la tanda."""
    tomado = conn.execute("select pg_try_advisory_lock(%s)",
                          (politicas.CANDADO_EDICTOS,)).fetchone()[0]
    try:
        yield tomado
    finally:
        if tomado:
            conn.execute("select pg_advisory_unlock(%s)", (politicas.CANDADO_EDICTOS,))


def en_horario_judicial(ahora):
    desde, hasta = politicas.FRANJA_JUDICIAL_HORAS
    return ahora.weekday() in politicas.DIAS_WORKER and desde <= ahora.hour < hasta


def main(argv=None):
    ap = argparse.ArgumentParser(description="El archivo de publicaciones de edictos.")
    ap.add_argument("accion", choices=["bajar", "llenar"])
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # Y no corre en una instancia que no es la declarada. Es la guarda que
    # distingue una COPIA RESTAURADA: el `instance-id` de la metadata no viaja con
    # el disco. Sin la variable no frena nada (una máquina de desarrollo y el banco no la declaran).
    codigo = maquina.exigir_instancia()
    if codigo:
        return codigo

    if not politicas.VENTANA_EDICTOS_FIJADA:
        print("La ventana de edictos no está fijada: no se guarda nada "
              "(politicas.VENTANA_EDICTOS_FIJADA).", file=sys.stderr)
        return 2
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    ahora = datetime.now(politicas.TZ)
    if args.accion == "llenar" and en_horario_judicial(ahora):
        print("El llenado no corre en horario judicial: es la corrida con más "
              "pedidos del sistema.", file=sys.stderr)
        return 2

    import psycopg
    import requests
    from worker import chequeo
    chequeo.identificar_user_agent()
    with psycopg.connect(dsn, autocommit=True) as conn, requests.Session() as sesion:
        with candado(conn) as tomado:
            if not tomado:
                log.info("edictos: otro proceso tiene el candado; sale")
                return 0
            accion = llenar if args.accion == "llenar" else bajar
            resultado = accion(conn, Cliente(sesion), directorio(), ahora.date())
            log.info("edictos %s: %s", args.accion, resultado)
    return 0


def sin_reintentos(conn, hoy):
    """Los días de la ventana que agotaron los reintentos: no se van a recuperar solos, y por eso se informan aparte de los que
    todavía se pueden leer. Se calcula mirando el archivo, no sumando eventos.
    """
    fila = conn.execute(
        "select count(*) from edictos_dias where estado = %s and intentos >= %s"
        " and fecha >= %s",
        (NO_LEIDA, politicas.INTENTOS_DIA_EDICTOS, inicio_ventana(hoy))).fetchone()
    return fila[0] if fila else 0


def leidas_sin_archivo(conn, hoy, carpeta=None):
    """Los días marcados «leida» cuyo PDF no está en disco (pasa si el llenado corrió con `EDICTOS_ARCHIVO` en una carpeta temporal
    y las filas quedaron en la base).
    No se pierde el edicto, porque la tanda lo manda a releer, pero el rastreo se demora. Se calcula mirando el archivo; no
    detecta el caso inverso (PDF sin fila), que la bajada vuelve a pedir.
    """
    c = Path(carpeta or directorio())
    filas = conn.execute(
        "select fecha from edictos_dias where estado = %s and fecha >= %s"
        " order by fecha", (LEIDA, inicio_ventana(hoy))).fetchall()
    faltan = []
    for (fecha,) in filas:
        try:
            if not ruta(c, fecha).exists():
                faltan.append(fecha)
        except OSError:
            faltan.append(fecha)
    return faltan


def atraso_del_archivo(conn, hoy):
    """Hace cuántos días que el archivo no registra un día nuevo, o None. La bajada se pone al día sola hasta
    `politicas.DIAS_PONERSE_AL_DIA_EDICTOS`; pasado eso hay que volver al llenado a mano.
    """
    fila = conn.execute("select max(fecha) from edictos_dias").fetchone()
    return None if not fila or fila[0] is None else (hoy - fila[0]).days


def perdidas_en_la_ventana(conn):
    """Cuántas publicaciones faltan hoy entre las leídas. Por cada par de leídas consecutivas cuenta los números que faltan,
    descontando los días no leídos y solo si todos los días del medio tienen estado. Se calcula sobre el archivo para no contar
    dos veces la misma pérdida.
    """
    filas = conn.execute(
        "select fecha, estado, numero from edictos_dias order by fecha"
    ).fetchall()
    perdidas, anterior = 0, None
    sin_leer = 0
    conocidos = 0
    for fecha, estado, numero in filas:
        if estado == LEIDA and numero is not None:
            if anterior is not None:
                dias_medio = (fecha - anterior[0]).days - 1
                if conocidos >= dias_medio:
                    salto = numero - anterior[1] - 1 - sin_leer
                    if salto > 0:
                        perdidas += salto
            anterior, sin_leer, conocidos = (fecha, numero), 0, 0
        elif anterior is not None:
            conocidos += 1
            sin_leer += 1 if estado == NO_LEIDA else 0
    return perdidas


if __name__ == "__main__":
    sys.exit(main())

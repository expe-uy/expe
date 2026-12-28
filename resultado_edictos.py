"""La página del resultado de edictos (R8, extensión): qué se lee y qué se consulta al abrir el enlace.
- La publicación se lee del archivo, o en vivo si rotó (solo si el número coincide). Se vuelve a buscar el nombre en memoria y
  se descarta lo demás.
- La IUE se consulta solo si la entrada trae exactamente una, y no va a ningún log. Con ninguna o con varias no se consulta, y
  el texto dice qué puede hacer la persona.
- El texto va sin la firma o no va. El enlace a la publicación va siempre.
- El límite por enlace cuenta una pregunta por página que contestó. El PDF se pide solo al tocar el botón, con su tope diario.
No cubre el teléfono del juzgado sin IUE.
"""

import time
import fechas
import logging
from dataclasses import dataclass

import archivo_edictos as archivo
import consulta_edictos
import juzgados
import edictos
import politicas
import textos
import topes
import ventanilla
from bot.comandos import iues_en

log = logging.getLogger("resultado_edictos")

# De dónde salió la publicación de la coincidencia.
ARCHIVO, EN_VIVO, NO_DISPONIBLE = "archivo", "en_vivo", "no_disponible"

# Por qué no se consulta por IUE, cuando no se consulta.
VARIAS_IUE, SIN_IUE = "varias_iue", "sin_iue"

# A dónde puede ir la persona cuando no consultamos nosotros.
URL_CONSULTA_IUE = ("https://edictos.poderjudicial.gub.uy/edictos/servlet/"
                    "edictos.frontend.veredictos2")
URL_PUBLICACIONES = archivo.URL


@dataclass(frozen=True)
class Ficha:
    """Lo que la página muestra de una entrada que coincidió. Vive en memoria."""
    fecha: object
    publicacion: int
    edicto: int
    ultima: bool
    iue: str | None
    texto: str | None
    iues: int  # Cuántas IUE trae la entrada: decide el texto cuando no consultamos
    # Todas las IUE de la entrada, en el orden en que aparecen:
    # la página ofrece seguir cada una, y con varias la persona elige. Vive en
    # memoria como el resto de la ficha; no se guarda (R8, extensión).
    todas: tuple = ()
    # En qué zona apareció el nombre: `edictos.CARATULA` o
    # `edictos.NOMBRADO` o `edictos.MENCIONADO`. Se vuelve a calcular al
    # abrir, como la coincidencia.
    zona: int | None = None
    # El tipo de edicto, del título de su grupo en la publicación, o
    # None si no se supo. Es el mismo dato que el rubro de la consulta por IUE,
    # y llega sin pedirle nada al Poder Judicial.
    tipo: str | None = None
    # Si la coincidencia es una persona o solo palabras cercanas.
    # Una débil no se dibuja como un edicto: la página la pliega (`plegar_debiles`).
    fuerte: bool = True
    # La huella de la entrada (`edictos.huella_de`), la misma que guardó el aviso. El ancla del bloque sale de acá: con la
    # IUE de la ficha, que es otra pregunta (una sola IUE en todo el texto), un edicto que nombra un segundo expediente
    # quedaba con un ancla distinta de la que lleva el enlace «ver».
    huella: str | None = None


def publicacion(carpeta, numero, fecha, cliente, permitir=None):
    """(bytes, origen) de la publicación: del archivo, o en vivo si rotó y el número coincide; si no, (None, NO_DISPONIBLE). El
    pedido en vivo pasa por el tope global (`permitir`), que se consulta después de mirar el archivo, y cuenta en
    `metricas.PEDIDOS_PJ`.
    """
    ruta = archivo.ruta(carpeta, fecha)
    try:
        if ruta.exists():
            return ruta.read_bytes(), ARCHIVO
    except OSError as e:
        log.warning("edictos: la publicación del %s no se pudo leer del archivo: %s",
                    fecha, type(e).__name__)
    if cliente is None or (permitir is not None and not permitir()):
        return None, NO_DISPONIBLE
    estado, numero_vivo, datos = cliente.publicacion(fecha)
    if estado != archivo.LEIDA or numero_vivo != numero or not datos:
        if estado == archivo.LEIDA and numero_vivo != numero:
            log.warning("edictos: la publicación del %s volvió con otro número", fecha)
        return None, NO_DISPONIBLE
    return datos, EN_VIVO


def iue_de(entrada):
    """La IUE de la entrada, si trae exactamente una. Si no, None."""
    encontradas = iues_en(entrada.texto)
    return encontradas[0] if len(encontradas) == 1 else None


def sin_consulta(ficha):
    """Por qué no se consulta por IUE (VARIAS_IUE o SIN_IUE), o None si se
    consulta. Es el quinto caso: no es ninguno de los cuatro estados."""
    if ficha.iue:
        return None
    if ficha.iues > 1:
        return VARIAS_IUE
    return SIN_IUE


def aviso_sin_consulta(ficha):
    """(texto, dirección del enlace, texto del enlace) del quinto caso, o None si
    se consulta. El texto trae `{enlace}` donde la página pone el enlace, que va
    siempre: sin corte de firma es lo único útil que damos."""
    motivo = sin_consulta(ficha)
    if motivo is None:
        return None
    if motivo == VARIAS_IUE:
        return (textos.EDICTOS_PAGINA_VARIAS_IUE, URL_CONSULTA_IUE,
                textos.EDICTOS_ENLACE_CONSULTA_IUE)
    texto = textos.EDICTOS_PAGINA_SIN_IUE.format(
        enlace="{enlace}", fecha=fechas.corta(ficha.fecha), edicto=ficha.edicto)
    return texto, URL_PUBLICACIONES, textos.EDICTOS_ENLACE_PUBLICACIONES


def fichas_de_texto(texto, fecha, numero, buscador):
    """(fichas hasta el máximo, cuántas coincidieron). El buscador es `edictos.PorNombre` o `edictos.PorIue` y decide la zona. El
    texto de la publicación no sale de acá.
    """
    return fichas_de_entradas(edictos.entradas(texto), fecha, numero, buscador)


def fichas_de_entradas(entradas, fecha, numero, buscador):
    """Lo mismo desde entradas ya partidas (líneas guardadas), sin abrir el PDF. Es la misma función para que los dos caminos armen
    la ficha igual.
    """
    # Las débiles vienen con su marca, no se sacan: el aviso de una
    # búsqueda hacia atrás las incluye, y una página que las callara mostraría
    # menos de lo que el aviso dijo. Quien dibuja decide qué hace con cada una
    # (`plegar_debiles`); quien necesita solo las personas, `solo_fuertes`.
    encontradas = buscador.buscar(entradas, con_debiles=True)
    # El tope cuenta por separado: con las débiles al final del mismo corte, cinco
    # fuertes dejarían afuera todas las débiles y el «En N edictos» se contaría
    # de menos.
    elegidas = ([e for e in encontradas if e.fuerte][:politicas.MAX_RESULTADOS_EDICTOS]
                + [e for e in encontradas if not e.fuerte][:politicas.MAX_RESULTADOS_EDICTOS])
    fichas = [Ficha(fecha, numero, e.edicto, e.ultima, iue_de(e),
                    edictos.reflujo(edictos.sin_restos_de_pdf(edictos.cuerpo_sin_firma(e))), len(iues_en(e.texto)),
                    tuple(iues_en(e.texto)), buscador.zona(e), e.tipo, e.fuerte, edictos.huella_de(e))
              for e in elegidas]
    return fichas, len(encontradas)


def solo_fuertes(fichas):
    """Las fichas que son una persona. Las rutas que actúan sobre UN edicto
    (el documento firmado, seguir su expediente) solo ven estas: una débil no se
    dibuja como edicto, así que no tiene botón que lleve ahí."""
    return [f for f in fichas if f.fuerte]


@dataclass(frozen=True)
class Debil:
    """Un edicto donde aparecen las palabras buscadas pero no como una misma
    persona. Es lo único que la página dice de él: el número y la última
    fecha en que lo leímos, nada del texto ni de las partes (R8)."""
    edicto: int
    fecha: object
    tipo: str | None = None


def plegar_debiles(fichas):
    """(fichas fuertes, edictos débiles). Las débiles se muestran plegadas, como las cuenta el aviso. Un edicto con alguna
    aparición fuerte no es débil, y uno débil cuenta una vez.
    """
    fuertes = solo_fuertes(fichas)
    con_persona = {f.edicto for f in fuertes}
    por_edicto = {}
    for f in fichas:
        if not f.fuerte and f.edicto not in con_persona:
            por_edicto.setdefault(f.edicto, []).append(f)
    debiles = [Debil(edicto, max(f.fecha for f in lista),
                     next((f.tipo for f in lista if f.tipo), None))
               for edicto, lista in por_edicto.items()]
    debiles.sort(key=lambda d: d.fecha, reverse=True)
    return fuertes, tuple(debiles)


def fichas_por_linea(carpeta, fecha, numero, buscador, lineas):
    """(fichas, cuántas) leyendo solo las líneas guardadas del `.pre`, o None si no está o alguna huella no coincide (un `.pre`
    regenerado apuntaría a la entrada de otra persona). No abre el PDF.
    """
    if not lineas:
        return None
    pre = archivo.ruta_precomputado(carpeta, fecha)
    if not pre.exists():
        return None
    try:
        with archivo.lineas_de(pre) as crudas:
            halladas = edictos.entradas_por_linea(crudas, [n for n, _ in lineas])
    except (ValueError, OSError) as e:
        log.warning("edictos: el precomputado del %s no se pudo leer: %s",
                    fecha, type(e).__name__)
        return None
    entradas = []
    for n, huella in lineas:
        e = halladas.get(n)
        if e is None or edictos.huella_de(e) != huella:
            log.warning("edictos: la línea guardada de la publicación del %s no es la"
                        " entrada esperada; se lee por página", fecha)
            return None
        entradas.append(e)
    return fichas_de_entradas(entradas, fecha, numero, buscador)


def fichas_por_precomputado(carpeta, fecha, numero, buscador):
    """(fichas, cuántas) leyendo el `.pre` entero en stream, para avisos sin líneas guardadas; mucho más rápido que abrir el PDF.
    None si no se puede leer, que no es lo mismo que sin coincidencias. No guarda nada (R2, R8).
    """
    pre = archivo.ruta_precomputado(carpeta, fecha)
    if not pre.exists():
        return None
    try:
        with archivo.lineas_de(pre) as crudas:
            return fichas_de_entradas(edictos.leer_precomputado(crudas), fecha, numero,
                                      buscador)
    except (ValueError, OSError) as e:
        log.warning("edictos: el precomputado del %s no se pudo leer entero: %s",
                    fecha, type(e).__name__)
        return None


def fichas(datos, fecha, numero, buscador, paginas=None):
    """Como `fichas_de_texto`, desde los bytes del PDF. Si no se puede extraer devuelve None, no ([], 0). Con `paginas` extrae solo
    esas y, si ahí no hay nada, la publicación entera.
    """
    try:
        if paginas is not None:
            encontradas = fichas_de_texto(edictos.texto_de_pdf(datos, solo=paginas),
                                          fecha, numero, buscador)
            if encontradas[1]:
                return encontradas
            log.warning("edictos: la publicación del %s no trajo la coincidencia en las"
                        " páginas guardadas; se lee entera", fecha)
        texto = edictos.texto_de_pdf(datos)
    except Exception as e:
        log.warning("edictos: la publicación del %s no se pudo extraer: %s",
                    fecha, type(e).__name__)
        return None
    return fichas_de_texto(texto, fecha, numero, buscador)


def ubicacion(session, iue):
    """La sede actual, su dirección y su teléfono, de la Ventanilla. Sin IUE no se
    consulta nada. Los autos que trae la respuesta no se leen (`ventanilla.py`)."""
    if not iue:
        return None
    return ventanilla.consultar(session, iue, timeout=politicas.SEGUNDOS_ESPERA_LECTURA)


# Los cuatro estados de R8, extensión. Los tres primeros son los de la consulta
# por IUE; el cuarto es nuestro, y no se confunde con el tercero: ahí no falló
# nada, esperamos a la hora siguiente.
CON_RESULTADO = consulta_edictos.OK
SIN_RESULTADO = consulta_edictos.SIN_RESULTADO
NO_CONSULTADO = consulta_edictos.NO_DISPONIBLE
LIMITE = "limite"


@dataclass(frozen=True)
class Grupo:
    """Un edicto con todas las publicaciones en las que apareció: el número de edicto se repite y cambia el de aviso. Agrupar evita
    mostrarlo diez veces y consultar diez veces la misma IUE.
    """
    edicto: int
    ficha: Ficha  # La representante: la más nueva con texto
    fechas: tuple  # (Fecha, publicación) de cada aparición, de la más nueva
    ultima: bool  # Alguna apareció marcada "Última Publicación"
    # La zona más fuerte de todas sus apariciones: si en algún día el nombre
    # estuvo en la carátula, está en la carátula del edicto.
    zona: int | None = None
    tipo: str | None = None  # El primero que se sepa, de la más nueva

    @property
    def ancla(self):
        """El `id` del bloque en la página, para que dos «ver» de un mismo token lleven a lugares distintos. Es la huella y no el
        índice, que se corre; como es un hash y va en el fragmento, no expone nada (R8).
        """
        return self.ficha.huella or edictos.huella(self.edicto, self.ficha.iue)


def agrupar(fichas):
    """Las fichas de todas las publicaciones, en un grupo por número de edicto.

    La representante es la más nueva con texto, y no la más nueva a secas: el
    corte de la firma puede fallar en un día y salir bien en otro (R8), y un
    grupo sin texto pudiendo tenerlo muestra de menos.
    """
    por_edicto = {}
    for ficha in fichas:
        por_edicto.setdefault(ficha.edicto, []).append(ficha)
    grupos = []
    for edicto, lista in por_edicto.items():
        lista.sort(key=lambda f: f.fecha, reverse=True)
        con_texto = next((f for f in lista if f.texto), None)
        grupos.append(Grupo(edicto, con_texto or lista[0],
                            tuple((f.fecha, f.publicacion) for f in lista),
                            any(f.ultima for f in lista),
                            min((f.zona for f in lista if f.zona is not None), default=None),
                            next((f.tipo for f in lista if f.tipo), None)))
    grupos.sort(key=lambda g: g.fechas[0][0], reverse=True)
    return grupos


@dataclass(frozen=True)
class Detalle:
    """Un edicto, con lo que se pudo traer de él. Vive en memoria."""
    grupo: Grupo
    estado: str | None = None          # None: el quinto caso, no se consulta
    aviso: tuple | None = None  # (Texto, dirección, etiqueta) del quinto caso
    consulta: object | None = None
    sede: object | None = None  # La Ventanilla, cuando se consultó
    hora: object | None = None  # Desde cuándo se vuelve a consultar (`LIMITE`)
    # La ficha del juzgado, armada por `juzgados.ficha` con la Ventanilla: la
    # misma función y la misma plantilla que en expedientes.
    juzgado: dict | None = None


# Lo que cuesta un edicto consultado: la consulta por IUE son dos pedidos (la
# página y el evento) y la Ventanilla otros dos.
PEDIDOS_POR_CONSULTA = 2
PEDIDOS_POR_VENTANILLA = 2
PEDIDOS_POR_DOCUMENTO = 1


# Las dos preguntas de la página.
# Son dos porque se hacen en momentos distintos y cuestan dos consultas
# distintas: el juzgado sale de la Ventanilla y los medios de la consulta de
# edictos por IUE. Un botón por pregunta, y no uno por fuente: uno solo haría
# esperar por lo que nadie pidió.
JUZGADO, MEDIOS = "juzgado", "medios"
LAS_DOS = frozenset((JUZGADO, MEDIOS))


def armar(conn, aviso_id, grupos, session, ahora, consultar=None, ubicar=None,
          gastar=True, presupuesto=None, reloj=None, preguntas=LAS_DOS):
    """(detalles, pedidos hechos al PJ). Una consulta por edicto; `preguntas` elige cuáles (por defecto las dos). El límite se
    gasta una vez por página y solo si alguna contestó; pasado, `LIMITE`, y con el tope global, `NO_CONSULTADO`. Los pedidos se
    devuelven para contarlos en `metricas.PEDIDOS_PJ`.
    """
    consultar = consultar or consulta_edictos.consultar
    ubicar = ubicar or ubicacion
    reloj = reloj or time.monotonic
    empezo = reloj()
    salida, chequeado, permitido, pedidos = [], False, None, 0
    gastado = False
    for grupo in grupos:
        # El presupuesto de tiempo.
        # La página se da por vencida a los `SEGUNDOS_ESPERA_PAGINA_EDICTO`, y
        # un resultado con varios edictos puede tardar el doble. Así que se consulta lo que entra en el presupuesto y
        # se devuelve; la página pide los que faltan en otro pedido y los va
        # mostrando a medida que llegan. Un edicto que no entró no se inventa:
        # queda afuera de la respuesta, y quien llama sabe desde cuál seguir.
        if presupuesto is not None and salida and reloj() - empezo >= presupuesto:
            break
        aviso = aviso_sin_consulta(grupo.ficha)
        if aviso is not None:
            salida.append(Detalle(grupo, aviso=aviso))
            continue
        if not chequeado:
            # Una vez por apertura. Con el flag y no con `permitido is None`:
            # cuando se puede consultar, `permitido` queda en None, y mirar eso
            # volvería a gastar el límite en cada edicto. Y la ruta llama a
            # `armar` una vez por apertura: con una llamada por publicación, el
            # flag se reiniciaría en cada una.
            chequeado = True
            # Se mira una vez por página y no por edicto (R8, extensión): con
            # `gastar=False` (los pedidos que continúan una página que ya
            # gastó su pregunta) se mira el tope global y no el de preguntas.
            if gastar and not topes.permitir_pregunta_edicto(conn, aviso_id, ahora):
                permitido = LIMITE
            elif topes.permitir_consulta(conn):
                permitido = NO_CONSULTADO
        if permitido is not None:
            salida.append(Detalle(grupo, estado=permitido,
                                  hora=topes.proxima_hora(ahora) if permitido == LIMITE else None))
            continue
        if MEDIOS in preguntas:
            consulta = consultar(session, grupo.ficha.iue, grupo.edicto,
                                 timeout=politicas.SEGUNDOS_ESPERA_LECTURA)
            pedidos += PEDIDOS_POR_CONSULTA
        else:
            consulta = None
        if JUZGADO in preguntas:
            sede = ubicar(session, grupo.ficha.iue)
            pedidos += PEDIDOS_POR_VENTANILLA if sede is not None else 0
        else:
            sede = None
        # La pregunta se gasta acá, DESPUÉS de las dos consultas, y solo si
        # alguna contestó (con el edicto o diciendo que no lo tiene), que es lo
        # que la persona ve: una consulta que se cayó o se agotó no cuesta
        # ninguna de las doce, y preguntar por el juzgado sin que la Ventanilla
        # conteste tampoco. `gastado` hace que se gaste una sola vez por página.
        contesto = ((consulta is not None and consulta.estado != NO_CONSULTADO)
                    or sede is not None)
        if gastar and not gastado and contesto:
            topes.gastar_pregunta_edicto(conn, aviso_id, ahora)
            gastado = True
        salida.append(Detalle(
            grupo, estado=consulta.estado if consulta is not None else None,
            consulta=consulta, sede=sede,
            juzgado=(juzgados.ficha(conn, ahora.date(), ventanilla=sede)
                     if JUZGADO in preguntas else None)))
    return salida, pedidos


def fallidas(detalle, preguntas):
    """Las preguntas cuya zona dice que no pudimos consultar: en esas la página devuelve el botón.
    El límite por hora no cuenta (tiene su hora), ni una fuente que contestó que no hay datos."""
    salida = []
    if JUZGADO in preguntas and not detalle.juzgado:
        if (detalle.sede.estado == ventanilla.NO_DISPONIBLE if detalle.sede is not None
                else detalle.estado == NO_CONSULTADO):
            salida.append(JUZGADO)
    if MEDIOS in preguntas and detalle.estado == NO_CONSULTADO:
        salida.append(MEDIOS)
    return salida


def pdf(conn, aviso_id, session, iue, numero_edicto, ahora=None):
    """(bytes del PDF, motivo si no llegó, pedidos al PJ). La IUE la vuelve a derivar quien llama, nunca viene de la dirección
    tocada, y la URL del PDF se usa en el momento sin guardarse. El motivo distingue el límite del día de una falla. Los pedidos
    cuentan y pasan por el tope global.
    """
    if not topes.permitir_pdf_edicto(conn, aviso_id, ahora):
        return None, LIMITE, 0
    # El tope global de lo que pide una persona vale acá también (R8, extensión).
    if topes.permitir_consulta(conn):
        return None, NO_CONSULTADO, 0
    consulta = consulta_edictos.consultar(session, iue, numero_edicto,
                                          timeout=politicas.SEGUNDOS_ESPERA_LECTURA)
    pedidos = PEDIDOS_POR_CONSULTA
    if consulta.estado != CON_RESULTADO:
        return None, consulta.estado, pedidos
    datos = consulta_edictos.bajar_pdf(session, consulta,
                                       timeout=politicas.SEGUNDOS_ESPERA_LECTURA)
    pedidos += PEDIDOS_POR_DOCUMENTO
    return (datos, None, pedidos) if datos else (None, NO_CONSULTADO, pedidos)

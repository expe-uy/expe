"""
La página del resultado de edictos (R8, extensión): qué se lee y qué se consulta
cuando la persona abre su enlace. La web solo dibuja lo que arma este módulo.

La publicación se lee del archivo, y en vivo si ya rotó. El aviso guarda el
número y la fecha de cada coincidencia (`edictos_avisos.fechas`): la fecha es la
que sobrevive a la rotación. Una publicación pedida en vivo vale solo si su
número es el guardado: con otro número es otra publicación.

Se vuelve a buscar el nombre, en memoria. De la coincidencia no se guardó la
entrada (R8): la página lee esa publicación, busca el nombre declarado y
descarta todo lo demás al terminar. Nada de lo leído se escribe ni se loggea.

La IUE sale de la entrada, y solo si trae exactamente una. Es la única que R8
deja consultar: la de una entrada que coincidió con el nombre de una persona con
el seguimiento activo. Una entrada que nombra dos (un exhorto y su principal, por
ejemplo) no se consulta: elegir una sería suponer, y consultar las dos sería
consultar una que nadie pidió. La IUE no va a ningún log.

El texto de la entrada va sin la firma, o no va (`edictos.cuerpo_sin_firma`). Y
lo que se muestra se resuelve por qué llegó: con la tabla por
medio y el PDF no hace falta texto nuestro; sin ellos, va el texto del estado.

Sin una sola IUE no se consulta, y es un quinto caso. Ninguno de los
cuatro estados de R8 sirve: "no pudimos consultar" sería falso, porque no falló
nada, y "consultado sin resultado" también, porque no consultamos. Cada caso
tiene su texto, que dice qué puede hacer la persona: con varias IUE, ir a la
consulta de edictos por número; sin ninguna, a la publicación diaria con la fecha
y el número de edicto. Sin corte de firma la página queda con el número y la
fecha, y ese enlace es lo único útil que damos: va siempre.

Los cuatro estados salen de acá, y cada uno tiene su texto (R8, extensión): con
resultado no va texto nuestro, y los otros tres lo dicen. El límite por enlace
cuenta preguntas: se gasta una por página que contestó, no por ficha, porque lo
que se acota son los pedidos al Poder Judicial, y una página con tres
coincidencias es una sola pregunta.

El PDF no se pide al abrir. Es el pedido pesado y el único que la persona hace a
propósito: la página muestra el botón y el PDF se baja cuando lo toca, con su
propio límite por día.

Lo que no cubre todavía: el teléfono sin IUE, que pediría emparejar el nombre del
juzgado contra la tabla de sedes y no se construye ahora.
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
    """(bytes, origen) de la publicación de una coincidencia.

    Del archivo si está; si ya rotó, en vivo con `cliente`, y solo si el
    número que devuelve el Poder Judicial es el guardado. Si no se puede, (None,
    NO_DISPONIBLE): la página lo dice con su texto, sin afirmar nada más.

    El pedido en vivo pasa por el tope global (`permitir`) y entra en
    `metricas.PEDIDOS_PJ`, como las otras rutas de edictos: con las publicaciones
    rotadas, una apertura le pide al Poder Judicial más que cualquier otra
    pantalla del sistema. El tope se consulta
    DESPUÉS de mirar el archivo: lo que ya está guardado no pide nada, así que
    no puede gastar un turno.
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
    """(las fichas hasta el máximo, cuántas coincidieron en total).

    Del más nuevo al más viejo va la página; dentro de una publicación, en el
    orden que da el buscador. El texto de la publicación no sale de acá.

    Recibe un buscador y no un nombre: `edictos.PorNombre` o `edictos.PorIue`. Un
    aviso de edictos no siempre viene de un nombre: el segundo camino es la IUE del
    expediente que la propia persona declaró al darlo de alta. La zona también
    la decide el buscador, y por IUE no da ninguna: no hay homónimos que
    distinguir, así que decir en qué zona apareció un número no significaría
    nada.
    """
    return fichas_de_entradas(edictos.entradas(texto), fecha, numero, buscador)


def fichas_de_entradas(entradas, fecha, numero, buscador):
    """Lo mismo, desde entradas ya partidas. Es el camino de las LÍNEAS
    GUARDADAS: el precomputado trae la entrada con su texto, sus páginas
    y su tipo, así que la ficha sale sin abrir el PDF.

    **Es la misma función que el camino del pdf**: con dos, un cambio en
    cómo se arma una ficha llegaría a una pantalla y no a la otra, y las dos son
    la misma pantalla vista por caminos distintos.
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
    —el documento firmado, seguir su expediente— solo ven estas: una débil no se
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
    """(las fichas fuertes, los edictos débiles) de lo que armó el aviso.

    **La página y el aviso muestran lo mismo**: el aviso de una búsqueda hacia
    atrás cuenta las débiles, y la página las dice plegadas en vez de callarlas
    —sacarlas sin decirlo convertiría «aparece, pero no como una misma persona»
    en «no apareció», que no podemos sostener—.

    Un edicto con una aparición fuerte en alguna publicación no es débil: se
    publica varios días y la lectura puede juzgarlo distinto según cómo corte
    cada uno; ahí gana la fuerte. Un edicto débil cuenta UNA vez, no por día.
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
    """(fichas, cuántas) leyendo SOLO las líneas guardadas del precomputado, o
    None si no se puede confiar en ellas.

    `lineas` son (línea, huella). **cada línea se verifica contra su huella**, y
    si una no coincide se devuelve None y quien llama cae a la lectura por
    página. Es la única forma en que esto puede fallar: si el `.pre` se
    regenera, las líneas guardadas pasan a apuntar a otra entrada. **Mostrar el edicto de otra
    persona es exactamente lo que la huella existe para impedir.**

    No abre el PDF, que es todo el punto: leer las líneas es mucho más rápido que
    leer el PDF por página. Y no lee ni una entrada de un tercero.

    None también si el `.pre` no está: es la publicación rotada, y ahí el camino
    es el de siempre, en vivo contra el Poder Judicial.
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
    """(fichas, cuántas) leyendo el `.pre` de la publicación entero y en stream, o
    None si no está o no se puede leer.

    Es el camino de un aviso sin líneas guardadas (un rastreo hacia atrás, o un
    aviso guardado sin ellas). Leer el `.pre` es mucho más rápido que abrir el PDF y volver
    a extraer y partir su texto en cada apertura, que es lo que el `.pre` ya trae hecho.

    No guarda nada nuevo (R2, R8): el `.pre` ya existe, lo escribió la bajada de
    cada día junto al PDF y se va con él en la rotación, y la tanda lo lee igual.
    Se lee en stream y se descarta, y la ubicación de lo encontrado no se
    guarda. Es la misma fuente con la que se encontró el edicto: el PDF
    trae `\r` que el `.pre` normalizó, y la página muestra el texto ya reflujado.

    None y no una lista vacía cuando no se puede: «no pude leer» y «no hay
    coincidencias» no se pueden confundir, y quien llama cae al PDF.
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
    """Como `fichas_de_texto`, desde los bytes del PDF. **Si no se puede extraer, None**,
    y no ([], 0), que la página mostraría como «la publicación no trae a nadie», igual que el caso
    normal. Queda en el log solo la clase del error, y quien llama cuenta la lectura fallida.

    CON `paginas`, (desde, hasta), se extraen solo esas: la tanda guardó
    dónde está la coincidencia, y extraer la publicación entera es lo que
    hace tardar la página. Si en esas páginas no aparece ninguna, se lee la
    publicación entera: un rango equivocado no puede esconder un edicto.
    Leer de más en el borde no cambia nada: una entrada cortada tiene menos
    palabras que la entera, así que no puede coincidir si la entera no coincide.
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
    """UN EDICTO, con todas las publicaciones en las que apareció.

    Un edicto se publica varios días seguidos, y en cada uno aparece en la
    publicación diaria con **el mismo número de edicto**; lo que cambia es el
    número de aviso. Sin agrupar, la página mostraría diez bloques
    del mismo edicto, con el mismo rubro, el mismo juzgado y el mismo teléfono
    diez veces, y **consultaría diez veces por la misma iue**.

    Si el número cambiara entre días, agrupar partiría un edicto en dos y sería
    peor que no agrupar.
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
        """El `id` de este bloque en la página.

        **Por qué hace falta:** un aviso puede traer varios edictos y todos
        comparten su token, así que la historia del expediente muestra dos
        líneas con «ver» que llevarían al mismo lugar. Con el ancla son dos
        destinos adentro de la misma página, sin ningún token nuevo.

        **Es la huella y no el índice del bloque**: el
        índice se corre cuando aparece un edicto nuevo, y un ancla corrida lleva
        al edicto equivocado sin que nada falle. La huella es estable y es la
        misma unidad con la que la página agrupa.

        **Y es un hash (R8):** el fragmento no viaja al servidor y no dice nada
        que la página no muestre ya a quien tiene el token.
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
    """(los detalles, cuántos pedidos se le hicieron al Poder Judicial).

    `preguntas` dice qué se va a buscar: con una sola, se hace una sola
    consulta. Por defecto las dos, que es lo que usa la página sin JavaScript.

    Una consulta por edicto, no por aparición: es la misma IUE y el mismo
    número.

    El límite de preguntas se gasta una vez por página, y solo si alguna
    pregunta contestó: una página con dos entradas sin IUE no consume nada.
    Pasado el límite, `LIMITE` para todos; con el tope global alcanzado,
    `NO_CONSULTADO`, que es lo que ese tope significa (no pudimos consultar).

    Los pedidos se devuelven para contarlos. Sin eso no entran en
    `metricas.PEDIDOS_PJ`, que es la única cuenta que dice cuánto le pedimos al
    Poder Judicial, y una apertura pesa más que cualquier otra pantalla.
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
            # `gastar=False` —los pedidos que continúan una página que ya
            # gastó su pregunta— se mira el tope global y no el de preguntas.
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
        # alguna contestó —con el edicto o diciendo que no lo tiene—, que es lo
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
    """(los bytes del PDF, el motivo si no llegó, los pedidos hechos al PJ). La IUE la vuelve a derivar
    quien llama, de la publicación: nunca viene de la dirección que se tocó.

    El motivo se devuelve porque son dos hechos distintos: el
    límite del día no es una falla, y "probá más tarde" y "mañana" no son lo
    mismo para quien lo lee.

    La dirección del PDF no sale de acá: se consulta de nuevo para conseguirla y
    se usa en el momento. Es una credencial, y no va a la persona ni a un log.

    Esta ruta también pide, y también cuenta. Bajar el documento son
    tres pedidos —la consulta por IUE son dos y el documento uno—, y entran en
    `metricas.PEDIDOS_PJ` y pasan por el tope global igual que los de la página:
    contar en una ruta y no en la de al lado sería un arreglo parcial.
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

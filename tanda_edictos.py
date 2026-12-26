"""
La tanda de edictos: los rastreos pendientes y las publicaciones nuevas, leídos
del archivo en disco (R8).

La tanda entera una vez por día, la búsqueda al pedirla cada minuto. La
búsqueda no le pide nada al Poder Judicial: lee lo que `archivo_edictos.py` ya
bajó. La corrida de las 20:00 (`--con-bajada`) sí: antes baja la publicación del
día y después reintenta el precálculo de la página del edicto. Lee una
publicación por vez, y compara cada una contra los nombres de quienes la
necesitan. Todos los rastreos
se resuelven en la misma pasada: el costo no crece con la gente.

Esta lectura no escribe nada de lo leído. De una coincidencia por nombre se guarda el número
de publicación y nada más: ni el nombre, ni la IUE, ni qué entrada. Por el camino de la IUE
se guarda además la línea y la huella (un hash) de la entrada, nunca un nombre. El log lleva
cuentas, nunca un nombre ni un número de publicación de alguien. (Las publicaciones
mismas ya están guardadas, enteras e iguales para todos, por `archivo_edictos.py`.)

El rastreo siempre termina en un mensaje, aunque no haya coincidencias: sin él,
el silencio se lee como "no hay edictos con tu nombre", que es lo que no podemos afirmar. El aviso sin coincidencias no lleva enlace.

Cada día es uno de tres (sin publicación, leída, no pudimos leerla). Un día que
no pudimos leer, o cuyo archivo falta, va a la lista de días por releer de cada
persona, y cuando se lee se compara igual: si aparece, sale un aviso "nuevo".

Toma el mismo candado que la bajada. No corre con la ventana sin fijar ni con el
seguimiento apagado. Corre en dos timers: la tanda entera a las 20:00, después
de la bajada, y solo los rastreos pendientes cada minuto (`--solo-rastreos`), para que la búsqueda arranque cuando se pide.
"""

import argparse
import logging
import multiprocessing
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta

import alertas
import archivo_edictos as archivo
import edictos
import errores
import maquina
import metricas
from dataclasses import replace

import politicas

log = logging.getLogger("tanda_edictos")


class ArchivoIlegible(Exception):
    """Un derivado que ESTÁ en el archivo y no se puede leer.

    Clase propia y no un `ValueError`: lo que la distingue es que no es un día
    que no pudimos bajar —ése vuelve como None y se cuenta para releer— sino un
    archivo inconsistente nuestro, y el resumen lo cuenta aparte para que el
    número diga qué pasó.
    """


def leer_del_archivo(carpeta):
    """Las entradas de la publicación de un día, en memoria, o None si el archivo
    no está o no se puede leer."""
    def leer(fecha):
        # El precomputado, sin camino de respaldo: volver al PDF tardaría mucho por
        # publicación sin que nada lo diga, así que un `.pre` que falta revienta.
        # Lo que lo hace posible es que el archivo esté siempre completo: la tanda
        # escribe los tres archivos juntos, la rotación se los lleva juntos y el
        # despliegue frena si falta alguno.
        # Y la publicación que no está sigue dando None, que es otra cosa: es un
        # día que no se pudo leer, se cuenta en `dias_por_releer` y lo alerta el
        # resumen. Lo que no puede pasar en silencio es que ESTÉ y no tenga su
        # precomputado, porque eso es un archivo inconsistente.
        pre = archivo.ruta_precomputado(carpeta, fecha)
        if not pre.exists():
            if not (archivo.ruta_texto(carpeta, fecha).exists()
                    or archivo.ruta(carpeta, fecha).exists()):
                return None  # No está la publicación: día sin leer
            raise FileNotFoundError(
                f"la publicación del {fecha} está en el archivo y no tiene su "
                f"precomputado ({pre.name}). Corré scripts/precomputar_edictos.py: "
                "la búsqueda no tiene camino de respaldo, a propósito.")
        return _entradas_de(pre, fecha)

    def _entradas_de(pre, fecha):
        """El stream de una publicación. Aparte de `leer` a propósito: si `leer`
        fuera una función generadora, su `return None` dejaría de ser None y el
        día sin leer volvería como un stream vacío —o sea, como una publicación
        sin ninguna coincidencia—."""
        try:
            # EN BINARIO: el texto del servidor trae `\r`, y en modo
            # texto Python lo toma por fin de línea y parte las entradas.
            with archivo.lineas_de(pre) as lineas:
                yield from edictos.leer_precomputado(lineas)
        except (ValueError, OSError) as e:
            # Un derivado ilegible falla fuerte, igual que uno ausente. Devolver
            # **lo que alcanzó a leer** haría que la búsqueda pareciera funcionar:
            # el día contaría como LEÍDO con casi nada, y la persona recibiría «no
            # encontramos el nombre que buscabas» sobre una publicación que no se leyó.
            # Son el mismo hecho con dos tratamientos: un `.pre` que
            # falta mientras la publicación está en el archivo revienta —diez
            # líneas más arriba— porque es un archivo inconsistente, y uno que
            # está y no se puede parsear es la misma inconsistencia. El día que
            # NO se pudo bajar sigue siendo otra cosa y sigue dando None.
            # Qué pasa cuando revienta, y es lo que lo hace aceptable: en la
            # búsqueda al pedirla lo agarra `buscar_pedidas`, que cuenta la
            # falla, NO marca el rastreo como hecho y lo deja para la noche; en
            # la tanda de la noche muere la corrida, que es ruidoso —unit en
            # `failed`, el vigía avisa y el resumen lo dice—. Las dos puntas
            # terminan en «no pudimos buscar», nunca en «no encontramos».
            raise ArchivoIlegible(
                f"el precomputado del {fecha} está en el archivo y no se pudo "
                f"leer ({type(e).__name__}). La búsqueda se corta a propósito: "
                f"un resultado parcial se le entrega como «no encontramos»."
            ) from e
    # De dónde lee, para poder leer varias a la vez: un proceso aparte no
    # puede recibir esta función, pero sí la carpeta.
    leer.carpeta = carpeta
    return leer


def cruzar_iues_del_archivo(carpeta, fecha, iues):
    """{IUE pedida: [entradas]} de una publicación, por el camino del índice.

    **Abre el `.pre` solo si hubo coincidencias, y solo en sus
    líneas** (R8): el `.iue` no tiene ningún nombre y es mucho más chico que el
    `.pre`, que los tiene todos, así que el día que una IUE no aparece —el caso normal,
    porque la mayoría de los expedientes no tiene ningún edicto— **los nombres de terceros no se leen ni una
    vez**. Es la propiedad por la que este índice existe, y por la que es de
    otra clase que los otros dos derivados.

    None si la publicación no está, igual que `leer_del_archivo`: es un día que
    no se pudo leer, se cuenta y lo alerta el resumen. Y un `.iue` que falta
    cuando la publicación SÍ está **revienta**, con el mismo motivo que el
    `.pre`: un camino de respaldo acá sería recorrer el precomputado, o sea leer
    los nombres que este camino existe para no leer, y hacerlo en silencio.
    """
    indice = archivo.ruta_indice_iue(carpeta, fecha)
    pre = archivo.ruta_precomputado(carpeta, fecha)
    if not pre.exists():
        return None
    with archivo.lineas_de(indice) as lineas:
        posiciones = edictos.buscar_iues(lineas, iues)
    if not posiciones:
        return {}
    todas = sorted({n for v in posiciones.values() for n in v})
    with archivo.lineas_de(pre) as lineas:
        # Salteando sin parsear: este camino existe para no leer los nombres de
        # miles de terceros. Se empareja por número de línea y no por posición:
        # una línea ilegible no desalinea lo que viene detrás.
        por_linea = edictos.entradas_por_linea(lineas, todas)
    # La línea viaja con la entrada: acá se conoce —es la clave del
    # índice— y se devuelve.
    return {pedida: [replace(por_linea[n], linea=n) for n in ns if n in por_linea]
            for pedida, ns in posiciones.items()}


class _Hallado(dict):
    """`{índice del plan: rango de páginas}`, con `huellas`: `{índice: [huella, ...]}` de las entradas que coincidieron.

    Es un `dict` para que todo lo que ya lee el resultado lo siga leyendo igual; las huellas viajan al lado porque el rango
    de páginas las pierde. Un hash del número de edicto y la IUE, nunca un nombre (R8). Pickle conserva el atributo, y la
    lectura en paralelo devuelve esto desde otro proceso."""
    huellas = {}


def _buscar_en(lista, pedidos, rastreos=frozenset(), descartadas=None):
    """{índice del plan: (página desde, página hasta)} de los que coincidieron.
    Lo único que sale de leer una publicación son números de página: ni el
    texto, ni el nombre, ni qué entrada (R8).

    **Solo coincidencias fuertes, salvo en una búsqueda hacia atrás**. Lo
    que se AVISA —lo que llega solo, sin que la persona lo pida— es una persona,
    no dos palabras cercanas: un aviso falso a quien busca su propio nombre es el
    peor error del producto. `rastreos` son los índices de los planes que son una
    búsqueda al pedirla, y esos conservan las débiles, porque
    **no hay dónde plegarlas**: mostrarlas aparte pide guardar cuántas fueron
y sacarlas sin eso convertiría un «aparece, pero no como una
    persona» en un «no apareció», que es una afirmación negativa que no podemos
    sostener."""
    # Una sola pasada, y hace falta: `lista` puede ser un stream del
    # precomputado, así que un recorrido por persona dejaría a la segunda con un
    # iterador agotado. `buscar_varios` da vuelta los bucles —por entrada, y
    # adentro por pedido— y sostiene las dos cosas: una pasada por publicación y
    # una sola entrada viva.
    hallado = edictos.buscar_varios(lista, pedidos, con_debiles=bool(rastreos))
    # `descartadas`: {índice: huellas} que esa persona marcó como «Edicto erróneo» para ese nombre. Se sacan ANTES
    # de armar el rango: si todas las del día están marcadas no hay coincidencia, y si queda alguna, el rango es solo el suyo.
    descartadas = descartadas or {}
    salida = _Hallado()
    salida.huellas = {}
    for i, encontradas in hallado.items():
        if i not in rastreos:
            encontradas = [e for e in encontradas if e.fuerte]
        marcadas = descartadas.get(i)
        if marcadas:
            encontradas = [e for e in encontradas if edictos.huella_de(e) not in marcadas]
        if encontradas:
            salida[i] = edictos.rango_de_paginas(encontradas)
            salida.huellas[i] = sorted({edictos.huella_de(e) for e in encontradas})
    return salida


def _leer_y_buscar(tarea):
    """Una publicación, de punta a punta, en el proceso que le toque.

    Un archivo que no se puede leer vuelve como None y cuenta como día sin leer.
    El aviso al log lo escribe el proceso que lee, que puede no
    tener el log configurado: lo que no se pierde es la cuenta, que va en la fila.
    """
    carpeta, fecha, pedidos, rastreos, descartadas = tarea
    lista = leer_del_archivo(carpeta)(fecha)
    return fecha, (None if lista is None else _buscar_en(lista, pedidos, rastreos, descartadas))


def _leer_todas(leer, fechas, planes):
    """(fecha, {índice del plan: rango de páginas}, o None si no se pudo leer),
    una publicación por vez.

    EN PARALELO cuando se lee del archivo. El tiempo de una búsqueda hacia atrás es casi todo extraer el
    texto, así que leer de a `politicas.PROCESOS_EDICTOS` es lo único que lo baja sin guardar
    nada. Secuencial cuando `leer` no es el del archivo, que es como leen los
    tests, y con una sola publicación, donde un proceso más no compra nada.
    """
    tareas = [(getattr(leer, "carpeta", None), f,
               [(i, p["seg"]["apellidos"], p["seg"]["nombres"])
                for i, p in enumerate(planes) if f in p["a_leer"]],
               # La releída conserva las débiles, como la búsqueda que no pudo leer ese día.
               frozenset(i for i, p in enumerate(planes) if p["rastreo"] or p.get("releida")),
               {i: p["descartadas"] for i, p in enumerate(planes) if p.get("descartadas")})
              for f in fechas]
    en_paralelo = (tareas and tareas[0][0] is not None
                   and politicas.PROCESOS_EDICTOS > 1 and len(tareas) > 1)
    if not en_paralelo:
        for _, fecha, pedidos, rastreos, descartadas in tareas:
            lista = leer(fecha)
            yield fecha, (None if lista is None else _buscar_en(lista, pedidos, rastreos, descartadas))
        return
    # "Spawn" y no "fork": la conexión a Postgres está abierta, y un proceso que
    # hereda su descriptor sin usarlo igual es una forma de romperla.
    with ProcessPoolExecutor(max_workers=politicas.PROCESOS_EDICTOS,
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        yield from pool.map(_leer_y_buscar, tareas, chunksize=1)


def seguimientos(conn):
    """Los seguimientos activos, con el destino donde avisar (o None): el de Telegram si lo hay y, si no, el de CORREO
    (una cuenta solo-correo recibe sus avisos de edictos por correo)."""
    cur = conn.execute(
        """
        select s.id, s.alias, s.usuario_id, s.apellidos, s.nombres, s.rastreo_pedido_at,
               s.rastreo_hecho_at, s.nombre_desde, s.ultima_publicacion_leida,
               s.dias_por_releer, s.solo_busqueda,
               -- LA MARCA DE LA DEMORA VIVE EN `usuarios`: es de
               -- la persona y no del nombre. Se trae como `demora_avisada_at`,
               -- que es el nombre que usa el resto de la tanda.
               u.edictos_demora_avisada_at as demora_avisada_at,
               (select d.id from destinos d
                 where d.usuario_id = s.usuario_id and d.tipo in ('telegram', 'email')
                   and d.verificado_at is not null and d.bloqueado_at is null
                 order by (d.tipo = 'telegram') desc, d.id limit 1) as destino_id
          from edictos_seguimientos s join usuarios u on u.id = s.usuario_id
         order by s.rastreo_pedido_at nulls last, s.usuario_id, s.id
        """)
    columnas = [c.name for c in cur.description]
    return [dict(zip(columnas, fila)) for fila in cur.fetchall()]


def iues_a_mirar(conn):
    """Los expedientes cuyos edictos hay que mirar, con su IUE.

    **La fuente es `suscripciones` y no una tabla propia:** el seguimiento de edictos llega prendido al dar de alta un
    expediente, y `suscripciones.edictos_avisar` vive y muere con la suscripción: darla de baja se lo lleva sin que nadie
    se acuerde de nada. Ningún comando lo apaga hoy. El tope es el de expedientes, porque la unidad es el expediente.

    **Qué no hace, para que no se lea como el feature:** no mira el archivo, no
    arma ningún aviso. Es la fuente; el aviso y su página son aparte.

    **La IUE sale de `expedientes` y no se guarda en ningún lado nuevo:** ya
    está ahí porque la persona la declaró al dar de alta, así que acá no se
    crea ningún dato (R8: lo que esta regla no construye es un índice por
    nombre, y una IUE que la propia persona declaró no es eso).
    """
    cur = conn.execute("""
        select s.id as suscripcion_id, s.usuario_id, s.alias, e.iue,
               (select d.id from destinos d
                 where d.usuario_id = s.usuario_id and d.tipo in ('telegram', 'email')
                   and d.verificado_at is not null and d.bloqueado_at is null
                 order by (d.tipo = 'telegram') desc, d.id limit 1) as destino_id
          from suscripciones s join expedientes e on e.id = s.expediente_id
         where s.activa and s.edictos_avisar
         order by s.id
    """)
    columnas = [c.name for c in cur.description]
    return [dict(zip(columnas, fila)) for fila in cur.fetchall()]


def _avisar_si_se_acerca_al_tope(antes, ahora_hechos, postergados=0):
    """Dos avisos a quien opera: al acercarse al tope del día y al alcanzarlo.

    POR QUÉ: el resumen sale a las 08:00 y cuenta lo de ayer, así que por ahí
    las búsquedas que quedaron afuera ya esperaron un día. Si el tope se toca
    seguido hay uso real y hay que revisar el límite antes de que a alguien le
    toque esperar.

    **Es lo que sostiene la promesa** del aviso a la persona («en los próximos días»): con la alerta se
    puede subir el tope a tiempo, y sin ella esa promesa no se podría escribir.

    Se avisa al cruzar y no al estar encima, y es lo que lo hace usable: la
    tanda de los rastreos corre **cada minuto**, así que «avisar mientras el día
    esté sobre el umbral» serían cientos de mensajes. Cruzar pasa una vez por
    día, y por eso no hace falta ninguna marca en disco.

    Los postergados son los de esta corrida, no los del día: los del día los
    cuenta el resumen. Se dicen porque son el número que convierte «se está
    acercando» en «ya le tocó esperar a alguien».

    No lleva nada de nadie: números y nada más.
    """
    despues = antes + ahora_hechos
    tope = politicas.MAX_RASTREOS_EDICTOS_DIA
    cola = f" {postergados} quedaron esperando." if postergados else ""
    if antes < politicas.RASTREOS_EDICTOS_AVISO <= despues < tope:
        alertas.avisar(f"Edictos: {despues} búsquedas hechas hoy, de {tope} que entran "
                       f"en el día.{cola}")
    elif antes < tope <= despues:
        alertas.avisar(f"Edictos: se alcanzó el tope del día, {tope} búsquedas.{cola} "
                       f"Las que queden se hacen en los días siguientes.")


def _local(momento):
    return momento.astimezone(politicas.TZ).date()


def _plan(seg, dias, desde, hoy):
    """(es rastreo, días a leer, días sin leer) de una persona."""
    leidas = {f for f, d in dias.items() if d["estado"] == archivo.LEIDA}
    sin_leer = {f for f, d in dias.items() if d["estado"] == archivo.NO_LEIDA}
    releer = {f for f in (seg["dias_por_releer"] or []) if f >= desde}
    if seg["rastreo_pedido_at"] and not seg["rastreo_hecho_at"]:
        inicio = max(desde, seg["nombre_desde"] or desde)
        a_leer = {f for f in leidas if f >= inicio}
        return True, a_leer, {f for f in sin_leer if f >= inicio} | (releer - leidas)
    inicio = seg["nombre_desde"] or (_local(seg["rastreo_hecho_at"]) if seg["rastreo_hecho_at"] else hoy)
    inicio = max(desde, inicio)
    ultima = seg["ultima_publicacion_leida"]
    nuevas = {f for f in leidas if f >= inicio
              and (ultima is None or dias[f]["numero"] is None or dias[f]["numero"] > ultima)}
    a_leer = nuevas | (releer & leidas)
    return False, a_leer, ({f for f in sin_leer if f >= inicio} | releer) - leidas


def _plan_releida(seg, dias, desde):
    """(días a leer, días que siguen sin leer) de una búsqueda de una sola vez ya hecha: solo los que le quedaron sin
    leer, nunca uno posterior. El que resultó no tener publicación deja de contar como sin leer."""
    releer = {f for f in (seg["dias_por_releer"] or []) if f >= desde}
    estado = {f: dias[f]["estado"] for f in releer if f in dias}
    a_leer = {f for f in releer if estado.get(f) == archivo.LEIDA}
    return a_leer, {f for f in releer - a_leer if estado.get(f) != archivo.SIN_PUBLICACION}


def _soltar_marcas_de_demora(conn):
    """Pone en null la marca de «ya le dijimos que espera» de quien no tiene esperando la búsqueda que la puso.

    La marca es de la persona (`usuarios.edictos_demora_avisada_at`) y dice que el aviso de demora o de tope ya salió.
    Sirve mientras espera la búsqueda por la que salió; cuando esa búsqueda termina o se borra, la marca vieja callaría
    a la siguiente. **Se suelta cuando no queda esperando ninguna búsqueda de la persona pedida hasta el momento del
    aviso**: una pedida después es otra búsqueda, y no la frena.

    Un solo lugar, al empezar cada tanda, y no uno por cada camino que termina o borra una búsqueda (la tanda que la
    resuelve, apagar o cambiar desde el bot o la web, borrar todo): un camino nuevo que se olvidara de soltarla
    volvería, sin que nada falle, al aviso una sola vez por persona. Ningún tope cambia: la marca solo decide si se
    repite un mensaje.
    """
    conn.execute(
        "update usuarios u set edictos_demora_avisada_at = null"
        " where u.edictos_demora_avisada_at is not null"
        "   and not exists (select 1 from edictos_seguimientos s"
        "                    where s.usuario_id = u.id and s.rastreo_hecho_at is null"
        "                      and s.rastreo_pedido_at <= u.edictos_demora_avisada_at)")


def _avisar_demora(conn, seg, ahora):
    """El aviso de que todavía no pudimos buscar. Devuelve
    1 si salió.

    CUÁNDO: el rastreo lleva más de `politicas.HORAS_RASTREO_TRABADO` pendiente,
    que es el mismo umbral con el que el resumen alerta al responsable. Antes de
    eso no hay nada que avisar. Con el archivo completo la búsqueda de cada
    minuto lo resuelve; con el archivo incompleto la búsqueda sale sin hacer
    nada, y este aviso lo manda la tanda de la noche.

    Una vez por búsqueda: `demora_avisada_at` lo marca, y `_soltar_marcas_de_demora` la vuelve a null cuando la
    búsqueda que la puso termina o se borra, así que la siguiente puede avisar otra vez. Sin la marca el mismo mensaje
    saldría en cada corrida mientras el archivo esté a medias, que es acoso y además enseña a ignorarlo.

    Lo que no cubre: si la tanda no corre, este aviso tampoco sale. Del otro lado eso lo agarra la alerta de rastreos
    trabados del resumen, que no depende de la tanda.
    """
    if seg["demora_avisada_at"] is not None or not seg["rastreo_pedido_at"]:
        return 0
    if seg["rastreo_pedido_at"] >= ahora - timedelta(hours=politicas.HORAS_RASTREO_TRABADO):
        return 0
    with conn.transaction():
        # Se vuelve a mirar con `for update`, igual que al guardar un aviso: entre
        # la lectura y acá la persona pudo apagar el seguimiento.
        # Dos pasos: la marca de «ya avisamos» vive en `usuarios` porque es un hecho de la persona y no
        # del nombre (por nombre, tres nombres pendientes mandarían tres avisos iguales).
        # Por `id`: con dos nombres buscados, por `usuario_id` esto
        # contestaría «sigue pendiente» mirando una fila cualquiera, que puede
        # ser la del otro nombre. La marca de «ya avisamos» sí es de la persona
        # y se queda en `usuarios`, abajo: avisarle dos veces que espera es lo
        # que esa marca existe para no hacer.
        sigue = conn.execute(
            "select 1 from edictos_seguimientos"
            " where id = %s and rastreo_hecho_at is null for update",
            (seg["id"],)).fetchone()
        if not sigue:
            return 0
        avisada = conn.execute(
            "select edictos_demora_avisada_at from usuarios where id = %s for update",
            (seg["usuario_id"],)).fetchone()
        if not avisada or avisada[0] is not None:
            return 0
        conn.execute(
            "insert into edictos_avisos (usuario_id, destino_id, motivo, publicaciones,"
            " seguimiento_id) values (%s, %s, 'demora', '{}', %s)",
            (seg["usuario_id"], seg["destino_id"], seg["id"]))
        conn.execute("update usuarios set edictos_demora_avisada_at = now()"
                     " where id = %s", (seg["usuario_id"],))
    return 1


def _avisar_tope(conn, seg):
    """El aviso de que hoy la búsqueda no entró en el día. Devuelve 1 si
    salió.

    La misma marca que la demora, `demora_avisada_at`, que significa
    **ya le dijimos una vez que su búsqueda está esperando**. Una segunda
    columna serían dos ideas de lo mismo, y decirle dos veces que espera
    —una por cada motivo nuestro— es lo que esa marca existe para no hacer.

    Sin la marca saldría uno por minuto: la tanda de los rastreos corre cada
    minuto, y mientras el día esté sobre el tope este caso se repite en cada
    corrida.
    """
    if seg["demora_avisada_at"] is not None or seg["destino_id"] is None:
        return 0
    with conn.transaction():
        # Se vuelve a mirar con `for update`, igual que la demora: entre la
        # lectura y acá la persona pudo apagar el seguimiento.
        # Dos pasos: la marca de «ya avisamos» vive en `usuarios` porque es un hecho de la persona y no
        # del nombre (por nombre, tres nombres pendientes mandarían tres avisos iguales).
        # Por `id`: con dos nombres buscados, por `usuario_id` esto
        # contestaría «sigue pendiente» mirando una fila cualquiera, que puede
        # ser la del otro nombre. La marca de «ya avisamos» sí es de la persona
        # y se queda en `usuarios`, abajo: avisarle dos veces que espera es lo
        # que esa marca existe para no hacer.
        sigue = conn.execute(
            "select 1 from edictos_seguimientos"
            " where id = %s and rastreo_hecho_at is null for update",
            (seg["id"],)).fetchone()
        if not sigue:
            return 0
        avisada = conn.execute(
            "select edictos_demora_avisada_at from usuarios where id = %s for update",
            (seg["usuario_id"],)).fetchone()
        if not avisada or avisada[0] is not None:
            return 0
        conn.execute(
            "insert into edictos_avisos (usuario_id, destino_id, motivo, publicaciones,"
            " seguimiento_id) values (%s, %s, 'tope', '{}', %s)",
            (seg["usuario_id"], seg["destino_id"], seg["id"]))
        conn.execute("update usuarios set edictos_demora_avisada_at = now()"
                     " where id = %s", (seg["usuario_id"],))
    return 1


def _paginas(coincidencias, orden):
    """(páginas desde, páginas hasta) de esas publicaciones, en ese orden. Un
    elemento nulo es una publicación donde no se pudo ubicar la entrada."""
    rangos = [coincidencias[f] for f in orden]
    return ([r[0] if r else None for r in rangos], [r[1] if r else None for r in rangos])


def _coincidencia(fecha, entrada):
    """Lo que se guarda de una coincidencia por IUE: dónde está y qué entrada es.
    Ni el texto, ni la IUE, ni el nombre.

    La huella es un hash y la línea una posición: las dos acotadas por su test
    en `tests/test_edictos_paginas.py`, que es el que mira la fila del aviso.
    """
    rango = edictos.rango_de_paginas([entrada])
    return {"fecha": fecha,
            "desde": rango[0] if rango else None,
            "hasta": rango[1] if rango else None,
            "linea": entrada.linea,
            "huella": edictos.huella_de(entrada)}


def _columnas(coincidencias, dias):
    """Las columnas paralelas del aviso, **una posición por coincidencia y no
    por publicación**.

    Por qué: una publicación puede traer dos entradas de la misma
    IUE —**muchas publicaciones del archivo tienen alguna IUE repetida, hasta 16
    entradas**— y
    con una posición por publicación habría que elegir una línea y tirar las
    otras. Tirarlas rompe las dos cosas que existen para dar: la
    entrada que no quedó se lee por página, y el número de edictos del aviso
    subcontaría.

    `publicaciones` y `fechas` repiten el número y la fecha, que es lo que
    mantiene todo uno a uno con el `check` de la tabla.

    El orden es por número de publicación y, dentro, por línea: la página lo usa
    para mostrar de la más nueva a la más vieja, y dentro de una publicación el
    orden del documento es el de las líneas.
    """
    orden = sorted(coincidencias,
                   key=lambda c: (dias[c["fecha"]]["numero"],
                                  -1 if c["linea"] is None else c["linea"]))
    return ([dias[c["fecha"]]["numero"] for c in orden],
            [c["fecha"] for c in orden],
            [c["desde"] for c in orden],
            [c["hasta"] for c in orden],
            [c["linea"] for c in orden],
            [c["huella"] for c in orden])


def _descartadas(conn, ids):
    """{id del nombre buscado: huellas que la persona marcó como «Edicto erróneo»}. Solo hashes (R8)."""
    if not ids:
        return {}
    salida = {}
    for seg_id, huella in conn.execute(
            "select seguimiento_id, huella from edictos_descartados where seguimiento_id = any(%s)",
            (list(ids),)).fetchall():
        salida.setdefault(seg_id, set()).add(huella)
    return salida


def _guardar_huellas(conn, aviso_id, huellas):
    """La huella de cada edicto del aviso, para que «Edicto erróneo» sepa cuál marcar."""
    for h in sorted(set(huellas)):
        conn.execute("insert into edictos_avisos_huellas (aviso_id, huella) values (%s, %s)"
                     " on conflict do nothing", (aviso_id, h))


def _sin_las_ya_avisadas(conn, seg_id, coincidencias, huellas):
    """Las fechas que traen algún edicto que ningún aviso de ese nombre trae. Un día sin huellas se queda."""
    ya = {h for (h,) in conn.execute(
        "select h.huella from edictos_avisos_huellas h join edictos_avisos a on a.id = h.aviso_id"
        " where a.seguimiento_id = %s", (seg_id,)).fetchall()}
    return {f: r for f, r in coincidencias.items() if not huellas.get(f) or set(huellas[f]) - ya}


def _guardar(conn, seg, rastreo, coincidencias, leidos, sin_leer, dias, huellas=None, releida=False):
    """Los avisos de una persona y lo que queda para la próxima. Si entre la
    lectura y acá apagó el seguimiento o cambió el nombre, no se escribe nada.

    `releida` es una búsqueda de una sola vez que volvió sobre sus días sin leer: lo que aparezca sale como resultado
    de la búsqueda (`rastreo`, cuyos textos no afirman que se siga buscando), y sin nada nuevo no sale ningún mensaje."""
    with conn.transaction():
        # Por `id` y no por (usuario, nombre): es exacto, y además es la unidad
        # con la que el `update` del final tiene que cerrar.
        sigue = conn.execute(
            "select 1 from edictos_seguimientos where id = %s"
            " and apellidos = %s and nombres = %s for update",
            (seg["id"], seg["apellidos"], seg["nombres"])).fetchone()
        if not sigue:
            return 0
        numeros_leidos = sorted(dias[f]["numero"] for f in leidos if dias[f]["numero"] is not None)
        avisos = 0
        if releida:
            coincidencias = _sin_las_ya_avisadas(conn, seg["id"], coincidencias, huellas or {})
        if rastreo or (releida and coincidencias):
            # El número y la fecha de cada coincidencia, en el mismo orden: son el
            # mismo dato, y la fecha es la que sobrevive a la rotación (R8).
            # Y la página de cada una, en el mismo orden: solo la página.
            orden = sorted(coincidencias, key=lambda f: dias[f]["numero"])
            nums = [dias[f]["numero"] for f in orden]
            desde, hasta = _paginas(coincidencias, orden)
            aviso_id = conn.execute(
                "insert into edictos_avisos (usuario_id, destino_id, motivo, publicacion_desde,"
                " publicacion_hasta, publicaciones, fechas, paginas_desde, paginas_hasta,"
                " fecha_desde, fecha_hasta, dias_sin_leer, publicaciones_leidas,"
                " seguimiento_id)"
                " values (%s, %s, 'rastreo', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " returning id",
                (seg["usuario_id"], seg["destino_id"], numeros_leidos[0], numeros_leidos[-1],
                 nums, orden, desde, hasta, min(leidos), max(leidos), sorted(sin_leer),
                 len(leidos), seg["id"])).fetchone()[0]
            _guardar_huellas(conn, aviso_id, [h for f in orden for h in (huellas or {}).get(f, ())])
            avisos = 1
        else:
            # De a un edicto por vez (R8): un aviso por publicación.
            for f in sorted(coincidencias):
                n = dias[f]["numero"]
                desde, hasta = _paginas(coincidencias, [f])
                aviso_id = conn.execute(
                    "insert into edictos_avisos (usuario_id, destino_id, motivo,"
                    " publicacion_desde, publicacion_hasta, publicaciones, fechas,"
                    " paginas_desde, paginas_hasta, fecha_desde, fecha_hasta,"
                    " publicaciones_leidas, seguimiento_id)"
                    " values (%s, %s, 'nuevo', %s, %s, %s, %s, %s, %s, %s, %s, 1, %s)"
                    " returning id",
                    (seg["usuario_id"], seg["destino_id"], n, n, [n], [f], desde, hasta,
                     f, f, seg["id"])).fetchone()[0]
                _guardar_huellas(conn, aviso_id, (huellas or {}).get(f, ()))
                avisos += 1
        ultima = max([seg["ultima_publicacion_leida"] or 0] + numeros_leidos) or None
        # Por `id` y no por `usuario_id`: con dos nombres buscados, por usuario pisaría
        # `ultima_publicacion_leida` y `rastreo_hecho_at` del OTRO y le daría por hecha una búsqueda que no se hizo.
        conn.execute(
            "update edictos_seguimientos set ultima_publicacion_leida = %s,"
            " dias_por_releer = %s,"
            " rastreo_hecho_at = case when %s then now() else rastreo_hecho_at end,"
            # Si había días para leer y no se pudo ninguno, no se buscó: la cuenta no dice que sí.
            " revisado_at = case when %s then now() else revisado_at end"
            " where id = %s",
            (ultima, sorted(sin_leer), rastreo, bool(leidos) or not sin_leer, seg["id"]))
        return avisos


def _pendiente(seg):
    return bool(seg["rastreo_pedido_at"]) and not seg["rastreo_hecho_at"]


def _rastreo_iue_hecho(conn, suscripcion_id):
    """Si ya se hizo la búsqueda hacia atrás de ese expediente.

    **La marca es el aviso, y no una columna nueva.** Un rastreo deja un aviso
    siempre, con coincidencias o sin ellas (R8), así que preguntar si existe
    contesta exactamente lo mismo que una columna `rastreo_hecho_at` por
    expediente, **sin un segundo lugar donde viva el mismo hecho** y sin
    una migración. Y se borra con la suscripción: darla de baja se lleva
    sus avisos en cascada.
    """
    return conn.execute(
        "select 1 from edictos_avisos where suscripcion_id = %s and motivo = 'rastreo'",
        (suscripcion_id,)).fetchone() is not None


def _reportadas(conn, suscripcion_id):
    """Las publicaciones de ese expediente que ya se procesaron, por su número.

    Es lo que evita mirar dos veces la misma publicación, y nada más. No es lo
    que evita avisar dos veces el mismo edicto: un edicto se publica diez días
    hábiles (artículo 89) y la publicación de mañana nunca salió en un aviso.
    Eso lo hace `_avisadas_por_huella`; acá vive la idempotencia, que
    hace falta porque la tanda recorre la ventana entera todas las noches.

    Por qué así y no con una marca de «hasta dónde miré»: una noche sin
    coincidencias no escribe ningún aviso, así que una marca que avanzara con
    los avisos se quedaría quieta y habría que avanzarla aparte —o sea un
    segundo estado del mismo hecho—. Recorrer el índice de la ventana entera
    cuesta lo mismo con 3 IUE que con 300, así que preguntar
    qué ya salió es más barato que recordar hasta dónde se llegó.
    """
    filas = conn.execute(
        "select publicaciones from edictos_avisos where suscripcion_id = %s",
        (suscripcion_id,)).fetchall()
    return {n for (nums,) in filas for n in (nums or [])}


def _avisadas_por_huella(conn, suscripcion_id):
    """Qué edicto de ese expediente ya tiene aviso, y en cuál. Huella -> aviso.

    **Es lo que evita un mensaje por noche del mismo edicto**,
    y es lo que `_reportadas` no puede hacer: un edicto se publica diez días
    hábiles (artículo 89) y **cada día es otra publicación**, así que preguntar
    por el NÚMERO siempre contesta que la de hoy no salió en ningún aviso. La
    unidad del edicto es su huella, que es la misma en los diez días.

    El test que lo cubre avisa una sola vez el mismo edicto en dos publicaciones.

    Devuelve el aviso más nuevo que trae cada huella, que es donde se suman las
    apariciones: la página muestra **un bloque por edicto con las fechas en que
    salió** (R8, extensión), así que las diez apariciones de un
    edicto tienen que vivir en una fila y no en diez.

    Un aviso sin huellas no puede ser destino y queda afuera por el `where`: sin
    huellas no hay con qué emparejar.
    """
    filas = conn.execute(
        "select id, huellas from edictos_avisos where suscripcion_id = %s"
        " and huellas is not null order by creado_at, id",
        (suscripcion_id,)).fetchall()
    return {h: aviso for aviso, huellas in filas for h in (huellas or []) if h}


def _sumar_apariciones(conn, aviso_id, coincidencias, dias):
    """Suma apariciones de un edicto que ya tiene aviso, sin mandar nada.

    **No toca `estado`**: el mensaje de ese aviso ya salió y no hay nada nuevo
    que decirle a la persona —es el mismo edicto, publicándose—. Volverlo a
    `pendiente` es lo que hace a propósito para reenviar el enlace, y acá
    sería un aviso por noche.

    **Las columnas se reescriben ordenadas y no se pegan al final:** el orden es
    el de `_columnas` —por número de publicación y, dentro, por línea— y un día
    que no se pudo leer y se lee más tarde trae una publicación más vieja que
    las que ya están.

    **`publicaciones_leidas` no se mueve:** describe la lectura del mensaje que
    ya salió, y el sender lo usa solo para el del rastreo. El rango sí se
    ensancha, porque el `check` lo exige y porque es cierto: esa publicación se
    leyó.
    """
    pubs, fechas, p_desde, p_hasta, lineas, huellas = conn.execute(
        "select publicaciones, fechas, paginas_desde, paginas_hasta, lineas,"
        " huellas from edictos_avisos where id = %s for update",
        (aviso_id,)).fetchone()
    n = len(pubs)
    filas = list(zip(pubs, fechas, p_desde or [None] * n, p_hasta or [None] * n,
                     lineas, huellas))
    filas += [(dias[c["fecha"]]["numero"], c["fecha"], c["desde"], c["hasta"],
               c["linea"], c["huella"]) for c in coincidencias]
    filas.sort(key=lambda f: (f[0], -1 if f[4] is None else f[4]))
    cols = [list(col) for col in zip(*filas)]
    conn.execute(
        "update edictos_avisos set publicaciones = %s, fechas = %s,"
        " paginas_desde = %s, paginas_hasta = %s, lineas = %s, huellas = %s,"
        " publicacion_desde = least(publicacion_desde, %s),"
        " publicacion_hasta = greatest(publicacion_hasta, %s),"
        " fecha_desde = least(fecha_desde, %s),"
        " fecha_hasta = greatest(fecha_hasta, %s) where id = %s",
        (*cols, min(cols[0]), max(cols[0]), min(cols[1]), max(cols[1]), aviso_id))


def _guardar_iue(conn, p, dias, leidos, sin_leer):
    """Los avisos de un expediente. Devuelve (avisos escritos, apariciones sumadas).

    Si entre la lectura y acá apagó los edictos de ese expediente, o lo dio de
    baja, no se escribe nada: es la misma guarda que el camino por nombre, con
    el interruptor en lugar del nombre.
    """
    with conn.transaction():
        sigue = conn.execute(
            "select 1 from suscripciones where id = %s and activa and edictos_avisar"
            " for update", (p["suscripcion_id"],)).fetchone()
        if not sigue:
            return 0, 0
        numeros = sorted(dias[f]["numero"] for f in leidos
                         if dias[f]["numero"] is not None)
        if p["rastreo"]:
            if not numeros:
                return 0, 0
            nums, fechas_, desde, hasta, lineas, huellas = _columnas(
                p["coincidencias"], dias)
            conn.execute(
                "insert into edictos_avisos (usuario_id, destino_id, suscripcion_id,"
                " motivo, publicacion_desde, publicacion_hasta, publicaciones, fechas,"
                " paginas_desde, paginas_hasta, lineas, huellas, fecha_desde,"
                " fecha_hasta, dias_sin_leer, publicaciones_leidas)"
                " values (%s, %s, %s, 'rastreo', %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, %s, %s)",
                (p["usuario_id"], p["destino_id"], p["suscripcion_id"],
                 numeros[0], numeros[-1], nums, fechas_, desde, hasta, lineas, huellas,
                 min(leidos), max(leidos), sorted(sin_leer), len(leidos)))
            return 1, 0
        # De a un edicto por vez, y la unidad del edicto es su huella:
        # un edicto nuevo es un aviso; una aparición más de uno que ya avisamos
        # se suma a SU aviso y no manda nada (artículo 89: son diez días).
        escritos, sumadas = 0, 0
        por_fecha = {}
        for c in p["coincidencias"]:
            por_fecha.setdefault(c["fecha"], []).append(c)
        for f in sorted(por_fecha):
            n = dias[f]["numero"]
            # El número sigue siendo la unidad de lo ya procesado: el archivo de
            # una fecha no cambia, así que una publicación que ya está en un
            # aviso se mira una vez. Sin eso, cada noche sumaría de nuevo las
            # mismas apariciones.
            if n is None or n in p["ya"]:
                continue
            nuevas, conocidas = [], {}
            for c in por_fecha[f]:
                aviso = p["huellas"].get(c["huella"])
                if aviso is None:
                    nuevas.append(c)
                else:
                    conocidas.setdefault(aviso, []).append(c)
            for aviso, cs in conocidas.items():
                _sumar_apariciones(conn, aviso, cs, dias)
                sumadas += len(cs)
            if not nuevas:
                continue
            nums, fechas_, desde, hasta, lineas, huellas = _columnas(nuevas, dias)
            aviso_id = conn.execute(
                "insert into edictos_avisos (usuario_id, destino_id, suscripcion_id,"
                " motivo, publicacion_desde, publicacion_hasta, publicaciones, fechas,"
                " paginas_desde, paginas_hasta, lineas, huellas, fecha_desde,"
                " fecha_hasta, publicaciones_leidas)"
                " values (%s, %s, %s, 'nuevo', %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, 1) returning id",
                (p["usuario_id"], p["destino_id"], p["suscripcion_id"], n, n, nums,
                 fechas_, desde, hasta, lineas, huellas, f, f)).fetchone()[0]
            # Y queda registrado para las fechas que siguen en esta misma
            # corrida: un edicto que empieza hoy y sigue mañana entra entero en
            # la primera noche en que el archivo trae los dos días.
            for h in huellas:
                p["huellas"][h] = aviso_id
            escritos += 1
        return escritos, sumadas


def _contar_iues(conn, hoy, cuenta):
    """Las cuentas del camino por IUE. Salen de los dos caminos de salida de
    `correr_iues`, porque si no, el día en que nadie esperaba nada se leería
    igual que el día en que el camino no corrió."""
    metricas.contar(conn, hoy, metricas.EDICTOS_IUE_RASTREOS, cuenta["rastreos"])
    metricas.contar(conn, hoy, metricas.EDICTOS_IUE_AVISOS, cuenta["avisos"])
    metricas.contar(conn, hoy, metricas.EDICTOS_IUE_SIN_ARCHIVO, cuenta["sin_archivo"])
    metricas.contar(conn, hoy, metricas.EDICTOS_IUE_APARICIONES,
                    cuenta["apariciones"])


def correr_iues(conn, hoy, carpeta, solo_rastreos=False):
    """Los edictos de los expedientes que la persona sigue.

    **La ventana es la del archivo y no la del nombre**, que es para lo que se
    guardan doce meses: la IUE la declaró la propia persona al
    dar de alta, así que mirar un año atrás no expone a nadie. Por nombre la
    ventana es `DIAS_NOMBRE_EDICTOS` (otra constante, aunque hoy valga lo mismo), y lo que lo acota son los topes.

    **No entra al tope del día ni al de la tabla de tramos**:
    el tope de rastreos es el de R8 —hacer visible el barrido por nombre— y acá
    no hay ningún nombre; y leer el archivo no le pide nada al Poder Judicial.

    **Una pasada por publicación, con todas las IUE a la vez.** El costo es
    recorrer los índices y no crece con la lista.

    **Por el camino del índice**, que es el que no lee los nombres de miles de
    terceros: el `.pre` se abre solo si el `.iue` coincidió, y solo en sus
    líneas (R8).

    Con `solo_rastreos` solo hace la búsqueda hacia atrás, igual que el camino
    por nombre: mirar lo nuevo es de la tanda de la noche, una vez por día.
    """
    cuenta = {"rastreos": 0, "avisos": 0, "sin_archivo": 0, "sin_destino": 0,
              "apariciones": 0}
    items = iues_a_mirar(conn)
    if not items:
        _contar_iues(conn, hoy, cuenta)
        return cuenta
    desde = archivo.inicio_ventana(hoy, politicas.DIAS_ARCHIVO_EDICTOS)
    dias = archivo.dias(conn, desde)
    completa = archivo.ventana_cubierta(dias, hoy, politicas.DIAS_ARCHIVO_EDICTOS)
    leidas = sorted(f for f, d in dias.items() if d["estado"] == archivo.LEIDA)
    sin_leer = sorted(f for f, d in dias.items() if d["estado"] == archivo.NO_LEIDA)

    planes = []
    for it in items:
        if it["destino_id"] is None:
            cuenta["sin_destino"] += 1
            continue
        hecho = _rastreo_iue_hecho(conn, it["suscripcion_id"])
        if hecho and solo_rastreos:
            continue
        if not hecho and not completa:
            # El mismo criterio que por nombre: una búsqueda hacia atrás sobre
            # un archivo a medio llenar cubre menos de lo que dice, y su aviso
            # queda como la marca de que ya se hizo. Espera a que esté completo.
            cuenta["sin_archivo"] += 1
            continue
        planes.append({
            **it, "rastreo": not hecho, "coincidencias": [],
            "ya": set() if not hecho else _reportadas(conn, it["suscripcion_id"]),
            "huellas": {} if not hecho else _avisadas_por_huella(
                conn, it["suscripcion_id"])})
    if not planes:
        # Las cuentas salen igual: «nadie esperando» y «no corrió» dan cero los
        # dos, y el resumen los tiene que separar.
        _contar_iues(conn, hoy, cuenta)
        return cuenta

    iues = sorted({p["iue"] for p in planes})
    leidos, no_leidos = set(), set(sin_leer)
    for fecha in leidas:
        cruce = cruzar_iues_del_archivo(carpeta, fecha, iues)
        if cruce is None:
            # La publicación no está en el archivo: es un día que no se pudo
            # leer, igual que por nombre.
            no_leidos.add(fecha)
            continue
        leidos.add(fecha)
        for p in planes:
            halladas = cruce.get(p["iue"])
            if halladas:
                # Una por entrada y no una por publicación: el rango que
                # cubre todas juntas y no dice en qué línea está ninguna.
                p["coincidencias"] += [_coincidencia(fecha, e) for e in halladas]

    for p in planes:
        if p["rastreo"] and not leidos:
            # La ventana figura cubierta (las filas dicen que la publicación
            # está) y no se pudo leer ninguna: acá no puede salir el aviso,
            # porque sería la marca de una búsqueda que no leyó nada. Cuenta como esperando el
            # archivo, que es lo que el resumen alerta.
            cuenta["sin_archivo"] += 1
            continue
        escritos, sumadas = _guardar_iue(conn, p, dias, leidos, no_leidos)
        cuenta["avisos"] += escritos
        cuenta["apariciones"] += sumadas
        if p["rastreo"] and escritos:
            cuenta["rastreos"] += 1
    _contar_iues(conn, hoy, cuenta)
    return cuenta


def correr(conn, hoy, leer, ahora=None, solo_rastreos=False):
    """Una tanda. Devuelve las cuentas, sin nombres.

    Con `solo_rastreos` es la búsqueda al pedirla: la corre un
    timer cada minuto y resuelve solo los rastreos pendientes. No mira hacia
    adelante —eso es de la tanda de la noche, una vez por día— y no cuenta nada
    que se repetiría en cada minuto: ni que la tanda corrió, ni los postergados
    por el tope o por el archivo, ni los seguimientos sin Telegram. De esas
    cuentas se encarga la tanda de la noche. Lo único que cuenta es lo que pasa
    una vez: el rastreo hecho, y el que falló.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    cuenta = {"rastreos": 0, "avisos": 0, "tope": 0, "sin_archivo": 0, "sin_destino": 0,
              "demoras": 0, "fallidos": 0}
    # Los edictos por IUE van primero y en su propio `try`: es
    # otro camino, con otra ventana y otra fuente, y una falla suya no puede
    # dejar sin búsqueda a quien pidió la de su nombre. Mismo criterio que el
    # sender, que despacha los de edictos en su propio `try`.
    # De dónde sale la carpeta: del propio lector, que la trae para poder leer
    # varias a la vez. Un lector sin carpeta es un doble de un test, y
    # entonces este camino no corre: **se dice en el log y queda en las cuentas**,
    # porque saltearlo en silencio se vería igual que correrlo sin encontrar
    # nada.
    carpeta = getattr(leer, "carpeta", None)
    if carpeta is None:
        log.info("edictos: el lector no trae carpeta, así que el camino por IUE "
                 "no corre en esta corrida")
        cuenta["iues"] = {"sin_carpeta": True}
    else:
        try:
            cuenta["iues"] = correr_iues(conn, hoy, carpeta, solo_rastreos)
        except Exception as e:
            # Solo la clase: el mensaje puede traer una ruta o un dato.
            log.error("edictos: el camino por IUE falló (%s); el de nombre corre "
                      "igual", type(e).__name__)
            cuenta["iues"] = {"error": type(e).__name__}
            # Una falla que nadie cuenta es un día que se ve igual que uno tranquilo. Las hermanas —la bajada y la búsqueda al pedirla— sí se cuentan.
            try:
                metricas.contar(conn, hoy, metricas.EDICTOS_IUES_FALLIDOS)
            except Exception as e2:
                log.error("edictos: tampoco se pudo contar la falla del camino por IUE (%s)", type(e2).__name__)
    # Antes de leer los seguimientos, para que la marca que traen ya sea la de la búsqueda que espera.
    _soltar_marcas_de_demora(conn)
    segs = seguimientos(conn)
    if solo_rastreos:
        segs = [s for s in segs if _pendiente(s) and s["destino_id"] is not None]
        if not segs:
            # El caso de casi todos los minutos: nada pedido, nada que leer.
            return cuenta
    # La tanda lee por nombre, así que su ventana es la de nombre y no la del
    # archivo: son dos constantes, aunque hoy valgan lo mismo.
    desde = archivo.inicio_ventana(hoy, politicas.DIAS_NOMBRE_EDICTOS)
    dias = archivo.dias(conn, desde)
    # El rastreo espera la ventana completa. Es uno solo por persona:
    # correrlo sobre un archivo a medio llenar lo gasta en menos de lo que dice.
    # Qué es completa lo define `archivo.ventana_cubierta`, que es la misma cuenta
    # que el bot usa para decirle a quien activa que todavía no se puede.
    completo = archivo.ventana_cubierta(dias, hoy, politicas.DIAS_NOMBRE_EDICTOS)
    if solo_rastreos and not completo:
        # Con el archivo incompleto sigue el camino: el bot ya lo dijo al
        # pedir, y el aviso de demora lo manda la tanda de la noche.
        return cuenta
    hechos_hoy = metricas.del_dia(conn, hoy).get(metricas.EDICTOS_RASTREOS_HECHOS, 0)

    descartadas = _descartadas(conn, [s["id"] for s in segs])
    planes = []
    for seg in segs:
        releida = bool(seg["solo_busqueda"] and seg["rastreo_hecho_at"])
        if releida:
            # Una búsqueda resuelta no mira hacia adelante: es lo único que la
            # distingue del seguimiento. Pero su resultado promete volver sobre
            # los días que no pudo leer, y esos se releen cuando ya están.
            rastreo, (a_leer, sin_leer) = False, _plan_releida(seg, dias, desde)
            if not a_leer:
                continue
        else:
            rastreo, a_leer, sin_leer = _plan(seg, dias, desde, hoy)
        if seg["destino_id"] is None:
            cuenta["sin_destino"] += 1
            continue
        if rastreo:
            if not completo or not a_leer:
                # Con el archivo incompleto, o sin ninguna publicación leída, no
                # hay rastreo que dar por hecho: queda pendiente para la próxima.
                # Y si lleva demasiado esperando, se lo decimos: el
                # texto del alta prometió que le íbamos a escribir, y el silencio
                # se lee como "no salió nada", que es lo contrario de lo que pasa.
                cuenta["sin_archivo"] += 1
                cuenta["demoras"] += _avisar_demora(conn, seg, ahora)
                continue
            if (politicas.LIMITES_EDICTOS  # Sin límites en el banco
                    and hechos_hoy + cuenta["rastreos"] >= politicas.MAX_RASTREOS_EDICTOS_DIA):
                cuenta["tope"] += 1
                # Y se le dice: sin mensaje quedaría esperando, con el texto del alta
                # prometiéndole que le escribíamos. El aviso dice que se hace en los próximos días, porque
                # acá sí se puede decir: no falta material, faltó lugar en el día.
                cuenta["demoras"] += _avisar_tope(conn, seg)
                continue
            cuenta["rastreos"] += 1
        planes.append({"seg": seg, "rastreo": rastreo, "releida": releida, "a_leer": a_leer,
                       "sin_leer": set(sin_leer), "leidos": set(), "coincidencias": {},
                       "descartadas": descartadas.get(seg["id"], set()), "huellas": {}})

    # Cada publicación se lee UNA vez, y se compara contra todos los que la necesitan.
    fechas = sorted(set().union(*(p["a_leer"] for p in planes)))
    # Se cuenta y se vuelve a lanzar. La cuenta va acá
    # porque acá está la conexión —el que lee puede ser otro proceso y
    # no la tiene— y el relanzamiento, porque lo que corta la búsqueda es
    # justamente lo que evita el falso negativo. Contar sin relanzar sería
    # cambiar un silencio por un número, con la persona igual de mal informada.
    try:
        for fecha, hallado in _leer_todas(leer, fechas, planes):
            for i, p in enumerate(planes):
                if fecha not in p["a_leer"]:
                    continue
                if hallado is None:
                    p["sin_leer"].add(fecha)
                    continue
                p["leidos"].add(fecha)
                if i in hallado:
                    p["coincidencias"][fecha] = hallado[i]
                    p["huellas"][fecha] = getattr(hallado, "huellas", {}).get(i, [])
    except ArchivoIlegible:
        metricas.contar(conn, hoy, metricas.EDICTOS_LECTURA_FALLIDA)
        raise

    for p in planes:
        if p["rastreo"] and not p["leidos"]:
            cuenta["rastreos"] -= 1
            # Con el archivo completo y ninguna publicación legible, al pedirla
            # es una FALLA: la tanda de la noche lo cuenta como esperando el
            # archivo, y la de cada minuto lo cuenta para su tope.
            cuenta["fallidos" if solo_rastreos else "sin_archivo"] += 1
            continue
        escritos = _guardar(conn, p["seg"], p["rastreo"], p["coincidencias"],
                            p["leidos"], p["sin_leer"], dias, p["huellas"], p["releida"])
        cuenta["avisos"] += escritos
        if p["rastreo"] and not escritos:
            # El nombre cambió o se borró mientras se leía: la búsqueda se
            # descartó y no cuenta como hecha, así el tope del día no cuenta
            # una de más.
            cuenta["rastreos"] -= 1

    _avisar_si_se_acerca_al_tope(hechos_hoy, cuenta["rastreos"], cuenta["tope"])
    if solo_rastreos:
        metricas.contar(conn, hoy, metricas.EDICTOS_RASTREOS_HECHOS, cuenta["rastreos"])
        metricas.contar(conn, hoy, metricas.EDICTOS_RASTREOS_FALLIDOS, cuenta["fallidos"])
        return cuenta
    metricas.contar(conn, hoy, metricas.EDICTOS_RASTREOS_HECHOS, cuenta["rastreos"])
    metricas.contar(conn, hoy, metricas.EDICTOS_RASTREOS_POR_TOPE, cuenta["tope"])
    metricas.contar(conn, hoy, metricas.EDICTOS_RASTREOS_SIN_ARCHIVO, cuenta["sin_archivo"])
    metricas.contar(conn, hoy, metricas.EDICTOS_SEGUIMIENTOS_SIN_DESTINO, cuenta["sin_destino"])
    metricas.contar(conn, hoy, metricas.EDICTOS_AVISOS_DEMORA, cuenta["demoras"])
    # Que corrió se cuenta aparte, al final: "no corrió" y "corrió y no encontró
    # nada" dan cero avisos los dos, y el resumen los tiene que separar.
    metricas.contar(conn, hoy, metricas.EDICTOS_TANDAS_CORRIDAS)
    return cuenta


def noche(conn, cliente, carpeta, hoy, leer):
    """La corrida de la noche: baja y, en el mismo proceso y con el candado ya
    tomado, corre la tanda.

    El orden lo asegura la secuencia, no el horario. El candado no espera: con
    un timer aparte, una bajada que se estira deja ese día sin tanda.

    Si la bajada falla, la tanda corre igual, sobre lo que ya está en el
    archivo. No hay riesgo de gastar un rastreo en menos de lo que dice: con el
    archivo incompleto `correr` no da ninguno por hecho. Lo que no se bajó queda
    para la corrida de la mañana, y la falla se cuenta.

    Y al revés: con el seguimiento apagado la bajada corre igual, y la tanda no.
    La bajada no depende del seguimiento: el archivo se llena y se mantiene antes
    de prender, y tener la ventana completa es la condición para prender (R8). Si
    esta corrida exigiera el interruptor, systemd la marcaría `failed` todas las
    noches y el resumen no lo diría: la línea de bajadas fallidas se cuenta acá
    adentro, así que una corrida que ni empieza no aparece.
    """
    try:
        archivo.bajar(conn, cliente, carpeta, hoy)
    except Exception as e:
        # Solo la clase: una excepción de red trae la dirección del pedido.
        log.error("edictos: la bajada de la noche falló (%s); la tanda corre igual",
                  type(e).__name__)
        metricas.contar(conn, hoy, metricas.EDICTOS_BAJADAS_FALLIDAS)
    if not politicas.EDICTOS_ACTIVO:
        log.info("edictos: la tanda no corre porque el seguimiento está apagado; "
                 "la bajada sí")
        return None
    return correr(conn, hoy, leer)


def disparar_busqueda():
    """Corre la búsqueda al pedirla en otro proceso, ahora.

    POR QUÉ: el timer corre cada minuto y la búsqueda tarda segundos, así que
    esperar al timer sería una parte importante de lo que espera la persona.

    Otro proceso y no un hilo: el bot atiende de a un mensaje, así que
    segundos adentro del bot son segundos sin atender a
    nadie más.

    No reemplaza al timer: si esto no sale —no se puede lanzar, el candado está
    tomado, la máquina está ocupada—, el minuto siguiente lo hace igual. Por eso
    no revienta nunca: devuelve si salió y quien llama sigue su camino.
    """
    import subprocess
    try:
        subprocess.Popen([sys.executable, "-m", "tanda_edictos", "--solo-rastreos"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except Exception as e:
        log.warning("edictos: no se pudo disparar la búsqueda (%s); la hace el "
                    "timer en su corrida", type(e).__name__)
        return False


def buscar_pedidas(dsn, ahora=None):
    """La búsqueda al pedirla: los rastreos pendientes, y nada más. La dispara un timer cada minuto.

    Un timer y no un proceso vivo: un proceso vivo más es una cosa más que se
    muere en silencio, y un timer que no dispara un minuto dispara el
    siguiente.

    No le pide nada al poder judicial, y por eso no mira el horario judicial:
    esa guarda es de la bajada, que sí le pide. Lee del disco, igual que la tanda
    de la noche, y no abre ninguna sesión de `requests`. Lo sostiene un test que
    corre esto con `requests` reventando si se lo llama.

    Dos a la vez no se pisan: la segunda no toma el candado y sale, y el rastreo
    lo resuelve el minuto siguiente. Una falla a la mitad no gasta nada:
    `rastreo_hecho_at` se escribe en la misma transacción que el aviso.

    Una falla que se repite no se reintenta para siempre: pasadas
    `politicas.MAX_FALLAS_RASTREOS_DIA` en el día, deja de intentar hasta el día
    siguiente y el rastreo queda para la tanda de la noche. El resumen lo alerta.
    """
    import psycopg
    ahora = ahora or datetime.now(politicas.TZ)
    hoy = ahora.date()
    with psycopg.connect(dsn, autocommit=True) as conn:
        fallas = metricas.del_dia(conn, hoy).get(metricas.EDICTOS_RASTREOS_FALLIDOS, 0)
        if fallas >= politicas.MAX_FALLAS_RASTREOS_DIA:
            log.warning("edictos: la búsqueda al pedirla falló %s veces hoy; no se "
                        "reintenta hasta mañana y queda para la tanda de la noche", fallas)
            return 0
        with archivo.candado(conn) as tomado:
            if not tomado:
                return 0
            try:
                cuenta = correr(conn, hoy, leer_del_archivo(archivo.directorio()), ahora,
                                solo_rastreos=True)
            except Exception as e:
                # Solo la clase: el mensaje de una excepción puede traer datos.
                log.error("edictos: la búsqueda al pedirla falló (%s)", type(e).__name__)
                metricas.contar(conn, hoy, metricas.EDICTOS_RASTREOS_FALLIDOS)
                return 1
            if cuenta["rastreos"] or cuenta["fallidos"] or cuenta.get("iues"):
                log.info("búsqueda al pedirla: %s", cuenta)
        # Y el aviso sale ahora, no en la próxima corrida del sender: resolver el
        # rastreo tarda segundos y el sender corre cada quince minutos. El aviso de
        # un expediente puede esperar; este lo está esperando una persona.
        # Fuera del candado: despachar no lee el archivo, y el candado es para
        # no leerlo dos veces a la vez. Un error antes de reclamar no pierde nada:
        # el aviso queda en la cola y lo manda el sender. Uno después de reclamar lo
        # deja en `enviando`, que no vuelve solo a la cola: ese lo ve el cuadre del
        # vigía al día siguiente.
        # Los de IUE también despachan acá: la búsqueda hacia
        # atrás de un expediente recién dado de alta la está esperando una
        # persona igual que la de un nombre, y el motivo es el mismo.
        if cuenta["rastreos"] or (cuenta.get("iues") or {}).get("avisos"):
            try:
                from sender import envio
                log.info("avisos de edictos despachados: %s",
                         envio.despachar_edictos(conn))
            except Exception as e:
                log.warning("no se pudieron despachar los avisos ahora (%s); "
                            "los manda el sender en su corrida", type(e).__name__)
    return 0


def _reintentar_pj(conn, sesion, hoy):
    """Lo que el Poder Judicial no contestó de día se reintenta de noche
    (hasta tres veces por edicto y pregunta), y se borra lo precalculado que ya
    venció. Nunca rompe la tanda: el aviso ya salió, y esto solo mejora lo que
    la página va a mostrar."""
    import precalculo_edictos
    from web import repositorio as repo_web
    try:
        reintentadas, borradas = precalculo_edictos.reintentar_de_noche(
            conn, repo_web, sesion, hoy)
        log.info("precálculo del Poder Judicial: %d reintentadas, %d vencidas borradas",
                 reintentadas, borradas)
    except Exception as e:
        errores.loguear(log, "el reintento del precálculo del Poder Judicial falló", e)


def main(argv=None):
    ap = argparse.ArgumentParser(description="La tanda de edictos.")
    grupo = ap.add_mutually_exclusive_group()
    grupo.add_argument("--con-bajada", action="store_true",
                       help="bajar primero, en el mismo proceso (la corrida de las 20:00)")
    grupo.add_argument("--solo-rastreos", action="store_true",
                       help="solo los rastreos pendientes (la búsqueda al pedirla, "
                            "cada minuto)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # Y no corre en una instancia que no es la declarada. Es la guarda que
    # distingue una COPIA RESTAURADA: el `instance-id` de la metadata no viaja con
    # el disco. Sin la variable no frena nada (una máquina de desarrollo y el banco no la declaran).
    codigo = maquina.exigir_instancia()
    if codigo:
        return codigo

    # La ventana sin fijar frena las dos cosas, y el interruptor solo la tanda
    # (más arriba en `noche`). La ventana es cuánto se guarda, así
    # que sin ella no se baja nada; el seguimiento apagado quiere decir que no
    # hay a quién avisarle, no que el archivo deje de mantenerse.
    if not politicas.VENTANA_EDICTOS_FIJADA:
        print("La ventana de edictos no está fijada: no se guarda nada "
              "(politicas.VENTANA_EDICTOS_FIJADA).", file=sys.stderr)
        return 2
    if args.solo_rastreos and not politicas.EDICTOS_ACTIVO:
        # Sale bien y en silencio: corre cada minuto, y un timer que termina con
        # error cada minuto es un timer que nadie mira (el `failed` de la noche).
        return 0
    if not politicas.EDICTOS_ACTIVO and not args.con_bajada:
        print("El seguimiento de edictos está apagado, así que la tanda no tiene "
              "a quién avisarle (politicas.EDICTOS_ACTIVO).", file=sys.stderr)
        return 2
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    if args.solo_rastreos:
        return buscar_pedidas(dsn)
    ahora = datetime.now(politicas.TZ)
    if archivo.en_horario_judicial(ahora):
        print("La tanda corre fuera del horario judicial.", file=sys.stderr)
        return 2

    import psycopg
    import requests
    from worker import chequeo
    chequeo.identificar_user_agent()
    with psycopg.connect(dsn, autocommit=True) as conn, requests.Session() as sesion:
        with archivo.candado(conn) as tomado:
            if not tomado:
                log.info("edictos: otro proceso tiene el candado; sale")
                return 0
            leer = leer_del_archivo(archivo.directorio())
            if args.con_bajada:
                cuenta = noche(conn, archivo.Cliente(sesion), archivo.directorio(),
                               ahora.date(), leer)
                _reintentar_pj(conn, sesion, ahora.date())
            else:
                cuenta = correr(conn, ahora.date(), leer)
            log.info("tanda de edictos: %s", cuenta)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""La tanda de edictos: rastreos pendientes y publicaciones nuevas, leídos del archivo en disco (R8). Toda entera a las 20:00
(`--con-bajada`) y los rastreos cada minuto (`--solo-rastreos`), con el mismo candado que la bajada. Todos se resuelven en una
pasada.
No escribe lo leído: por nombre, solo el número de publicación; por IUE, además línea y huella. El log lleva cuentas.
El rastreo siempre termina en un mensaje, porque el silencio se leería como «no hay». Un día no leído va a releer. No corre con
la ventana sin fijar ni el seguimiento apagado.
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
import audiencia_decreto
import audiencias_db
import edictos
import errores
import maquina
import metricas
from dataclasses import replace

import politicas

log = logging.getLogger("tanda_edictos")


class ArchivoIlegible(Exception):
    """Un derivado que ESTÁ en el archivo y no se puede leer.

    Clase propia y no un `ValueError`: es un archivo inconsistente
    nuestro (un día que no pudimos bajar vuelve como None y se cuenta para releer), y el resumen lo cuenta aparte para que el
    número diga qué pasó.
    """


def leer_del_archivo(carpeta):
    """Las entradas de la publicación de un día, en memoria, o None si el archivo
    no está o no se puede leer."""
    def leer(fecha):
        # El precomputado, sin respaldo en el PDF: un `.pre` que falta con la publicación en disco es un archivo inconsistente y
        # lanza. Sin publicación da None, que se cuenta en `dias_por_releer`.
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
        """El stream de una publicación. Aparte de `leer`: si `leer`
        fuera una función generadora, su `return None` dejaría de ser None y el
        día sin leer volvería como un stream vacío (o sea, como una publicación
        sin ninguna coincidencia)."""
        try:
            # EN BINARIO: el texto del servidor trae `\r`, y en modo
            # texto Python lo toma por fin de línea y parte las entradas.
            with archivo.lineas_de(pre) as lineas:
                yield from edictos.leer_precomputado(lineas)
        except (ValueError, OSError) as e:
            # Un derivado ilegible falla, igual que uno ausente: devolver lo leído marcaría el día como leído y diría «no
            # encontramos». En la búsqueda al pedirla queda para la noche; en la tanda, la unit falla y el vigía avisa.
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
    """{IUE: [entradas]} de una publicación por el índice `.iue`: abre el `.pre` solo si hubo coincidencias y solo en sus líneas
    (R8). None si la publicación no está; un `.iue` ausente con la publicación presente lanza.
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
    # La línea viaja con la entrada: acá se conoce (es la clave del
    # índice) y se devuelve.
    return {pedida: [replace(por_linea[n], linea=n) for n in ns if n in por_linea]
            for pedida, ns in posiciones.items()}


class _Hallado(dict):
    """`{índice del plan: rango de páginas}`, con `huellas`: `{índice: [huella, ...]}` de las entradas que coincidieron.

    Es un `dict` para que todo lo que ya lee el resultado lo siga leyendo igual; las huellas viajan al lado porque el rango
    de páginas las pierde. Un hash del número de edicto y la IUE, nunca un nombre (R8). Pickle conserva el atributo, y la
    lectura en paralelo devuelve esto desde otro proceso."""
    huellas = {}


def _buscar_en(lista, pedidos, rastreos=frozenset(), descartadas=None, precisiones=None):
    """{índice del plan: (página desde, hasta)} de los que coincidieron; de la lectura salen solo números de página (R8). Solo
    fuertes, salvo en las búsquedas hacia atrás (`rastreos`), que conservan las débiles para no convertirlas en «no apareció».
    """
    # Una sola pasada, y hace falta: `lista` puede ser un stream del
    # precomputado, así que un recorrido por persona dejaría a la segunda con un
    # iterador agotado. `buscar_varios` da vuelta los bucles (por entrada, y
    # adentro por pedido) y sostiene las dos cosas: una pasada por publicación y
    # una sola entrada viva.
    hallado = edictos.buscar_varios(lista, pedidos, con_debiles=bool(rastreos))
    # `descartadas`: {índice: huellas} que esa persona marcó como «Edicto erróneo» para ese nombre. Se sacan ANTES
    # de armar el rango: si todas las del día están marcadas no hay coincidencia, y si queda alguna, el rango es solo el suyo.
    descartadas, precisiones = descartadas or {}, precisiones or {}
    nombres_de = {i: (apellidos, nombres) for i, apellidos, nombres in pedidos}
    salida = _Hallado()
    salida.huellas = {}
    for i, encontradas in hallado.items():
        if i not in rastreos:
            encontradas = [e for e in encontradas if e.fuerte]
        marcadas = descartadas.get(i)
        if marcadas:
            encontradas = [e for e in encontradas if edictos.huella_de(e) not in marcadas]
        if i in precisiones:   # el nombre precisado deja afuera a quien dice otro segundo nombre o apellido
            encontradas = [e for e in encontradas if not edictos.es_de_otro(e.texto, *nombres_de[i], *precisiones[i])]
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
    carpeta, fecha, pedidos, rastreos, descartadas, precisiones = tarea
    lista = leer_del_archivo(carpeta)(fecha)
    return fecha, (None if lista is None else _buscar_en(lista, pedidos, rastreos, descartadas, precisiones))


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
               {i: p["descartadas"] for i, p in enumerate(planes) if p.get("descartadas")},
               {i: p["precision"] for i, p in enumerate(planes) if any(p.get("precision") or ())})
              for f in fechas]
    en_paralelo = (tareas and tareas[0][0] is not None
                   and politicas.PROCESOS_EDICTOS > 1 and len(tareas) > 1)
    if not en_paralelo:
        for _, fecha, pedidos, rastreos, descartadas, precisiones in tareas:
            lista = leer(fecha)
            yield fecha, (None if lista is None else _buscar_en(lista, pedidos, rastreos, descartadas, precisiones))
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
               s.dias_por_releer, s.solo_busqueda, s.segundo_nombre, s.segundo_apellido,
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
    """Los expedientes cuyos edictos hay que mirar, desde `suscripciones.edictos_avisar` (seguir los incluye y la baja se lo
    lleva). La IUE es la que la persona declaró.
    """
    cur = conn.execute("""
        select s.id as suscripcion_id, s.usuario_id, s.alias, e.iue, e.id as expediente_id,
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
    """Dos avisos a quien opera, al acercarse al tope del día y al alcanzarlo, para subirlo antes de que alguien espere. Se avisa
    al cruzar, una vez por día. Solo números.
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
    """Suelta la marca de «ya le dijimos que espera» (`usuarios.edictos_demora_avisada_at`) cuando no queda ninguna búsqueda de la
    persona pedida hasta ese momento, para que no calle a la siguiente. En un solo lugar, al empezar la tanda.
    """
    conn.execute(
        "update usuarios u set edictos_demora_avisada_at = null"
        " where u.edictos_demora_avisada_at is not null"
        "   and not exists (select 1 from edictos_seguimientos s"
        "                    where s.usuario_id = u.id and s.rastreo_hecho_at is null"
        "                      and s.rastreo_pedido_at <= u.edictos_demora_avisada_at)")


def _avisar_demora(conn, seg, ahora):
    """El aviso de que todavía no pudimos buscar (1 si salió), cuando el rastreo lleva más de `politicas.HORAS_RASTREO_TRABADO`.
    Una vez por búsqueda (`demora_avisada_at`). Si la tanda no corre, lo agarra la alerta del resumen.
    """
    if seg["demora_avisada_at"] is not None or not seg["rastreo_pedido_at"]:
        return 0
    if seg["rastreo_pedido_at"] >= ahora - timedelta(hours=politicas.HORAS_RASTREO_TRABADO):
        return 0
    with conn.transaction():
        # Se vuelve a mirar con `for update`, porque la persona pudo apagarlo. Por `id` del nombre; la marca de «ya avisamos» es
        # de la persona, para no avisarle dos veces.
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
    """El aviso de que hoy la búsqueda no entró en el día (1 si salió). Usa la misma marca que la demora, para decir una sola vez
    que la búsqueda espera.
    """
    if seg["demora_avisada_at"] is not None or seg["destino_id"] is None:
        return 0
    with conn.transaction():
        # Se vuelve a mirar con `for update`, como en la demora.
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
    """Las columnas paralelas del aviso, una posición por coincidencia y no por publicación: una publicación puede traer varias
    entradas de la misma IUE. Ordenadas por número de publicación y línea.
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
    """Si ya se hizo la búsqueda hacia atrás: la marca es el aviso, que un rastreo deja siempre y se borra con la suscripción."""
    return conn.execute(
        "select 1 from edictos_avisos where suscripcion_id = %s and motivo = 'rastreo'",
        (suscripcion_id,)).fetchone() is not None


def _reportadas(conn, suscripcion_id):
    """Las publicaciones de ese expediente ya procesadas, por número: idempotencia, porque la tanda recorre la ventana entera cada
    noche. No evita repetir un edicto (eso es `_avisadas_por_huella`).
    """
    filas = conn.execute(
        "select publicaciones from edictos_avisos where suscripcion_id = %s",
        (suscripcion_id,)).fetchall()
    return {n for (nums,) in filas for n in (nums or [])}


def _avisadas_por_huella(conn, suscripcion_id):
    """{huella: aviso más nuevo que la trae}. Un edicto se publica diez días hábiles en publicaciones distintas, así que las
    apariciones se suman a un solo aviso y no se manda uno por noche. Los avisos sin huellas quedan afuera.
    """
    filas = conn.execute(
        "select id, huellas from edictos_avisos where suscripcion_id = %s"
        " and huellas is not null order by creado_at, id",
        (suscripcion_id,)).fetchall()
    return {h: aviso for aviso, huellas in filas for h in (huellas or []) if h}


def _sumar_apariciones(conn, aviso_id, coincidencias, dias):
    """Suma apariciones a un aviso sin mandar nada: no toca `estado` ni `publicaciones_leidas`, reescribe las columnas ordenadas y
    ensancha el rango de fechas.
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


def _guardar_audiencia(conn, p, hoy):
    """La audiencia a la que cita un edicto de un expediente seguido (R7: fecha y hora, nada más). El texto se lee en memoria.

    Del más nuevo al más viejo, y corre después de guardar el aviso en su propia transacción: nunca lo frena. Nunca lanza."""
    try:
        for publicado, texto in sorted(p["textos"], key=lambda t: t[0], reverse=True):
            aud = audiencia_decreto.de_edicto(texto, publicado)
            if aud is None:
                continue
            with conn.transaction():
                if audiencias_db.guardar_de_edicto(conn, p["expediente_id"], aud, publicado, hoy):
                    log.info("%s: audiencia leída de un edicto", p["iue"])
            return
    except Exception as e:
        # Solo la clase: el mensaje puede traer el texto del edicto.
        log.warning("%s: la audiencia del edicto no se leyó: %s", p["iue"], type(e).__name__)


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
    """Los edictos de los expedientes que se siguen, por el índice (R8), en una pasada con todas las IUE. La ventana es la del
    archivo, porque la persona declaró la IUE, y no cuenta para los topes, que son del barrido por nombre. Con `solo_rastreos`,
    solo la búsqueda hacia atrás.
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
            **it, "rastreo": not hecho, "coincidencias": [], "textos": [],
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
                p["textos"] += [(fecha, e.texto) for e in halladas if "audiencia" in e.texto.lower()]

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
        _guardar_audiencia(conn, p, hoy)
    _contar_iues(conn, hoy, cuenta)
    return cuenta


def correr(conn, hoy, leer, ahora=None, solo_rastreos=False, solo_nombre=None):
    """Una tanda; devuelve cuentas sin nombres. Con `solo_rastreos` resuelve solo los rastreos pendientes y cuenta solo lo que pasa
    una vez; `solo_nombre`, un único nombre.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    cuenta = {"rastreos": 0, "avisos": 0, "tope": 0, "sin_archivo": 0, "sin_destino": 0,
              "demoras": 0, "fallidos": 0}
    # Los edictos por IUE van primero y en su propio `try`, para que su falla no deje sin búsqueda a quien pidió un nombre. La
    # carpeta sale del lector; sin ella (dobles de tests) este camino no corre y se cuenta.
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
            # Una falla que nadie cuenta es un día que se ve igual que uno tranquilo. Las hermanas (la bajada y la búsqueda al pedirla) sí se cuentan.
            try:
                metricas.contar(conn, hoy, metricas.EDICTOS_IUES_FALLIDOS)
            except Exception as e2:
                log.error("edictos: tampoco se pudo contar la falla del camino por IUE (%s)", type(e2).__name__)
    # Antes de leer los seguimientos, para que la marca que traen ya sea la de la búsqueda que espera.
    _soltar_marcas_de_demora(conn)
    segs = seguimientos(conn)
    if solo_rastreos:
        segs = [s for s in segs if _pendiente(s) and s["destino_id"] is not None
                and solo_nombre in (None, s["id"])]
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
                       "descartadas": descartadas.get(seg["id"], set()), "huellas": {},
                       "precision": (seg.get("segundo_nombre") or "", seg.get("segundo_apellido") or "")})

    # Cada publicación se lee UNA vez, y se compara contra todos los que la necesitan.
    fechas = sorted(set().union(*(p["a_leer"] for p in planes)))
    # Se cuenta y se vuelve a lanzar. La cuenta va acá
    # porque acá está la conexión (el que lee puede ser otro proceso y
    # no la tiene) y el relanzamiento, porque lo que corta la búsqueda es
    # lo que evita el falso negativo. Contar sin relanzar sería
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
    """La corrida de la noche: baja y después, con el candado ya tomado, corre la tanda. El orden lo da la secuencia, no el
    horario.
    Si la bajada falla, la tanda corre igual sobre lo que hay (con el archivo incompleto no da ningún rastreo por hecho). Con el
    seguimiento apagado la bajada corre igual, porque el archivo tiene que estar completo antes de prender (R8).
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
    """Corre la búsqueda al pedirla en otro proceso, para no esperar el timer ni frenar al bot. Si no sale, el timer la hace al
    minuto; por eso nunca lanza y devuelve si salió.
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
    """Los rastreos pendientes y nada más; la dispara un timer cada minuto. No le pide nada al Poder Judicial (lee del disco, con
    test), así que no mira el horario judicial. Dos a la vez no se pisan (candado) y una falla a mitad no gasta nada. Pasadas
    `MAX_FALLAS_RASTREOS_DIA` queda para la tanda de la noche y el resumen alerta.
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
        # El aviso sale ahora y no en la próxima corrida del sender, porque la persona lo espera. Fuera del candado, que solo
        # evita leer el archivo dos veces. Si falla antes de reclamar queda en la cola; después, queda en `enviando` y lo ve el
        # cuadre del vigía. Los de IUE también despachan acá.
        if cuenta["rastreos"] or (cuenta.get("iues") or {}).get("avisos"):
            try:
                from sender import envio
                log.info("avisos de edictos despachados: %s",
                         envio.despachar_edictos(conn))
            except Exception as e:
                log.warning("no se pudieron despachar los avisos ahora (%s); "
                            "los manda el sender en su corrida", type(e).__name__)
    return 0


def buscar_en_el_momento(conn, seg_id, ahora=None):
    """La búsqueda hacia atrás de un nombre, ya y sin mensaje, porque la persona está entrando a su cuenta. Va en la transacción
    que guardó el nombre, así nadie la repite. Si no se puede, devuelve False y queda pendiente. Lee en este proceso, sin la
    carpeta del lector.
    """
    from sender import edictos as envio_edictos
    ahora = ahora or datetime.now(politicas.TZ)
    leer = leer_del_archivo(archivo.directorio())
    with conn.transaction():
        cuenta = correr(conn, ahora.date(), lambda fecha: leer(fecha), ahora, solo_rastreos=True, solo_nombre=seg_id)
        if not cuenta["rastreos"]:
            return False
        for aviso_id, usuario_id, hallado in conn.execute(
                "update edictos_avisos set estado = 'enviado' where seguimiento_id = %s and motivo = 'rastreo'"
                " and estado = 'pendiente' returning id, usuario_id, cardinality(publicaciones) > 0", (seg_id,)).fetchall():
            if hallado:
                envio_edictos.crear_token(conn, usuario_id, aviso_id)
    return True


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

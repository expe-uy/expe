"""
Todo el SQL del worker. Nada de reglas de negocio acá.

R1: ninguna consulta de este módulo escribe la carátula. El WS la devuelve en
cada respuesta y el worker la descarta sin tocarla.
R2: no hay tabla de decretos. Se guarda `movimientos.decreto`, que es el
número, nunca el texto.
"""

import logging
from datetime import timedelta

from psycopg.rows import dict_row

import politicas

log = logging.getLogger("worker.repositorio")

# Tope del backoff exponencial: la espera más larga es 2^FALLOS_TOPE veces
# `HORAS_ENTRE_CHEQUEOS`. Un tope corto es a propósito: un expediente que falló
# durante una caída del PJ vuelve a chequearse poco después de que el servicio
# se recupere, en vez de quedarse a oscuras una semana. Y para el PJ es
# irrelevante: con la espera más larga, ese expediente es menos de una consulta
# por día.
FALLOS_TOPE = 5


def expedientes_a_chequear(conn, limite=politicas.MAX_EXPEDIENTES_POR_CORRIDA, horas=None):
    """Paso 1: IUEs distintas con suscripción activa, ya deduplicadas.

    Mil usuarios siguiendo el mismo expediente son una sola consulta al PJ:
    la deduplicación la da el `join`, porque `expedientes.iue`
    es unique y se agrupa por expediente, no por suscripción.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select e.id, e.iue, e.iue_original, e.estado, e.fallos,
                   e.estado_avisado_at, e.ultimo_chequeo_at,
                   e.historial_cargado_at
              from expedientes e
             where exists (select 1 from suscripciones s
                            where s.expediente_id = e.id and s.activa)
               -- EL MARGEN NO ES ADORNO. Sin él la comparación es estricta
               -- contra el intervalo exacto, y con el intervalo igual a la
               -- separación entre disparos del timer, que la corrida haga
               -- algo depende de si arrancó un segundo antes o después que
               -- la anterior.
               --
               -- Va SOLO sobre el intervalo base y no multiplicado por el
               -- backoff: el margen existe para el caso "el timer y el
               -- intervalo son el mismo número", que solo ocurre sin fallos.
               -- Multiplicarlo agrandaría el margen con cada fallo, y una
               -- espera larga no lo necesita.
               -- LA ESPERA CORRE DESDE EL ÚLTIMO INTENTO, bueno o fallido
               -- El fallo tiene su campo para no pasar por consulta.
               and (greatest(e.ultimo_chequeo_at, e.ultimo_fallo_at) is null
                    or greatest(e.ultimo_chequeo_at, e.ultimo_fallo_at) <
                       now() - (interval '1 hour' * %s
                                * power(2, least(e.fallos, %s))
                                - interval '1 minute' * %s))
             order by greatest(e.ultimo_chequeo_at, e.ultimo_fallo_at) asc nulls first
             limit %s
            """,
            (horas or politicas.HORAS_ENTRE_CHEQUEOS, FALLOS_TOPE, politicas.MINUTOS_MARGEN_CHEQUEO, limite),
        )
        return cur.fetchall()


def expediente_caido(conn):
    """El expediente con suscripción activa que falló MÁS RECIENTEMENTE, en la forma de
    `expedientes_a_chequear`, o None. Es la prueba liviana de una caída: una consulta que
    había que hacer igual, y no un pedido de más al Poder Judicial. **El más reciente y no el más
    viejo**: el más viejo puede fallar por algo propio (un número que no anda) y dejaría la fuente
    marcada como caída aunque el servicio ande."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select e.id, e.iue, e.iue_original, e.estado, e.fallos,
                   e.estado_avisado_at, e.ultimo_chequeo_at, e.historial_cargado_at
              from expedientes e
             where e.fallos > 0
               and exists (select 1 from suscripciones s
                            where s.expediente_id = e.id and s.activa)
             order by e.ultimo_fallo_at desc nulls last
             limit 1
            """)
        return cur.fetchone()


def guardar_movimientos(conn, expediente_id, filas, historico=False):
    """Paso 3. `filas` es lo que devuelve `reglas.filas_de`:
    [(fecha, tipo, decreto, sede, hash, posicion, ocurrencia)].

    Devuelve solo los movimientos que no estaban. El unique
    (expediente_id, hash) es lo que hace idempotente la corrida: si el worker
    corre dos veces el mismo día, la segunda no encola nada.

    **La posición se refresca en cada consulta, no solo al insertar**.
    Ese es el punto: mientras todas las filas de un día entren en la misma
    consulta, el orden de inserción alcanza; el día que un día reciba
    movimientos en dos consultas, la fila nueva entra con un id más alto y se
    ordena mal. El web service manda la respuesta entera cada vez, así que la
    posición se vuelve a fijar siempre, y **el `update` no puede marcar nada
    como nuevo**: toca una columna que no está en el hash y no encola nada.
    """
    # La guarda que impide avisar repeticiones viejas: una repetición de un día
    # que no es el más nuevo que ya teníamos no es una novedad, es una fila que no
    # se había guardado (la ocurrencia va en el hash), y avisarla sería mandar una
    # Mesa De Giro de hace meses. Lo que no silencia: una repetición del día más
    # nuevo, que sí es que el expediente se volvió a mover, y cualquier
    # movimiento de un día nuevo.
    ultimo = conn.execute(
        "select max(fecha) from movimientos where expediente_id = %s",
        (expediente_id,)).fetchone()[0]
    nuevos = []
    viejas = 0
    for fila in filas:
        vieja = ultimo is not None and fila[6] > 1 and fila[0] < ultimo
        cur = conn.execute(
            """
            insert into movimientos
                   (expediente_id, fecha, tipo, decreto, sede, hash, posicion,
                    ocurrencia, historico)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (expediente_id, hash)
                do update set posicion = excluded.posicion
                where movimientos.posicion is distinct from excluded.posicion
            returning id, fecha, tipo, (xmax = 0) as insertado, decreto
            """,
            (expediente_id, *fila, historico or vieja),
        )
        encontrado = cur.fetchone()
        # `do update` devuelve fila también cuando SOLO corrigió la posición:
        # `xmax = 0` es lo único que distingue el insert del update, y sin eso
        # un reordenamiento se avisaría como si fuera un movimiento nuevo.
        # Y la repetición vieja no se devuelve: se guarda, para que el
        # recorrido del día quede completo, pero no es una novedad y no puede
        # disparar un envío. Lo que sí entra en `nuevos` con `historico=True`
        # es la primera corrida entera, que es lo que alimenta la cola del
        # diccionario de tipos.
        if encontrado is not None and encontrado[3] and not vieja:
            nuevos.append({"id": encontrado[0], "fecha": encontrado[1],
                           "tipo": encontrado[2], "decreto": encontrado[4]})
        elif encontrado is not None and encontrado[3]:
            viejas += 1
    # La rama que decide no avisar deja su línea con el motivo. Solo el id: ni IUE ni oficina.
    if viejas:
        log.info("expediente %s: %d %s de un día viejo, %s sin avisar", expediente_id, viejas,
                 "repetición" if viejas == 1 else "repeticiones", "guardada" if viejas == 1 else "guardadas")
    return nuevos


def actualizar_expediente(conn, expediente_id, estado, sede, ultimo_mov_at,
                          iue_original=None, visible=True, totales=None,
                          origen=None, historial_cargado=False):
    conn.execute(
        """
        update expedientes
           set estado = %s::text,
               sede = coalesce(%s::text, sede),
               -- greatest() ignora NULL, así que una corrida sin movimientos
               -- no pisa la fecha que ya había
               ultimo_mov_at = greatest(%s::date, ultimo_mov_at),
               iue_original = coalesce(%s::text, iue_original),
               movimientos_totales = coalesce(%s::int, movimientos_totales),
               origen = coalesce(%s::text, origen),
               -- Solo cuando la consulta trajo el expediente: una reserva o una
               -- desaparición no cargan nada.
               historial_cargado_at = case when %s
                                           then coalesce(historial_cargado_at, now())
                                           else historial_cargado_at end,
               -- Cuando el expediente vuelve a ser visible se limpia la marca,
               -- así una desaparición futura vuelve a avisar. "Avisar una vez"
               -- es una vez por episodio, no una vez en la vida de la fila.
               estado_avisado_at = case when %s then null
                                        else estado_avisado_at end,
               ultimo_chequeo_at = now(),
               ultimo_fallo_at = null,
               fallos = 0
         where id = %s
        """,
        (estado, sede, ultimo_mov_at, iue_original, totales, origen,
         historial_cargado, visible, expediente_id),
    )


def marcar_estado_avisado(conn, expediente_id):
    """El candado de "avisar UNA vez".

    Va en la misma transacción que el encolado: si se encolara sin marcar, el
    aviso saldría en cada corrida.
    """
    conn.execute(
        "update expedientes set estado_avisado_at = now() where id = %s",
        (expediente_id,),
    )


def registrar_fallo(conn, expediente_id):
    """Un intento que no trajo nada. NO sella `ultimo_chequeo_at`: esa
    es la marca "Última consulta" que ve la persona, y un fallo no es una
    consulta. La espera del worker corre igual, desde `ultimo_fallo_at`."""
    conn.execute(
        """
        update expedientes
           set fallos = fallos + 1, ultimo_fallo_at = now()
         where id = %s
        """,
        (expediente_id,),
    )


def registrar_tipo_desconocido(conn, tipo):
    """Cola de trabajo para completar el diccionario.

    Devuelve (veces, expedientes_distintos) para que el worker decida si
    dispara la alerta. `expedientes_distintos` se recalcula contando sobre
    `movimientos`, que ya tiene el vínculo: así esta tabla queda agregada por
    tipo, sin filas por aparición ni referencia a expedientes concretos.

    Llamar DESPUÉS de insertar los movimientos nuevos, o la cuenta va atrasada.
    """
    cur = conn.execute(
        """
        insert into tipos_desconocidos (tipo) values (%s)
        on conflict (tipo) do update
           set veces = tipos_desconocidos.veces + 1,
               ultima_vez = now(),
               expedientes_distintos = (
                   select count(distinct m.expediente_id)
                     from movimientos m
                    where m.tipo = excluded.tipo)
        returning veces, expedientes_distintos
        """,
        (tipo,),
    )
    return cur.fetchone()


def destinos_a_avisar(conn, expediente_id):
    """Suscripciones activas del expediente, con sus destinos entregables.

    Un destino sin verificar o bloqueado no entra: mandarle es quemar
    reputación del dominio.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select s.id as suscripcion_id, s.nivel, d.id as destino_id
              from suscripciones s
              join destinos d on d.usuario_id = s.usuario_id
             where s.expediente_id = %s
               and s.activa
               and d.verificado_at is not null
               and d.bloqueado_at is null
            """,
            (expediente_id,),
        )
        return cur.fetchall()


# Motivos de envío y quién produce cada uno. Ninguno queda sin productor: un
# motivo declarado que nadie inserta es una funcionalidad que no existe y que
# los tests parametrizados por motivo hacen parecer que sí.
# - `movimiento`: este worker, cuando hay movimientos nuevos que pasan el nivel.
# - `desaparicion`: este worker, cuando el expediente deja de estar en el sistema.
# - `reserva`: este worker, cuando el expediente pasa a tener reserva.
# - `inactividad`: `inactividad/job.py`.
# - `renovacion`: la página, cuando alguien pide un enlace nuevo.
# - `bienvenida`: el alta web, al confirmar; es lo que deja el enlace de baja
#   en la casilla desde el primer minuto.
MOTIVO_MOVIMIENTO = "movimiento"
MOTIVO_DESAPARICION = "desaparicion"
MOTIVO_RESERVA = "reserva"
MOTIVO_INACTIVIDAD = "inactividad"


# La lista sale de `politicas` y no se copia acá: el `where` tiene que
# ser el MISMO del índice parcial o Postgres no encuentra la restricción, y
# dos copias divergirían.
_EXENTOS = politicas.MOTIVOS_EXENTOS_SQL


def encolar_envio(conn, suscripcion_id, destino_id, fecha_lote,
                  motivo=MOTIVO_MOVIMIENTO):
    """Paso 4. Devuelve True si encoló, False si ya había uno ese día.

    La agrupación diaria no se decide acá: la impone el unique
    (suscripcion_id, destino_id, fecha_lote). Un día con 7 movimientos
    produce 1 fila, no 7.

    Si el choque es con un aviso de
    movimiento que ya salió (`enviado`) o está saliendo (`enviando`), ese aviso ya leyó su lote y el movimiento de ahora
    no entra. Se encola en el lote del día siguiente, que el sender manda desde las
    `politicas.HORA_AVISO_CORRIDO` y que trae lo del día anterior visto después de aquel aviso. Con el aviso del día
    `pendiente` o `reintentar` no hace falta: todavía no leyó su lote, y lo va a traer.
    """
    if _insertar_envio(conn, suscripcion_id, destino_id, fecha_lote, motivo):
        return True
    if motivo != MOTIVO_MOVIMIENTO:
        return False
    fila = conn.execute(
        "select estado, id, motivo from envios where suscripcion_id = %s and destino_id = %s and fecha_lote = %s"
        " and motivo not in " + _EXENTOS, (suscripcion_id, destino_id, fecha_lote)).fetchone()
    if fila is not None and fila[0] == "descartado" and fila[2] == MOTIVO_MOVIMIENTO:
        # Un aviso de movimiento `descartado` no llevó nada
        # (`SIN_VISIBLES`; un corrido que salió vacío, por ejemplo), así que no gastó el mensaje del día. Si se queda
        # así, tapa todo movimiento de su día. Vuelve a `pendiente` y el sender lo arma otra vez, ahora con lo nuevo.
        # Un corrido revivido sigue siendo corrido: espera su hora como antes.
        volvio = conn.execute(
            "update envios set estado = 'pendiente', error = null, proximo_intento_at = null"
            " where id = %s and estado = 'descartado'", (fila[1],)).rowcount > 0
        log.info("suscripción %s, destino %s: el aviso del %s estaba descartado; vuelve a pendiente (%s)",
                 suscripcion_id, destino_id, fecha_lote, "sí" if volvio else "ya lo había tomado otro")
        return volvio
    if fila is None or fila[0] not in ("enviado", "enviando"):
        return False
    siguiente = fecha_lote + timedelta(days=1)
    encolo = _insertar_envio(conn, suscripcion_id, destino_id, siguiente, motivo)
    # Toda rama que decide deja su línea: sin IUE ni datos de la persona, solo ids.
    log.info("suscripción %s, destino %s: el aviso del %s ya estaba %s; el movimiento pasa al lote del %s (%s)",
             suscripcion_id, destino_id, fecha_lote, fila[0], siguiente,
             "encolado" if encolo else "ya había uno ese día")
    return encolo


def _insertar_envio(conn, suscripcion_id, destino_id, fecha_lote, motivo):
    """El `insert` contra el tope diario. True si insertó.

    El where del `ON conflict` se concatena, no se interpola: un `%` de formato
    tomaría los `%s` de los parámetros por suyos. Y un signo de porcentaje
    adentro de una consulta es del driver aunque esté en un comentario, que
    psycopg lee como un placeholder más, así que esto va acá y no en el SQL.
    """
    cur = conn.execute(
        """
        insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)
        values (%s, %s, %s, %s)
        -- El WHERE repite el del índice parcial `envios_uno_por_dia_idx`.
        -- Sin él, Postgres no encuentra a qué restricción corresponde el
        -- ON CONFLICT y falla: "there is no unique or exclusion constraint
        -- matching the ON CONFLICT specification".
        on conflict (suscripcion_id, destino_id, fecha_lote)
             where motivo not in """ + _EXENTOS + """ do nothing
        """,
        (suscripcion_id, destino_id, fecha_lote, motivo),
    )
    return cur.rowcount > 0

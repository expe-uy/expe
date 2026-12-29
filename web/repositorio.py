"""SQL de la página. No escribe movimientos ni decretos (R2); escribe lo de las personas: tokens, suscripciones, altas pendientes,
usuarios, destinos, avisos, edictos y la cola `envios`.
"""

from psycopg.rows import dict_row

import bot.repositorio as bot_repo
import politicas
from sender import repositorio as _sender_repo


def resolver(conn, token, tipo):
    """Token más los datos de la suscripción que cuelga de él.

    Se filtra por `tipo` en la consulta: un token de baja no puede usarse para
    abrir la vista, aunque alguien lo pegue en la URL de la vista.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select t.token, t.tipo, t.vence_at, t.usado_at, t.envio_id,
                   s.usuario_id, s.id as suscripcion_id, s.alias, s.nivel, s.activa, s.optin_at,
                   x.id as expediente_id, x.iue, x.sede, x.estado, x.estado_avisado_at,
                   x.ultimo_mov_at, x.movimientos_totales,
                   -- CUÁNDO MIRAMOS. Distinto de cuándo se armó la página:
                   -- el decreto se trae en vivo, la lista de movimientos sale
                   -- de acá y puede ser de ayer.
                   x.ultimo_chequeo_at,
                   e.fecha_lote as lote, e.destino_id as lote_destino_id,
                   """ + _sender_repo.corrido_sql("e.") + """ as lote_corrido
              from tokens t
              join suscripciones s on s.id = t.suscripcion_id
              join expedientes  x on x.id = s.expediente_id
              left join envios  e on e.id = t.envio_id
             where t.token = %s and t.tipo = %s
            """,
            (token, tipo),
        )
        return cur.fetchone()


def cuenta_token(conn, token):
    """El token de CUENTA con su usuario y su vencimiento, o None. No mira si venció: lo decide quien llama."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select token, usuario_id, vence_at from tokens_cuenta where token = %s", (token,))
        return cur.fetchone()


def compartir_usuario(conn, token):
    """De qué cuenta es un enlace para compartir, o None."""
    fila = conn.execute("select usuario_id from tokens_compartir where token = %s", (token,)).fetchone()
    return fila[0] if fila else None


def compartir_de(conn, usuario_id):
    """El enlace para compartir que la cuenta tiene prendido, o None."""
    fila = conn.execute("select token from tokens_compartir where usuario_id = %s", (usuario_id,)).fetchone()
    return fila[0] if fila else None


def crear_compartir(conn, usuario_id, token):
    """Prende el enlace para compartir. Si ya había uno, queda ese."""
    conn.execute("insert into tokens_compartir (token, usuario_id) values (%s, %s) on conflict (usuario_id) do nothing",
                 (token, usuario_id))


def dejar_de_compartir(conn, usuario_id):
    conn.execute("delete from tokens_compartir where usuario_id = %s", (usuario_id,))


def expedientes_de_la_cuenta(conn, usuario_id):
    """Las suscripciones ACTIVAS de la cuenta, en orden: id, alias, el número, la SEDE y la fecha del último movimiento («Expediente 1 ·
    Número de expediente: … · Juzgado … · Último movimiento: …», para distinguir uno de otro). La carátula no va: no se guarda (R1).
    La página de la cuenta es un índice detrás de su token, y cada expediente se abre con SU propia credencial."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select s.id as suscripcion_id, s.expediente_id, s.alias, s.nivel, x.iue, x.iue_original, x.sede, x.ultimo_mov_at, x.estado, x.ultimo_chequeo_at"
                    "  from suscripciones s join expedientes x on x.id = s.expediente_id"
                    " where s.usuario_id = %s and s.activa order by s.id", (usuario_id,))
        return cur.fetchall()


def expedientes_dejados_de_la_cuenta(conn, usuario_id):
    """Las suscripciones que la persona dio de baja (no activas), para ofrecerle volver a seguirlas. Solo el alias y el
    número, detrás del token de la cuenta: sin carátula (R1) y sin nada del Poder Judicial."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select s.id as suscripcion_id, s.alias, x.iue"
                    "  from suscripciones s join expedientes x on x.id = s.expediente_id"
                    " where s.usuario_id = %s and not s.activa order by s.id", (usuario_id,))
        return cur.fetchall()


def volver_a_seguir(conn, usuario_id, suscripcion_id):
    """Reactiva una baja de ESTA cuenta con el nombre que ya tenía. Renueva `optin_at` (volver a seguir es un
    consentimiento nuevo, y los avisos cuentan desde ahí: no llega lo que pasó mientras no lo seguía). Devuelve el alias,
    o None si no hay nada que reactivar. El tope de 3 lo impone el trigger: quien llama lo mira antes."""
    fila = conn.execute("update suscripciones set activa = true, optin_at = now()"
                        " where id = %s and usuario_id = %s and not activa returning alias",
                        (suscripcion_id, usuario_id)).fetchone()
    return fila[0] if fila else None


def hay_movimiento_desde(conn, expediente_id, desde):
    """Si vimos algún movimiento nuevo del expediente después de `desde`."""
    return conn.execute("select exists(select 1 from movimientos where expediente_id = %s and (%s::timestamptz is null or visto_at > %s) and not historico)",
                        (expediente_id, desde, desde)).fetchone()[0]


def ultima_visita(conn, usuario_id):
    """Cuándo se abrió la cuenta por última vez, sin anotar nada, o None."""
    return conn.execute("select max(usado_at) from tokens_cuenta where usuario_id = %s", (usuario_id,)).fetchone()[0]


def marcar_cuenta_usada(conn, token):
    """Anota que la cuenta se abrió y devuelve cuándo había sido la visita anterior, o None. De cada cuenta quedan esas dos fechas
    y ninguna otra. Se guarda cuándo, y nada de quién."""
    fila = conn.execute(
        "update tokens_cuenta set usado_antes_at = case when usado_at < now() - make_interval(mins => %s) then usado_at"
        " else usado_antes_at end, usado_at = now() where token = %s returning usado_antes_at",
        (politicas.MINUTOS_MISMA_VISITA, token)).fetchone()
    return fila[0] if fila else None


def edicto_token(conn, token):
    """El token de la página de edictos, con el rango del aviso, o None.

    Sin el nombre declarado ni ningún resultado: la página los vuelve a leer.
    La IUE sí viene, porque por ese camino es lo que hay que buscar y no está en
    ningún otro lado que la página pueda consultar sin un viaje más.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select t.token, t.usuario_id, t.aviso_id, t.vence_at, t.usado_at,
                   a.motivo, a.publicacion_desde, a.publicacion_hasta,
                   a.publicaciones, a.fechas, a.paginas_desde, a.paginas_hasta,
                   -- De qué expediente es el aviso, y su IUE.
                   -- Nulos en un aviso de una búsqueda por nombre, que es el
                   -- dato correcto: ahí no hay ningún expediente. La
                   -- página los necesita para saber QUÉ buscar adentro de la
                   -- publicación, que por este camino es el número que la
                   -- propia persona declaró y no el nombre.
                   a.suscripcion_id, e.iue,
                   -- Y DE QUÉ NOMBRE: con dos nombres buscados no
                   -- existe «el nombre declarado» y la página
                   -- tiene que saber cuál buscar. Nulo en un aviso por IUE.
                   a.seguimiento_id,
                   -- El alias que la persona le puso a ese nombre (B1155). Nulo en una búsqueda de una sola vez:
                   -- ahí el alias lo puso el sistema y no se busca nada.
                   case when g.solo_busqueda then null else g.alias end as alias_nombre
              from edictos_tokens t
              join edictos_avisos a on a.id = t.aviso_id
              left join edictos_seguimientos g on g.id = a.seguimiento_id
              left join suscripciones s on s.id = a.suscripcion_id
              left join expedientes e on e.id = s.expediente_id
             where t.token = %s
            """,
            (token,),
        )
        return cur.fetchone()


# La historia del expediente con sus edictos vive en `bot/repositorio.py`: la miran el bot y la página,
# y dos copias darían dos ideas distintas de qué es un edicto del expediente (cuántas publicaciones, desde cuándo).
edictos_del_expediente = bot_repo.edictos_del_expediente
sin_edictos_tras_buscar = bot_repo.sin_edictos_tras_buscar


def resolver_edicto(conn, token):
    """De quién es el token de edictos, sin mirar la vigencia: es la salida (`/e/<token>/apagar`), que no vence nunca."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            # De qué nombre es el aviso: con dos buscados, apagar por
            # `usuario_id` apagaría el que no es y se llevaría los enlaces del
            # otro. `null` cuando el aviso es por IUE o no sabe de qué nombre
            # es, y ahí el camino de abajo lo dice.
            "select t.token, t.usuario_id, t.aviso_id, t.vence_at, t.usado_at,"
            "       a.seguimiento_id, s.solo_busqueda,"
            "       exists (select 1 from edictos_avisos x where x.seguimiento_id = a.seguimiento_id"
            "                  and cardinality(x.publicaciones) >= 1) as hay_edicto"
            "  from edictos_tokens t join edictos_avisos a on a.id = t.aviso_id"
            "  left join edictos_seguimientos s on s.id = a.seguimiento_id"
            " where t.token = %s", (token,))
        return cur.fetchone()


def busqueda_sin_vigilar(conn, aviso_id):
    """El id de la búsqueda de ese aviso si es solo una búsqueda, o None. Vale para los dos canales."""
    fila = conn.execute(
        "select s.id from edictos_avisos a join edictos_seguimientos s on s.id = a.seguimiento_id"
        " where a.id = %s and s.solo_busqueda", (aviso_id,)).fetchone()
    return fila[0] if fila else None


def descartar_edicto(conn, seg_id, aviso_id):
    """Marca como «Edicto erróneo» los edictos de ese aviso, para ese nombre buscado. Devuelve cuántas huellas
    marcó o ya estaban marcadas: 0 es un aviso sin huellas (de antes, o por IUE) y no se marcó nada.

    Solo hashes (R8): copia las huellas del aviso a la tabla de descartadas. La búsqueda no se toca."""
    conn.execute(
        "insert into edictos_descartados (seguimiento_id, huella)"
        " select %s, h.huella from edictos_avisos_huellas h where h.aviso_id = %s"
        " on conflict do nothing", (seg_id, aviso_id))
    return conn.execute("select count(*) from edictos_avisos_huellas where aviso_id = %s",
                        (aviso_id,)).fetchone()[0]


def marcas_del_aviso(conn, aviso_id):
    """(huellas que se pueden sacar, huellas sacadas) de un aviso por nombre; vacías si es de un expediente. Solo hashes (R8)."""
    filas = conn.execute(
        "select h.huella, d.huella is not null from edictos_avisos_huellas h join edictos_avisos a on a.id = h.aviso_id"
        " left join edictos_descartados d on d.seguimiento_id = a.seguimiento_id and d.huella = h.huella"
        " where h.aviso_id = %s and a.seguimiento_id is not null", (aviso_id,)).fetchall()
    return {h for h, _ in filas}, {h for h, sacada in filas if sacada}


def descartar_huella(conn, aviso_id, huella):
    """Saca UN edicto de ese aviso para ese nombre. Una huella que no es del aviso no hace nada."""
    conn.execute(
        "insert into edictos_descartados (seguimiento_id, huella)"
        " select a.seguimiento_id, h.huella from edictos_avisos_huellas h join edictos_avisos a on a.id = h.aviso_id"
        " where a.id = %s and h.huella = %s and a.seguimiento_id is not null on conflict do nothing", (aviso_id, huella))


def corregir_nombres(conn, seg_id, nombres):
    """Los nombres de pila como los completó la persona. El primero, que es el que se busca, no cambió."""
    conn.execute("update edictos_seguimientos set nombres = %s where id = %s", (nombres, seg_id))


def precisar_nombre(conn, seg_id, segundo_nombre, segundo_apellido):
    """Guarda el segundo nombre y apellido que la persona confirmó; vacíos los saca."""
    conn.execute("update edictos_seguimientos set segundo_nombre = %s, segundo_apellido = %s where id = %s",
                 (segundo_nombre or None, segundo_apellido or None, seg_id))


def avisos_del_nombre(conn, seg_id):
    """Los avisos de ese nombre, con la forma de la fila de `edicto_token` que la página usa para leerlos."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select a.id as aviso_id, a.usuario_id, a.motivo, a.publicacion_desde, a.publicacion_hasta, a.publicaciones,"
            "       a.fechas, a.paginas_desde, a.paginas_hasta, a.suscripcion_id, null as iue, a.seguimiento_id"
            "  from edictos_avisos a where a.seguimiento_id = %s order by a.id", (seg_id,))
        return cur.fetchall()


def edictos_del_aviso(conn, aviso_id):
    """Cuántos edictos trae ese aviso (las huellas de `edictos_avisos_huellas`): 0 si no hay nada para marcar."""
    return conn.execute("select count(*) from edictos_avisos_huellas where aviso_id = %s",
                        (aviso_id,)).fetchone()[0]


def rastreo_edictos_hecho(conn, seg_id):
    """Si la búsqueda hacia atrás de ese nombre ya se resolvió, para avisar que borrarlo no la devuelve (R8). Sin `seg_id`, False."""
    if seg_id is None:
        return False
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select rastreo_hecho_at is not null as hecho"
                    "  from edictos_seguimientos where id = %s", (seg_id,))
        fila = cur.fetchone()
    return bool(fila and fila["hecho"])


def apagar_edictos(conn, usuario_id, seg_id):
    """Apaga ese nombre como el bot: borra nombre y avisos con sus enlaces (R8). `edictos_cambios_nombre` y `edictos_busquedas`
    sobreviven, para que apagar y prender no saltee el límite; solo BORRAR TODO las borra.
    """
    # Una sola definición, la del bot: así el bot y la web apagan lo mismo. Borra
    # por la fila, sin `usuario_id` en el `where`, porque quien llama valida que el
    # nombre sea de la persona.
    return bot_repo.apagar_edictos(conn, usuario_id, seg_id)


def reenviar_aviso_edictos(conn, aviso_id, tope):
    """Vuelve el aviso a `pendiente` para que el sender cree un token nuevo por el canal verificado. No es una búsqueda nueva; se
    cuenta en `reenvios`.
    `tope=None` (sin tope) es solo para el camino por IUE; el tope existe para el de nombre. Devuelve False si ya llegó al tope
    o el estado no lo permite, todo en una sentencia.
    """
    if tope is None:
        cur = conn.execute(
            """
            update edictos_avisos
               set estado = 'pendiente', intentos = 0, error = null,
                   proximo_intento_at = null, reenvios = reenvios + 1
             where id = %s and estado in ('enviado', 'fallido')
            """, (aviso_id,))
        return cur.rowcount == 1
    cur = conn.execute(
        """
        update edictos_avisos
           set estado = 'pendiente', intentos = 0, error = null,
               proximo_intento_at = null, reenvios = reenvios + 1
         where id = %s and reenvios < %s and estado in ('enviado', 'fallido')
        """, (aviso_id, tope))
    return cur.rowcount == 1


def marcar_edicto_usado(conn, token):
    conn.execute("update edictos_tokens set usado_at = coalesce(usado_at, now())"
                 " where token = %s", (token,))


def marcar_usado(conn, token):
    """`coalesce` conserva la PRIMERA vez: es métrica de primera apertura, no
    candado."""
    conn.execute(
        "update tokens set usado_at = coalesce(usado_at, now()) where token = %s",
        (token,),
    )


def movimientos_del_lote(conn, expediente_id, fecha_lote, tz, optin_at=None):
    """Los movimientos del aviso que se abrió, para que un enlace viejo muestre la resolución que anunciaba. Es la definición del
    sender.
    """
    return _sender_repo.movimientos_del_lote(conn, expediente_id, fecha_lote, tz, optin_at)


def movimientos_del_corrido(conn, expediente_id, fecha_lote, tz, optin_at, suscripcion_id, destino_id):
    """Los del aviso corrido que abrió la persona: la misma consulta que el aviso, por el mismo motivo."""
    return _sender_repo.movimientos_del_corrido(conn, expediente_id, fecha_lote, tz, optin_at, suscripcion_id,
                                                destino_id)


def movimientos_para_ver(conn, expediente_id):
    """Todo lo que sabemos del expediente. No filtra `historico`, que significa «no avisar», no «no mostrar»."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select fecha, tipo, decreto
              from movimientos
             where expediente_id = %s
             -- Dentro del día, por la posición: `id desc` es el orden
             -- de inserción, y ordena mal el día que un día recibe
             -- movimientos en dos consultas. `nulls last` por las filas
             -- sin posición.
             order by fecha desc, posicion nulls last, id desc
            """,
            (expediente_id,),
        )
        return cur.fetchall()


def dar_de_baja(conn, suscripcion_id):
    """Idempotente por construcción: darla de baja dos veces no cambia nada."""
    conn.execute(
        "update suscripciones set activa = false where id = %s",
        (suscripcion_id,),
    )


def mantener_activa(conn, suscripcion_id):
    """La respuesta al aviso de inactividad.

    El job de inactividad tiene que mirar el `usado_at` del token de tipo
    `seguir` para no volver a disparar al día siguiente: reactivar la
    suscripción no mueve `ultimo_mov_at`, así que sin ese chequeo el
    expediente vuelve a quedar quieto y el aviso se repite.
    """
    conn.execute(
        "update suscripciones set activa = true where id = %s",
        (suscripcion_id,),
    )


def destinos_verificados(conn, suscripcion_id):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select d.id
              from destinos d
              join suscripciones s on s.usuario_id = d.usuario_id
             where s.id = %s
               and d.verificado_at is not null
               and d.bloqueado_at is null
            """,
            (suscripcion_id,),
        )
        return cur.fetchall()


def _id_de(cursor):
    """El id del envío recién encolado, o None si la conexión no lo devuelve.

    Las tres `encolar_*` devuelven el ID: la web despacha ese envío en el
    acto, porque la persona lo está esperando.
    """
    fila = cursor.fetchone()
    return fila[0] if fila else None


def encolar_renovacion(conn, suscripcion_id, destino_id, fecha_lote):
    """Encola el reemplazo del enlace con la `fecha_lote` original. El tope de 3 lo impone un trigger."""
    return _id_de(conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
        " values (%s, %s, %s, 'renovacion') returning id",
        (suscripcion_id, destino_id, fecha_lote),
    ))


def usuario_de(conn, suscripcion_id):
    """El usuario dueño de la suscripción, o None si ya no existe."""
    fila = conn.execute("select usuario_id from suscripciones where id = %s",
                        (suscripcion_id,)).fetchone()
    return fila[0] if fila else None


def destino_de_correo(conn, usuario_id):
    """La dirección de correo verificada y que no rebota, o None.

    Solo el correo: la confirmación de borrar todo se hace desde la casilla, y
    en Telegram existe `/borrar_todo`, que no necesita esto."""
    fila = conn.execute(
        "select id from destinos where usuario_id = %s and tipo = 'email'"
        " and verificado_at is not null and bloqueado_at is null"
        " order by id limit 1", (usuario_id,)).fetchone()
    return fila[0] if fila else None


def tipos_de_destino(conn, usuario_id):
    """Los canales por los que se le puede avisar a esta cuenta ('telegram', 'email'): los destinos verificados y que no rebotaron."""
    return {f[0] for f in conn.execute(
        "select distinct tipo from destinos where usuario_id = %s"
        " and verificado_at is not null and bloqueado_at is null", (usuario_id,)).fetchall()}


def pedidos_de_borrar(conn, usuario_id, dia):
    """Cuántos correos de confirmación se encolaron hoy para esta persona, por
    cualquiera de sus suscripciones: el tope es por persona, no por enlace."""
    return conn.execute(
        "select count(*) from envios e join suscripciones s on s.id = e.suscripcion_id"
        " where s.usuario_id = %s and e.motivo = 'borrar' and e.fecha_lote = %s",
        (usuario_id, dia)).fetchone()[0]


def encolar_borrar(conn, suscripcion_id, destino_id, fecha_lote):
    """El correo que confirma borrar todo. Fuera del tope de uno por
    día, como `renovacion`: lo decide el índice parcial, no esta función."""
    return _id_de(conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
        " values (%s, %s, %s, 'borrar') returning id",
        (suscripcion_id, destino_id, fecha_lote),
    ))


# ---------------------------------------------------------------------------
# Alta web
# ---------------------------------------------------------------------------

def correo_normalizado(email):
    """Minúsculas y sin espacios. El mismo correo escrito con otras mayúsculas crearía una SEGUNDA cuenta (el correo es de la persona, no una clave sensible a
    mayúsculas). Una sola definición, en el lugar donde se guarda y se busca."""
    return (email or "").strip().lower()


def crear_alta_pendiente(conn, token, email, iue, vence_at):
    email = correo_normalizado(email)
    conn.execute(
        "insert into altas_pendientes (token, email, iue, vence_at)"
        " values (%s, %s, %s, %s)",
        (token, email, iue, vence_at),
    )


def crear_alta_pendiente_edictos(conn, token, email, apellidos, nombres,
                                 vence_at):
    """El alta de edictos esperando el correo, en la misma tabla que la de expedientes, con `iue` nulo y el nombre (lo exige un
    `check`). No hay usuario hasta verificar y la fila se borra al vencer (R8).
    """
    email = correo_normalizado(email)
    conn.execute(
        "insert into altas_pendientes (token, email, apellidos, nombres, vence_at)"
        " values (%s, %s, %s, %s, %s)",
        (token, email, apellidos, nombres, vence_at),
    )


def pendiente_vigente(conn, email, ahora):
    """El pedido sin confirmar y todavía válido de esa dirección, o None.

    Con uno vigente por dirección alcanza: sin esto, alguien manda 200 altas contra la misma casilla y son 200 mails de
    verificación. Volver a pedirlo reenvía el MISMO enlace, con sus topes (`topes.permitir_reenvio`).
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select token, iue, apellidos, nombres from altas_pendientes where lower(email) = %s and vence_at > %s limit 1",
            (correo_normalizado(email), ahora),
        )
        return cur.fetchone()


def borrar_altas_vencidas(conn, corte):
    """Borra las que vencieron antes de `corte`, o sea pasada la gracia.

    Esta tabla guarda direcciones y expedientes de gente que no es usuaria de
    nada y que puede no haber pedido nunca esto. Es el rastro que menos
    queremos conservar, y no sirve para nada una vez que ya no se puede
    reofrecer el alta.
    """
    cur = conn.execute("delete from altas_pendientes where vence_at <= %s", (corte,))
    return cur.rowcount


def alta_pendiente(conn, token):
    """La fila del pedido, con QUÉ se pidió: un expediente o un nombre.

    Trae las dos formas y no una, porque el que la lee tiene que poder saber
    cuál es: una lectura que devuelve solo `iue` deja al flujo de edictos
    viendo un alta sin nada pedido, que es el modo degradado con la cara del
    normal.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select token, email, iue, apellidos, nombres, vence_at, usado_at"
            " from altas_pendientes where token = %s",
            (token,),
        )
        return cur.fetchone()


def borrar_alta_pendiente(conn, token):
    conn.execute("delete from altas_pendientes where token = %s", (token,))


def marcar_alta_usada(conn, token):
    """El enlace se USÓ. La fila no se borra: queda con `usado_at` y sin datos personales, para que tocar «Sí» de nuevo, abrir dos
    pestañas o volver atrás diga «ya quedó hecho» y no «venció». Se vacía el correo y lo pedido, respetando la forma (un número O un nombre, nunca los dos):
    en blanco y no nulo, porque `altas_pendientes_forma_check` pide nulos solo en la otra forma. El barrido por `vence_at` la borra igual."""
    conn.execute(
        "update altas_pendientes set usado_at = now(), email = '',"
        " iue = case when iue is not null then '' end,"
        " apellidos = case when apellidos is not null then '' end,"
        " nombres = case when nombres is not null then '' end"
        " where token = %s and usado_at is null", (token,))


def usuario_de_email(conn, email):
    cur = conn.execute(
        "select usuario_id from destinos where tipo = 'email' and lower(valor) = %s",
        (correo_normalizado(email),),
    )
    fila = cur.fetchone()
    return fila[0] if fila else None


def crear_usuario_con_email(conn, email):
    """Usuario y destino, en el momento de verificar y no antes.

    Antes de la verificación no existe nada de esta persona en las tablas
    reales, así que nadie puede ocupar una casilla ajena.
    """
    cur = conn.execute("insert into usuarios default values returning id")
    usuario_id = cur.fetchone()[0]
    conn.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at)"
        " values (%s, 'email', %s, now())",
        (usuario_id, correo_normalizado(email)),
    )
    return usuario_id


def verificar_email(conn, email):
    conn.execute(
        "update destinos set verificado_at = coalesce(verificado_at, now()),"
        " bloqueado_at = null"
        " where tipo = 'email' and lower(valor) = %s",
        (correo_normalizado(email),),
    )


# --- Lo precalculado del poder judicial, por edicto ----
# La clave es el edicto. Ninguna de estas funciones recibe ni escribe una
# persona, un aviso o un token (R8): `precalculo_edictos` decide qué se guarda.

def pj_leer(conn, publicacion, edicto, pregunta):
    """{estado, datos, intentos, edad} de esa pregunta sobre ese edicto, o None.
    `edad` son segundos desde la última escritura, medidos por la base."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """select estado, datos, intentos,
                      extract(epoch from now() - actualizado_at) as edad
                 from edictos_pj
                where publicacion = %s and edicto = %s and pregunta = %s""",
            (publicacion, edicto, pregunta))
        return cur.fetchone()


def pj_reservar(conn, publicacion, edicto, pregunta, iue, tras_error, tras_abandono,
                dias_vigencia):
    """True si ESTE llamador tiene que hacer la consulta: la fila no estaba, o
    estaba en error hace más de `tras_error` segundos, o «consultando» hace más
    de `tras_abandono` (nadie la terminó), o vencida. Una sola sentencia: dos
    pedidos a la vez no arrancan dos consultas."""
    with conn.cursor() as cur:
        cur.execute(
            """insert into edictos_pj (publicacion, edicto, pregunta, iue, estado, intentos)
               values (%s, %s, %s, %s, 'consultando', 1)
               on conflict (publicacion, edicto, pregunta) do update
                  set estado = 'consultando', iue = excluded.iue,
                      intentos = case when edictos_pj.estado in ('ok', 'sin_datos')
                                      then 1 else edictos_pj.intentos + 1 end,
                      actualizado_at = now()
                where (edictos_pj.estado = 'error'
                       and now() - edictos_pj.actualizado_at >= %s * interval '1 second')
                   or (edictos_pj.estado = 'consultando'
                       and now() - edictos_pj.actualizado_at >= %s * interval '1 second')
                   or (edictos_pj.estado in ('ok', 'sin_datos')
                       and now() - edictos_pj.actualizado_at >= %s * interval '1 day')
               returning 1""",
            (publicacion, edicto, pregunta, iue, tras_error, tras_abandono,
             dias_vigencia))
        return cur.fetchone() is not None


def pj_guardar(conn, publicacion, edicto, pregunta, estado, datos):
    from psycopg.types.json import Jsonb
    conn.execute(
        """update edictos_pj set estado = %s, datos = %s, actualizado_at = now()
            where publicacion = %s and edicto = %s and pregunta = %s""",
        (estado, Jsonb(datos) if datos is not None else None,
         publicacion, edicto, pregunta))


def pj_soltar(conn, publicacion, edicto, pregunta):
    """Borra la reserva cuando no se llegó a consultar (el tope global): no es
    un error del Poder Judicial y no tiene que contar como intento."""
    conn.execute(
        """delete from edictos_pj where estado = 'consultando'
              and publicacion = %s and edicto = %s and pregunta = %s""",
        (publicacion, edicto, pregunta))


def pj_caidos(conn, max_intentos):
    """Lo que terminó en error y todavía admite un intento: lo que la corrida
    nocturna reintenta. [(publicacion, edicto, pregunta, iue)]."""
    with conn.cursor() as cur:
        cur.execute(
            """select publicacion, edicto, pregunta, iue from edictos_pj
                where estado = 'error' and intentos < %s
                order by actualizado_at""", (max_intentos,))
        return cur.fetchall()


def pj_purgar(conn, dias):
    """Borra lo que pasó de `dias` días; devuelve cuántas filas."""
    with conn.cursor() as cur:
        cur.execute(
            "delete from edictos_pj where actualizado_at < now() - %s * interval '1 day'",
            (dias,))
        return cur.rowcount


def nombre_a_confirmar(conn, token):
    """El apodo del nombre buscado que pregunta ese enlace, o None. No trae el nombre buscado (R8)."""
    fila = conn.execute("select alias from edictos_seguimientos where confirmar_token = %s", (token,)).fetchone()
    return None if fila is None else (fila["alias"] if isinstance(fila, dict) else fila[0])


def confirmar_nombre(conn, token):
    """«Sí, seguir buscando»: empieza otro año y el enlace deja de servir."""
    return conn.execute("update edictos_seguimientos set confirmado_at = now(), preguntas = 0, preguntado_at = null, intento_at = null,"
                        " confirmar_token = null where confirmar_token = %s", (token,)).rowcount == 1

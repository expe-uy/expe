"""
SQL de la página.

No escribe movimientos ni decretos (R2). Lo que escribe es lo de las personas y sus avisos: los tokens
y su uso, las suscripciones, las altas pendientes, los usuarios y sus destinos, los avisos y los
seguimientos de edictos y la cola de `envios` (el enlace nuevo, la bienvenida y el correo que confirma
borrar todo).
"""

from psycopg.rows import dict_row

import bot.repositorio as bot_repo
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


def expedientes_de_la_cuenta(conn, usuario_id):
    """Las suscripciones ACTIVAS de la cuenta, en orden: id, alias, el número, la SEDE y la fecha del último movimiento («Expediente 1 ·
    Número de expediente: … · Juzgado … · Último movimiento: …», para distinguir uno de otro). La carátula no va: no se guarda (R1).
    La página de la cuenta es un índice detrás de su token, y cada expediente se abre con SU propia credencial."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select s.id as suscripcion_id, s.expediente_id, s.alias, s.nivel, x.iue, x.iue_original, x.sede, x.ultimo_mov_at, x.estado"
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


def marcar_cuenta_usada(conn, token):
    conn.execute("update tokens_cuenta set usado_at = now() where token = %s", (token,))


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
                   -- Y DE QUÉ NOMBRE: con dos nombres vigilados no
                   -- existe «el nombre declarado» y la página
                   -- tiene que saber cuál buscar. Nulo en un aviso por IUE.
                   a.seguimiento_id,
                   -- El alias que la persona le puso a ese nombre (B1155). Nulo en una búsqueda de una sola vez:
                   -- ahí el alias lo puso el sistema y no se vigila nada.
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
    """De quién es este token de edictos, sin mirar si está vigente.

    La usa la salida (`/e/<token>/apagar`), y por eso no filtra por vencimiento:
    negarle la salida a alguien porque pasaron 30 días es dejarlo sin forma de
    parar los avisos, que es el mismo criterio del token de baja, que no vence
    nunca.

    Es la única salida de quien recibe los avisos de edictos por correo: la
    llaman el GET y el POST de `/e/<token>/apagar`.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            # De qué nombre es el aviso: con dos vigilados, apagar por
            # `usuario_id` apagaría el que no es y se llevaría los enlaces del
            # otro. `null` cuando el aviso es por IUE o no sabe de qué nombre
            # es, y ahí el camino de abajo lo dice.
            "select t.token, t.usuario_id, t.aviso_id, t.vence_at, t.usado_at,"
            "       a.seguimiento_id, s.solo_busqueda"
            "  from edictos_tokens t join edictos_avisos a on a.id = t.aviso_id"
            "  left join edictos_seguimientos s on s.id = a.seguimiento_id"
            " where t.token = %s", (token,))
        return cur.fetchone()


def busqueda_sin_vigilar(conn, aviso_id):
    """El id de la búsqueda de ese aviso si es solo una búsqueda y el aviso fue por correo, o None."""
    fila = conn.execute(
        "select s.id from edictos_avisos a join edictos_seguimientos s on s.id = a.seguimiento_id"
        " join destinos d on d.id = a.destino_id"
        " where a.id = %s and s.solo_busqueda and d.tipo = 'email'", (aviso_id,)).fetchone()
    return fila[0] if fila else None


def descartar_edicto(conn, seg_id, aviso_id):
    """Marca como «Edicto erróneo» los edictos de ese aviso, para ese nombre vigilado. Devuelve cuántas huellas
    marcó o ya estaban marcadas: 0 es un aviso sin huellas (de antes, o por IUE) y no se marcó nada.

    Solo hashes (R8): copia las huellas del aviso a la tabla de descartadas. La vigilancia no se toca."""
    conn.execute(
        "insert into edictos_descartados (seguimiento_id, huella)"
        " select %s, h.huella from edictos_avisos_huellas h where h.aviso_id = %s"
        " on conflict do nothing", (seg_id, aviso_id))
    return conn.execute("select count(*) from edictos_avisos_huellas where aviso_id = %s",
                        (aviso_id,)).fetchone()[0]


def edictos_del_aviso(conn, aviso_id):
    """Cuántos edictos trae ese aviso (las huellas de `edictos_avisos_huellas`): 0 si no hay nada para marcar."""
    return conn.execute("select count(*) from edictos_avisos_huellas where aviso_id = %s",
                        (aviso_id,)).fetchone()[0]


def rastreo_edictos_hecho(conn, seg_id):
    """Si la búsqueda hacia atrás de ese nombre ya se resolvió.

    Es lo único que hace falta para saber si hay que avisarle que borrar el
    nombre **no le devuelve la búsqueda**: la cuenta sobrevive a apagar y solo la
    borra BORRAR TODO (R8, la asimetría). No trae el nombre ni nada del resultado.

    Por fila y no por cuenta. Sin `seg_id` —un aviso por IUE o
    uno que no sabe de qué nombre es— devuelve False, y entonces la pantalla no
    afirma nada: decir que la búsqueda no vuelve sin saber si se hizo sería
    afirmar de más.
    """
    if seg_id is None:
        return False
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select rastreo_hecho_at is not null as hecho"
                    "  from edictos_seguimientos where id = %s", (seg_id,))
        fila = cur.fetchone()
    return bool(fila and fila["hecho"])


def apagar_edictos(conn, usuario_id, seg_id):
    """Apaga ESE nombre desde la web. La misma operación que el bot.

    Borra el nombre y los avisos, con sus enlaces por la cascada: la página
    busca el nombre dentro de la publicación, así que sin el nombre no queda
    nada que mostrar, y un enlace que abre una página vacía es peor que uno que
    no abre (R8).

    Las cuentas no se borran, y es a propósito: `edictos_cambios_nombre` y
    `edictos_busquedas` sobreviven a apagar, porque si se fueran, apagar y
    prender saltearía el límite (R8, la asimetría). Solo BORRAR TODO las borra,
    porque ahí la persona pidió que no quede nada.

    El cupo de búsquedas hacia atrás vive en `edictos_busquedas`, y apagar no lo
    toca.
    """
    # Una sola definición, la del bot: así el bot y la web apagan lo mismo. Borra
    # por la fila, sin `usuario_id` en el `where`, porque quien llama valida que el
    # nombre sea de la persona.
    return bot_repo.apagar_edictos(conn, usuario_id, seg_id)


def reenviar_aviso_edictos(conn, aviso_id, tope):
    """Vuelve a poner el aviso en la cola para que el sender lo mande de nuevo.

    Reusa el despacho que ya existe. El sender despacha los avisos en
    `pendiente`, y al hacerlo **crea un token nuevo** y lo manda por el canal
    verificado, que es exactamente lo que hace falta acá. No se escribe ningún
    segundo camino, y por eso tampoco hay un segundo lugar donde el enlace pueda
    salir mal.

    No es una búsqueda nueva y no toca el límite de R8: el resultado ya se
    entregó, es el mismo aviso y el mismo nombre. Lo único que se cuenta es
    cuántos mensajes salieron, porque cada reenvío es un mensaje.

    `tope` en `None` es sin tope, y solo lo usa el camino por IUE. **El tope existe para
    el camino por NOMBRE**, donde el aviso puede ser de un homónimo y cada
    apertura consulta al Poder Judicial; por IUE no pasa ninguna de las dos
    cosas: la IUE la declaró la propia persona al dar de alta y la historia sale
    del archivo. Lo que acota de verdad es el reuso del token —mientras hay uno
    vigente la página lo muestra y no encola nada—, así que el techo es **una
    credencial viva por edicto** y no un contador.

    Se sigue contando en `reenvios` igual, porque cada reenvío es un mensaje y
    sin el número no quedaría rastro de cuántos salieron.

    Devuelve True si quedó encolado, y False si ya se mandó `tope` veces o si el
    aviso no está en un estado desde el que se pueda mandar. El `where` hace las
    dos verificaciones en la misma sentencia, así que dos pedidos a la vez no
    pueden pasar los dos: no hay ventana entre mirar y escribir.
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
    """Los movimientos del aviso que abrió la persona.

    Es lo que hace que un link de hace tres semanas muestre la resolución que ese mail anunciaba, y no otra. En un expediente judicial, confundir dos resoluciones
    no es un detalle de interfaz.

    Una sola definición, la del sender, que es la del aviso: con dos copias, el día que alguien tocara una el aviso y la página que abre su
    enlace dirían cosas distintas.
    """
    return _sender_repo.movimientos_del_lote(conn, expediente_id, fecha_lote, tz, optin_at)


def movimientos_del_corrido(conn, expediente_id, fecha_lote, tz, optin_at, suscripcion_id, destino_id):
    """Los del aviso corrido que abrió la persona: la misma consulta que el aviso, por el mismo motivo."""
    return _sender_repo.movimientos_del_corrido(conn, expediente_id, fecha_lote, tz, optin_at, suscripcion_id,
                                                destino_id)


def movimientos_para_ver(conn, expediente_id):
    """TODO lo que sabemos del expediente, para la vista de estado actual.

    NO FILTRA `historico`, y es la diferencia con las dos de arriba.

    `historico` marca los movimientos que ya habían pasado cuando la persona
    se dio de alta, y significa **no avisar de esto**, no **no mostrar esto**.
    Usarlo para filtrar la página confunde una cosa con la otra, y el efecto
    es el peor posible: alguien que se da de alta hoy abre la página de su
    propio expediente y **no ve nada**, sobre un expediente que acabamos de
    leer entero.

    Es la misma distinción que separa `ULTIMOS` de un aviso: lo
    que empujamos se filtra, lo que la persona pide, no.
    """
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
    """Encola el reemplazo del link.

    `fecha_lote` es el del aviso original, no el de hoy: así el token nuevo
    abre el mismo lote que abría el que venció.

    El tope de 3 lo impone un trigger, no esta función. Un envío que dispara
    una página pública es vector de abuso, y el endpoint puede cambiar; la
    base no.
    """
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


def encolar_bienvenida(conn, suscripcion_id, destino_id, fecha_lote):
    """El correo que queda en la casilla al darse de alta.

    Queda fuera del tope de uno por día, como `renovacion`: es la respuesta a
    algo que la persona hizo recién, no un aviso que mandamos nosotros. Si
    contara, darse de alta un día con movimiento se comería el aviso de ese día.
    Lo decide el índice parcial, no esta función.
    """
    return _id_de(conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
        " values (%s, %s, %s, 'bienvenida') returning id",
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
    """El alta de edictos por web, esperando que se verifique el correo.

    La misma tabla que la de expedientes, con `iue` nulo y el nombre en su
    lugar: el hecho es uno —un alta pedida por web, esperando el correo— y dos
    tablas serían dos barridos, dos plazos y dos clases de token para lo mismo.
    El `check` de la tabla exige exactamente una de las dos
    formas, así que una fila con las dos cosas no entra.

    Y hereda las dos garantías de la tabla: no hay usuario ni destino hasta que
    se verifique, así que lo peor que consigue quien escriba la dirección de
    otro es un correo que nadie confirma; y la fila se borra al vencer, con el
    mismo barrido. Eso último pesa más acá que en la de expedientes, porque lo
    que queda esperando es **el nombre de una persona** (R8).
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


def actualizar_iue_pendiente(conn, token, iue):
    """El número en el formato que aceptó el PJ, que puede no ser el tipeado
    (variantes). Se guarda en la búsqueda, que va después del
    mail verificado."""
    conn.execute("update altas_pendientes set iue = %s where token = %s",
                 (iue, token))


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
    """El apodo del nombre vigilado que pregunta ese enlace, o None. No trae el nombre buscado (R8)."""
    fila = conn.execute("select alias from edictos_seguimientos where confirmar_token = %s", (token,)).fetchone()
    return None if fila is None else (fila["alias"] if isinstance(fila, dict) else fila[0])


def confirmar_nombre(conn, token):
    """«Sí, seguir vigilando»: empieza otro año y el enlace deja de servir."""
    return conn.execute("update edictos_seguimientos set confirmado_at = now(), preguntas = 0, preguntado_at = null, intento_at = null,"
                        " confirmar_token = null where confirmar_token = %s", (token,)).rowcount == 1

"""
SQL del bot.

Es el único módulo que da de alta suscripciones, así que acá se materializa el
alias automático: el contador vive en `usuarios.alias_seq` y solo sube, para
que dos avisos separados en el tiempo no se llamen igual.
"""

import logging
import re
import secrets
from datetime import datetime, timedelta

import psycopg
from psycopg.rows import dict_row

import archivo_edictos
import errores
import metricas
import politicas
import textos
from worker import chequeo
from worker import reglas
from worker import repositorio as worker_repo

log = logging.getLogger("bot.repositorio")


def estado(conn, usuario_id):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            # `actualizado_at` viene porque es cuándo se armó lo que está
            # pendiente, y no solo cuándo se tocó la fila. Vale porque
            # `guardar_estado` pisa el estado entero: cada escritura o arma
            # algo nuevo (y entonces el sello es el de esa pregunta) o limpia
            # todo, y entonces no hay nada pendiente que fechar.
            "select iue_pendiente, confirmacion, confirmacion_id,"
            "       confirmacion_at, eligiendo, eligiendo_id, eligiendo_arg,"
            "       actualizado_at, intentos"
            "  from conversaciones where usuario_id = %s",
            (usuario_id,),
        )
        return cur.fetchone() or {"iue_pendiente": None, "confirmacion": None,
                                  "confirmacion_id": None,
                                  "confirmacion_at": None,
                                  "eligiendo": None, "eligiendo_id": None,
                                  "eligiendo_arg": None,
                                  "actualizado_at": None, "intentos": 0}


def sumar_intento(conn, usuario_id):
    """Una respuesta que no contestó la pregunta abierta. Devuelve cuántas van.

    NO toca `actualizado_at`: el plazo de la pregunta corre desde que se armó,
    y un intento fallido no la vuelve más nueva.
    """
    fila = conn.execute(
        "update conversaciones set intentos = intentos + 1"
        " where usuario_id = %s returning intentos", (usuario_id,)).fetchone()
    return fila[0] if fila else 1


def guardar_estado(conn, usuario_id, iue_pendiente=None, confirmacion=None,
                   confirmacion_id=None, eligiendo=None,
                   eligiendo_id=None, eligiendo_arg=None):
    """Pisa el estado entero, no lo mezcla.

    Que sea un reemplazo y no un merge es lo que garantiza que haya UNA sola
    cosa pendiente: armar una confirmación borra la otra, y cualquier comando
    que llame a esto sin argumentos limpia todo.
    """
    conn.execute(
        """
        insert into conversaciones
               (usuario_id, iue_pendiente, confirmacion, confirmacion_id,
                confirmacion_at, eligiendo, eligiendo_id, eligiendo_arg)
        values (%s, %s, %s, %s,
                case when %s::text is not null then now() end, %s, %s, %s)
        on conflict (usuario_id) do update
           set iue_pendiente = excluded.iue_pendiente,
               confirmacion = excluded.confirmacion,
               confirmacion_id = excluded.confirmacion_id,
               confirmacion_at = excluded.confirmacion_at,
               eligiendo = excluded.eligiendo,
               eligiendo_id = excluded.eligiendo_id,
               eligiendo_arg = excluded.eligiendo_arg,
               actualizado_at = now(),
               -- Cada pregunta nueva, o ninguna, empieza sin intentos.
               intentos = 0
        """,
        (usuario_id, iue_pendiente, confirmacion, confirmacion_id, confirmacion,
         eligiendo, eligiendo_id, eligiendo_arg),
    )


def suscripciones(conn, usuario_id):
    """Las activas, en orden estable. La posición de esta lista es la que usa
    `BAJA <n>`, así que el orden no puede depender de nada que cambie solo."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select s.id, s.alias, s.nivel, s.expediente_id, s.edictos_avisar,
                   x.iue, x.sede, x.ultimo_mov_at
              from suscripciones s
              join expedientes x on x.id = s.expediente_id
             where s.usuario_id = %s and s.activa
             order by s.id
            """,
            (usuario_id,),
        )
        return cur.fetchall()


def puede_seguir(conn, usuario_id):
    """Si la cuenta tiene por dónde recibir lo que sigue: un destino verificado
    y no bloqueado. Sin eso, ofrecerle seguir un expediente es
    ofrecer algo que no puede cumplirse: la web por nombre crea
    cuentas así."""
    with conn.cursor() as cur:
        cur.execute(
            "select 1 from destinos where usuario_id = %s"
            " and verificado_at is not null and bloqueado_at is null limit 1",
            (usuario_id,),
        )
        return cur.fetchone() is not None


def tiene_correo(conn, usuario_id):
    """Si la cuenta dio un correo. `/borrar_todo` no puede decirle «tu correo» a quien solo tiene Telegram."""
    with conn.cursor() as cur:
        cur.execute("select 1 from destinos where usuario_id = %s and tipo = 'email' limit 1", (usuario_id,))
        return cur.fetchone() is not None


def ultima_avisada(conn, usuario_id):
    """La suscripción del último aviso que le mandamos.

    Es lo que resuelven `MAS`, `MENOS` y `BAJA` sin número: la persona acaba de
    recibir un aviso y contesta sobre ese, no sobre una lista que no vio.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select s.id, s.alias, s.nivel
              from envios e
              join suscripciones s on s.id = e.suscripcion_id
             where s.usuario_id = %s and s.activa and e.estado = 'enviado'
             order by e.id desc
             limit 1
            """,
            (usuario_id,),
        )
        return cur.fetchone()


def _expediente_previo(conn, iue):
    """(id, historial_cargado_at) del expediente si ya existe, o None.

    SIN `for update`: el worker toma los locks en el orden movimientos,
    envíos, expediente, y bloquear el expediente primero invertiría ese orden.
    """
    return conn.execute(
        "select id, historial_cargado_at from expedientes where iue = %s",
        (iue,)).fetchone()


def _seguido(conn, expediente_id):
    """Si alguien lo sigue AHORA, antes de la suscripción de esta alta."""
    return conn.execute(
        "select exists (select 1 from suscripciones"
        " where expediente_id = %s and activa)", (expediente_id,)).fetchone()[0]


def _guardar_expediente(conn, iue, iue_original, sede, ultimo_mov_at, sellar):
    """El upsert del expediente que usa `alta` (aparte, para poder ir
    DESPUÉS de los movimientos cuando el expediente ya existe).

    `sellar` pone `ultimo_chequeo_at` e `historial_cargado_at`. Con False no
    los toca: el `coalesce` conserva lo que había."""
    return conn.execute(
        """
        insert into expedientes (iue, iue_original, sede, ultimo_mov_at,
                                 ultimo_chequeo_at, historial_cargado_at)
        values (%s, %s, %s, %s,
                case when %s then now() end, case when %s then now() end)
        on conflict (iue) do update
           set sede = coalesce(excluded.sede, expedientes.sede),
               ultimo_mov_at = greatest(excluded.ultimo_mov_at,
                                        expedientes.ultimo_mov_at),
               ultimo_chequeo_at = coalesce(excluded.ultimo_chequeo_at,
                                            expedientes.ultimo_chequeo_at),
               historial_cargado_at = coalesce(expedientes.historial_cargado_at,
                                               excluded.historial_cargado_at)
        returning id
        """,
        (iue, iue_original, sede, ultimo_mov_at, sellar, sellar),
    ).fetchone()[0]


def _incorporar_lo_nuevo(conn, expediente_id, iue, filas, hoy):
    """Si otra persona ya seguía el expediente, lo nuevo que vio el alta se guarda por el camino del worker y se le avisa a quien
    ya lo seguía (quien se da de alta todavía no tiene suscripción).
    Va en su propio savepoint: si falla, el alta sigue, se cuenta, se loguea y lo toma el worker. Devuelve True si lo guardó.
    """
    try:
        with conn.transaction():
            nuevos, encolados = chequeo.incorporar(
                conn, expediente_id, iue, filas, hoy, primera=False)
    except Exception as e:
        metricas.contar(conn, hoy, metricas.ALTA_NOVEDADES_FALLIDAS)
        errores.loguear(log, "%s: el alta no pudo guardar lo nuevo que vio", e, iue)
        return False
    if nuevos:
        metricas.contar(conn, hoy, metricas.ALTA_MOVIMIENTOS_NUEVOS, len(nuevos))
        log.info("%s: el alta vio %d movimientos nuevos, %d envíos encolados",
                 iue, len(nuevos), encolados)
    return True


def alta(conn, usuario_id, iue, iue_original, sede, optin_texto,
         ultimo_mov_at=None, movimientos=None, alias=None):
    """Crea el expediente si no existe, y la suscripción con `alias` (ya validado) o con el automático. El tope de 3 lo impone un
    trigger.
    Guarda lo que el alta consultó (sede y `ultimo_mov_at`; `greatest` ignora NULL). Con `movimientos` (aunque sea una lista
    vacía) y en la primera carga, sella `ultimo_chequeo_at` e `historial_cargado_at`, para que la primera corrida del worker no
    tome como histórico lo publicado después del alta. Con None no sella nada.
    Si otra persona ya seguía el expediente, lo nuevo se guarda por el camino del worker (`chequeo.incorporar`), se le avisa
    antes de crear esta suscripción y no se sella la consulta. Si eso falla, el alta se hace igual y se cuenta
    (`ALTA_NOVEDADES_FALLIDAS`).
    """
    consulto = movimientos is not None
    hoy = datetime.now(politicas.TZ).date()
    with conn.transaction():
        previo = _expediente_previo(conn, iue)
        compartido = (consulto and previo is not None
                      and previo[1] is not None
                      and _seguido(conn, previo[0]))
        if previo is None:
            expediente_id = _guardar_expediente(conn, iue, iue_original, sede,
                                                ultimo_mov_at, sellar=consulto)
        else:
            expediente_id = previo[0]

        # Los movimientos que el alta acaba de ver, antes de la suscripción.
        # Primera carga (expediente nuevo, sin historial o que nadie sigue):
        # son historial, `historico = true`, y el aviso de bienvenida no es el
        # historial. Expediente compartido: son novedades del
        # worker que todavía no corrió, y van por su camino. La suscripción va
        # al final: es lo que deja a quien se da de alta afuera de ese aviso.
        guardado = True
        if compartido:
            guardado = _incorporar_lo_nuevo(conn, expediente_id, iue,
                                            movimientos, hoy)
        else:
            worker_repo.guardar_movimientos(conn, expediente_id,
                                            movimientos or [], historico=True)

        if previo is not None:
            _guardar_expediente(conn, iue, iue_original, sede,
                                ultimo_mov_at if guardado else None,
                                sellar=consulto and not compartido)

        with conn.cursor(row_factory=dict_row) as cur:
            # El contador solo sube: un número dado de baja no se reutiliza.
            cur.execute(
                "update usuarios set alias_seq = alias_seq + 1 where id = %s"
                " returning alias_seq",
                (usuario_id,),
            )
            numero = cur.fetchone()["alias_seq"]
            # El automático salta los números que la persona ya eligió como nombre («Expediente 3» escrito a mano):
            # el `unique` por cuenta lo rechazaría, y eso es un error donde no pasó nada.
            while alias is None and por_alias(conn, usuario_id, textos.ALIAS_AUTOMATICO.format(n=numero)):
                cur.execute("update usuarios set alias_seq = alias_seq + 1 where id = %s returning alias_seq",
                            (usuario_id,))
                numero = cur.fetchone()["alias_seq"]
            alias = alias or textos.ALIAS_AUTOMATICO.format(n=numero)

            # `baja` deja la fila con `activa = false`, así que volver a seguir choca con el unique: el `do update` la revive.
            # El `where not suscripciones.activa` hace que no devuelva fila si ya la seguía. Se conservan alias y nivel; el
            # opt-in se renueva.
            cur.execute(
                """
                insert into suscripciones (usuario_id, expediente_id, alias,
                                           optin_texto, nivel)
                values (%s, %s, %s, %s, %s)
                on conflict (usuario_id, expediente_id) do update
                   set activa = true,
                       optin_at = now(),
                       optin_texto = excluded.optin_texto
                 where not suscripciones.activa
                -- `xmax <> 0` distingue el update del insert: sirve para decirle
                -- a la persona que el expediente volvió con el nombre que ella le
                -- había puesto, en vez de dejarla creer que arranca de cero.
                returning id, alias, (xmax <> 0) as revivida
                """,
                (usuario_id, expediente_id, alias, optin_texto,
                 politicas.NIVEL_INICIAL),
            )
            # None = ya la seguía y sigue activa. No es un error.
            return cur.fetchone()


def decretos(conn, expediente_id, limite=None):
    """Los decretos del expediente, del más nuevo al más viejo. `limite=None` son todos (la página de resoluciones); el bot pide
    `politicas.DECRETOS_EN_EL_BOT`. Sale de `movimientos.decreto`, que guarda el número y nunca el texto (R2).
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select fecha, decreto
              from movimientos
             where expediente_id = %s and decreto is not null and decreto <> ''
             -- Dentro del día, por la posición: `id desc` ordena mal el día
             -- que un día recibe movimientos en dos consultas. `nulls last` por
             -- las filas que no tienen posición.
             order by fecha desc, posicion nulls last, id desc
             limit %s
            """,
            (expediente_id, limite),
        )
        return cur.fetchall()


def tiene_decreto(conn, expediente_id, numero):
    """¿Este número de decreto pertenece a este expediente?

    La página lo consulta antes de pedirle el texto al PJ. Sin esto, el número
    viene de la URL y nuestro backend se convierte en un proxy para traer
    cualquier decreto de cualquier expediente: el token dejaría de acotar a
    qué da acceso.
    """
    return conn.execute(
        "select 1 from movimientos where expediente_id = %s and decreto = %s"
        " limit 1",
        (expediente_id, numero),
    ).fetchone() is not None


def dias_con_actividad(conn, expediente_id, cuantos):
    """Los movimientos de los últimos N días que tuvieron actividad.

    No los últimos N movimientos: `tipo` registra por dónde pasó el
    expediente, así que tres movimientos pueden ser un solo día de tránsito
    interno y se leerían como tres novedades. Y no los últimos N
    días de calendario, que en este expediente serían casi siempre ninguno.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select fecha, tipo, decreto
              from movimientos
             where expediente_id = %s
               and fecha in (select distinct fecha from movimientos
                              where expediente_id = %s
                              order by fecha desc limit %s)
             -- Dentro del día, por la posición: `id desc` ordena mal el día
             -- que un día recibe movimientos en dos consultas. `nulls last` por
             -- las filas que no tienen posición.
             order by fecha desc, posicion nulls last, id desc
            """,
            (expediente_id, expediente_id, cuantos),
        )
        return cur.fetchall()


def token_de_vista(conn, suscripcion_id, vence_at, minimo_dias=0):
    """Get-or-create de un token de vista sin envío atado, para los comandos pedidos a mano. Se reusa porque cada token es una
    credencial viva.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select token from tokens
             where suscripcion_id = %s and tipo = 'vista' and envio_id is null
               and (vence_at is null or vence_at > now() + make_interval(days => %s))
             order by creado_at desc limit 1
            """,
            (suscripcion_id, minimo_dias),
        )
        fila = cur.fetchone()
        if fila:
            return fila["token"]
        cur.execute(
            "insert into tokens (token, suscripcion_id, tipo, vence_at)"
            " values (%s, %s, 'vista', %s) returning token",
            (secrets.token_urlsafe(32), suscripcion_id, vence_at),
        )
        return cur.fetchone()["token"]


def token_de_cuenta(conn, usuario_id, vence_at, minimo_dias=0):
    """Get-or-create del token de cuenta (la página que lista los expedientes). Vence siempre, porque abre todo. Con `minimo_dias`
    solo se reusa uno al que le quede más que eso, así que puede haber dos vigentes; sin candado, dos senders pueden crear dos,
    y se acepta. También lo usa el sender para el pie de los correos.
    """
    vence_at = datetime.now(politicas.TZ) + timedelta(days=politicas.DIAS_ENLACE_CUENTA)  # una sola definición: el de la cuenta es permanente
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select token from tokens_cuenta where usuario_id = %s"
            " and vence_at > now() + make_interval(days => %s) order by creado_at desc limit 1",
            (usuario_id, minimo_dias))
        fila = cur.fetchone()
        if fila:
            return fila["token"]
        cur.execute(
            "insert into tokens_cuenta (token, usuario_id, vence_at) values (%s, %s, %s) returning token",
            (secrets.token_urlsafe(32), usuario_id, vence_at))
        return cur.fetchone()["token"]


def token_de_cuenta_nuevo(conn, usuario_id):
    """El enlace que va en un correo: uno nuevo cada vez. Los anteriores se anulan recién cuando el
    correo salió (`anular_otros_enlaces`): si el envío falla, el que la persona tiene sigue sirviendo."""
    vence_at = datetime.now(politicas.TZ) + timedelta(days=politicas.DIAS_ENLACE_CUENTA)
    return conn.execute("insert into tokens_cuenta (token, usuario_id, vence_at) values (%s, %s, %s) returning token",
                        (secrets.token_urlsafe(32), usuario_id, vence_at)).fetchone()[0]


def anular_otros_enlaces(conn, token):
    """Vence los demás enlaces de la cuenta de `token`. Quedan en la tabla, así quien abre uno ve que ya no sirve y
    puede pedir otro. El de compartir es de otra tabla y no se toca."""
    conn.execute("update tokens_cuenta set vence_at = 'epoch' where token <> %s"
                 " and usuario_id = (select usuario_id from tokens_cuenta where token = %s)", (token, token))


def baja(conn, suscripcion_id):
    conn.execute("update suscripciones set activa = false where id = %s",
                 (suscripcion_id,))


def poner_alias(conn, suscripcion_id, alias):
    conn.execute("update suscripciones set alias = %s where id = %s",
                 (alias, suscripcion_id))


def cambiar_nivel(conn, suscripcion_id, nivel):
    conn.execute("update suscripciones set nivel = %s where id = %s",
                 (nivel, suscripcion_id))


def reactivar(conn, suscripcion_id):
    conn.execute("update suscripciones set activa = true where id = %s",
                 (suscripcion_id,))


def borrar_todo(conn, usuario_id):
    """Borra el usuario y, por `on delete cascade`, suscripciones, destinos, conversación, tokens, envíos y todo lo de edictos,
    incluidas las cuentas de cambios y búsquedas, porque la persona pidió que no quede nada (R8).
    No cuelgan `edictos_dias`, `edictos_llenados`, los expedientes ni sus movimientos, que no son de nadie. Lo sostiene el test
    contra Postgres, no esta lista.
    """
    conn.execute("delete from usuarios where id = %s", (usuario_id,))


def por_alias(conn, usuario_id, alias):
    """Busca por alias, activas o no: `SEGUIR` sirve para revivir una que se
    dio de baja por inactividad."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select id, alias, activa from suscripciones
             where usuario_id = %s and lower(alias) = lower(%s)
             limit 1
            """,
            (usuario_id, alias),
        )
        return cur.fetchone()



def alias_de(conn, suscripcion_id):
    """Para los botones: el `callback_data` trae el id, no el alias."""
    fila = conn.execute("select alias from suscripciones where id = %s",
                        (suscripcion_id,)).fetchone()
    return fila[0] if fila else "ese expediente"


def expediente_para_refrescar(conn, expediente_id, desde):
    """La fila del expediente si conviene volver a consultarlo (la última consulta es anterior a `desde`), o None. El freno contra
    el botón repetido vive acá. Devuelve las columnas de `expedientes_a_chequear`, para pasárselas a `worker.chequeo.procesar`.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select id, iue, iue_original, estado, fallos,
                   estado_avisado_at, ultimo_chequeo_at, historial_cargado_at
              from expedientes
             where id = %s
               and (ultimo_chequeo_at is null or ultimo_chequeo_at < %s)
            """,
            (expediente_id, desde),
        )
        return cur.fetchone()


def desaparecido(conn, expediente_id):
    """(True, desde cuándo) si el expediente dejó de aparecer en el Poder Judicial; (False, None) si no."""
    from worker import reglas
    fila = conn.execute("select estado, estado_avisado_at from expedientes where id = %s", (expediente_id,)).fetchone()
    if fila and reglas.dejo_de_aparecer(fila[0]):
        return True, fila[1]
    return False, None


def visto_at(conn, expediente_id):
    """Cuándo miramos este expediente por última vez.

    Es lo que la persona necesita para leer bien una pantalla vieja, y es
    distinto de la fecha del último movimiento: una dice cuándo se movió el
    expediente y la otra cuándo lo sabríamos.
    """
    fila = conn.execute(
        "select ultimo_chequeo_at from expedientes where id = %s",
        (expediente_id,)).fetchone()
    return fila[0] if fila else None


# --- El seguimiento de edictos (R8) ------------------------------------------
# El nombre declarado vive en `edictos_seguimientos` y se borra al apagar. Lo que
# sobrevive a apagar son dos cuentas SIN el nombre: los cambios de nombre y las
# búsquedas hechas (`edictos_busquedas`). Si se borraran con el seguimiento,
# apagar y prender saltearía los dos límites (R8).

def rastreos_trabados(conn, ahora):
    """Los rastreos pedidos hace más de `politicas.HORAS_RASTREO_TRABADO` y sin resolver. Alertan porque la persona espera una
    respuesta que no llega. La causa (tanda sin correr, archivo incompleto, tope del día) se ve en el resumen.
    """
    cur = conn.execute(
        """
        select usuario_id, rastreo_pedido_at
          from edictos_seguimientos
         where rastreo_pedido_at is not null and rastreo_hecho_at is null
           and rastreo_pedido_at < %s
         order by rastreo_pedido_at
        """,
        (ahora - timedelta(hours=politicas.HORAS_RASTREO_TRABADO),))
    return cur.fetchall()



def ultimo_resultado_edictos(conn, usuario_id):
    """El último aviso con coincidencias ya enviado de esta persona, o None, para ofrecerle verlo de nuevo. Devuelve solo id y
    cantidad de envíos; los avisos sin publicaciones no tienen página.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select id, reenvios
              from edictos_avisos
             where usuario_id = %s and publicaciones <> '{}'
               and estado in ('enviado', 'fallido')
             order by id desc
             limit 1
            """, (usuario_id,))
        return cur.fetchone()


def reenviar_resultado_edictos(conn, usuario_id, tope):
    """Vuelve a encolar el último resultado para que salga con un enlace nuevo. Devuelve True si quedó encolado; el `where`
    verifica el tope en la misma sentencia, así dos toques seguidos no lo pasan.
    """
    cur = conn.execute(
        """
        update edictos_avisos
           set estado = 'pendiente', intentos = 0, error = null,
               proximo_intento_at = null, reenvios = reenvios + 1
         where id = (select id from edictos_avisos
                      where usuario_id = %s and publicaciones <> '{}'
                        and estado in ('enviado', 'fallido')
                      order by id desc limit 1)
           and reenvios < %s
        """, (usuario_id, tope))
    return cur.rowcount == 1


# Las columnas de una fila de seguimiento, en un solo lugar: las piden tres
# funciones de acá y una de la web, y cuatro listas serían cuatro ideas de qué
# es un nombre buscado. `id` es la unidad de todas las operaciones porque una
# cuenta puede buscar más de uno.
_COLUMNAS_SEGUIMIENTO = ("id, alias, apellidos, nombres, rastreo_pedido_at,"
                         " rastreo_hecho_at, nombre_desde, solo_busqueda")


class TopeDeCambios(Exception):
    """La cuenta dejó de buscar un nombre y ya usó los cambios de la ventana.

    Sin datos, como `YaVigilado`: quien la atrapa arma el texto del tope con
    `sesion.tope_de_cambios`, que lee las fechas de la base.
    """


class YaVigilado(Exception):
    """Esa cuenta ya busca ese nombre. Es una excepción propia porque la `UniqueViolation` de psycopg trae en el `DETAIL` el nombre
    buscado, que no puede llegar a un log (R8).
    """


def ya_vigila_el_nombre(conn, usuario_id, apellidos, nombres, excepto=None):
    """Si la cuenta ya busca ese nombre, sin tildes ni mayúsculas (`reglas.normalizar`). Devuelve sí o no, ningún nombre (R8). Es
    más amplio que el unique, que compara exacto y queda como red contra la carrera. `excepto` es la fila que se está editando.
    """
    clave = (reglas.normalizar(apellidos), reglas.normalizar(nombres))
    with conn.cursor() as cur:
        cur.execute("select id, apellidos, nombres from edictos_seguimientos"
                    "  where usuario_id = %s", (usuario_id,))
        for fid, ap, no in cur.fetchall():
            if excepto is not None and fid == excepto:
                continue
            if (reglas.normalizar(ap), reglas.normalizar(no)) == clave:
                return True
    return False


def nombres_vigilados(conn, usuario_id):
    """Los nombres que busca la cuenta, del más viejo al más nuevo, sin el nombre (R8): las listas muestran el alias. Trae lo que
    las pantallas necesitan para elegir botones.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "select id, alias, rastreo_pedido_at, rastreo_hecho_at, solo_busqueda"
            "  from edictos_seguimientos where usuario_id = %s order by id",
            (usuario_id,))
        return cur.fetchall()


def nombre_vigilado(conn, usuario_id, seg_id):
    """Esa fila con su nombre, o None si no es de esa cuenta.

    **El `usuario_id` no es decorativo: el id viene del `callback_data`, que lo
    manda el cliente y no es confiable**. Sin ese filtro, un id
    ajeno devolvería el nombre declarado de otra persona, que es exactamente la
    asociación que R8 protege.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"select {_COLUMNAS_SEGUIMIENTO},"
                    "       exists (select 1 from edictos_avisos a where a.seguimiento_id = edictos_seguimientos.id"
                    "                  and cardinality(a.publicaciones) >= 1) as hay_edicto"
                    "  from edictos_seguimientos"
                    "  where id = %s and usuario_id = %s", (seg_id, usuario_id))
        return cur.fetchone()


def estado_vigilado(conn, usuario_id, seg_id):
    """Lo que la cuenta puede decir de un nombre: desde cuándo se busca, qué se revisó hacia atrás y el enlace a la última
    aparición. Sin nada del resultado: eso lo lee la página `/e/<token>` al abrirla (R8). Una aparición cuyos edictos se
    marcaron todos como erróneos no cuenta."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select s.activado_at, s.rastreo_pedido_at, s.rastreo_hecho_at, s.revisado_at, s.nombre_desde,
                   cardinality(s.dias_por_releer) as sin_leer,
                   u.token, u.hallado_at,
                   (select count(*) from edictos_avisos_huellas h where h.aviso_id = u.aviso_id and h.huella not in
                      (select d.huella from edictos_descartados d where d.seguimiento_id = s.id)) as cuantos
              from edictos_seguimientos s
              left join lateral (
                    select t.token, a.creado_at as hallado_at, a.id as aviso_id
                      from edictos_avisos a join edictos_tokens t on t.aviso_id = a.id
                     where a.seguimiento_id = s.id and a.motivo in ('rastreo', 'nuevo') and cardinality(a.publicaciones) >= 1
                       and (not exists (select 1 from edictos_avisos_huellas h where h.aviso_id = a.id)
                            or exists (select 1 from edictos_avisos_huellas h where h.aviso_id = a.id and h.huella not in
                                       (select d.huella from edictos_descartados d where d.seguimiento_id = s.id)))
                     order by a.creado_at desc, t.creado_at desc limit 1) u on true
             where s.id = %s and s.usuario_id = %s
            """, (seg_id, usuario_id))
        return cur.fetchone()


def cuantos_nombres_vigilados(conn, usuario_id):
    """Cuántos busca, para el tope de `politicas.MAX_NOMBRES_VIGILADOS`.

    Es una cuenta y no `len(nombres_vigilados(...))` porque quien la llama no
    necesita las filas: el tope se mira antes de pedir el nombre, cuando
    todavía no hay nada que mostrar.
    """
    return conn.execute("select count(*) from edictos_seguimientos"
                        " where usuario_id = %s", (usuario_id,)).fetchone()[0]


def seguimiento_edictos(conn, usuario_id):
    """La fila de la persona, o None; `solo_busqueda` dice si es búsqueda suelta o seguimiento (comparten el cupo).
    Es para los caminos que no reciben un id (un aviso sin `seguimiento_id`, botones de chats viejos). Con varios nombres
    devuelve None: elegir uno al azar mostraría una página vacía sin que se note.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"select {_COLUMNAS_SEGUIMIENTO} from edictos_seguimientos"
                    "  where usuario_id = %s", (usuario_id,))
        filas = cur.fetchall()
    return filas[0] if len(filas) == 1 else None


# El cupo de búsquedas hacia atrás lo cuenta la tabla `edictos_busquedas`.


def cambios_nombre_edictos(conn, usuario_id, desde):
    """Cuándo cambió el nombre desde `desde`, del más viejo al más nuevo."""
    return [fila[0] for fila in conn.execute(
        "select cambiado_at from edictos_cambios_nombre"
        " where usuario_id = %s and cambiado_at >= %s order by cambiado_at",
        (usuario_id, desde)).fetchall()]


def busquedas_edictos(conn, usuario_id):
    """Cuándo hizo cada búsqueda hacia atrás, de la más vieja a la más nueva. Sin ventana en la consulta: la elige el tramo según
    la edad de la cuenta, que sale de esta misma lista.
    """
    return [fila[0] for fila in conn.execute(
        "select hecha_at from edictos_busquedas where usuario_id = %s"
        " order by hecha_at", (usuario_id,)).fetchall()]


def registrar_busqueda_edictos(conn, usuario_id):
    """Una fila por búsqueda hacia atrás: el usuario y cuándo, nada más (R8)."""
    conn.execute("insert into edictos_busquedas (usuario_id) values (%s)",
                 (usuario_id,))


def ventana_edictos_cubierta(conn, hoy):
    """Si el archivo cubre la ventana, con la MISMA cuenta que la tanda.

    El bot la necesita para decirle en el momento a quien activa que la búsqueda
    hacia atrás todavía no se puede hacer. La definición es una sola y vive en
    `archivo_edictos`: una segunda acá sería otra idea de qué es «completo»,
    y la persona leería una y el sistema aplicaría la otra.
    """
    ventana = politicas.DIAS_NOMBRE_EDICTOS
    dias = archivo_edictos.dias(conn, archivo_edictos.inicio_ventana(hoy, ventana))
    return archivo_edictos.ventana_cubierta(dias, hoy, ventana)


def activar_edictos(conn, usuario_id, apellidos, nombres, con_rastreo,
                    solo_busqueda=False, alias=None):
    """Activa el seguimiento y devuelve el id de la fila. Con el rastreo ya usado, mira solo desde hoy.
    `solo_busqueda` pide el rastreo sin dejar seguimiento; la fila queda porque la página del resultado necesita el nombre.
    `alias` es lo que el aviso puede decir, porque el nombre no viaja (R1); sin alias se usa `nombre N`.
    """
    assert con_rastreo or not solo_busqueda, "una búsqueda sin rastreo no es nada"
    # `sesion` ya preguntó, pero dos mensajes pueden cruzarse: la restricción manda, y se traduce a `YaVigilado`, sin datos. El
    # savepoint deja la conexión usable después del rechazo.
    try:
        with conn.transaction():
            _cobrar_baja_pendiente(conn, usuario_id)
            return _insertar_seguimiento(conn, usuario_id, apellidos, nombres,
                                         con_rastreo, solo_busqueda, alias)
    except psycopg.errors.UniqueViolation as e:
        if getattr(e.diag, "constraint_name", "") != "edictos_seguimientos_nombre_unico":
            raise
        raise YaVigilado from None  # `from None`: la original no sube


def _cobrar_baja_pendiente(conn, usuario_id):
    """Anotar un nombre después de dejar de buscar otro es un cambio de nombre.

    Si la cuenta tiene una baja de la ventana sin cobrar, se consume y suma un
    cambio; con los cambios de la ventana ya usados, `TopeDeCambios` y no se
    anota nada (el `savepoint` de quien llama deshace la baja consumida). Sin
    una baja pendiente es un nombre más, y lo acota el tope de nombres a la vez.
    """
    dias = politicas.DIAS_VENTANA_CAMBIOS_NOMBRE
    baja = conn.execute(
        "select ctid from edictos_bajas_nombre"
        " where usuario_id = %s and borrado_at >= now() - make_interval(days => %s)"
        " order by borrado_at limit 1 for update",
        (usuario_id, dias)).fetchone()
    if baja is None:
        return
    if politicas.LIMITES_EDICTOS:
        usados = conn.execute(
            "select count(*) from edictos_cambios_nombre"
            " where usuario_id = %s and cambiado_at >= now() - make_interval(days => %s)",
            (usuario_id, dias)).fetchone()[0]
        if usados >= politicas.MAX_CAMBIOS_NOMBRE_EDICTOS:
            raise TopeDeCambios
    conn.execute("delete from edictos_bajas_nombre where ctid = %s::tid", (baja[0],))
    conn.execute("insert into edictos_cambios_nombre (usuario_id) values (%s)",
                 (usuario_id,))


def es_alias_automatico(alias):
    """Si el alias es el que pone `_insertar_seguimiento` cuando la persona no eligió ninguno (`nombre N`): sirve para
    distinguirlo en las listas del bot, y en un correo se lee como un marcador de plantilla sin llenar."""
    return bool(re.fullmatch(r"nombre \d+", alias or ""))


def _insertar_seguimiento(conn, usuario_id, apellidos, nombres, con_rastreo,
                          solo_busqueda, alias):
    fila = conn.execute(
        """
        insert into edictos_seguimientos
               (usuario_id, apellidos, nombres, rastreo_pedido_at, nombre_desde,
                solo_busqueda, alias)
        values (%s, %s, %s,
                case when %s then now() end,
                case when %s then null else (now() at time zone %s)::date end,
                %s,
                -- EL AUTOMÁTICO ES EL PRIMER `nombre N` LIBRE y no «cuántos hay
                -- más uno»: con una fila borrada en el medio, contar da un
                -- número que ya existe y el unique revienta con un 500. Entre
                -- 1 y (cuántos hay + 1) siempre hay uno libre.
                coalesce(%s, (
                  select 'nombre ' || n
                    from generate_series(1, (select count(*) + 1
                                               from edictos_seguimientos
                                              where usuario_id = %s)) n
                   where not exists (select 1 from edictos_seguimientos x
                                      where x.usuario_id = %s
                                        and x.alias = 'nombre ' || n)
                   order by n limit 1)))
        returning id
        """,
        (usuario_id, apellidos, nombres, con_rastreo, con_rastreo, str(politicas.TZ),
         solo_busqueda, alias, usuario_id, usuario_id)).fetchone()
    if con_rastreo:
        # El cupo se cuenta en `edictos_busquedas` (`politicas.TRAMOS_BUSQUEDAS_EDICTOS`):
        # una fila por búsqueda, con su fecha y sin el nombre.
        registrar_busqueda_edictos(conn, usuario_id)
    return fila[0]


def seguir_ademas_de_buscar(conn, seg_id):
    """La búsqueda pedida pasa a ser también seguimiento, con el mismo nombre, sin gastar otro rastreo. Va por fila porque con dos
    nombres uno puede ser búsqueda suelta y el otro seguimiento.
    """
    conn.execute("update edictos_seguimientos set solo_busqueda = false"
                 " where id = %s and solo_busqueda", (seg_id,))


def nueva_busqueda_edictos(conn, seg_id, apellidos, nombres):
    """Otra búsqueda hacia atrás, con otro nombre, sobre esa fila, limitada por `politicas.TRAMOS_BUSQUEDAS_EDICTOS`. Actualiza
    porque el nombre nuevo reemplaza al anterior (y a su seguimiento); no cuenta como cambio de nombre. Los avisos del nombre
    anterior se borran con sus enlaces, porque la página busca el nombre declarado.
    """
    # Los avisos que se van son los de esa fila, y no los de la cuenta:
    # el nombre nuevo reemplaza a ESE, así que los enlaces que mueren son los
    # suyos. Los de otro nombre buscado siguen abriendo, que es lo que su
    # propio texto promete.
    conn.execute("delete from edictos_avisos where seguimiento_id = %s", (seg_id,))
    usuario_id = conn.execute(
        """
        update edictos_seguimientos
           set apellidos = %s, nombres = %s, segundo_nombre = null, segundo_apellido = null, rastreo_pedido_at = now(),
               rastreo_hecho_at = null, nombre_desde = null,
               ultima_publicacion_leida = null, dias_por_releer = '{}', revisado_at = null
         where id = %s
        returning usuario_id
        """, (apellidos, nombres, seg_id)).fetchone()[0]
    registrar_busqueda_edictos(conn, usuario_id)


def cambiar_nombre_edictos(conn, seg_id, apellidos, nombres, solo_nuevas):
    """Cambia el nombre de esa fila y cuenta el cambio, sin guardar el anterior.

    `solo_nuevas` es True si la búsqueda hacia atrás ya se hizo: con el nombre
    nuevo se mira desde hoy. Si todavía no corrió, la búsqueda pendiente se hace
    con el nombre nuevo: un error de tipeo no gasta una búsqueda del cupo (R8).
    """
    usuario_id = conn.execute(
        """
        update edictos_seguimientos
           set apellidos = %s, nombres = %s, segundo_nombre = null, segundo_apellido = null, revisado_at = null,
               nombre_desde = case when %s then (now() at time zone %s)::date
                                   else nombre_desde end
         where id = %s
        returning usuario_id
        """,
        (apellidos, nombres, solo_nuevas, str(politicas.TZ), seg_id)).fetchone()[0]
    # El cambio se cuenta por cuenta y no por fila (R8, medida 3): el tope
    # existe para que nadie rote nombres, y rotar dos filas es rotar igual.
    conn.execute("insert into edictos_cambios_nombre (usuario_id) values (%s)",
                 (usuario_id,))


def cambiar_alias_vigilado(conn, usuario_id, seg_id, alias):
    """Cambia solo el alias. No cuenta como cambio de nombre ni toca `nombre_desde`, porque lo que se busca no cambia (el tope de
    R8 es para nombres). Filtra por `usuario_id` además del id, que viene de un botón.
    """
    conn.execute(
        """
        update edictos_seguimientos set alias = %s
         where id = %s and usuario_id = %s
        """,
        (alias, seg_id, usuario_id))


def apagar_edictos(conn, usuario_id, seg_id):
    """Borra ESE nombre y sus avisos, con sus enlaces por la cascada.

    Los avisos se van porque la página busca el nombre dentro de la publicación:
    sin el nombre no queda nada que mostrar, y un enlace que abre una página
    vacía es peor que uno que no abre.
    """
    # Los avisos se van por la cascada de `seguimiento_id`. Los avisos por nombre sin fila se borran solo si ya no busca ningún
    # otro nombre, para no dejar un enlace a una página vacía (R8). La baja queda anotada sin el nombre: anotar otro dentro de
    # la ventana cuenta como cambio.
    conn.execute(
        "with borrada as (delete from edictos_seguimientos where id = %s and usuario_id = %s"
        " returning usuario_id)"
        " insert into edictos_bajas_nombre (usuario_id) select usuario_id from borrada",
        (seg_id, usuario_id))
    conn.execute(
        """
        delete from edictos_avisos a
         where a.suscripcion_id is null and a.seguimiento_id is null
           and a.usuario_id = %s
           and not exists (select 1 from edictos_seguimientos s
                            where s.usuario_id = a.usuario_id)
        """, (usuario_id,))


# El edicto como un día más en la historia del expediente, armado con lo ya guardado (R2, R8): publicaciones, fechas y huellas.
# Agrupa por huella porque un edicto se publica diez días hábiles. No devuelve IUE ni nombres.
EDICTOS_DEL_EXPEDIENTE = """
select a.id, a.publicaciones, a.fechas, a.huellas,
       (select t.token from edictos_tokens t
         where t.aviso_id = a.id and t.vence_at > now()
         order by t.creado_at desc limit 1) as token,
       (a.creado_at at time zone %s)::date as hallado
  from edictos_avisos a
 where a.suscripcion_id = %s
   and a.motivo in ('rastreo', 'nuevo')
   and cardinality(a.publicaciones) >= 1
 order by a.creado_at
"""


def sin_edictos_tras_buscar(conn, suscripcion_id):
    """Si la ficha puede decir «No encontramos edictos publicados de este expediente»: edictos prendidos, búsqueda hacia atrás
    hecha (el aviso `rastreo`) y ningún aviso con publicaciones, aunque no tenga huellas.
    """
    fila = conn.execute(
        """
        select s.edictos_avisar
               and exists (select 1 from edictos_avisos a
                            where a.suscripcion_id = s.id and a.motivo = 'rastreo')
               and not exists (select 1 from edictos_avisos a
                                where a.suscripcion_id = s.id
                                  and cardinality(a.publicaciones) >= 1)
          from suscripciones s
         where s.id = %s
        """, (suscripcion_id,)).fetchone()
    if not fila:
        return False
    return bool(fila[0] if not isinstance(fila, dict) else next(iter(fila.values())))


def edictos_del_expediente(conn, suscripcion_id):
    """Los edictos del expediente, uno por huella: [{fecha, publicaciones, hasta, token, huella, aviso, hallado}], del más nuevo al
    más viejo.
    `fecha` es el primer día publicado; `hallado` es el día en que lo encontramos (el aviso más viejo con esa huella), y
    enciende la banda «Hoy encontramos». Los avisos sin huellas no entran porque no se pueden agrupar.
    """
    por_huella = {}
    for fila in conn.execute(EDICTOS_DEL_EXPEDIENTE,
                             (str(politicas.TZ), suscripcion_id)).fetchall():
        huellas = fila["huellas"] if isinstance(fila, dict) else fila[3]
        if not huellas:
            continue
        fechas = fila["fechas"] if isinstance(fila, dict) else fila[2]
        token = fila["token"] if isinstance(fila, dict) else fila[4]
        aviso = fila["id"] if isinstance(fila, dict) else fila[0]
        hallado = fila["hallado"] if isinstance(fila, dict) else fila[5]
        for huella, fecha in zip(huellas, fechas):
            d = por_huella.setdefault(huella, {"fechas": [], "token": token,
                                               "aviso": aviso, "hallado": hallado})
            d["fechas"].append(fecha)
            # El aviso más viejo, que es cuando lo encontramos: se toma el
            # mínimo, así que esto no depende del orden de la consulta.
            if hallado is not None and (d["hallado"] is None or hallado < d["hallado"]):
                d["hallado"] = hallado
            # Un token que sirva, el primero que aparece: un edicto puede estar en
            # dos avisos (uno del rastreo y otro de una publicación posterior), y
            # la persona puede abrir cualquiera de los vigentes.
            if token and not d["token"]:
                d["token"] = token
            # Y el aviso más nuevo que lo tenga, que es el que la página
            # vuelve a encolar cuando el enlace venció. Esto SÍ se apoya en el
            # `order by a.creado_at` de la consulta: el último que pasa es el
            # más nuevo, y su reenvío es el que trae el edicto completo.
            d["aviso"] = aviso
    salida = []
    for huella, d in por_huella.items():
        fechas = sorted(f for f in d["fechas"] if f is not None)
        if not fechas:
            continue
        salida.append({"fecha": fechas[0], "hasta": fechas[-1],
                       "publicaciones": len(fechas), "token": d["token"],
                       # El aviso, para pedir un enlace nuevo. La página
                       # no confía en lo que le manden: verifica que este id
                       # esté en esta lista, que ya salió de la suscripción del
                       # token (R8, extensión).
                       "aviso": d["aviso"], "hallado": d["hallado"],
                       # El ancla del bloque en la página: dos
                       # edictos del mismo aviso comparten token, así que
                       # sin esto las dos líneas llevan al mismo lugar.
                       "huella": huella})
    return sorted(salida, key=lambda e: e["fecha"], reverse=True)

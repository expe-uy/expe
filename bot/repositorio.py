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
            # algo nuevo —y entonces el sello es el de esa pregunta— o limpia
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
    """Lo que el alta vio de un expediente que otra persona ya seguía va
    por el camino del worker: lo nuevo no es histórico y se le avisa a quien ya
    lo seguía. Quien se da de alta todavía no tiene suscripción, así que no
    entra en el aviso de lo que acaba de ver.

    En su propio savepoint. Si falla, el alta se hace igual sin guardar lo
    nuevo, y queda para el worker (que lo avisa también a quien se da de alta:
    es el modo degradado). Se cuenta y se loguea: no es silencioso.

    Devuelve True si lo guardó, False si falló."""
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
    """Crea el expediente si no existe, y la suscripción con el alias elegido o, sin él, el automático.

    `alias` ya validado (`sesion.alias_de_expediente`): el alta por correo lo pide en el mismo formulario del «sí».

    El tope de 3 lo impone un trigger, no esta función.

    Guarda lo que el alta acaba de consultar, la sede y `ultimo_mov_at`: si no,
    `MIS EXPEDIENTES`, que lee de la base, mostraría una fecha más vieja que la
    que el bot acaba de decir en la pantalla anterior.

    `greatest` ignora NULL, así que una consulta que no trae fecha no pisa la
    que ya había. Es el mismo criterio que usa el worker.

    CON `movimientos` (aunque sea una lista vacía) el alta consultó, y lo
    sella solo si es la primera carga (expediente nuevo, sin historial, o que
    nadie sigue): la consulta (`ultimo_chequeo_at`) y el historial cargado
    (`historial_cargado_at`). Así la primera corrida del worker no marca como
    histórico lo que el Poder Judicial publique después del alta, que se
    perdería. Con `None` no se sabe qué se consultó, y no se sella
    nada: la primera corrida del worker carga el historial.

    Un expediente que otra persona ya seguía. Lo que el alta ve de nuevo
    no es historial: es una novedad que el worker todavía no avisó. (1) Se
    guarda por el camino del worker (`chequeo.incorporar`), no como histórico.
    (2) Se le avisa a quien ya lo seguía. (3) No se sella `ultimo_chequeo_at`,
    porque esta consulta no es la corrida del worker. (4) Quien se da de alta
    no entra en ese aviso: los movimientos y el encolado van ANTES de su
    suscripción, que va al final. Si ese camino falla, el alta se hace igual y
    queda contado (`ALTA_NOVEDADES_FALLIDAS`): lo avisa el worker.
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

            # Una baja no es definitiva. `baja` deja la fila con `activa = false`,
            # así que un insert pelado choca con el unique y la persona no puede
            # volver a seguir su propio expediente NUNCA. El `do update` la
            # revive.
            # El `where not suscripciones.activa` es lo que distingue los dos
            # casos: si ya la está siguiendo de verdad, no devuelve fila y quien
            # llama lo sabe sin adivinar.
            # Se conservan el alias y el nivel: es el mismo expediente y la
            # persona ya lo bautizó. El opt-in se renueva, porque volver a darlo
            # de alta es un consentimiento nuevo y la fecha tiene que decirlo.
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
    """Los decretos del expediente, del más nuevo al más viejo.

    `limite=None` son TODOS, porque la página de resoluciones dice «todas las
    que registramos» y es adonde manda el aviso del tope del bot. Quien quiere
    menos lo pide: el bot, con `politicas.DECRETOS_EN_EL_BOT`.

    Sale de `movimientos.decreto`, que guarda el NÚMERO y nunca el texto (R2).
    El texto se trae en vivo recién cuando alguien abre uno.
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
    """Get-or-create de un token de vista SIN envío atado.

    Lo usan los comandos que se piden a mano. Reusar en vez de crear uno por
    comando no es ahorro: cada token es una credencial viva, y `DECRETOS`
    tres veces en un día no tienen por qué dejar tres.

    El de `baja` hace lo mismo por el mismo motivo.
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
    """Get-or-create del token de CUENTA: la credencial de la página que lista los expedientes de esa cuenta.

    Se reusa el vigente, por el mismo motivo que el de vista: cada token es una credencial viva, y pedirlo dos veces
    no tiene por qué dejar dos. No es «uno solo»: con `minimo_dias` un token con menos de
    ese margen se deja vivir y se emite otro, así que puede haber dos vigentes hasta `minimo_dias` días; y el
    select+insert no tiene candado, así que dos senders a la vez pueden crear dos. Ninguno cruza cuentas y todos
    vencen: se acepta. A diferencia del de vista **vence siempre** (`vence_at` no es nulo): abre la
    lista de todos los expedientes, que pesa más que el de uno solo.

    `minimo_dias`: solo se reusa uno al que le queden MÁS de esos días; si no, se emite uno nuevo.

    La llama el sender para el pie «Tus expedientes» de cada correo (`sender/repositorio.token_de_cuenta`)."""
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


def anular_enlaces_de_cuenta(conn, usuario_id):
    """«Generar un enlace nuevo»: los enlaces de «Tus expedientes» de esta cuenta dejan de servir ya."""
    conn.execute("update tokens_cuenta set vence_at = now() where usuario_id = %s and vence_at > now()", (usuario_id,))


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
    """Borra el usuario, y con él todo lo suyo por `on delete cascade`.

    Lo que cuelga, según la base y no según el esquema escrito:
    suscripciones, destinos, conversación, tokens
    (por suscripción), envíos (por suscripción Y por destino) y las de edictos
    —seguimientos, cambios de nombre, búsquedas hechas (`edictos_busquedas`),
    avisos y sus tokens.

    Las dos cuentas sin nombre —los cambios y las búsquedas hechas— se borran a
    propósito: sobreviven a apagar el seguimiento y a cambiar el nombre, pero no
    a esto, porque acá la persona pidió que no quede nada (R8).

    NO CUELGAN, y es correcto: `edictos_dias` y `edictos_llenados`, que son del
    archivo de publicaciones y no de ninguna persona; los expedientes y sus
    movimientos, que son compartidos entre usuarios y no son de nadie.

    Este docstring enumera, así que envejece solo: lo que lo sostiene es el test
    contra Postgres real, no la lista. Si una tabla no tiene cascade, borrar el
    usuario falla con ForeignKeyViolation y la persona sigue viendo sus
    expedientes después de pedir que se borrara todo.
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


def pedir_consulta(conn, suscripcion_id, materia=None, departamento=None):
    """Anota interés en consultar con un abogado. Devuelve True si es nueva.

    Idempotente por el unique de la tabla: pedirla dos veces no crea dos
    filas y la respuesta es la misma.

    `materia` y `departamento` van vacíos: el WS de SGJWeb no los devuelve. Se
    podrían inferir del texto de la sede, pero inferir un dato para una métrica
    es peor que no tenerlo.
    """
    cur = conn.execute(
        """
        insert into derivaciones (suscripcion_id, materia, departamento)
        values (%s, %s, %s)
        on conflict (suscripcion_id) do nothing
        returning id
        """,
        (suscripcion_id, materia, departamento),
    )
    return cur.fetchone() is not None


def alias_de(conn, suscripcion_id):
    """Para los botones: el `callback_data` trae el id, no el alias."""
    fila = conn.execute("select alias from suscripciones where id = %s",
                        (suscripcion_id,)).fetchone()
    return fila[0] if fila else "ese expediente"


def expediente_para_refrescar(conn, expediente_id, desde):
    """La fila del expediente si conviene volver a consultarlo, o None.

    `desde` es el momento antes del cual una consulta ya se considera vieja.
    Con `ultimo_chequeo_at` más nuevo que eso se devuelve None y la lectura
    contesta con lo guardado: el piso contra el botón apretado veinte veces
    vive acá y no en cada adaptador.

    Devuelve las mismas columnas que `expedientes_a_chequear`, porque lo que
    sigue es `worker.chequeo.procesar`, que es UNA sola idea de qué es un
    chequeo.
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
    """Los rastreos pedidos hace más de `politicas.HORAS_RASTREO_TRABADO` y
    todavía sin resolver, del más viejo al más nuevo.

    Mientras está pendiente, la persona no recibe nada, y el texto que leyó al
    activar le dijo que le íbamos a escribir. Por eso alerta, y no es solo una
    línea del resumen.

    Es un estado y no una suma de eventos: se corrige solo cuando el
    rastreo se resuelve y no puede contar dos veces.

    Lo que no dice es por qué, y son tres cosas distintas que se ven en la misma
    sección del resumen: que la tanda no corrió, que el archivo no cubre la
    ventana, o que el tope del día lo dejó afuera.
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
    """El último aviso con coincidencias de esta persona, o None.

    Es para ofrecerle volver a verlo, no para mostrar nada: de acá salen el id
    del aviso y cuántas veces ya se mandó, y nada sobre el resultado. La página
    sigue siendo la única que lee la publicación.

    Solo los que ya se mandaron: uno que todavía está en la cola va a llegar
    solo, y ofrecer reenviarlo sería ofrecer adelantar algo que ya está en
    camino. `publicaciones <> '{}'` deja afuera el fin de búsqueda sin
    coincidencias, que no tiene página ni enlace.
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
    """Vuelve a encolar el último resultado para que salga con un enlace nuevo.

    La misma operación que desde la web (`web/repositorio.reenviar_aviso_edictos`)
    y con el mismo criterio: el sender lo despacha y crea el token. Acá se elige
    el aviso —el último con coincidencias— porque el botón no lleva número.

    Devuelve True si quedó encolado. El `where` verifica el tope en la misma
    sentencia: dos toques seguidos no pueden pasar los dos.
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
    """Esa cuenta ya busca ese nombre.

    Es una excepción de dominio y no la de psycopg, y ahí está el punto: la
    `UniqueViolation` trae en su mensaje el `DETAIL` **con los valores de la
    clave**, o sea el nombre buscado, y eso no puede viajar hacia arriba para
    que alguien lo loguee (R8: los logs son almacenamiento). Esto no lleva
    ningún dato: el que la atrapa ya sabe de qué nombre estaba hablando.
    """


def ya_vigila_el_nombre(conn, usuario_id, apellidos, nombres, excepto=None):
    """Si esa cuenta ya busca ese nombre, sin tildes ni mayúsculas.

    **Devuelve sí o no y ningún nombre** (R8), y la comparación usa
    `reglas.normalizar`, que es la única definición de «¿es el mismo texto?» que
    tiene el proyecto: escribirla otra vez en SQL serían dos respuestas
    para la misma pregunta.

    Por qué normalizado y no exacto como el unique: el unique compara las
    cadenas tal cual, así que el mismo nombre con otra tilde o en minúscula
    entra como distinto. Esto es más ancho a propósito —le contesta a la persona
    antes de pedirle un alias para algo que ya tiene—, y el unique queda como
    red contra la carrera.

    `excepto` es la fila que se está editando: corregir un nombre no choca
    consigo mismo.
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
    """Los nombres que busca esa cuenta, del más viejo al más nuevo.

    **No devuelve el nombre, y eso es R8**: lo que la lista muestra es el alias,
    que es lo que la persona puso. El nombre sale solo en la ficha de uno
    —`nombre_vigilado`—, que es una pantalla que ella abrió a propósito.

    Lo que sí trae es lo que las pantallas necesitan para decidir qué botones
    van: si la búsqueda hacia atrás se pidió, si ya corrió, y si es una búsqueda
    sin seguimiento.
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
        cur.execute(f"select {_COLUMNAS_SEGUIMIENTO} from edictos_seguimientos"
                    "  where id = %s and usuario_id = %s", (seg_id, usuario_id))
        return cur.fetchone()


def estado_vigilado(conn, usuario_id, seg_id):
    """Lo que la cuenta puede decir de un nombre: desde cuándo se busca, qué se revisó hacia atrás y el enlace a la última
    aparición. Sin nada del resultado: eso lo lee la página `/e/<token>` al abrirla (R8). Una aparición cuyos edictos se
    marcaron todos como erróneos no cuenta."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select s.activado_at, s.rastreo_hecho_at, s.revisado_at, s.nombre_desde,
                   cardinality(s.dias_por_releer) as sin_leer,
                   u.token, u.hallado_at
              from edictos_seguimientos s
              left join lateral (
                    select t.token, a.creado_at as hallado_at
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
    """La fila de la persona, o None. `solo_busqueda` dice cuál de las dos es.

    Una sola fila para las dos cosas: la búsqueda hacia
    atrás y el seguimiento se reparten el cupo de búsquedas de la cuenta (R8,
    medida 1). Quien pidió una búsqueda y después quiere el seguimiento
    convierte la que tiene, y por eso no gasta otra.

    **Tiene su guarda aunque se permitan varios nombres**.
    Lo usan los caminos que **no reciben un id**: la página del
    resultado de un aviso sin `seguimiento_id`, y los botones de un chat
    anterior. Ahí no hay forma de saber de cuál hablan, y
    **elegir uno al azar no se vería**: la página buscaría el nombre
    equivocado y saldría vacía, que se lee igual que «no hay ningún edicto
    tuyo».

    Con un solo nombre devuelve ese, que es el caso habitual. Con varios
    **devuelve None en vez de reventar**: dos filas son un estado legítimo, y un
    500 sería nuestro bug y no una guarda. `None` lleva a cada camino a su texto
    de «no queda nada que mostrar», que es el que ya existe.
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
    """Cuándo hizo cada búsqueda hacia atrás, de la más vieja a la más nueva.

    Sin ventana en la consulta, a propósito: la ventana la elige el tramo, y el
    tramo sale de la edad de la cuenta, que es `min(hecha_at)` de esta misma
    lista. Filtrar acá obligaría a saber la ventana antes de saber la edad, o a
    consultar dos veces (una sola cuenta, en un solo lugar).

    Son unas pocas filas por persona —el techo del primer tramo son seis— así que
    traerlas todas no cuesta nada.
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
    """Activa el seguimiento y devuelve el id de la fila. Con el rastreo ya
    usado, mira solo desde hoy.

    `solo_busqueda` es el comando de buscar: pide el rastreo y **no deja
    seguimiento**, o sea que la tanda lo resuelve y después no mira hacia
    adelante. La fila queda, porque la página del resultado necesita el nombre
    para volver a encontrar la entrada. Sin rastreo no hay búsqueda que pedir,
    y por eso las dos van juntas.

    **El alias es lo que el aviso puede decir**: con dos
    nombres buscados, un aviso que no dice cuál es no se puede usar, y el
    nombre no viaja (R1).

    **Es opcional en la firma y no en el producto**, y conviene decir qué lo
    sostiene: el bot siempre lo manda —lo pide en el alta— y sin él se usa el
    contador de la fila, `nombre N`, que es la forma de los alias automáticos
    y no revela nada. Así un camino que no lo pide no se queda sin alias, que
    con `not null` sería un 500.

    **Devuelve el id**: la unidad de todas las
    operaciones es la fila y no la cuenta.
    """
    assert con_rastreo or not solo_busqueda, "una búsqueda sin rastreo no es nada"
    # La red contra la carrera, y en su propio savepoint.
    # `sesion` pregunta antes si el nombre ya está, pero entre esa pregunta y
    # este `insert` hay tiempo: dos mensajes de la misma cuenta pueden cruzarse.
    # La restricción es la verdad, así que acá no se comprueba de nuevo: se
    # atrapa y se traduce a `YaVigilado`, que no lleva ningún dato.
    # `conn.transaction` abre un savepoint cuando ya hay transacción, y es lo
    # que deja la conexión usable después del rechazo: sin eso, el update sigue
    # con la transacción abortada y lo próximo que toque la base revienta con
    # otro error, que es el que se vería.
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
    """La búsqueda pedida pasa a ser también seguimiento, con el mismo nombre.

    Por fila y no por cuenta: con dos nombres buscados, uno
    puede ser una búsqueda suelta y el otro un seguimiento, y por `usuario_id`
    esto prendería el que no es.

    No gasta otro rastreo, y ese es el punto: es el mismo pedido, que ahora
    además deja el seguimiento prendido. Sin esto habría que pedir el nombre de
    nuevo y el rastreo ya estaría usado, así que la persona perdería su búsqueda
    por querer además los avisos.
    """
    conn.execute("update edictos_seguimientos set solo_busqueda = false"
                 " where id = %s and solo_busqueda", (seg_id,))


def nueva_busqueda_edictos(conn, seg_id, apellidos, nombres):
    """Otra búsqueda hacia atrás, con otro nombre, sobre esa fila.

    La acota el cupo de búsquedas (`politicas.TRAMOS_BUSQUEDAS_EDICTOS`), el mismo
    para la primera búsqueda y para esta.

    Actualiza y no inserta porque el nombre nuevo reemplaza al anterior: la
    persona dijo que el primero no era, y una fila más serían dos nombres. Con
    él se reemplaza el seguimiento si estaba prendido. La búsqueda vuelve a pendiente y mira la ventana entera, y la tanda
    la resuelve como cualquier otra. No cuenta como cambio de nombre: lo que la
    cuenta es el cupo. Los avisos del nombre anterior se van con sus enlaces, como
    al borrar el nombre: la página busca el nombre declarado, y ya no es ese.
    """
    # Los avisos que se van son los de esa fila, y no los de la cuenta:
    # el nombre nuevo reemplaza a ESE, así que los enlaces que mueren son los
    # suyos. Los de otro nombre buscado siguen abriendo, que es lo que su
    # propio texto promete.
    conn.execute("delete from edictos_avisos where seguimiento_id = %s", (seg_id,))
    usuario_id = conn.execute(
        """
        update edictos_seguimientos
           set apellidos = %s, nombres = %s, rastreo_pedido_at = now(),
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
           set apellidos = %s, nombres = %s, revisado_at = null,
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
    """Cambia el alias de ese nombre buscado. Nada más.

    **No cuenta un cambio de nombre, y es la distinción entera**. `cambiar_nombre_edictos` escribe en `edictos_cambios_nombre`
    porque el tope de R8 existe para que nadie rote NOMBRES BUSCADOS; el alias
    es cómo lo llama la persona y **no cambia qué se busca**, así que contarlo
    le gastaría un cambio por renombrar algo que no afecta a nadie.

    **Y no toca `nombre_desde`**, por lo mismo: la ventana de la búsqueda
    depende de qué nombre se busca, y acá el nombre no se movió.

    **Filtra por `usuario_id` además del id**, como todas las de esta familia: el
    id viene de un botón y un botón viene del cliente.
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
    # Los avisos se van por la cascada de `edictos_avisos.seguimiento_id`, así que borrar la fila
    # alcanza; un `delete` por `usuario_id` se llevaría los enlaces del otro nombre buscado.
    # Los avisos por nombre sin fila se van igual, y por eso son dos sentencias:
    # un aviso por nombre puede tener los dos campos en nulo —sin saber de qué
    # nombre es— y, apagado el último, lo que queda es un
    # enlace que abre una página sin nada que mostrar (R8). Si todavía busca
    # otro nombre no se toca ninguno: con dos, un aviso sin dueño podría ser de
    # cualquiera de los dos.
    # La baja queda pendiente, sin el nombre: si la cuenta anota otro dentro de
    # la ventana, cuenta como un cambio (`_cobrar_baja_pendiente`). Una sola
    # sentencia: solo se anota si de verdad se borró una fila de esta cuenta.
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


# El edicto como un día más en la historia del expediente.
# Se arma con lo que ya se guarda y no agrega una sola columna: las
# publicaciones del aviso, sus fechas y sus huellas (R2/R8). **La huella es lo
# que agrupa**, igual que en la página de edictos: un edicto se publica diez
# días hábiles (artículo 89), así que contar publicaciones diría diez edictos
# de uno solo.
# No devuelve ninguna IUE ni ningún nombre: lo que sale es cuándo salió cada
# edicto, en cuántas publicaciones, y el token con el que la persona ya puede
# abrirlo. La huella no se puede invertir sin tener el archivo y la línea.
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
    """Si la ficha puede decir «No encontramos edictos publicados de este expediente».

    Las tres cosas a la vez: la suscripción tiene los edictos prendidos, la búsqueda hacia atrás se hizo (el aviso
    `rastreo` es la marca, como en `tanda_edictos._rastreo_iue_hecho`; el sin coincidencias queda cerrado sin
    mandarse, y sigue siendo la marca), y **ningún aviso trae publicaciones**. Lo último no se toma de
    `edictos_del_expediente`: ese deja afuera los avisos sin huellas, y con uno de esos la línea diría que no hay
    un edicto que sí encontramos. Sin la búsqueda hecha no afirma nada.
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
    """Los edictos de ese expediente, uno por huella, con sus fechas.

    DEVUELVE [{fecha, publicaciones, hasta, token, huella, aviso, hallado}], del más
    nuevo al más viejo, fechado el primer día: es cuando el edicto salió, y las otras
    apariciones son el mismo edicto repitiéndose.

    **`hallado` es el día en que lo encontramos, y no es `fecha`**: el `creado_at` del aviso MÁS VIEJO
    que trae esa huella, en la zona de Montevideo. Un edicto publicado hace tres
    semanas y hallado hoy por la búsqueda hacia atrás tiene `fecha` de hace tres
    semanas y `hallado` de hoy; una aparición nueva de un edicto que ya habíamos
    avisado se suma a su aviso y NO cambia `hallado`. Es lo que enciende la banda
    «Hoy encontramos», que tiene que medir eso.

    Un aviso sin huellas **no se puede
    agrupar**: sin ellas, diez apariciones de un edicto y diez edictos
    distintos se escriben igual. Ese aviso no entra, que es el lado seguro
    —decir «un edicto» sobre lo que no podemos contar sería afirmar de más
    (y es el mismo criterio que para el número del aviso)—.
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

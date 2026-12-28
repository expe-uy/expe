"""Los avisos de edictos (R8), con despacho propio (`edictos_avisos`, `edictos_tokens`) para que un error acá no frene los de
expedientes. Corre después de ese despacho, en su propio `try`.
El mensaje no dice de qué se trata (R1): un botón lleva a la página detrás del token. El fin de un rastreo sin coincidencias
sale sin enlace y dice qué fechas se leyeron.
"""

import errores
import fechas
import logging
import secrets
from datetime import datetime, timedelta

import juzgados
import marcado
import metricas
import politicas
import textos
from bot.repositorio import es_alias_automatico
from sender import repositorio as _repo_envio
from sender import transporte as transporte_mod
from psycopg.rows import dict_row

log = logging.getLogger("sender.edictos")

RASTREO, NUEVO, DEMORA, TOPE = "rastreo", "nuevo", "demora", "tope"
# El motivo con que se cierra, sin mandarse, el fin sin coincidencias de un expediente seguido.
NO_SE_MANDA_SIN_COINCIDENCIAS_IUE = "no se manda: sin edictos del expediente, despues del alta"


def _ventana():
    return textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)


def _ventana_archivo():
    """La del camino por IUE: la del archivo (`MESES_ARCHIVO_EDICTOS`). Sale de la
    constante, así que si el número cambia el texto cambia."""
    return textos.de_la_ventana(politicas.MESES_ARCHIVO_EDICTOS)


def _terminada(titulo, cuerpo, aviso, expediente=""):
    """El título en negrita (que es LA RESPUESTA, distinta con y sin
    coincidencias), el cuerpo, el renglón del expediente si es por IUE, y los
    días sin leer SOLO si los hubo."""
    partes = [marcado.negrita(titulo), cuerpo] + ([expediente] if expediente else [])
    if aviso["dias_sin_leer"]:
        partes.append(textos.EDICTOS_AVISO_DIAS_SIN_LEER.strip())
    return marcado.unir("\n\n", partes)


def _con_alias(texto, alias, solo_busqueda=False):
    """El texto de un aviso por nombre, con la línea del alias si hay uno.

    Sin alias va el texto sin esa línea, no un par de comillas vacías: la columna
    es `not null`, pero un aviso puede llegar con el `seguimiento_id` nulo, y ahí
    el mensaje dice menos en vez de decir algo raro.
    """
    if solo_busqueda:
        # Una búsqueda de una sola vez NO es un nombre que buscamos, y su alias
        # lo puso el sistema, no la persona: el texto no le afirma una búsqueda
        # que no pidió. La invitación a buscar va en el botón (`con_boton_de_vigilar`).
        # Sin línea propia: la invitación ya está en el botón.
        return texto
    if not alias:
        return texto
    return marcado.unir("\n\n", [texto, textos.EDICTOS_NOMBRE_ALIAS.format(alias=alias)])


def con_boton_de_vigilar(botones, solo_busqueda):
    """Los botones del resultado de una búsqueda de una sola vez, con «Avisarme si aparece» abajo: es el mismo botón
    de `/edictos` y manda `BUSCAR`, que ofrece buscar el nombre ya buscado con su propia confirmación. Sin la marca de
    una pregunta: no contesta ninguna, y tocarlo días después hace lo mismo que escribir /buscar."""
    if not solo_busqueda:
        return botones
    return list(botones or []) + [[{"text": textos.BOTON_EDICTOS_CUAL_SEGUIR, "callback_data": "BUSCAR"}]]


def _con_expediente(texto, expediente):
    """El renglón del número y el juzgado debajo del texto: solo en el camino por IUE, nunca en la
    primera línea. Vacío, el texto como estaba."""
    return marcado.unir("\n\n", [texto, expediente]) if expediente else texto


def armar_fin_sin_coincidencias(aviso, alias=None, solo_busqueda=False, expediente=""):
    """(texto, botones) del fin de una búsqueda sin coincidencias. El camino por IUE se decide antes que el motivo, porque los
    textos del nombre serían falsos.
    """
    if aviso.get("suscripcion_id") is not None:
        # Sin alias va el cuerpo genérico, por lo mismo que en `armar_aviso`: la
        # columna es `not null` y la cascada se lleva el aviso con la
        # suscripción, así que no debería pasar.
        if alias:
            cuerpo = textos.EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS_IUE.format(
                ventana=_ventana_archivo(), alias=alias)
            return (_terminada(textos.EDICTOS_FIN_SIN_COINCIDENCIAS_IUE, cuerpo,
                               aviso, expediente), None)
        return (_con_expediente(marcado.negrita(textos.EDICTOS_FIN_SIN_COINCIDENCIAS_IUE), expediente), None)
    # Cómo probar con otro nombre y, si es una búsqueda, que seguimos mirando.
    cuerpo = _con_alias("\n\n".join(
        [textos.EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS,
         textos.EDICTOS_PROBAR_OTRO_NOMBRE]
        + ([] if solo_busqueda else [textos.EDICTOS_SIGUE_MIRANDO])), alias, solo_busqueda)
    titulo = textos.EDICTOS_FIN_SIN_COINCIDENCIAS.format(
        ventana=textos.en_la_ventana(politicas.MESES_NOMBRE_EDICTOS))
    return _terminada(titulo, cuerpo, aviso), None


def cuantos_edictos(aviso):
    """Cuántos edictos distintos (por huella, no por publicación) trae el aviso, o None si no tiene huellas y no se puede afirmar
    un número.
    """
    huellas = aviso.get("huellas")
    if not huellas:
        return None
    return len({h for h in huellas if h})


def _primera_iue(aviso):
    """La primera línea del aviso por IUE: la respuesta, con el número cuando se
    puede contar."""
    cuantos = cuantos_edictos(aviso)
    if cuantos is None or cuantos <= 1:
        return textos.EDICTOS_FIN_ENCONTRADO_IUE
    return textos.EDICTOS_FIN_ENCONTRADOS_IUE.format(n=cuantos)


def armar_aviso(aviso, enlace, alias=None, solo_busqueda=False, expediente=""):
    """(texto, botones) del aviso con coincidencias; lanza con un motivo desconocido. El camino por IUE se decide antes, porque sus
    textos no pueden decir «el nombre que buscabas».
    """
    if aviso.get("suscripcion_id") is not None:
        # El reenvío pedido va antes: es el mismo edicto con un enlace nuevo, y
        # la primera línea del aviso lo haría leer como otro.
        if aviso.get("reenvios"):
            cuerpo = (textos.EDICTOS_AVISO_REENVIO_IUE.format(alias=alias) if alias
                      else textos.EDICTOS_AVISO_REENVIO)
            return (_con_expediente(cuerpo, expediente), [[{"text": textos.EDICTOS_BOTON_VER, "url": enlace}]])
        # El alias entre comillas en la primera línea del cuerpo, y el número y el juzgado debajo (R8 se acota para el
        # camino por IUE; la primera línea, que se ve en la pantalla bloqueada, sigue sin el número). Sin
        # alias va el cuerpo genérico en vez de un par de comillas vacías: la columna es `not null` y la cascada se
        # lleva el aviso con la suscripción, así que no debería pasar, y si pasa el mensaje dice menos en vez de
        # decir algo raro.
        cuerpo = (textos.EDICTOS_AVISO_NUEVO_IUE.format(alias=alias) if alias
                  else textos.EDICTOS_AVISO_NUEVO)
        return (_terminada(_primera_iue(aviso), cuerpo, aviso, expediente),
                [[{"text": textos.EDICTOS_BOTON_VER, "url": enlace}]])
    motivo = aviso["motivo"]
    # Un reenvío pedido no es una búsqueda que terminó: el
    # aviso es el mismo y el enlace es nuevo, así que el texto dice eso y no
    # anuncia de nuevo algo que pasó hace una semana. `.get` porque los
    # dobles de los tests arman el aviso a mano, sin esa columna.
    if aviso.get("reenvios"):
        return (_con_alias(textos.EDICTOS_AVISO_REENVIO, alias, solo_busqueda),
                [[{"text": textos.EDICTOS_BOTON_VER, "url": enlace}]])
    if motivo == RASTREO:
        # SIN CONTAR: ni en el texto ni en el botón.
        cuerpo = _con_alias(textos.EDICTOS_AVISO_RASTREO.format(ventana=_ventana()),
                            alias, solo_busqueda)
        return (_terminada(textos.EDICTOS_FIN_ENCONTRADO, cuerpo, aviso),
                [[{"text": textos.EDICTOS_BOTON_VER, "url": enlace}]])
    nuevo = {NUEVO: (textos.EDICTOS_AVISO_NUEVO_NOMBRE.format(alias=alias) if alias
                     else textos.EDICTOS_AVISO_NUEVO)}[motivo]
    return (nuevo, [[{"text": textos.EDICTOS_BOTON_VER, "url": enlace}]])


# --- Repositorio ---------------------------------------------------------------

def reclamar(conn, limite=politicas.MAX_ENVIOS_POR_CORRIDA):
    """Mismo criterio que `sender.repositorio.reclamar`: marca `enviando` antes de
    llamar al proveedor, con `skip locked`, y retoma el que quedó trabado."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            update edictos_avisos a
               set """ + _repo_envio.TOMAR.format(t="a.") + """
              from destinos d
             where a.id in (select id from edictos_avisos
                             where estado = 'pendiente'
                                or (estado = 'reintentar' and proximo_intento_at <= now())
                                or """ + _repo_envio.TRABADO + """
                             order by proximo_intento_at nulls first, id
                             limit %s
                               for update skip locked)
               and d.id = a.destino_id
            returning a.id, a.usuario_id, a.destino_id, a.motivo, a.intentos,
                      a.reenvios, a.suscripcion_id, a.seguimiento_id,
                      a.publicaciones, a.fecha_desde, a.fecha_hasta, a.dias_sin_leer,
                      a.publicaciones_leidas, a.huellas,
                      d.valor as chat_id, d.tipo as destino_tipo, d.bloqueado_at
            """,
            (limite,),
        )
        return cur.fetchall()


def alias_de(conn, suscripcion_id):
    """El alias de la suscripción, o None. Va en una consulta aparte porque un join en `reclamar` perdería los avisos por nombre."""
    fila = conn.execute("select alias from suscripciones where id = %s",
                        (suscripcion_id,)).fetchone()
    return fila[0] if fila else None


def alias_del_nombre(conn, seguimiento_id):
    """El alias de ese nombre buscado, o None.

    **De la fila del nombre y nunca el nombre** (R1): el aviso aparece en la
    pantalla bloqueada, y lo único que puede decir es lo que la persona puso.
    Un viaje aparte, por el mismo motivo que `alias_de`: el `update ... from
    destinos` de `reclamar` no admite colgarle otro join.
    """
    fila = conn.execute("select alias from edictos_seguimientos where id = %s",
                        (seguimiento_id,)).fetchone()
    return fila[0] if fila else None


def expediente_de(conn, suscripcion_id):
    """El renglón del número y el juzgado del expediente de esa suscripción, o vacío.

    **Solo del camino por IUE**: el aviso por nombre no lo pide nunca (R8), y por eso es un viaje aparte y no una
    columna de `reclamar`. De lo que ya está en la base, la IUE y la sede; la carátula no se guarda.
    """
    fila = conn.execute("select x.iue, x.sede from suscripciones s join expedientes x on x.id = s.expediente_id"
                        " where s.id = %s", (suscripcion_id,)).fetchone()
    if not fila:
        return ""
    iue, sede = fila
    return textos.expediente_del_aviso(iue, juzgados.nombre_legible(sede) if sede else None)


def ficha_del_expediente(conn, suscripcion_id, hoy, canal="email"):
    """(ficha del juzgado para el aviso, renglón del número sin el juzgado) del expediente de esa suscripción, o
    ("", None) si no hay ficha con dirección o teléfono (`juzgados.bloque_aviso`).

    El correo del edicto de un expediente seguido dice «consultá en el juzgado» y da cómo llegar, como el
    recordatorio de una audiencia (`sender.recordatorios`). **Solo del camino por IUE** (R8), igual que `expediente_de`.
    Con ficha, el renglón del número va sin el juzgado, que la ficha ya nombra. Nunca frena el aviso: si falla, sale
    sin la ficha y queda la línea en el log (sin valores); el punto de guardado deja sana la transacción del aviso."""
    try:
        with conn.transaction():
            fila = conn.execute("select x.iue, x.sede from suscripciones s join expedientes x on x.id = s.expediente_id"
                                " where s.id = %s", (suscripcion_id,)).fetchone()
            if not fila or not fila[1]:
                return "", None
            bloque = juzgados.bloque_aviso(juzgados.ficha(conn, hoy, sede=fila[1]), textos, canal)
    except Exception as e:
        errores.loguear(log, "aviso de edicto sin la ficha del juzgado", e)
        return "", None
    return (bloque, textos.expediente_del_aviso(fila[0], None)) if bloque else ("", None)


def audiencia_del_edicto(conn, suscripcion_id, desde, hasta, hoy):
    """La línea de la audiencia a la que citan los edictos de este aviso (los publicados entre `desde` y `hasta`), o "".

    La guarda la tanda (`tanda_edictos._guardar_audiencia`). Nunca frena el aviso: si falla, sale sin la línea."""
    if not desde or not hasta:
        return ""
    try:
        with conn.transaction():
            fila = conn.execute(
                "select a.fecha, a.hora from audiencias a join suscripciones s on s.expediente_id = a.expediente_id"
                " where s.id = %s and a.de_edicto and a.fecha >= %s and a.decreto_fecha between %s and %s"
                " order by a.fecha limit 1", (suscripcion_id, hoy, desde, hasta)).fetchone()
    except Exception as e:
        errores.loguear(log, "aviso de edicto sin la audiencia", e)
        return ""
    return textos.aviso_audiencia_de_edicto(*fila) if fila else ""


def nombre_es_solo_busqueda(conn, seguimiento_id):
    """Si esa fila es una búsqueda de una sola vez y no un nombre buscado.
    Un viaje aparte, por lo mismo que `alias_del_nombre`."""
    fila = conn.execute("select solo_busqueda from edictos_seguimientos where id = %s",
                        (seguimiento_id,)).fetchone()
    return bool(fila[0]) if fila else False


def crear_token(conn, usuario_id, aviso_id):
    token = secrets.token_urlsafe(32)
    vence = datetime.now(politicas.TZ) + timedelta(days=politicas.TOKEN_VISTA_DIAS)
    conn.execute(
        "insert into edictos_tokens (token, usuario_id, aviso_id, vence_at)"
        " values (%s, %s, %s, %s)", (token, usuario_id, aviso_id, vence))
    return token


# El estado de un aviso de edictos se marca con las mismas tres funciones que el de un movimiento: son las mismas
# columnas en otra tabla.
def marcar_enviado(conn, aviso_id, proveedor_id):
    _repo_envio.marcar_enviado(conn, aviso_id, proveedor_id, tabla="edictos_avisos")


def marcar_reintento(conn, aviso_id, error, espera):
    _repo_envio.marcar_reintento(conn, aviso_id, error, espera, tabla="edictos_avisos")


def marcar_fallido(conn, aviso_id, error):
    _repo_envio.marcar_fallido(conn, aviso_id, error, tabla="edictos_avisos")


# Una sola definición, la del sender de movimientos (rebote duro: seguir mandando a
# una dirección muerta quema la reputación del dominio).
bloquear_destino = _repo_envio.bloquear_destino


# La baja de la SUSCRIPCIÓN es la del sender de movimientos (una sola fuente); acá se expone a nivel de módulo para el `Repositorio` y para el cruce de dobles.
token_de_baja = _repo_envio.token_de_baja


def token_de_cuenta(conn, usuario_id):
    """La credencial de «Entrar a mi cuenta», la misma que la de los demás avisos."""
    from bot import repositorio as bot_repo
    return bot_repo.token_de_cuenta(conn, usuario_id, None, minimo_dias=politicas.DIAS_MINIMOS_ENLACE_CUENTA)


def token_de_cuenta_nuevo(conn, usuario_id):
    from bot import repositorio as bot_repo
    return bot_repo.token_de_cuenta_nuevo(conn, usuario_id)


def anular_otros_enlaces(conn, token):
    from bot import repositorio as bot_repo
    bot_repo.anular_otros_enlaces(conn, token)


class Repositorio:
    """Las funciones de arriba, juntas, para poder pasar un doble en los tests."""
    reclamar = staticmethod(reclamar)
    crear_token = staticmethod(crear_token)
    alias_de = staticmethod(alias_de)
    alias_del_nombre = staticmethod(alias_del_nombre)
    expediente_de = staticmethod(expediente_de)
    audiencia_del_edicto = staticmethod(audiencia_del_edicto)
    nombre_es_solo_busqueda = staticmethod(nombre_es_solo_busqueda)
    token_de_baja = staticmethod(token_de_baja)  # La baja de la SUSCRIPCIÓN, para los avisos de un expediente seguido
    token_de_cuenta = staticmethod(token_de_cuenta)
    token_de_cuenta_nuevo = staticmethod(token_de_cuenta_nuevo)
    anular_otros_enlaces = staticmethod(anular_otros_enlaces)
    marcar_enviado = staticmethod(marcar_enviado)
    marcar_reintento = staticmethod(marcar_reintento)
    marcar_fallido = staticmethod(marcar_fallido)
    bloquear_destino = staticmethod(bloquear_destino)


# --- Despacho --------------------------------------------------------------------

def _plano_del_bot(texto, base_url):
    """El texto de Telegram en la forma de un correo: sin marcas, con la línea de
    «probar con otro nombre» apuntando a la web (un comando del bot no le sirve a
    quien recibe el correo) y sin la frase del botón, porque el enlace va justo
    después con su línea."""
    plano = marcado.sin_marcas(marcado.a_html(texto))
    if base_url:
        plano = plano.replace(textos.EDICTOS_PROBAR_OTRO_NOMBRE, textos.EDICTOS_PROBAR_OTRO_NOMBRE_CORREO.format(
            enlace=f"{base_url.rstrip('/')}/edictos/alta"))
    return plano.replace(" " + textos.EDICTOS_FRASE_BOTON, "").replace(textos.EDICTOS_FRASE_BOTON, "").rstrip()


def _varios(aviso):
    return (cuantos_edictos(aviso) or 0) > 1


def _ya_estaba(aviso):
    """Un edicto de un expediente seguido que salió en la búsqueda hacia atrás."""
    return (aviso.get("suscripcion_id") is not None and aviso["motivo"] == RASTREO
            and bool(aviso.get("publicaciones")) and bool(aviso.get("fecha_hasta")))


def _boton_ver(aviso):
    return textos.EDICTOS_BOTON_VER_VARIOS if _varios(aviso) else textos.EDICTOS_BOTON_VER


def _encontrado(aviso, apodo):
    """El cuerpo del aviso por nombre: que puede ser otra persona (R8). El hecho ya lo dice el asunto, así que se repite
    solo para decir cuál de los nombres es, con el apodo."""
    if not apodo:
        return textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO
    plantilla = textos.EDICTOS_CORREO_ENCONTRADOS_ALIAS if _varios(aviso) else textos.EDICTOS_CORREO_ENCONTRADO_ALIAS
    return f"{plantilla.format(alias=apodo)}\n\n{textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO}"


def _cuerpo_corto(aviso, alias, solo_busqueda, base_url, expediente="", canal="email"):
    """El primer párrafo cuando el aviso tiene forma propia (`textos.EDICTOS_CORREO_*`), o None; los demás salen con el texto del
    bot.
    """
    motivo, reenvio = aviso["motivo"], aviso.get("reenvios")
    if _ya_estaba(aviso) and alias and not reenvio and not aviso.get("dias_sin_leer"):
        if _varios(aviso):
            cuerpo = textos.EDICTOS_EXPEDIENTE_ANTERIORES.format(alias=alias, fecha=fechas.corta(aviso["fecha_hasta"]))
        else:
            cuerpo = textos.EDICTOS_EXPEDIENTE_ANTERIOR.format(alias=alias, fecha=fechas.corta(aviso["fecha_desde"]))
        return _con_expediente(cuerpo, expediente)
    if motivo in (TOPE, DEMORA):
        return None
    if motivo == NUEVO and aviso.get("suscripcion_id") is None:
        # Sin título ni días sin leer: el aviso del bot es una sola frase.
        return None if reenvio else _encontrado(aviso, alias)
    # Los demás llevan título y, si los hubo, los días sin leer: con esa línea
    # el aviso dice dos hechos y sale con el texto del bot.
    if aviso.get("dias_sin_leer"):
        return None
    if aviso.get("suscripcion_id") is not None:
        # El reenvío lleva el texto del bot, como en `armar_aviso`: «Apareció un edicto» lo haría leer como otro.
        if reenvio or not alias or (motivo == RASTREO and not aviso["publicaciones"]):
            return None
        cuantos = cuantos_edictos(aviso)
        if cuantos is not None and cuantos > 1:
            return None
        return _con_expediente(textos.EDICTOS_CORREO_NUEVO_IUE.format(alias=alias), expediente)
    apodo = alias if alias and not solo_busqueda else None
    if motivo == RASTREO and aviso["publicaciones"]:
        # Un reenvío lleva el texto del bot: es el mismo aviso con un enlace nuevo.
        if reenvio:
            return None
        return _encontrado(aviso, apodo)
    if motivo == RASTREO:
        if solo_busqueda or not base_url:
            return None
        primera = (textos.EDICTOS_CORREO_SIN_COINCIDENCIAS_ALIAS if apodo
                   else textos.EDICTOS_CORREO_SIN_COINCIDENCIAS).format(alias=apodo, ventana=_ventana())
        otro = (f"\n{base_url.rstrip('/')}/edictos/alta" if canal == "email"
                else f" {textos.EDICTOS_COMANDO_BUSCAR}")
        return (f"{primera}\n\n{textos.EDICTOS_CORREO_SIN_COINCIDENCIAS_OTRA_FORMA}\n\n"
                f"{textos.EDICTOS_CORREO_PROBAR_OTRO_NOMBRE}{otro}")
    return None


def _parrafos(aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, canal, audiencia=""):
    """Lo que dicen los dos canales antes de los enlaces: el hecho y, con un edicto, qué hacer."""
    corto = _cuerpo_corto(aviso, alias, solo_busqueda, base_url, expediente, canal)
    # Por Telegram, «probar con otro nombre» es el comando del texto del bot y no la dirección de la web.
    cuerpo = [corto if corto is not None
              else _plano_del_bot(texto, base_url if canal == "email" else None).replace("🔎 ", "")]
    if audiencia:
        cuerpo.append(audiencia)
    if enlace:
        # Un aviso con enlace trae un edicto: el de un nombre dice que puede ser otra persona.
        # Ya lo dicen `_encontrado` y `EDICTOS_AVISO_RASTREO`, salvo el reenvío, que lleva el texto del bot de una línea.
        # El de un expediente seguido es de ese expediente.
        por_nombre = aviso.get("suscripcion_id") is None
        if por_nombre and aviso.get("reenvios"):
            cuerpo.append(textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO)
        # Qué hacer, en un expediente seguido, con la ficha del juzgado (`ficha_del_expediente`). El de un nombre lleva
        # solo el botón: qué hacer, marcarlo como ajeno, seguir buscando y borrar el nombre están en la página del edicto.
        if not por_nombre:
            cuerpo.append(textos.EDICTOS_CORREO_SI_ES_PARA_VOS)
        if ficha:
            cuerpo.append(ficha)
        if not por_nombre:
            # El de un expediente seguido suma la Defensoría y el enlace a /ayuda-gratuita (el de un nombre, no).
            cuerpo.append(textos.DEFENSORIA_CORREO)
    return cuerpo


def armar_telegram(aviso, texto, enlace, base_url=None, alias=None, solo_busqueda=False, expediente="", ficha="",
                   apagar=None, cuenta=None, audiencia=""):
    """(texto, botones) del aviso de edictos en Telegram: el asunto del correo arriba, los mismos párrafos, y los
    enlaces del correo como botones."""
    cuerpo = _parrafos(aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, "telegram", audiencia)
    botones = []
    if enlace:
        botones.append([{"text": _boton_ver(aviso), "url": enlace}])
    elif solo_busqueda and aviso["motivo"] == RASTREO:
        # Sin resultado no hay página del edicto que lo pregunte: queda la pregunta del bot con su botón.
        cuerpo.append(textos.EDICTOS_QUERES_QUE_TE_AVISEMOS)
        botones = con_boton_de_vigilar(botones, solo_busqueda)
    if cuenta:
        botones.append([{"text": textos.ENTRAR_A_MI_CUENTA, "url": cuenta}])
    # Con un edicto, la salida del correo también acá: la baja del expediente, o el enlace que apaga el nombre. Una búsqueda de una
    # sola vez no manda más avisos: borrar el nombre está en la página del edicto.
    if enlace and aviso.get("suscripcion_id") is not None:
        botones.append([{"text": textos.BOTON_BAJA, "callback_data": f"BAJA:{aviso['suscripcion_id']}"}])
    elif enlace and apagar and not solo_busqueda:
        botones.append([{"text": textos.CORREO_ENLACE_APAGAR, "url": apagar}])
    return textos.con_asunto(_asunto(aviso), marcado.unir("\n\n", cuerpo)), botones or None


def _asunto(aviso):
    """Por nombre y por expediente seguido: dice si salió un edicto o no; el tope y la demora no traen ninguno y
    su asunto no lo afirma."""
    if aviso.get("suscripcion_id") is None:
        if aviso["motivo"] in (TOPE, DEMORA):
            return textos.EDICTOS_ASUNTO_NOMBRE_SIN_EDICTO
        if aviso["motivo"] == RASTREO and not aviso.get("publicaciones"):
            return textos.EDICTOS_ASUNTO_NOMBRE_SIN
        return textos.EDICTOS_ASUNTO_NOMBRE_VARIOS if _varios(aviso) else textos.EDICTOS_ASUNTO_NOMBRE
    if aviso["motivo"] in (TOPE, DEMORA):
        return textos.EDICTOS_ASUNTO_EXPEDIENTE_SIN_EDICTO
    if aviso["motivo"] == RASTREO and not aviso.get("publicaciones"):  # Distinto del ancla de la mutación R8 de abajo
        return textos.EDICTOS_ASUNTO_EXPEDIENTE_SIN
    if _ya_estaba(aviso) and not aviso.get("reenvios"):
        return textos.EDICTOS_ASUNTO_EXPEDIENTE_ANTERIORES if _varios(aviso) else textos.EDICTOS_ASUNTO_EXPEDIENTE_ANTERIOR
    return textos.EDICTOS_ASUNTO_EXPEDIENTE_VARIOS if _varios(aviso) else textos.EDICTOS_ASUNTO_EXPEDIENTE


def armar_correo(aviso, texto, enlace, apagar, remitente, pie, baja=None, base_url=None,
                 alias=None, solo_busqueda=False, expediente="", ficha="", cuenta=None, audiencia=""):
    """El MIME de un aviso de edictos. El primer párrafo es el de `_cuerpo_corto` o el del bot sin marcas; el enlace va con una
    línea que dice a dónde lleva. La cabecera de baja apaga el seguimiento (Gmail la exige).
    """
    cuerpo = _parrafos(aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, "email", audiencia)
    if enlace:
        cuerpo.append(f"{textos.EDICTOS_CORREO_ENLACE_VARIOS if _varios(aviso) else textos.EDICTOS_CORREO_ENLACE}\n{enlace}")
    solo = solo_busqueda and aviso.get("suscripcion_id") is None
    # Un aviso de un expediente seguido cuelga de una suscripción, y su salida es la baja de esa suscripción (`/b/<token>`, el mismo texto que
    # en los avisos de movimiento). `/apagar` es para los avisos por NOMBRE: en un expediente seguido apagaría «el seguimiento» de otra cosa, y la
    # cabecera `List-Unsubscribe` mandaría a un lugar que no es el que la persona pidió.
    cuerpo.append(textos.FIRMA_CORREO)  # La firma de todos los correos, antes del enlace de baja y del aviso legal
    if baja:
        cuerpo.append(textos.BAJA.format(link_baja=baja))
        apagar = baja
    elif solo:
        # No hay avisos que apagar: se ofrece borrar el nombre, en la página del edicto o, si no salió ninguno, acá.
        # El `#nombre` solo elige el rótulo del enlace; la cabecera de baja va siempre, sin él.
        if not enlace:
            cuerpo.append(f"{textos.EDICTOS_CORREO_BORRAR_NOMBRE}\n{apagar}#nombre")
    else:
        cuerpo.append(f"{textos.EDICTOS_CORREO_APAGAR}\n{apagar}")
    if cuenta:
        cuerpo.append(textos.CUENTA_PIE.format(enlace=cuenta))
    cuerpo.append(pie)
    return transporte_mod.armar_mensaje(
        remitente, aviso["chat_id"], _asunto(aviso), "\n\n".join(cuerpo), apagar)


def procesar(conn, transporte, aviso, base_url, repo=Repositorio,
             transporte_correo=None, remitente=None):
    """Un aviso. Devuelve "enviado", "reintentar", "fallido" o "sin_mandar" (el fin sin coincidencias por IUE)."""
    por_correo = aviso["destino_tipo"] == "email"
    if por_correo and (transporte_correo is None or not remitente):
        repo.marcar_fallido(conn, aviso["id"], "sin transporte de correo")
        return "fallido"
    if aviso["destino_tipo"] not in ("telegram", "email") or aviso["bloqueado_at"] is not None:
        repo.marcar_fallido(conn, aviso["id"], "destino no disponible para edictos")
        return "fallido"
    if (aviso["motivo"] == RASTREO and aviso.get("suscripcion_id") is not None
            and not aviso["publicaciones"]):
        # El «no encontramos ningún edicto» de un expediente seguido NO se manda: llega solo después del alta, sin
        # pedirlo, y parece un error. El aviso no se borra, porque es la marca de que la búsqueda se hizo
        # (`tanda_edictos._rastreo_iue_hecho`): se cierra sin mandar, con el motivo en `error`, que es el rastro de la
        # rama que decide no actuar. Va como 'fallido' porque `edictos_avisos` no tiene un estado 'descartado' y nada cuenta sus fallidos; sin
        # publicaciones, ningún reenvío la elige.
        repo.marcar_fallido(conn, aviso["id"], NO_SE_MANDA_SIN_COINCIDENCIAS_IUE)
        return "sin_mandar"
    enlace = None
    # El alias se busca antes de la rama: lo necesitan las dos
    # (el aviso con coincidencias y el fin sin ellas), y pedirlo adentro de cada
    # una serían dos lugares donde acordarse de lo mismo.
    # Por nombre el alias sale de la fila del nombre, por IUE de la
    # suscripción. Un aviso es de uno de los dos y nunca de los dos.
    solo_busqueda = False
    expediente = ""
    if aviso.get("suscripcion_id") is not None:
        alias = repo.alias_de(conn, aviso["suscripcion_id"])
        expediente = repo.expediente_de(conn, aviso["suscripcion_id"])
    elif aviso.get("seguimiento_id") is not None:
        alias = repo.alias_del_nombre(conn, aviso["seguimiento_id"])
        # El automático no sale en un aviso: «nombre 1» se lee como un marcador sin llenar.
        if es_alias_automatico(alias):
            alias = None
        solo_busqueda = repo.nombre_es_solo_busqueda(conn, aviso["seguimiento_id"])
    else:
        alias = None
    if aviso["motivo"] == TOPE:
        # Hoy no entró en el día. Sin enlace y sin token, como la demora:
        # no hay ninguna página que mostrar, y un token creado para nada es una
        # credencial viva de más en un chat.
        texto = textos.EDICTOS_AVISO_TOPE
    elif aviso["motivo"] == DEMORA:
        # Todavía no pudimos buscar. Sin enlace y sin token: no hay
        # ninguna página que mostrar, y un token creado para nada es una
        # credencial viva de más en un chat.
        texto = textos.EDICTOS_AVISO_DEMORA
    elif aviso["motivo"] == RASTREO and not aviso["publicaciones"]:
        texto = armar_fin_sin_coincidencias(aviso, alias, solo_busqueda, expediente)[0]
    else:
        token = repo.crear_token(conn, aviso["usuario_id"], aviso["id"])
        enlace = f"{base_url.rstrip('/')}/e/{token}"
        texto = armar_aviso(aviso, enlace, alias, solo_busqueda, expediente)[0]
    ficha = audiencia = ""
    if enlace and aviso.get("suscripcion_id") is not None:
        audiencia = repo.audiencia_del_edicto(conn, aviso["suscripcion_id"], aviso.get("fecha_desde"), aviso.get("fecha_hasta"),
                                              fechas.hoy())
        # La ficha del juzgado del expediente, y con ella el renglón del número sin el juzgado repetido.
        ficha, sin_juzgado = ficha_del_expediente(conn, aviso["suscripcion_id"], fechas.hoy(),
                                                  "email" if por_correo else "telegram")
        if ficha and expediente:
            expediente = sin_juzgado
    # El token de apagar es otro, y no el de ver: el de ver puede no existir
    # (el fin sin coincidencias no lleva enlace) y la salida tiene que ir en
    # todos los correos, incluido ese: un aviso sin salida es peor cuanto
    # más tarda el siguiente. Por Telegram, solo en los que traen un edicto.
    apagar = None
    if por_correo or (enlace and aviso.get("suscripcion_id") is None):
        apagar = (f"{base_url.rstrip('/')}/e/"
                  f"{repo.crear_token(conn, aviso['usuario_id'], aviso['id'])}/apagar")
    crear = repo.token_de_cuenta_nuevo if por_correo else repo.token_de_cuenta
    token_cuenta = crear(conn, aviso["usuario_id"])
    cuenta = f"{base_url.rstrip('/')}/m/{token_cuenta}"
    if por_correo:
        baja = (f"{base_url.rstrip('/')}/b/{repo.token_de_baja(conn, aviso['suscripcion_id'])}"
                if aviso.get("suscripcion_id") is not None else None)
        mensaje = armar_correo(aviso, texto, enlace, apagar, remitente,
                               textos.PIE, baja, base_url, alias, solo_busqueda, expediente, ficha, cuenta,
                               audiencia)
        resultado = transporte_correo.enviar(mensaje)
    else:
        resultado = transporte.enviar((aviso["chat_id"],) + armar_telegram(
            aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, apagar, cuenta,
            audiencia))
    if not resultado.ok and por_correo:
        # El mismo contador que el aviso de movimiento (`envio.procesar`): un día con solo edictos y SES caído no puede quedar mudo.
        metricas.contar(conn, datetime.now(politicas.TZ).date(), metricas.SES_FALLAS_API)
    if resultado.ok:
        repo.marcar_enviado(conn, aviso["id"], resultado.proveedor_id)
        if por_correo:
            repo.anular_otros_enlaces(conn, token_cuenta)
        return "enviado"
    if resultado.permanente:
        # Se bloquea solo si es de la persona, igual que en `envio.py`.
        repo.marcar_fallido(conn, aviso["id"], resultado.error)
        if resultado.bloquea:
            repo.bloquear_destino(conn, aviso["destino_id"])
        return "fallido"
    intentos = (aviso.get("intentos") or 0) + 1
    if intentos >= politicas.MAX_INTENTOS:
        repo.marcar_fallido(conn, aviso["id"], resultado.error)
        return "fallido"
    repo.marcar_reintento(conn, aviso["id"], resultado.error,
                          politicas.ESPERAS_REINTENTO[intentos - 1])
    return "reintentar"


def correr(conn, transporte, base_url, limite=politicas.MAX_ENVIOS_POR_CORRIDA, repo=Repositorio,
           transporte_correo=None, remitente=None):
    """Todos los avisos listos. Un aviso que revienta no frena a los demás."""
    total = {}
    for aviso in repo.reclamar(conn, limite):
        try:
            r = procesar(conn, transporte, aviso, base_url, repo,
                         transporte_correo=transporte_correo, remitente=remitente)
        except Exception as e:
            errores.loguear(log, "aviso de edicto %s falló", e, aviso["id"])
            # Puede ser de un momento (la base, por ejemplo): se reintenta con las esperas de siempre.
            intentos = (aviso.get("intentos") or 0) + 1
            if intentos >= politicas.MAX_INTENTOS:
                repo.marcar_fallido(conn, aviso["id"], type(e).__name__)
            else:
                repo.marcar_reintento(conn, aviso["id"], type(e).__name__, politicas.ESPERAS_REINTENTO[intentos - 1])
            r = "error"
        total[r] = total.get(r, 0) + 1
    return total

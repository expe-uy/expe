"""
Los avisos del seguimiento de edictos (R8), con despacho propio.

Van aparte de `sender/envio.py` y de la tabla `envios`, que cuelgan de una
suscripción. Un error acá no puede frenar los avisos de
expedientes: es la separación de procesos. Las tablas son
`edictos_avisos` y `edictos_tokens`, y cuelgan del usuario con cascada.

El mensaje no dice de qué se trata (R1): sin la palabra "edicto", sin nombre,
sin juzgado y sin número, con un botón a la página detrás del token, donde está
lo que distingue un homónimo. Sale por Telegram (`armar_aviso`) o por correo
(`armar_correo`), según el canal de la cuenta.

Corre después del despacho de expedientes y en su propio `try`
(`sender/envio.main`). Los avisos los crea la tanda (`tanda_edictos.py`), que no
corre con el seguimiento apagado.

El fin de un rastreo sin coincidencias también sale, sin enlace y sin token: dice
qué fechas se leyeron (R8).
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
    """El título en negrita —que es LA RESPUESTA, distinta con y sin
    coincidencias—, el cuerpo, el renglón del expediente si es por IUE, y los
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
    """(texto, botones) del fin de una búsqueda sin coincidencias, sin enlace.

    El camino por IUE se reparte antes que el motivo, igual que en `armar_aviso`:
    el texto del nombre dice «el nombre que buscabas» —falso por este camino— e
    invita a probar otra variante, que no se le puede pedir a un número. Y la
    ventana es la del archivo (`MESES_ARCHIVO_EDICTOS`).

    Es el mensaje que más veces va a salir: la mayoría de los expedientes no
    tiene ningún edicto, y este es el primero que recibe quien acaba de dar de
    alta.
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
    """Cuántos edictos distintos trae el aviso, o None si no se puede contar.

    **Son las huellas distintas y no las publicaciones**: un edicto se
    publica diez días hábiles (artículo 89), así que contar publicaciones diría
    «diez edictos» de uno solo. La huella es el hash del número de edicto y la
    IUE, así que dos apariciones del mismo edicto comparten la suya.

    **None sin huellas, y no uno**: en un aviso sin huellas el número no se
    conoce, y decir «un edicto» sería afirmar un número que no podemos contar. Sale
    el texto que no afirma ninguno.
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
    """(texto, botones) del aviso con coincidencias. Revienta con un motivo
    desconocido: un aviso sin texto decidido no sale.

    El del fin de búsqueda dice qué terminó y lleva «Ver lo que
    encontramos», igual que el de una publicación nueva: no cuenta.

    El camino por IUE se reparte antes que el motivo, y el
    orden importa: los textos del nombre dicen «el nombre que buscabas», que por
    este camino sería falso. Vale para los dos motivos sin mentir en ninguno
    —«encontramos un edicto de un expediente que seguís» es cierto si salió de
    una publicación nueva y si salió de la búsqueda hacia atrás— y por eso no
    nombra ninguna ventana, que es lo único que los distinguiría.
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
    llamar al proveedor, con `skip locked`."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            update edictos_avisos a
               set estado = 'enviando'
              from destinos d
             where a.id in (select id from edictos_avisos
                             where estado = 'pendiente'
                                or (estado = 'reintentar' and proximo_intento_at <= now())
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
    """El alias de esa suscripción, o None.

    Un viaje aparte y no un join en `reclamar`: ahí el
    `update ... from destinos` no puede colgarle un `left join` a la tabla que
    actualiza, y un join común perdería los avisos de una búsqueda por nombre,
    que no son de ningún expediente. Sale una vez por aviso por IUE, que son los
    de una publicación nueva de un expediente seguido: pocos.
    """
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


def nombre_es_solo_busqueda(conn, seguimiento_id):
    """Si esa fila es una búsqueda de una sola vez y no un nombre buscado.
    Un viaje aparte, por lo mismo que `alias_del_nombre`."""
    fila = conn.execute("select solo_busqueda from edictos_seguimientos where id = %s",
                        (seguimiento_id,)).fetchone()
    return bool(fila[0]) if fila else False


def tiene_edictos_marcables(conn, aviso_id):
    """Si ese aviso trae las huellas de sus edictos, o sea si «Edicto erróneo» tiene qué marcar. Los avisos de antes de la
    migración 042 y los de un expediente seguido no las traen, y ahí el aviso sale sin el enlace ni el botón."""
    return conn.execute("select exists (select 1 from edictos_avisos_huellas where aviso_id = %s)",
                        (aviso_id,)).fetchone()[0]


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


class Repositorio:
    """Las funciones de arriba, juntas, para poder pasar un doble en los tests."""
    reclamar = staticmethod(reclamar)
    crear_token = staticmethod(crear_token)
    tiene_edictos_marcables = staticmethod(tiene_edictos_marcables)
    alias_de = staticmethod(alias_de)
    alias_del_nombre = staticmethod(alias_del_nombre)
    expediente_de = staticmethod(expediente_de)
    nombre_es_solo_busqueda = staticmethod(nombre_es_solo_busqueda)
    token_de_baja = staticmethod(token_de_baja)  # La baja de la SUSCRIPCIÓN, para los avisos de un expediente seguido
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


def _encontrado(aviso, apodo):
    """La primera línea del aviso por nombre: con el apodo si lo hay, y en plural si trae varios edictos."""
    if apodo:
        plantilla = textos.EDICTOS_CORREO_ENCONTRADOS_ALIAS if _varios(aviso) else textos.EDICTOS_CORREO_ENCONTRADO_ALIAS
        return plantilla.format(alias=apodo)
    return textos.EDICTOS_CORREO_ENCONTRADOS if _varios(aviso) else textos.EDICTOS_CORREO_ENCONTRADO


def _cuerpo_corto(aviso, alias, solo_busqueda, base_url, expediente="", canal="email"):
    """El primer párrafo del aviso cuando tiene forma propia (`textos.EDICTOS_CORREO_*`), o None. Es el mismo en los
    dos canales; solo cambia cómo se prueba con otro nombre (la web o el comando).

    Tienen forma propia los cuatro avisos de un solo hecho: lo encontrado al
    buscar por nombre, el fin sin coincidencias de un nombre buscado, el edicto
    de un expediente seguido y el de una publicación nueva de un nombre
    buscado. Los demás —el tope, la demora, un reenvío, varios edictos, los días
    sin leer, el fin sin coincidencias de un expediente o de una búsqueda de una
    sola vez— salen con el texto del bot."""
    motivo, reenvio = aviso["motivo"], aviso.get("reenvios")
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
        primera = _encontrado(aviso, apodo)
        return f"{primera}\n\n{textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO}"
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


def _parrafos(aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, canal):
    """Lo que dicen los dos canales antes de los enlaces: el hecho y, con un edicto, qué hacer."""
    corto = _cuerpo_corto(aviso, alias, solo_busqueda, base_url, expediente, canal)
    # Por Telegram, «probar con otro nombre» es el comando del texto del bot y no la dirección de la web.
    cuerpo = [corto if corto is not None
              else _plano_del_bot(texto, base_url if canal == "email" else None).replace("🔎 ", "")]
    if enlace:
        # Un aviso con enlace trae un edicto: el de un nombre dice que puede ser otra persona.
        # El fin de una búsqueda por nombre con lo encontrado ya lo dice (`_cuerpo_corto` y `EDICTOS_AVISO_RASTREO`),
        # salvo el reenvío, que lleva el texto del bot de una línea. El de un expediente seguido es de ese expediente.
        por_nombre = aviso.get("suscripcion_id") is None
        if por_nombre and (aviso["motivo"] != RASTREO or aviso.get("reenvios")):
            cuerpo.append(textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO)
        # Qué hacer; en un expediente seguido, con la ficha del juzgado (`ficha_del_expediente`).
        cuerpo.append(textos.EDICTOS_CORREO_SI_ES_PARA_VOS_NOMBRE if por_nombre else textos.EDICTOS_CORREO_SI_ES_PARA_VOS)
        if ficha:
            cuerpo.append(ficha)
        if not por_nombre:
            # El de un expediente seguido suma la Defensoría y el enlace a /ayuda-gratuita (el de un nombre, no).
            cuerpo.append(textos.DEFENSORIA_CORREO)
    return cuerpo


def _ofrece_otro(aviso, solo_busqueda, enlace):
    """«Primero el detalle»: quien solo buscó recibe el edicto y recién ahí la pregunta."""
    return bool(solo_busqueda and aviso.get("suscripcion_id") is None and enlace and aviso["motivo"] == RASTREO)


def armar_telegram(aviso, texto, enlace, base_url=None, alias=None, solo_busqueda=False, expediente="", ficha="",
                   erroneo=None, apagar=None):
    """(texto, botones) del aviso de edictos en Telegram: el asunto del correo arriba, los mismos párrafos, y los
    enlaces del correo como botones."""
    cuerpo = _parrafos(aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, "telegram")
    botones = []
    if enlace:
        botones.append([{"text": textos.EDICTOS_BOTON_VER, "url": enlace}])
    if _ofrece_otro(aviso, solo_busqueda, enlace):
        cuerpo.append(textos.EDICTOS_OTRO_PREGUNTA)
        botones.append([{"text": textos.EDICTOS_OTRO_BOTON, "callback_data": "BUSCAR"}])
    elif solo_busqueda and aviso["motivo"] == RASTREO:
        # Sin resultado no hay correo que preguntarlo: queda la pregunta del bot con su botón.
        cuerpo.append(textos.EDICTOS_QUERES_QUE_TE_AVISEMOS)
        botones = con_boton_de_vigilar(botones, solo_busqueda)
    if erroneo:
        cuerpo.append(textos.EDICTOS_ERRONEO_CORREO)
        botones.append([{"text": textos.EDICTOS_ERRONEO, "url": erroneo}])
    # Con un edicto, la salida del correo también acá: la baja del expediente, o el enlace que apaga el nombre (o lo borra, si fue una búsqueda).
    if enlace and aviso.get("suscripcion_id") is not None:
        botones.append([{"text": textos.BOTON_BAJA, "callback_data": f"BAJA:{aviso['suscripcion_id']}"}])
    elif enlace and apagar:
        botones.append([{"text": textos.CORREO_ENLACE_BORRAR_NOMBRE, "url": f"{apagar}#nombre"} if solo_busqueda
                        else {"text": textos.CORREO_ENLACE_APAGAR, "url": apagar}])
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
    return textos.EDICTOS_ASUNTO_EXPEDIENTE_VARIOS if _varios(aviso) else textos.EDICTOS_ASUNTO_EXPEDIENTE


def armar_correo(aviso, texto, enlace, apagar, remitente, pie, baja=None, base_url=None,
                 alias=None, solo_busqueda=False, expediente="", ficha="", erroneo=None):
    """El MIME de un aviso de edictos.

    El primer párrafo es el de `_cuerpo_corto` cuando el aviso tiene forma
    propia de correo, y si no el texto del bot sin marcas (`_plano_del_bot`): es
    el mismo hecho y dice lo mismo. En un correo no hay botones, y por eso el
    enlace va con una línea que diga a dónde lleva: uno suelto se lee como un
    enlace que no hay que abrir.

    La cabecera de baja apunta a apagar el seguimiento, que es la única salida
    que tiene sentido acá: estos avisos no cuelgan de una suscripción. Es
    requisito de hecho de Gmail y pesa en la entregabilidad de TODOS los avisos,
    no solo de estos.
    """
    cuerpo = _parrafos(aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, "email")
    if enlace:
        cuerpo.append(f"{textos.EDICTOS_CORREO_ENLACE}\n{enlace}")
    solo = solo_busqueda and aviso.get("suscripcion_id") is None
    if _ofrece_otro(aviso, solo_busqueda, enlace):  # Sin tocar la pregunta no se busca nada.
        cuerpo.append(textos.EDICTOS_OTRO_PREGUNTA)
        cuerpo.append(f"{textos.EDICTOS_OTRO_BOTON}:\n{enlace}/buscar-nombre")
    if erroneo:
        # «Edicto erróneo»: solo el de un nombre con las huellas de sus edictos guardadas.
        cuerpo.append(f"{textos.EDICTOS_ERRONEO_CORREO}\n{erroneo}")
    # Un aviso de un expediente seguido cuelga de una suscripción, y su salida es la baja de esa suscripción (`/b/<token>`, el mismo texto que
    # en los avisos de movimiento). `/apagar` es para los avisos por NOMBRE: en un expediente seguido apagaría «el seguimiento» de otra cosa, y la
    # cabecera `List-Unsubscribe` mandaría a un lugar que no es el que la persona pidió.
    cuerpo.append(textos.FIRMA_CORREO)  # La firma de todos los correos, antes del enlace de baja y del aviso legal
    if baja:
        cuerpo.append(textos.BAJA.format(link_baja=baja))
        apagar = baja
    elif solo:
        # No hay avisos que apagar: se ofrece borrar el nombre. El `#nombre` solo elige el rótulo del enlace; la cabecera de baja va sin él.
        cuerpo.append(f"{textos.EDICTOS_CORREO_BORRAR_NOMBRE}\n{apagar}#nombre")
    else:
        cuerpo.append(f"{textos.EDICTOS_CORREO_APAGAR}\n{apagar}")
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
    # —el aviso con coincidencias y el fin sin ellas—, y pedirlo adentro de cada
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
    # «Edicto erróneo»: un token propio para marcar, y solo si el aviso es de un nombre y trae los edictos que marcar.
    erroneo = None
    if (enlace and aviso.get("seguimiento_id") is not None and aviso.get("suscripcion_id") is None
            and getattr(repo, "tiene_edictos_marcables", lambda *_: False)(conn, aviso["id"])):
        erroneo = (f"{base_url.rstrip('/')}/e/"
                   f"{repo.crear_token(conn, aviso['usuario_id'], aviso['id'])}/erroneo")
    ficha = ""
    if enlace and aviso.get("suscripcion_id") is not None:
        # La ficha del juzgado del expediente, y con ella el renglón del número sin el juzgado repetido.
        ficha, sin_juzgado = ficha_del_expediente(conn, aviso["suscripcion_id"], fechas.hoy(),
                                                  "email" if por_correo else "telegram")
        if ficha and expediente:
            expediente = sin_juzgado
    # El token de apagar es otro, y no el de ver: el de ver puede no existir
    # —el fin sin coincidencias no lleva enlace— y la salida tiene que ir en
    # todos los correos, incluido ese: un aviso sin salida es peor cuanto
    # más tarda el siguiente. Por Telegram, solo en los que traen un edicto.
    apagar = None
    if por_correo or (enlace and aviso.get("suscripcion_id") is None):
        apagar = (f"{base_url.rstrip('/')}/e/"
                  f"{repo.crear_token(conn, aviso['usuario_id'], aviso['id'])}/apagar")
    if por_correo:
        baja = (f"{base_url.rstrip('/')}/b/{repo.token_de_baja(conn, aviso['suscripcion_id'])}"
                if aviso.get("suscripcion_id") is not None else None)
        mensaje = armar_correo(aviso, texto, enlace, apagar, remitente,
                               textos.PIE, baja, base_url, alias, solo_busqueda, expediente, ficha,
                               erroneo)
        resultado = transporte_correo.enviar(mensaje)
    else:
        resultado = transporte.enviar((aviso["chat_id"],) + armar_telegram(
            aviso, texto, enlace, base_url, alias, solo_busqueda, expediente, ficha, erroneo, apagar))
    if not resultado.ok and por_correo:
        # El mismo contador que el aviso de movimiento (`envio.procesar`): un día con solo edictos y SES caído no puede quedar mudo.
        metricas.contar(conn, datetime.now(politicas.TZ).date(), metricas.SES_FALLAS_API)
    if resultado.ok:
        repo.marcar_enviado(conn, aviso["id"], resultado.proveedor_id)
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
            repo.marcar_fallido(conn, aviso["id"], type(e).__name__)
            r = "error"
        total[r] = total.get(r, 0) + 1
    return total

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
import logging
import secrets
from datetime import datetime, timedelta

import marcado
import politicas
import textos
from sender import repositorio as _repo_envio
from sender import transporte as transporte_mod
from psycopg.rows import dict_row

log = logging.getLogger("sender.edictos")

RASTREO, NUEVO, DEMORA, TOPE = "rastreo", "nuevo", "demora", "tope"


def _ventana():
    return textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)


def _ventana_archivo():
    """La del camino por IUE: la del archivo (`MESES_ARCHIVO_EDICTOS`). Sale de la
    constante, así que si el número cambia el texto cambia."""
    return textos.de_la_ventana(politicas.MESES_ARCHIVO_EDICTOS)


def _terminada(titulo, cuerpo, aviso):
    """El título en negrita —que es LA RESPUESTA, distinta con y sin
    coincidencias—, el cuerpo, y los días sin leer SOLO si los hubo."""
    partes = [marcado.negrita(titulo), cuerpo]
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
        # Una búsqueda de una sola vez NO es un nombre que vigilamos, y su alias
        # lo puso el sistema, no la persona: el texto no le afirma una vigilancia
        # que no pidió.
        return marcado.unir("\n\n", [texto, textos.EDICTOS_NOMBRE_BUSQUEDA])
    if not alias:
        return texto
    return marcado.unir("\n\n", [texto, textos.EDICTOS_NOMBRE_ALIAS.format(alias=alias)])


def armar_fin_sin_coincidencias(aviso, alias=None, solo_busqueda=False):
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
                               aviso), None)
        return (marcado.negrita(textos.EDICTOS_FIN_SIN_COINCIDENCIAS_IUE), None)
    # Cómo probar con otro nombre y, si es una vigilancia, que seguimos mirando.
    cuerpo = _con_alias("\n\n".join(
        [textos.EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS.format(ventana=_ventana()),
         textos.EDICTOS_PROBAR_OTRO_NOMBRE]
        + ([] if solo_busqueda else [textos.EDICTOS_SIGUE_MIRANDO])), alias, solo_busqueda)
    return _terminada(textos.EDICTOS_FIN_SIN_COINCIDENCIAS, cuerpo, aviso), None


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


def armar_aviso(aviso, enlace, alias=None, solo_busqueda=False):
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
        # El alias entre comillas y nunca la IUE (R1): el número de expediente no
        # viaja por ningún canal. Sin alias va el cuerpo genérico en vez de un
        # par de comillas vacías: la columna es `not null` y la cascada se lleva
        # el aviso con la suscripción, así que no debería pasar, y si pasa el
        # mensaje dice menos en vez de decir algo raro.
        cuerpo = (textos.EDICTOS_AVISO_NUEVO_IUE.format(alias=alias) if alias
                  else textos.EDICTOS_AVISO_NUEVO)
        return (_terminada(_primera_iue(aviso), cuerpo, aviso),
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
    """El alias de ese nombre vigilado, o None.

    **De la fila del nombre y nunca el nombre** (R1): el aviso aparece en la
    pantalla bloqueada, y lo único que puede decir es lo que la persona puso.
    Un viaje aparte, por el mismo motivo que `alias_de`: el `update ... from
    destinos` de `reclamar` no admite colgarle otro join.
    """
    fila = conn.execute("select alias from edictos_seguimientos where id = %s",
                        (seguimiento_id,)).fetchone()
    return fila[0] if fila else None


def nombre_es_solo_busqueda(conn, seguimiento_id):
    """Si esa fila es una búsqueda de una sola vez y no un nombre vigilado.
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


def marcar_enviado(conn, aviso_id, proveedor_id):
    conn.execute("update edictos_avisos set estado = 'enviado', proveedor_id = %s,"
                 " error = null where id = %s", (proveedor_id, aviso_id))


def marcar_reintento(conn, aviso_id, error, espera):
    conn.execute("update edictos_avisos set estado = 'reintentar', intentos = intentos + 1,"
                 " proximo_intento_at = now() + %s, error = %s where id = %s",
                 (espera, error[:500], aviso_id))


def marcar_fallido(conn, aviso_id, error):
    conn.execute("update edictos_avisos set estado = 'fallido', intentos = intentos + 1,"
                 " error = %s where id = %s", (error[:500], aviso_id))


# Una sola definición, la del sender de movimientos (rebote duro: seguir mandando a
# una dirección muerta quema la reputación del dominio).
bloquear_destino = _repo_envio.bloquear_destino


# La baja de la SUSCRIPCIÓN es la del sender de movimientos (una sola fuente); acá se expone a nivel de módulo para el `Repositorio` y para el cruce de dobles.
token_de_baja = _repo_envio.token_de_baja


class Repositorio:
    """Las funciones de arriba, juntas, para poder pasar un doble en los tests."""
    reclamar = staticmethod(reclamar)
    crear_token = staticmethod(crear_token)
    alias_de = staticmethod(alias_de)
    alias_del_nombre = staticmethod(alias_del_nombre)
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


def _cuerpo_corto(aviso, alias, solo_busqueda, base_url):
    """El primer párrafo del correo cuando el aviso tiene forma propia de correo
    (`textos.EDICTOS_CORREO_*`), o None.

    Tienen forma propia los cuatro avisos de un solo hecho: lo encontrado al
    buscar por nombre, el fin sin coincidencias de un nombre vigilado, el edicto
    de un expediente seguido y el de una publicación nueva de un nombre
    vigilado. Los demás —el tope, la demora, un reenvío, varios edictos, los días
    sin leer, el fin sin coincidencias de un expediente o de una búsqueda de una
    sola vez— salen con el texto del bot."""
    motivo, reenvio = aviso["motivo"], aviso.get("reenvios")
    if motivo in (TOPE, DEMORA):
        return None
    if motivo == NUEVO and aviso.get("suscripcion_id") is None:
        # Sin título ni días sin leer: el aviso del bot es una sola frase.
        if reenvio or not alias:
            return None
        return textos.EDICTOS_CORREO_NUEVO_NOMBRE.format(alias=alias)
    # Los demás llevan título y, si los hubo, los días sin leer: con esa línea
    # el aviso dice dos hechos y sale con el texto del bot.
    if aviso.get("dias_sin_leer"):
        return None
    if aviso.get("suscripcion_id") is not None:
        if not alias or (motivo == RASTREO and not aviso["publicaciones"]):
            return None
        cuantos = cuantos_edictos(aviso)
        if cuantos is not None and cuantos > 1:
            return None
        return textos.EDICTOS_CORREO_NUEVO_IUE.format(alias=alias)
    apodo = alias if alias and not solo_busqueda else None
    if motivo == RASTREO and aviso["publicaciones"]:
        # Un reenvío lleva el texto del bot: es el mismo aviso con un enlace nuevo.
        if reenvio:
            return None
        primera = (textos.EDICTOS_CORREO_ENCONTRADO_ALIAS.format(alias=apodo) if apodo
                   else textos.EDICTOS_CORREO_ENCONTRADO)
        return f"{primera}\n\n{textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO}"
    if motivo == RASTREO:
        if solo_busqueda or not base_url:
            return None
        primera = (textos.EDICTOS_CORREO_SIN_COINCIDENCIAS_ALIAS if apodo
                   else textos.EDICTOS_CORREO_SIN_COINCIDENCIAS).format(alias=apodo, ventana=_ventana())
        return (f"{primera}\n\n{textos.EDICTOS_CORREO_SIN_COINCIDENCIAS_OTRA_FORMA}\n\n"
                f"{textos.EDICTOS_CORREO_PROBAR_OTRO_NOMBRE}\n{base_url.rstrip('/')}/edictos/alta")
    return None


def armar_correo(aviso, texto, enlace, apagar, remitente, pie, baja=None, base_url=None,
                 alias=None, solo_busqueda=False):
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
    corto = _cuerpo_corto(aviso, alias, solo_busqueda, base_url)
    cuerpo = [corto if corto is not None else _plano_del_bot(texto, base_url).replace("🔎 ", "")]
    if enlace:
        cuerpo.append(f"{textos.EDICTOS_CORREO_ENLACE}\n{enlace}")
    # Un aviso de un expediente seguido cuelga de una suscripción, y su salida es la baja de esa suscripción (`/b/<token>`, el mismo texto que
    # en los avisos de movimiento). `/apagar` es para los avisos por NOMBRE: en un expediente seguido apagaría «el seguimiento» de otra cosa, y la
    # cabecera `List-Unsubscribe` mandaría a un lugar que no es el que la persona pidió.
    cuerpo.append(textos.FIRMA_CORREO)  # La firma de todos los correos, antes del enlace de baja y del aviso legal
    if baja:
        cuerpo.append(textos.BAJA.format(link_baja=baja))
        apagar = baja
    else:
        cuerpo.append(f"{textos.EDICTOS_CORREO_APAGAR}\n{apagar}")
    cuerpo.append(pie)
    # «Búsqueda terminada» para todo fin de búsqueda, con o sin coincidencias
    # los dos son el mismo hecho. «Encontramos algo» queda para una
    # publicación nueva.
    # Un expediente seguido tiene su propio asunto, sin la palabra «edicto» ni «búsqueda» (la persona no buscó un nombre: sigue un expediente).
    if aviso.get("suscripcion_id") is not None:
        asunto = textos.EDICTOS_ASUNTO_EXPEDIENTE
    else:
        asunto = (textos.EDICTOS_ASUNTO_FIN if aviso["motivo"] == RASTREO
                  else textos.EDICTOS_ASUNTO)
    return transporte_mod.armar_mensaje(
        remitente, aviso["chat_id"], asunto, "\n\n".join(cuerpo), apagar)


def procesar(conn, transporte, aviso, base_url, repo=Repositorio,
             transporte_correo=None, remitente=None):
    """Un aviso. Devuelve "enviado", "reintentar" o "fallido"."""
    por_correo = aviso["destino_tipo"] == "email"
    if por_correo and (transporte_correo is None or not remitente):
        repo.marcar_fallido(conn, aviso["id"], "sin transporte de correo")
        return "fallido"
    if aviso["destino_tipo"] not in ("telegram", "email") or aviso["bloqueado_at"] is not None:
        repo.marcar_fallido(conn, aviso["id"], "destino no disponible para edictos")
        return "fallido"
    enlace = None
    # El alias se busca antes de la rama: lo necesitan las dos
    # —el aviso con coincidencias y el fin sin ellas—, y pedirlo adentro de cada
    # una serían dos lugares donde acordarse de lo mismo.
    # Por nombre el alias sale de la fila del nombre, por IUE de la
    # suscripción. Un aviso es de uno de los dos y nunca de los dos.
    solo_busqueda = False
    if aviso.get("suscripcion_id") is not None:
        alias = repo.alias_de(conn, aviso["suscripcion_id"])
    elif aviso.get("seguimiento_id") is not None:
        alias = repo.alias_del_nombre(conn, aviso["seguimiento_id"])
        solo_busqueda = repo.nombre_es_solo_busqueda(conn, aviso["seguimiento_id"])
    else:
        alias = None
    if aviso["motivo"] == TOPE:
        # Hoy no entró en el día. Sin enlace y sin token, como la demora:
        # no hay ninguna página que mostrar, y un token creado para nada es una
        # credencial viva de más en un chat.
        texto, botones = textos.EDICTOS_AVISO_TOPE, []
    elif aviso["motivo"] == DEMORA:
        # Todavía no pudimos buscar. Sin enlace y sin token: no hay
        # ninguna página que mostrar, y un token creado para nada es una
        # credencial viva de más en un chat.
        texto, botones = textos.EDICTOS_AVISO_DEMORA, []
    elif aviso["motivo"] == RASTREO and not aviso["publicaciones"]:
        texto, botones = armar_fin_sin_coincidencias(aviso, alias, solo_busqueda)
    else:
        token = repo.crear_token(conn, aviso["usuario_id"], aviso["id"])
        enlace = f"{base_url.rstrip('/')}/e/{token}"
        texto, botones = armar_aviso(aviso, enlace, alias, solo_busqueda)
    if por_correo:
        # El token de apagar es otro, y no el de ver: el de ver puede no existir
        # —el fin sin coincidencias no lleva enlace— y la salida tiene que ir en
        # todos los correos, incluido ese: un aviso sin salida es peor cuanto
        # más tarda el siguiente.
        apagar = (f"{base_url.rstrip('/')}/e/"
                  f"{repo.crear_token(conn, aviso['usuario_id'], aviso['id'])}/apagar")
        baja = (f"{base_url.rstrip('/')}/b/{repo.token_de_baja(conn, aviso['suscripcion_id'])}"
                if aviso.get("suscripcion_id") is not None else None)
        mensaje = armar_correo(aviso, texto, enlace, apagar, remitente,
                               textos.PIE, baja, base_url, alias, solo_busqueda)
        resultado = transporte_correo.enviar(mensaje)
    else:
        resultado = transporte.enviar((aviso["chat_id"], texto, botones))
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

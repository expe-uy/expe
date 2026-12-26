"""El envío de los recordatorios de audiencia.

La persona pidió «Recordármela» —una semana, un día o una hora antes, combinables— y `audiencias_db.recordar` dejó una fila en `recordatorios_audiencia` con la hora
de envío en hora de Montevideo. Este módulo las manda, y es lo que hace cierta la promesa «te lo recordaremos» (`scripts/promesas.py`).

Por el canal del aviso: a todos los destinos verificados y no bloqueados de la persona, como los demás avisos. Telegram sin el pie; el correo con el pie fijo y la baja.

Lo que manda: el alias, la fecha y la hora, la fecha de la resolución que la citó (que es lo que la persona verifica), si después hubo otra y de qué fecha, el juzgado
(nombre, dirección, mapa y teléfono, si la tabla de sedes los tiene), el número de expediente y el enlace a la resolución. NUNCA
la carátula ni el texto de nada (R2), ni nada del expediente en el asunto o la primera línea.

Dos decisiones que cambian qué pasa cuando algo falla, y se escriben acá:
  - **Un recordatorio que llega tarde no se manda**: «mañana» dicho dos días después es peor que nada. Cada tipo tiene su vida (`politicas.VIDA_RECORDATORIO_AUDIENCIA`); lo que la
    pasa se BORRA y se cuenta (`RECORDATORIOS_AUDIENCIA_VENCIDOS`), y el resumen diario lo muestra con alerta: sin eso, un sender caído no dejaría ningún rastro de lo que no mandó.
  - **Al menos una vez, no a lo sumo una**: se marca enviado DESPUÉS de mandar. Si el proceso muere en el medio, el próximo pase lo repite. Para una audiencia, uno de más es mejor
    que uno de menos.

El sello es POR DESTINO:`destinos_enviados` guarda por dónde ya salió, y a ese destino no se le vuelve a mandar. `enviado_at` se pone
recién cuando ningún destino quedó con una falla blanda, así que si Telegram salió y el correo falló, el correo se reintenta en la pasada
siguiente y Telegram no se repite. Un destino bloqueado, o sin transporte o sin remitente, no deja pendiente al recordatorio: reintentarlo
no lo arregla.
"""
import logging
from datetime import datetime, timedelta

import errores
import juzgados
import metricas
import politicas
import textos
from sender import repositorio as repo
from sender import transporte as mod_transporte

log = logging.getLogger("sender.recordatorios")

_VIDA = ("case r.antes when 'semana' then %s::interval when 'dia' then %s::interval else %s::interval end")


def descartar_vencidos(conn, ahora):
    """Borra los recordatorios a los que ya se les pasó la hora útil y devuelve cuántos. Nunca se mandan."""
    v = politicas.VIDA_RECORDATORIO_AUDIENCIA
    # Solo se cuentan los de una suscripción ACTIVA. Quien se dio de baja con un recordatorio pedido no deja uno «que no salió a
    # tiempo»: en el resumen sería una ALERTA falsa que manda a revisar un sender sano. Se borran igual.
    filas = conn.execute(
        f"""delete from recordatorios_audiencia r where r.enviado_at is null and r.enviar_at + ({_VIDA}) < %s
            returning (select s.activa from suscripciones s where s.id = r.suscripcion_id), cardinality(r.destinos_enviados) > 0""",
        (v["semana"], v["dia"], v["hora"], ahora)).fetchall()
    # El que salió por un canal y no por otro no es un recordatorio «que no salió»: ya se contó como enviado. Su canal
    # que falló deja su línea, y la falla de SES ya la cuenta `SES_FALLAS_API`.
    n = sum(1 for (activa, salio) in filas if activa and not salio)
    a_medias = sum(1 for (activa, salio) in filas if activa and salio)
    if n:
        metricas.contar(conn, ahora.date(), metricas.RECORDATORIOS_AUDIENCIA_VENCIDOS, n)
        log.warning("recordatorios de audiencia vencidos sin mandar: %d", n)
    if a_medias:
        log.warning("recordatorios de audiencia vencidos con algún canal sin salir: %d", a_medias)
    return n


def _siguiente(conn, ahora, ya):
    """UN recordatorio vencido de hora (y sus datos), trabado para que otro proceso no lo tome a la vez; None si no hay."""
    return conn.execute(
        """select r.id, r.antes, a.fecha, a.hora, a.anio_inferido, a.decreto_fecha,
                  s.id as suscripcion_id, s.alias, s.usuario_id, x.sede, x.iue, a.uid, r.destinos_enviados
             from recordatorios_audiencia r
             join audiencias a on a.id = r.audiencia_id
             join suscripciones s on s.id = r.suscripcion_id
             join expedientes x on x.id = s.expediente_id
            where r.enviado_at is null and r.enviar_at <= %s and s.activa and a.fecha >= %s
              and r.id <> all(%s)
            order by r.enviar_at, r.id limit 1
              for update of r skip locked""",
        (ahora, ahora.date(), list(ya))).fetchone()


def _destinos(conn, usuario_id):
    return conn.execute(
        "select id, tipo, valor, ultimo_msg_at from destinos where usuario_id = %s and verificado_at is not null "
        "and bloqueado_at is null order by id", (usuario_id,)).fetchall()


def _decreto_que_cito(conn, suscripcion_id, decreto_fecha):
    """El número de la resolución de `decreto_fecha` en el expediente de la suscripción, si es UNA sola; si no, None."""
    numeros = [r[0] for r in conn.execute(
        """select distinct m.decreto from movimientos m join suscripciones s on s.expediente_id = m.expediente_id
            where s.id = %s and m.fecha = %s and coalesce(m.decreto, '') <> ''""", (suscripcion_id, decreto_fecha)).fetchall()]
    return numeros[0] if len(numeros) == 1 else None


def _resoluciones_despues(conn, suscripcion_id, decreto_fecha):
    """(cuántas resoluciones hay en el expediente con fecha posterior a `decreto_fecha`, la fecha de la última). Las del mismo
    día no cuentan: el Poder Judicial no da la hora y no se sabe si son de antes o de después de la que citó."""
    n, ultima = conn.execute(
        """select count(distinct m.decreto), max(m.fecha) from movimientos m join suscripciones s on s.expediente_id = m.expediente_id
            where s.id = %s and m.fecha > %s and coalesce(m.decreto, '') <> ''""", (suscripcion_id, decreto_fecha)).fetchone()
    return (n, ultima)


def _juzgado(conn, sede, ahora):
    """La ficha del juzgado del expediente, o None. Nunca frena el recordatorio: si falla, sale sin el juzgado."""
    try:
        return juzgados.ficha(conn, ahora.date(), sede=sede)
    except Exception as e:
        errores.loguear(log, "recordatorio sin el juzgado", e)
        return None


def _mandar(conn, fila, transportes, base_url, remitente, ahora):
    """Manda un recordatorio a cada destino entregable por el que todavía no salió.

    Devuelve `(los destinos por los que salió en esta pasada, cuántos fallaron blando)`."""
    (_id, antes, fecha, hora, inferido, decreto_fecha, suscripcion_id, alias, usuario_id, sede, iue, uid, ya_salio) = fila
    faltan = [d for d in _destinos(conn, usuario_id) if d[0] not in set(ya_salio)]
    if not faltan:
        return [], 0
    despues = _resoluciones_despues(conn, suscripcion_id, decreto_fecha)
    aud = {"fecha": fecha, "hora": hora, "decreto_fecha": decreto_fecha, "despues": despues}
    # «Ver la resolución» abre la resolución que citó a la audiencia (`/v/<token>/decreto/<n>`), no la lista.
    # El número sale del movimiento de ese día: `audiencias.decreto` no se llena nunca (R2). Si ese día hay más de una resolución, o
    # ninguna registrada, no se adivina: va a la lista de resoluciones (`/decretos`), con la que citó entre ellas. Si después hubo
    # otra, también va a la lista: el texto le pide leer la nueva, y ahí están las dos.
    numero = None if despues[0] else _decreto_que_cito(conn, suscripcion_id, decreto_fecha)
    token = repo.crear_token(conn, suscripcion_id, "vista", ahora + timedelta(days=politicas.TOKEN_VISTA_DIAS))
    raiz = f"{base_url.rstrip('/')}/v/{token}"
    enlace = raiz + (f"/decreto/{numero}" if numero else "/decretos")
    agendar = f"{raiz}/audiencia/{uid}.ics"
    # El juzgado va en el cuerpo (nombre, dirección y teléfono): el de una hora antes llega a la pantalla bloqueada, y quien
    # no abre el enlace tiene que saber a dónde ir. Sin datos de la sede, el nombre de la sede; sin sede, nada.
    juzgado = juzgados.datos_aviso(_juzgado(conn, sede, ahora), textos, sede)
    mapa = juzgado["mapa"] if juzgado else None
    texto = textos.audiencia_recordatorio(antes, alias, aud, iue, juzgado, mapa, agendar, enlace, correo=True)
    texto_telegram = textos.con_asunto(textos.audiencia_recordatorio_asunto(antes, hora),
                                       textos.audiencia_recordatorio(antes, alias, aud, iue, juzgado))
    botones = textos.botones_audiencia(mapa, agendar, enlace)
    salieron, blandas = [], 0
    for destino_id, tipo, valor, ultimo_msg_at in faltan:
        transp = transportes.get(tipo)
        if transp is None:
            log.warning("recordatorio sin transporte para %s", tipo)
            continue
        if tipo == "telegram":
            from sender import envio  # Perezoso: `envio` importa este módulo al cargarse (ciclo de imports)
            envio.esperar_turno("telegram", ultimo_msg_at)
            mensaje = (valor, texto_telegram, botones)
        else:
            if not remitente:
                continue
            link_baja = f"{base_url.rstrip('/')}/b/{repo.token_de_baja(conn, suscripcion_id)}"
            # El enlace de baja visible (además de la cabecera `List-Unsubscribe`): quien lo lee en un lector de pantalla o en un cliente que
            # esconde las cabeceras tiene que poder dejar de recibirlo desde el propio correo, como en los avisos de movimiento.
            mensaje = mod_transporte.armar_mensaje(remitente, valor, textos.audiencia_recordatorio_asunto(antes, hora),
                                                   f"{texto}\n\n{textos.FIRMA_CORREO}\n\n{textos.BAJA.format(link_baja=link_baja)}\n\n{textos.PIE}", link_baja)
        resultado = transp.enviar(mensaje)
        if not resultado.ok and tipo == "email":
            # El mismo contador que el aviso de movimiento (`envio.procesar`).
            metricas.contar(conn, ahora.date(), metricas.SES_FALLAS_API)
        repo.marcar_ultimo_mensaje(conn, destino_id)
        if resultado.ok:
            salieron.append(destino_id)
        elif resultado.permanente and resultado.bloquea:
            log.warning("destino %s bloqueado: %s", destino_id, resultado.error)
            repo.bloquear_destino(conn, destino_id)
        else:
            blandas += 1
            log.info("recordatorio no salió (%s): %s", tipo, resultado.error)
    return salieron, blandas


def correr(conn, transportes, base_url, remitente, ahora=None, limite=politicas.MAX_ENVIOS_POR_CORRIDA):
    """Todos los recordatorios que ya vencieron, uno por vez y cada uno en su transacción. Un recordatorio que revienta no frena a los demás.

    Devuelve `{"enviados": n, "vencidos": n, "sin_salir": n, "error": n}`."""
    ahora = ahora or datetime.now(politicas.TZ)
    total = {"enviados": 0, "vencidos": descartar_vencidos(conn, ahora), "sin_salir": 0, "error": 0}
    ya = {0}
    for _ in range(limite):
        try:
            with conn.transaction():
                fila = _siguiente(conn, ahora, ya)
                if fila is None:
                    break
                ya.add(fila[0])
                antes_salio = bool(fila[-1])
                salieron, blandas = _mandar(conn, fila, transportes, base_url, remitente, ahora)
                if salieron:
                    conn.execute("update recordatorios_audiencia set destinos_enviados = destinos_enviados || %s::bigint[] where id = %s",
                                 (salieron, fila[0]))
                if (antes_salio or salieron) and not blandas:
                    conn.execute("update recordatorios_audiencia set enviado_at = %s where id = %s", (ahora, fila[0]))
                if salieron and not antes_salio:
                    # Se cuenta una vez por recordatorio, cuando sale por el primer canal.
                    metricas.contar(conn, ahora.date(), metricas.RECORDATORIOS_AUDIENCIA_ENVIADOS)
                    total["enviados"] += 1
                if blandas or not (antes_salio or salieron):
                    total["sin_salir"] += 1  # Sin destino o con un canal caído: queda pendiente hasta que se le pase la vida
        except Exception as e:
            errores.loguear(log, "recordatorio de audiencia falló", e)
            total["error"] += 1
    return total

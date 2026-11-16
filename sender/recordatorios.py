"""El envío de los recordatorios de audiencia.

La persona pidió «Recordármela» —una semana, un día o una hora antes, combinables— y `audiencias_db.recordar` dejó una fila en `recordatorios_audiencia` con la hora
de envío en hora de Montevideo. Este módulo las manda, y es lo que hace cierta la promesa «te lo recordaremos» (`scripts/promesas.py`).

Por el canal del aviso: a todos los destinos verificados y no bloqueados de la persona, como los demás avisos. Telegram sin el pie; el correo con el pie fijo y la baja.

Lo que manda: el alias, la fecha y la hora, la fecha de la resolución que la citó (que es lo que la persona verifica) y el enlace a la resolución. NUNCA la IUE, la carátula ni el
texto de nada (R1, R2).

Dos decisiones que cambian qué pasa cuando algo falla, y se escriben acá:
  - **Un recordatorio que llega tarde no se manda**: «mañana» dicho dos días después es peor que nada. Cada tipo tiene su vida (`politicas.VIDA_RECORDATORIO_AUDIENCIA`); lo que la
    pasa se BORRA y se cuenta (`RECORDATORIOS_AUDIENCIA_VENCIDOS`), y el resumen diario lo muestra con alerta: sin eso, un sender caído no dejaría ningún rastro de lo que no mandó.
  - **Al menos una vez, no a lo sumo una**: se marca enviado DESPUÉS de mandar. Si el proceso muere en el medio, el próximo pase lo repite. Para una audiencia, uno de más es mejor
    que uno de menos.
"""
import logging
from datetime import datetime, timedelta

import errores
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
            returning (select s.activa from suscripciones s where s.id = r.suscripcion_id)""",
        (v["semana"], v["dia"], v["hora"], ahora)).fetchall()
    n = sum(1 for (activa,) in filas if activa)
    if n:
        metricas.contar(conn, ahora.date(), metricas.RECORDATORIOS_AUDIENCIA_VENCIDOS, n)
        log.warning("recordatorios de audiencia vencidos sin mandar: %d", n)
    return n


def _siguiente(conn, ahora, ya):
    """UN recordatorio vencido de hora (y sus datos), trabado para que otro proceso no lo tome a la vez; None si no hay."""
    return conn.execute(
        """select r.id, r.antes, a.fecha, a.hora, a.anio_inferido, a.decreto_fecha,
                  s.id as suscripcion_id, s.alias, s.usuario_id
             from recordatorios_audiencia r
             join audiencias a on a.id = r.audiencia_id
             join suscripciones s on s.id = r.suscripcion_id
            where r.enviado_at is null and r.enviar_at <= %s and s.activa and a.fecha >= %s
              and r.id <> all(%s)
            order by r.enviar_at, r.id limit 1
              for update of r skip locked""",
        (ahora, ahora.date(), list(ya))).fetchone()


def _destinos(conn, usuario_id):
    return conn.execute(
        "select id, tipo, valor, ultimo_msg_at from destinos where usuario_id = %s and verificado_at is not null "
        "and bloqueado_at is null order by id", (usuario_id,)).fetchall()


def _mandar(conn, fila, transportes, base_url, remitente, ahora):
    """Manda un recordatorio a cada destino entregable. Devuelve cuántos salieron."""
    (_id, antes, fecha, hora, inferido, decreto_fecha, suscripcion_id, alias, usuario_id) = fila
    aud = {"fecha": fecha, "hora": hora, "decreto_fecha": decreto_fecha}
    # «Ver la resolución» va a `/v/<token>/decretos`, la misma ruta que arma `telegram.adaptador._enlace_vista`: el token de vista
    # sin envío, solo, abre la página del expediente y no la resolución.
    enlace = (f"{base_url.rstrip('/')}/v/" + repo.crear_token(conn, suscripcion_id, "vista", ahora + timedelta(days=politicas.TOKEN_VISTA_DIAS))
              + "/decretos")
    # En Telegram la dirección va en un botón de URL y no escrita (el lector de pantalla deletrea unos 40 caracteres aleatorios); el correo sí la lleva escrita.
    texto = textos.audiencia_recordatorio(antes, alias, aud, enlace)
    texto_telegram = textos.audiencia_recordatorio(antes, alias, aud)
    salieron = 0
    for destino_id, tipo, valor, ultimo_msg_at in _destinos(conn, usuario_id):
        transp = transportes.get(tipo)
        if transp is None:
            log.warning("recordatorio sin transporte para %s", tipo)
            continue
        if tipo == "telegram":
            from sender import envio  # Perezoso: `envio` importa este módulo al cargarse (ciclo de imports)
            envio.esperar_turno("telegram", ultimo_msg_at)
            mensaje = (valor, texto_telegram, [[{"text": textos.BOTON_VER_RESOLUCION_RECORDATORIO, "url": enlace}]])
        else:
            if not remitente:
                continue
            link_baja = f"{base_url.rstrip('/')}/b/{repo.token_de_baja(conn, suscripcion_id)}"
            # El enlace de baja visible (además de la cabecera `List-Unsubscribe`): quien lo lee en un lector de pantalla o en un cliente que
            # esconde las cabeceras tiene que poder dejar de recibirlo desde el propio correo, como en los avisos de movimiento.
            mensaje = mod_transporte.armar_mensaje(remitente, valor, textos.AUDIENCIA_RECORDATORIO_ASUNTO,
                                                   f"{texto}\n\n{textos.FIRMA_CORREO}\n\n{textos.BAJA.format(link_baja=link_baja)}\n\n{textos.PIE}", link_baja)
        resultado = transp.enviar(mensaje)
        repo.marcar_ultimo_mensaje(conn, destino_id)
        if resultado.ok:
            salieron += 1
        elif resultado.permanente and resultado.bloquea:
            log.warning("destino %s bloqueado: %s", destino_id, resultado.error)
            repo.bloquear_destino(conn, destino_id)
        else:
            log.info("recordatorio no salió (%s): %s", tipo, resultado.error)
    return salieron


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
                if _mandar(conn, fila, transportes, base_url, remitente, ahora):
                    conn.execute("update recordatorios_audiencia set enviado_at = %s where id = %s", (ahora, fila[0]))
                    metricas.contar(conn, ahora.date(), metricas.RECORDATORIOS_AUDIENCIA_ENVIADOS)
                    total["enviados"] += 1
                else:
                    total["sin_salir"] += 1  # Sin destino o con el canal caído: queda pendiente hasta que se le pase la vida
        except Exception as e:
            errores.loguear(log, "recordatorio de audiencia falló", e)
            total["error"] += 1
    return total

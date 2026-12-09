#!/usr/bin/env python3
"""
Worker de chequeo.

Proceso aparte del web, disparado por cron o systemd timer. Los cuatro pasos:

  1. Toma las IUEs distintas con suscripción activa, deduplicadas.
  2. Consulta el WS del PJ con pausa entre requests.
  3. Escribe los movimientos nuevos.
  4. Encola envíos agrupados por día.

Lo que este proceso NO hace: mandar. La cola de envío va separada del
scraping, así que si Telegram o el proveedor de mail fallan se reintenta el
envío sin volver a consultar al PJ.

Uso:
    DATABASE_URL=postgresql://... python3 -m worker.chequeo
"""

import argparse
import logging
import os
import sys
import time
from datetime import datetime

import psycopg
import requests

import fuentes_pj
import maquina
import metricas
import politicas

import abogados
import audiencia_decreto
import audiencias_db
import lenguaje
from scripts import consulta_expedientes as pj
from scripts.movimientos import clasificar
from worker import reglas
from worker import repositorio as repo

log = logging.getLogger("worker.chequeo")

# Un tipo desconocido avisa en los tres niveles, MENOS incluido.
# Eso sostiene el nivel solo si el vocabulario nuevo se clasifica rápido: si un
# tipo frecuente de trámite interno queda sin clasificar, los usuarios de MENOS
# pasan de unos pocos mensajes por mes a varios sin haber tocado nada, y se dan de
# baja. Pasado cualquiera de estos dos umbrales hay que clasificarlo a mano.
ALERTA_VECES = 5
ALERTA_EXPEDIENTES = 3

# User-Agent identificable, para que un eventual bloqueo por IP
# sea una conversación y no un portazo. Se pisa la constante del cliente del PJ
# en vez de tocarlo: ese archivo tiene el SOAPAction verificado y no se edita
# para esto.
USER_AGENT = os.environ.get(
    "PJ_USER_AGENT",
    "ExpeUY/0.1 (+https://expe.com.uy; contacto@expe.com.uy)",
)


def identificar_user_agent():
    """Pone el User-Agent identificable en el cliente del PJ.

    Lo llaman los tres procesos que le piden algo al PJ: el worker, la web y el
    bot. Los tres, porque el correo a División Tecnología dice que nos
    identificamos en todas las consultas.
    """
    pj.HEADERS_BASE["User-Agent"] = USER_AGENT
    # Con el Poder Judicial inventado pedido (`pj_inventado.py`), un proceso fuera del banco no arranca, y lo dice. Sin la variable,
    # `pj_inventado` no se importa.
    if os.environ.get("EXPE_PJ_INVENTADO") == "1":
        import pj_inventado
        motivo = pj_inventado.motivo_de_negarse()
        if motivo:
            raise SystemExit(motivo)
        log.warning("Poder Judicial INVENTADO: ninguna consulta sale a la red")


def encolar(conn, expediente_id, tipos_nuevos, fecha_lote):
    """Paso 4. Un envío por suscripción, por canal, por día.

    El filtro por nivel se resuelve acá y no en SQL porque el diccionario de
    tipos vive en Python. La agrupación diaria la garantiza el unique de la
    tabla, no este código.
    """
    encolados = 0
    for fila in repo.destinos_a_avisar(conn, expediente_id):
        if not any(reglas.avisa(t, fila["nivel"]) for t in tipos_nuevos):
            continue
        if repo.encolar_envio(conn, fila["suscripcion_id"], fila["destino_id"],
                              fecha_lote, repo.MOTIVO_MOVIMIENTO):
            encolados += 1
    return encolados


# Los dos estados que dejan a la persona sin ver su expediente, con el motivo
# de aviso que le corresponde a cada uno. Son casos distintos y NO comparten
# texto: uno dice que dejó de aparecer, el otro que dejó de poder consultarse.
# Usar el mismo para los dos sería afirmar algo falso en la mitad de los casos.
MOTIVO_POR_ESTADO = {
    reglas.ESTADO_NO_ESTA: repo.MOTIVO_DESAPARICION,
    reglas.ESTADO_RESERVA: repo.MOTIVO_RESERVA,
}


def avisar_dejo_de_verse(conn, exp, estado, fecha_lote):
    """El expediente dejó de poder verse. Se avisa UNA vez y no se da de baja.

    Cubre los dos estados que producen el mismo silencio por causas distintas:

    - `NO SE ENCUENTRA`: lo más probable no es que el expediente haya
      terminado, sino que haya migrado a un sistema que todavía no podemos
      consultar.
    - `MANTIENE RESERVA`: el expediente está y dejó de ser público. Suele
      querer decir que se puso más serio, no menos.

    No darlo de baja es lo importante en los dos: darlo de baja convertiría
    una limitación nuestra en una pérdida de la persona.

    Y avisar es obligatorio por lo mismo que cualquier falla silenciosa: si callamos, la
    persona deja de recibir avisos y eso es indistinguible de un expediente
    que no se mueve. Deja de enterarse, y no se entera de que dejó de
    enterarse.

    `estado_avisado_at` es el candado. Sin él saldría en cada corrida, o sea
    en cada pasada del worker.

    INCIERTO, y no se puede probar sin un expediente que pase a reserva: no
    sabemos si el WS devuelve `MANTIENE RESERVA` o `NO SE ENCUENTRA` cuando un
    expediente que era público pasa a tener reserva. Si devolviera lo segundo,
    la persona recibiría el texto de desaparición, que en ese caso es falso.
    Es una pregunta para el abogado, y se registra en el log para
    aprenderlo de producción: si en meses de uso nunca aparece un
    `MANTIENE RESERVA`, la respuesta es que devuelve el otro.
    """
    motivo = MOTIVO_POR_ESTADO.get(estado)
    if motivo is None or exp["estado_avisado_at"] is not None:
        return 0

    encolados = 0
    for fila in repo.destinos_a_avisar(conn, exp["id"]):
        if repo.encolar_envio(conn, fila["suscripcion_id"], fila["destino_id"],
                              fecha_lote, motivo):
            encolados += 1
    # Se marca aunque no haya encolado nada: si no hay destinos entregables,
    # tampoco los va a haber en la próxima corrida, y reintentar sería mirar
    # la misma lista vacía en cada corrida, para siempre.
    repo.marcar_estado_avisado(conn, exp["id"])
    metricas.contar(conn, fecha_lote, metricas.POR_ESTADO[motivo])
    log.info("%s: %s (%s), %d avisos encolados",
             exp["iue"], motivo, estado, encolados)
    return encolados


def registrar_desconocidos(conn, iue, nuevos):
    # Se cuentan los movimientos NUEVOS, no los de la respuesta.
    # El WS devuelve el expediente entero en cada consulta, así que contar
    # sobre la respuesta sumaría los mismos movimientos en cada corrida y
    # los umbrales de alerta se dispararían por el paso del tiempo.
    for mov in nuevos:
        if clasificar(mov["tipo"]).get("conocido"):
            continue
        veces, distintos = repo.registrar_tipo_desconocido(conn, mov["tipo"])
        if veces > ALERTA_VECES or distintos > ALERTA_EXPEDIENTES:
            log.warning(
                "tipo desconocido %r: %d apariciones en %d expedientes. "
                "Clasificar y agregar al diccionario, o MENOS se degrada.",
                mov["tipo"], veces, distintos)
        else:
            log.info("%s: tipo desconocido %r: %d apariciones en %d "
                     "expedientes", iue, mov["tipo"], veces, distintos)


def incorporar(conn, expediente_id, iue, filas, fecha_lote, primera):
    """Pasos 3 y 4 sobre lo que trajo UNA consulta: guarda los movimientos,
    registra los tipos desconocidos de los nuevos y encola el aviso.

    La comparten el worker (`procesar`) y el alta de un expediente que otra
    persona ya seguía (`bot/repositorio.alta`). Dos copias serían dos
    ideas de qué es "nuevo", y la del alta se tragaría el aviso de la primera
    persona.

    El orden es parte del contrato: movimientos, tipos, envíos. El expediente
    se actualiza DESPUÉS, afuera de esta función, en el worker y en el alta.
    Con el mismo orden de locks en los dos lados, un alta y una corrida
    cruzadas se esperan en vez de trabarse.

    Devuelve (nuevos, encolados).
    """
    nuevos = repo.guardar_movimientos(conn, expediente_id, filas,
                                      historico=primera)
    registrar_desconocidos(conn, iue, nuevos)
    encolados = 0 if primera else encolar(
        conn, expediente_id, [m["tipo"] for m in nuevos], fecha_lote)
    return nuevos, encolados


def leer_audiencias(conn, session, exp, nuevos, fecha_lote, pausa=pj.PAUSA, dormir=time.sleep):
    """La audiencia que cita cada resolución nueva, guardada (solo fecha y hora) para que el aviso la diga.

    Corre DESPUÉS de encolar, en su propia transacción por resolución: **la audiencia nunca frena ni demora el aviso**. Si
    leer el texto falla, tarda más que `SEGUNDOS_DECRETO_DEL_AVISO` o no dice una fecha clara, no se guarda nada y el aviso
    sale sin la línea, como antes. El texto vive en memoria y no se guarda ni se loguea (R2). Nunca lanza. Devuelve cuántas
    audiencias quedaron guardadas."""
    # Import acá y no arriba: `web.decreto` es de la página, y el worker lo usa solo en este camino.
    from web import decreto as mod_decreto
    iue = exp["iue_original"] or exp["iue"]
    con_decreto = [m for m in nuevos if reglas.tiene_texto_detras(m)]
    guardadas = 0
    for i, m in enumerate(con_decreto[:politicas.MAX_DECRETOS_DEL_AVISO]):
        if i:
            dormir(pausa)  # La misma pausa entre pedidos al Poder Judicial que entre expedientes.
        try:
            res = mod_decreto.traer(session, iue, m["decreto"].strip(), timeout=politicas.SEGUNDOS_DECRETO_DEL_AVISO)
            with conn.transaction():
                metricas.contar(conn, fecha_lote, metricas.PEDIDOS_PJ)
            if res.estado != mod_decreto.OK:
                continue
            aud = audiencia_decreto.extraer(res.texto, m["fecha"])
            if aud is None:
                continue
            with conn.transaction():
                g = audiencias_db.guardar(conn, exp["id"], aud, None, m["fecha"], fecha_lote)
                if g is None:
                    continue
                guardadas += 1
                if aud.hora is None and g["nueva"]:
                    metricas.contar(conn, fecha_lote, metricas.AUDIENCIA_SIN_HORA)
        except Exception as e:
            # Solo la clase: el mensaje puede traer el texto (R2) o valores de la base.
            log.warning("%s: la audiencia de la resolución %s no se leyó: %s", exp["iue"], m["decreto"], type(e).__name__)
    if len(con_decreto) > politicas.MAX_DECRETOS_DEL_AVISO:
        log.info("%s: %d resoluciones nuevas; se leyeron %d para la audiencia del aviso",
                 exp["iue"], len(con_decreto), politicas.MAX_DECRETOS_DEL_AVISO)
    if guardadas:
        log.info("%s: %d audiencias leídas para el aviso", exp["iue"], guardadas)
    return guardadas


def procesar(conn, session, exp, fecha_lote, penalizar=True, timeout=None):
    """Un expediente, en su propia transacción.

    `penalizar=False` lo usa la lectura en vivo del bot. Un fallo
    de consulta ahí NO puede subir `fallos`: el backoff es exponencial, así
    que tres lecturas con el PJ caído dejarían al expediente ocho horas sin
    chequearse por haberlo mirado. La lectura puede fallar sin consecuencias;
    el que mide la salud del WS es el worker, que consulta solo.

    `timeout` lo pasa quien tiene a alguien esperando del otro lado.
    """
    iue = exp["iue_original"] or exp["iue"]
    if os.environ.get("EXPE_PJ_INVENTADO") == "1":
        # El Poder Judicial inventado del banco solo conoce sus escenarios. Un expediente real que el banco ya seguía no es
        # «no se encuentra»: tratarlo así lo marca desaparecido y le encola el aviso. Se saltea sin tocar su estado.
        import pj_inventado
        if not pj_inventado.conoce(iue):
            log.info("%s: no es de los escenarios del Poder Judicial inventado; no se chequea", exp["iue"])
            return {"fuera_del_inventado": 1}
    # PRIMERA CORRIDA del expediente. Se calcula antes de escribir nada porque
    # marca los movimientos que entran.
    # Con su campo propio y no con `ultimo_chequeo_at` nulo: el alta con lo
    # consultado sella el historial, y lo que el PJ publica entre el alta y
    # esta corrida se avisa.
    primera = exp["historial_cargado_at"] is None
    with conn.transaction():
        # El worker y las lecturas se cuentan aparte. Sumados, los
        # segundos por expediente del resumen saldrían más bajos que los reales:
        # el tiempo medido es solo del worker.
        metricas.contar(conn, fecha_lote, metricas.EXPEDIENTES_CHEQUEADOS
                        if penalizar else metricas.LECTURAS_PJ)

    try:
        datos = pj.consultar_iue(session, pj.EP_IUE, iue, timeout=timeout)
    except Exception as e:
        # El estado de la fuente, con lo que pasó (sin IUE ni texto de nadie).
        fuentes_pj.registrar_si_puede(conn, fuentes_pj.EXPEDIENTES,
                                      fuentes_pj.clasificar_excepcion(e))
        with conn.transaction():
            metricas.contar(conn, fecha_lote, metricas.PEDIDOS_PJ,
                            getattr(e, "pedidos", 1))
        # El mensaje no trae nada del expediente: es fijo (mantenimiento, sin resultado), la posición de un XML roto,
        # o el código HTTP con la dirección del servicio, que lleva la IUE en el cuerpo y no en la URL.
        log.warning("%s: fallo de consulta: %s: %s", exp["iue"], type(e).__name__, e)
        if not penalizar:
            return {"fallos": 1}
        with conn.transaction():
            repo.registrar_fallo(conn, exp["id"])
            # Señal de salud del WS del PJ: si se cae o cambia algo, se ve en
            # el resumen del día siguiente y no por un usuario que reclama.
            metricas.contar(conn, fecha_lote, metricas.FALLOS_WS)
        return {"fallos": 1}

    fuentes_pj.registrar_si_puede(conn, fuentes_pj.EXPEDIENTES, fuentes_pj.OK)
    with conn.transaction():
        metricas.contar(conn, fecha_lote, metricas.PEDIDOS_PJ,
                        (datos or {}).get("pedidos", 1))
    crudo = (datos or {}).get("estado") or ""
    estado = reglas.clasificar_estado(crudo)

    if estado != reglas.ESTADO_OK:
        if crudo != exp["estado"]:
            log.info("%s: estado %s -> %s", exp["iue"], exp["estado"], crudo)
        with conn.transaction():
            # Sin datos no es silencioso: si el PJ cambia algo, los avisos paran,
            # y esto es lo que lo cuenta. La normalización cubre lo que previmos;
            # el conteo cubre lo que no.
            # Solo el worker: la proporción del resumen es por corrida, y una
            # lectura repetiría la misma consulta.
            if penalizar:
                metricas.contar(conn, fecha_lote, metricas.SIN_DATOS)
            if estado is None:
                # Un estado que no conocemos. Es LA señal de que el PJ cambió
                # algo, y se cuenta aparte de la reserva y la desaparición,
                # que son estados esperados. El literal va al log: no es dato
                # de nadie, es vocabulario del sistema del PJ.
                if penalizar:
                    metricas.contar(conn, fecha_lote, metricas.ESTADOS_DESCONOCIDOS)
                log.warning("%s: el WS devolvió un estado que no conozco: %r",
                            exp["iue"], crudo)
            repo.actualizar_expediente(conn, exp["id"], crudo, None, None,
                                       visible=False)
            avisados = avisar_dejo_de_verse(conn, exp, estado, fecha_lote)
        return {"sin_datos": 1, "dejo_de_verse": avisados}

    movimientos = datos.get("movimientos") or []
    filas = reglas.filas_de(movimientos)

    with conn.transaction():
        nuevos, encolados = incorporar(conn, exp["id"], exp["iue"], filas,
                                       fecha_lote, primera)

        # El lenguaje de los tipos de movimiento nuevos (nombres de oficinas, nunca de personas). Suma una FUENTE DISTINTA solo la primera vez que se mira el expediente: dos lotes
        # del mismo expediente son una misma fuente, y si no el umbral de cinco se alcanzaría con un solo expediente. Apagado, no hace nada.
        if nuevos:
            lenguaje.registrar_seguro(conn, " . ".join(m["tipo"] for m in nuevos), "movimientos", bool(primera), hoy=fecha_lote)

        # Se guarda lo que la consulta ya trajo. El total viene
        # en la misma respuesta: sin él no podríamos
        # decirle a la persona un número que coincidiera con la web del PJ,
        # porque `count(*)` de `movimientos` cuenta menos (los que comparten
        # hash se colapsan).
        repo.actualizar_expediente(
            conn,
            exp["id"],
            estado,
            reglas.sede_actual(movimientos),
            max((f[0] for f in filas), default=None),
            iue_original=datos.get("iue_consultada"),
            totales=len(movimientos),
            origen=(datos.get("origen") or "").strip() or None,
            historial_cargado=True,
        )

        # La brecha entre lo que el WS devuelve y lo que guardamos, partida en
        # dos diferencias distintas:
        # - REPETIDOS: la misma oficina dos veces el mismo día. Se guardan las dos
        # (la ocurrencia entra al hash desde la segunda); lo que se cuenta es
        # cuántas veces pasa, que es un hecho del PJ.
        # - SIN FECHA: movimientos cuya fecha no se pudo leer. No se guardan
        # ni se avisan: es el WS devolviendo algo que no entendemos.
        # No se cuentan acá: se devuelven, y `correr` guarda el máximo del día
        # de una corrida. El WS devuelve el expediente entero en cada consulta,
        # así que sumarlos en el día mediría cuántas veces se consultó.
        repetidos = sum(1 for f in filas if f[6] > 1)
        sin_fecha = len(movimientos) - len(filas)
        if sin_fecha:
            log.warning("%s: %d movimientos con fecha ilegible: no se guardan "
                        "ni se avisan", exp["iue"], sin_fecha)

        # El campo `vencimiento` viene vacío, y de eso sale
        # que "el sistema no dice de quién es un plazo". Si algún
        # día empieza a venir con contenido, eso cambia el producto y hoy no
        # nos enteraríamos: el campo se lee, se descarta y nadie lo mira.
        con_vencimiento = sum(1 for m in movimientos
                              if (m.get("vencimiento") or "").strip())
        if con_vencimiento:
            log.warning("%s: %d movimientos traen `vencimiento`: revisar qué trae",
                        exp["iue"], con_vencimiento)

        # No se encola nada en la primera corrida. Además, los movimientos
        # quedan marcados `historico`: no alcanza con no avisar hoy, porque el
        # lote se define por `visto_at` y la primera corrida sella el historial
        # entero con la fecha de hoy. Sin la marca, el primer aviso REAL del
        # mismo día arrastraría el historial entero.
        # El encolado está en `incorporar`, antes de `actualizar_expediente`: es
        # el orden de locks que comparte con el alta.
        if primera:
            log.info("%s: primera corrida, %d movimientos registrados sin avisar",
                     exp["iue"], len(nuevos))

    if nuevos and not primera:
        log.info("%s: %d movimientos nuevos, %d envíos encolados",
                 exp["iue"], len(nuevos), encolados)
        # Con el aviso ya encolado. Solo el worker: una lectura del bot tiene a alguien esperando.
        if penalizar:
            leer_audiencias(conn, session, exp, nuevos, fecha_lote)

    # Los abogados vuelven en memoria y no se guardan. Vienen en la misma
    # respuesta que la carátula, así que no cuestan un pedido; lo que no pueden
    # es quedar en ninguna tabla, porque son nombres de terceros que no son
    # usuarios del sistema (`tests/test_garantias.py`). Los devuelve para que
    # una lectura que la persona pidió pueda mostrarlos y descartarlos.
    return {"ok": 1, "movimientos_nuevos": len(nuevos), "encolados": encolados,
            "repetidos": repetidos, "sin_fecha": sin_fecha,
            "con_vencimiento": con_vencimiento,
            "abogados": abogados.de(datos),
            # La carátula, por el mismo camino: la página del expediente con token la muestra y la descarta.
            "caratula": (datos or {}).get("caratula") or ""}


def correr(conn, session, limite, pausa):
    # El día es siempre el de Montevideo, no el del server: si el worker
    # corre en São Paulo o en UTC, el corte diario tiene que seguir siendo el
    # del usuario, o dos corridas de la misma noche caen en lotes distintos.
    fecha_lote = datetime.now(politicas.TZ).date()

    # Que hubo corrida se registra ANTES de mirar si hay algo que hacer. Una
    # corrida sin expedientes es un día tranquilo; que no haya corrida es que
    # el timer no disparó, y sin esto las dos serían la misma fila de ceros.
    metricas.contar(conn, fecha_lote, metricas.CORRIDAS_WORKER)

    # Uno de más, para saber si quedan afuera. Los
    # que no entran en el tope esperan a la corrida siguiente y van primeros,
    # porque se eligen por chequeo más viejo: nadie queda último siempre. Pero
    # que queden afuera SE CUENTA: un tope que corta sin que nadie lo vea deja
    # expedientes sin chequear con la misma cara que uno quieto.
    # Cada dos horas (`politicas.HORAS_ENTRE_CHEQUEOS`): el timer sigue
    # disparando cada hora y la consulta pide dos horas de antigüedad, así que
    # cada expediente entra en una corrida de cada dos.
    horas = politicas.HORAS_ENTRE_CHEQUEOS
    metricas.maximo(conn, fecha_lote, metricas.WORKER_HORAS, horas)
    pendientes = repo.expedientes_a_chequear(conn, limite + 1, horas)
    if len(pendientes) > limite:
        pendientes = pendientes[:limite]
        metricas.contar(conn, fecha_lote, metricas.WORKER_CORRIDAS_INCOMPLETAS)
        log.warning("el tope de %d no alcanza: quedan expedientes para la "
                    "corrida siguiente", limite)
    log.info("%d expedientes a chequear", len(pendientes))

    total = {}
    inicio = time.monotonic()
    for i, exp in enumerate(pendientes):
        if i:
            time.sleep(pausa)
        resultado = procesar(conn, session, exp, fecha_lote)
        # Los abogados no se suman ni se loguean: `procesar` los devuelve para que una lectura que pidió
        # una persona pueda mostrarlos, y `total` va entero a `log.info`, así que sumarlos pondría nombres
        # de terceros en el log (y una tupla no se suma con un entero).
        resultado.pop("abogados", None)
        resultado.pop("caratula", None)
        for k, v in resultado.items():
            total[k] = total.get(k, 0) + v
    # Por corrida, no sumado en el día: se guarda el máximo del día
    # de lo que tuvo el padrón en una corrida, así no depende de la cadencia.
    for clave, metrica in (("repetidos", metricas.MOVIMIENTOS_REPETIDOS_MAX),
                           ("sin_fecha", metricas.MOVIMIENTOS_SIN_FECHA_MAX),
                           ("con_vencimiento", metricas.CON_VENCIMIENTO_MAX)):
        if total.get(clave):
            metricas.maximo(conn, fecha_lote, metrica, total[clave])
    # CUÁNTO TARDÓ, pausas incluidas. Dividido por los
    # expedientes chequeados da los segundos por expediente, que es lo que dice
    # hasta cuántos caben en una hora. Sin expedientes no hay nada que medir.
    if pendientes:
        metricas.contar(conn, fecha_lote, metricas.WORKER_MS,
                        int((time.monotonic() - inicio) * 1000))
    return total


def main():
    ap = argparse.ArgumentParser(description="Worker de chequeo de expedientes.")
    ap.add_argument("--limite", type=int, default=politicas.MAX_EXPEDIENTES_POR_CORRIDA,
                    help="máximo de expedientes por corrida")
    ap.add_argument("--pausa", type=float, default=pj.PAUSA,
                    help="segundos entre requests al PJ")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    # Y no corre en una instancia que no es la declarada. Es la guarda que
    # distingue una COPIA RESTAURADA: el `instance-id` de la metadata no viaja con
    # el disco. Sin la variable no frena nada (una máquina de desarrollo y el banco no la declaran).
    codigo = maquina.exigir_instancia()
    if codigo:
        return codigo

    # No hay calendario de feriados acá, y es una decisión.
    # La cadencia vive en el timer, no acá.
    # De qué días son hábiles el worker no sabe nada, y no tiene que saber.
    # La lista tentadora es la de feriados. **No se agrega.** Los feriados
    # uruguayos incluyen móviles, Semana de Turismo y la feria judicial de
    # enero, así que cualquier lista escrita a mano envejece en un año y falla
    # del peor modo posible: sigue pareciendo correcta. Un feriado que se cae
    # de la lista hace que el worker se saltee un día hábil de verdad, y eso
    # no se ve, porque un día sin avisos es indistinguible de un día sin
    # movimientos.
    # Correr igual en un feriado cuesta dos consultas al PJ que no encuentran
    # nada. Mantener la lista cuesta acordarse todos los años. Y `calendario.py`
    # existe para contarle días a la persona, que es otra cosa: ahí un error
    # se ve en la pantalla, acá se traga un aviso.
    # Quien venga a agregar la lista creyendo que optimiza: esto es lo que
    # optimiza, y esto es lo que cuesta.

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1

    identificar_user_agent()
    session = requests.Session()

    with psycopg.connect(dsn, autocommit=True) as conn:
        total = correr(conn, session, args.limite, args.pausa)

    log.info("listo: %s", total or "nada para hacer")
    return 0


if __name__ == "__main__":
    sys.exit(main())

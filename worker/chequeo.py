#!/usr/bin/env python3
"""Worker de chequeo (cron o timer): toma las IUE con suscripción activa, consulta el WS del PJ con pausa, escribe lo nuevo y
encola envíos por día. No manda: eso es del sender.
  DATABASE_URL=postgresql://... python3 -m worker.chequeo
"""

import argparse
import logging
import os
import sys
import time
import traceback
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
    """El expediente dejó de poder verse (`NO SE ENCUENTRA` o `MANTIENE RESERVA`): se avisa una vez (`estado_avisado_at`) y no se
    da de baja, porque sería una pérdida de la persona por una limitación nuestra.
    No sabemos cuál devuelve el WS cuando pasa a reserva (pregunta al abogado); queda en el log para aprenderlo.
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
    """Guarda los movimientos, registra los tipos y encola el aviso. La usan el worker y el alta de un expediente ya seguido. El
    orden (movimientos, tipos, envíos; el expediente después) es parte del contrato, para no trabarse entre sí. Devuelve
    (nuevos, encolados).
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


def _confirmar_que_no_esta(conn, session, exp, iue, datos, fecha_lote, timeout):
    """(datos, confirmado) cuando el Poder Judicial no muestra el expediente.

    Una sola respuesta puede ser una falla de un momento, y el aviso alarma. Está confirmado si ya estaba así en la
    consulta anterior. «No se encuentra» no se vuelve a preguntar en el momento: lo confirma la corrida siguiente, dos
    horas después. La reserva sí: si la segunda consulta lo trae, valen sus datos; si falla o dice otra cosa no se avisa
    y la próxima corrida lo confirma."""
    estado = reglas.clasificar_estado(datos.get("estado") or "")
    if estado not in MOTIVO_POR_ESTADO or exp["estado_avisado_at"] is not None:
        return datos, False
    if reglas.clasificar_estado(exp["estado"] or "") == estado:
        return datos, True
    if estado == reglas.ESTADO_NO_ESTA:
        return datos, False
    time.sleep(pj.PAUSA)
    try:
        otra = pj.consultar_iue(session, pj.EP_IUE, iue, timeout=timeout) or {}
    except Exception as e:
        log.warning("%s: no se pudo confirmar que no está: %s", exp["iue"], type(e).__name__)
        with conn.transaction():
            metricas.contar(conn, fecha_lote, metricas.PEDIDOS_PJ, getattr(e, "pedidos", 1))
        return datos, False
    with conn.transaction():
        metricas.contar(conn, fecha_lote, metricas.PEDIDOS_PJ, otra.get("pedidos", 1))
    segundo = reglas.clasificar_estado(otra.get("estado") or "")
    if segundo == reglas.ESTADO_OK:
        log.info("%s: la segunda consulta sí lo trajo", exp["iue"])
        return otra, False
    return datos, segundo == estado


def procesar(conn, session, exp, fecha_lote, penalizar=True, timeout=None):
    """Un expediente en su propia transacción. `penalizar=False` (lectura en vivo) no sube `fallos`, que es exponencial. `timeout`
    lo pasa quien tiene a alguien esperando.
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
    confirmado = False
    if penalizar:  # En una lectura hay alguien esperando: no pregunta dos veces ni avisa; lo confirma el worker.
        datos, confirmado = _confirmar_que_no_esta(conn, session, exp, iue, datos or {}, fecha_lote, timeout)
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
            avisados = avisar_dejo_de_verse(conn, exp, estado, fecha_lote) if confirmado else 0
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

        # La brecha entre lo que devuelve el WS y lo guardado: REPETIDOS (misma oficina el mismo día, se guardan ambos) y SIN
        # FECHA (no se guardan ni avisan). Se devuelven y `correr` guarda el máximo del día, porque el WS trae el expediente
        # entero cada vez.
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
    # Con tres disparos por día, cada corrida revisa todos: la antigüedad que se pide es menor que la separación entre ellos.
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
        try:
            resultado = procesar(conn, session, exp, fecha_lote)
        except Exception as e:
            # Un expediente que revienta no frena a los demás, y con el fallo anotado espera su turno: sin eso
            # sería siempre el primero de la cola. Solo la clase y el lugar: el mensaje puede traer la carátula (R1).
            donde = traceback.extract_tb(e.__traceback__)[-1]
            log.error("%s: el chequeo reventó: %s en %s:%s", exp["iue"], type(e).__name__,
                      os.path.basename(donde.filename), donde.lineno)
            repo.registrar_fallo(conn, exp["id"])
            resultado = {"reventados": 1}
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

    # Sin calendario de feriados, por decisión: la cadencia vive en el timer. Una lista a mano envejece y saltearse un día hábil
    # no se ve; correr en feriado cuesta dos consultas. `calendario.py` es para contarle días a la persona.

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1

    identificar_user_agent()
    session = requests.Session()

    with psycopg.connect(dsn, autocommit=True) as conn:
        total = correr(conn, session, args.limite, args.pausa)

    log.info("listo: %s", total or "nada para hacer")
    # Con 1 la unidad queda fallida y salta la alerta: los demás se chequearon, pero hay uno para mirar.
    return 1 if total.get("reventados") else 0


if __name__ == "__main__":
    sys.exit(main())

"""Lo que dice el Poder Judicial de cada edicto, precalculado, para que la persona no espere una consulta lenta: `/e/<token>/pj`
lee `edictos_pj` y, si falta, `completar` la hace en un hilo.
- Por edicto y no por persona (R8): la clave es (publicación, edicto, pregunta), sin usuario ni token.
- Sin el texto del decreto (R2) ni la dirección del PDF, que es una credencial (solo `HAY_PDF`).
- `sin_datos` (el PJ no lo tiene) se muestra; `error` (no se pudo consultar) se reintenta.
Los topes son de la página (`topes` y la ruta).
"""

import logging
import threading
import time

import consulta_edictos
import metricas
import politicas
import resultado_edictos
import ventanilla
from resultado_edictos import JUZGADO, MEDIOS

log = logging.getLogger("expe.precalculo_edictos")

OK, SIN_DATOS, ERROR, CONSULTANDO = "ok", "sin_datos", "error", "consultando"

# Lo que se guarda en lugar de la dirección del PDF: la página solo necesita
# saber si hay documento para ofrecerlo (`Consulta.direccion_pdf` truthy).
HAY_PDF = "hay-pdf"


def estado_de(pregunta, resultado):
    """`ok`, `sin_datos` o `error` para lo que devolvió el Poder Judicial.
    `None` (se agotó el tope de tiempo o la consulta levantó) es error."""
    if resultado is None:
        return ERROR
    if pregunta == JUZGADO:
        return {ventanilla.OK: OK, ventanilla.NO_EXISTE: SIN_DATOS}.get(
            resultado.estado, ERROR)
    return {consulta_edictos.OK: OK, consulta_edictos.SIN_RESULTADO: SIN_DATOS}.get(
        resultado.estado, ERROR)


def a_datos(pregunta, resultado):
    """Lo que se guarda: un dict de texto y números, sin credenciales."""
    if pregunta == JUZGADO:
        return {"estado": resultado.estado, "sede": resultado.sede,
                "direccion": resultado.direccion, "ciudad": resultado.ciudad,
                "telefono": resultado.telefono}
    return {"estado": resultado.estado, "rubro": resultado.rubro,
            "sede": resultado.sede, "departamento": resultado.departamento,
            "pdf": bool(resultado.direccion_pdf),
            "medios": [{"emisor": m.emisor, "primera_fecha": m.primera_fecha,
                        "primera_numero": m.primera_numero,
                        "ultima_fecha": m.ultima_fecha,
                        "ultima_numero": m.ultima_numero} for m in resultado.medios]}


def de_datos(pregunta, datos):
    """Lo contrario de `a_datos`: lo mismo que devuelve la consulta en vivo."""
    if pregunta == JUZGADO:
        return ventanilla.Ubicacion(datos["estado"], datos.get("sede", ""),
                                    datos.get("direccion", ""), datos.get("ciudad", ""),
                                    datos.get("telefono", ""))
    return consulta_edictos.Consulta(
        datos["estado"],
        tuple(consulta_edictos.Medio(m["emisor"], m["primera_fecha"], m["primera_numero"],
                                     m["ultima_fecha"], m["ultima_numero"])
              for m in datos.get("medios", [])),
        datos.get("rubro", ""), datos.get("sede", ""), datos.get("departamento", ""),
        HAY_PDF if datos.get("pdf") else None)


def _con_tope(funcion, segundos):
    """(valor, motivo): lo que devuelve `funcion`, o `None` y el motivo si pasó
    el tope TOTAL o levantó. El tope es externo a la llamada: el `timeout` de
    `requests` es por operación de socket, y un servidor que gotea bytes lo
    estira sin límite. El hilo que se pasó queda corriendo hasta que el socket
    se cierre y su resultado se descarta."""
    salida = {}

    def correr():
        try:
            salida["valor"] = funcion()
        except Exception as e:
            salida["clase"] = type(e).__name__

    hilo = threading.Thread(target=correr, daemon=True)
    hilo.start()
    hilo.join(segundos)
    if hilo.is_alive():
        return None, "tope"
    if "clase" in salida:
        return None, salida["clase"]
    return salida["valor"], None


def consultar(pregunta, session, iue, edicto, publicacion, dormir=time.sleep,
              segundos=None):
    """(resultado o None, intentos). Un reintento tras `SEGUNDOS_ANTES_DEL_REINTENTO_PJ`, cada intento con
    `SEGUNDOS_TOPE_CONSULTA_PJ`. Loguea por intento el número de edicto (no la IUE), la consulta, los milisegundos y el
    resultado.
    """
    segundos = politicas.SEGUNDOS_TOPE_CONSULTA_PJ if segundos is None else segundos

    def una():
        if pregunta == JUZGADO:
            return resultado_edictos.ubicacion(session, iue)
        return consulta_edictos.consultar(session, iue, edicto,
                                          timeout=politicas.SEGUNDOS_ESPERA_LECTURA)

    resultado = None
    for intento in (1, 2):
        inicio = time.monotonic()
        resultado, motivo = _con_tope(una, segundos)
        log.info("pj de edicto: publicación %s, edicto %s, pregunta %s, intento %d, "
                 "%d ms, %s", publicacion, edicto, pregunta, intento,
                 (time.monotonic() - inicio) * 1000, motivo or estado_de(pregunta, resultado))
        if estado_de(pregunta, resultado) != ERROR:
            return resultado, intento
        if intento == 1:
            dormir(politicas.SEGUNDOS_ANTES_DEL_REINTENTO_PJ)
    return None, 2


def completar(conn, repo, session, publicacion, edicto, pregunta, iue, hoy,
              dormir=time.sleep):
    """Hace la consulta de una reserva y guarda cómo salió. Es lo que corre el
    hilo. Nunca lanza: si algo falla queda en error y se reintenta."""
    try:
        resultado, intentos = consultar(pregunta, session, iue, edicto, publicacion,
                                        dormir=dormir)
        estado = estado_de(pregunta, resultado)
        repo.pj_guardar(conn, publicacion, edicto, pregunta, estado,
                        a_datos(pregunta, resultado) if estado != ERROR else None)
        por_intento = (resultado_edictos.PEDIDOS_POR_VENTANILLA if pregunta == JUZGADO
                       else resultado_edictos.PEDIDOS_POR_CONSULTA)
        metricas.contar(conn, hoy, metricas.PEDIDOS_PJ, por_intento * intentos)
    except Exception as e:
        from errores import loguear
        loguear(log, "el precálculo del Poder Judicial falló", e)
        try:
            repo.pj_guardar(conn, publicacion, edicto, pregunta, ERROR, None)
        except Exception:
            pass


def reintentar_de_noche(conn, repo, session, hoy, dormir=time.sleep):
    """La corrida nocturna (la tanda de las 20:00): reintenta lo que quedó en
    error, hasta `MAX_INTENTOS_PJ` en total, y borra lo que pasó de
    `DIAS_VIGENCIA_PJ`. (cuántos reintentó, cuántas filas borró). No pasa por el
    tope por hora de lo que piden las personas: esto no lo pide nadie."""
    borradas = repo.pj_purgar(conn, politicas.DIAS_VIGENCIA_PJ)
    reintentadas = 0
    for publicacion, edicto, pregunta, iue in repo.pj_caidos(conn, politicas.MAX_INTENTOS_PJ):
        if not repo.pj_reservar(conn, publicacion, edicto, pregunta, iue, 0,
                                politicas.SEGUNDOS_CONSULTA_PJ_ABANDONADA,
                                politicas.DIAS_VIGENCIA_PJ):
            continue
        completar(conn, repo, session, publicacion, edicto, pregunta, iue, hoy,
                  dormir=dormir)
        reintentadas += 1
    return reintentadas, borradas


def detalle(conn, ahora, grupo, filas):
    """El `Detalle` que la página dibuja, de las filas de `edictos_pj`
    ({pregunta: fila}). Una pregunta en error se dibuja como «no pudimos
    consultar», igual que una consulta en vivo caída."""
    import juzgados
    consulta = sede = None
    if MEDIOS in filas:
        f = filas[MEDIOS]
        consulta = (de_datos(MEDIOS, f["datos"]) if f["estado"] in (OK, SIN_DATOS)
                    else consulta_edictos.Consulta(consulta_edictos.NO_DISPONIBLE))
    if JUZGADO in filas:
        f = filas[JUZGADO]
        sede = (de_datos(JUZGADO, f["datos"]) if f["estado"] in (OK, SIN_DATOS)
                else ventanilla.Ubicacion(ventanilla.NO_DISPONIBLE))
    return resultado_edictos.Detalle(
        grupo, estado=consulta.estado if consulta is not None else None,
        consulta=consulta, sede=sede,
        juzgado=(juzgados.ficha(conn, ahora.date(), ventanilla=sede)
                 if JUZGADO in filas else None))


def contesto(filas):
    """¿Alguna pregunta contestó (con datos o diciendo que no los hay)? Es lo que
    gasta una pregunta de la página: un error no cuesta ninguna."""
    return any(f["estado"] in (OK, SIN_DATOS) for f in filas.values())

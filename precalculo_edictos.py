"""
Lo que dice el Poder Judicial de cada edicto, precalculado.

EL PRINCIPIO: el trabajo lento se hace antes y en segundo plano, nunca mientras
la persona espera: consultar al Poder Judicial en el momento, con el servicio
lento, termina en «no pudimos consultar». `/e/<token>/pj` lee de `edictos_pj` y,
si lo que pide no está, arranca la consulta (`completar`, en un hilo) y la
página sondea.

Qué se guarda, y por qué es de esta forma:

- **Por edicto y no por persona (R8).** La clave es (publicación, edicto,
  pregunta). Nada de acá recibe un usuario, un aviso ni un token, y un test
  mira el esquema para que siga así. La IUE se guarda (la corrida nocturna la
  necesita para reintentar) y no está ligada a ningún nombre.
- **Sin el texto del decreto (R2) y sin la dirección del pdf.** Lo guardado es
  lo que la página dibuja. La dirección del PDF es una credencial: se guarda
  solo que EXISTE (`HAY_PDF`) y el documento se vuelve a consultar al pedirlo.
- **El error se guarda como error.** Un edicto sin datos (`sin_datos`: el Poder
  Judicial contestó que no lo tiene) y uno que no se pudo consultar (`error`) son
  hechos distintos: el primero se muestra y el segundo se reintenta.

Los topes siguen siendo de la página: quién gasta una pregunta, y cuándo, es de
`topes` y de la ruta; esto no sabe de avisos.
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
    """(resultado o None, cuántos intentos se hicieron). Un intento, y uno más
    tras `SEGUNDOS_ANTES_DEL_REINTENTO_PJ` si el primero no dio respuesta; cada
    uno con el tope total `SEGUNDOS_TOPE_CONSULTA_PJ`.

    Una línea por intento, para saber qué tarda y qué falla: el edicto por su
    número (no por la IUE ni por nadie), cuál de las dos consultas, los
    milisegundos y cómo terminó. El código HTTP no está: los clientes de la
    consulta lo tragan y devuelven el estado."""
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

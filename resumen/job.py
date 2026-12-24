#!/usr/bin/env python3
"""
Resumen diario por mail a una dirección de administración.

Proceso propio con cadencia diaria. No es un paso del worker ni del sender:
cadencia distinta, y un bug del resumen no puede frenar los avisos.

Resuelve además la alerta de tipos de movimiento desconocidos: un WARNING en el
log sirve si alguien lo mira, y no sirve si nadie lo mira.

Sale todos los días, aunque no haya nada que reportar. Un mail que no llega
tiene que significar que algo se rompió, no que no pasó nada.

Este mail NO pasa por la cola de `envios`: no cuelga de ninguna suscripción.
Es una de las dos excepciones acotadas a la separación entre el envío y la consulta; la
otra es el mail de verificación del alta.

Los textos viven acá y no en `textos.py` porque no le llegan a ningún usuario:
`textos.py` es el conjunto que se revisa con un abogado.

Uso:
    DATABASE_URL=... REMITENTE=... ADMIN_EMAIL=... python3 -m resumen.job
"""

import argparse
import logging
import os
import shutil
import sys
from datetime import date, datetime, timedelta

import psycopg

import anomalia
import cuadre_avisos
import archivo_edictos
import calendario
import circulares
import fechas
import juzgados
import maquina
import direcciones
import metricas
import politicas
import suma_firmada
import recursos
import topes
from bot import repositorio as bot_repo
from resumen import calendario_vencido
from resumen import repositorio as repo
from sender import transporte as mod_transporte
from worker import chequeo as worker_chequeo

log = logging.getLogger("resumen")

ANCHO = 26


def _linea(etiqueta, valor):
    return f"  {etiqueta:<{ANCHO}} {valor:>6}"


def _envuelto(texto, ancho=66):
    """Párrafo sangrado, cortado en palabras. Una alerta partida al medio de
    una frase se lee peor que el número que la disparó."""
    import textwrap
    return textwrap.wrap(texto, ancho, initial_indent="  ",
                         subsequent_indent="  ")


def _coma(valor):
    """1.8 -> '1,8'. El resumen lo lee una persona en Uruguay."""
    return f"{valor:.1f}".replace(".", ",")


def juntar(conn, dia, ahora=None):
    """Todo lo que va al resumen, ya agregado."""
    ahora = ahora or datetime.now(politicas.TZ)
    conteos = metricas.del_dia(conn, dia)
    envios = repo.envios_del_dia(conn, dia)
    return {
        "dia": dia,
        "conteos": conteos,
        "envios": envios,
        "cuadre": cuadre_avisos.del_dia(conn, dia),
        "totales": repo.totales(conn),
        "tipos_nuevos": repo.tipos_desconocidos_nuevos(conn, dia),
        "tipos_urgentes": repo.tipos_desconocidos_sobre_umbral(
            conn, worker_chequeo.ALERTA_VECES, worker_chequeo.ALERTA_EXPEDIENTES),
        # Se revisa acá y no en el worker: es una cuenta sobre TODO el padrón
        # y una vez por día alcanza. Marca la anomalía si la encuentra, así
        # que la página deja de mostrar el número desde el mismo momento.
        "anomalias": anomalia.revisar(conn, dia),
        # Cuánto tarda el PJ en publicar, medido con lo que ya guardamos.
        "retardo": repo.retardo_de_publicacion(conn, dia),
        # Y los expedientes que llevan demasiado sin consultarse, que es la
        # falla que del lado de la persona no se ve.
        "sin_consultar": repo.sin_consultar_hace_mucho(
            conn, politicas.HORAS_SIN_CONSULTAR_ALERTA),
        # Las sedes seguidas sin datos de contacto: que avise, no que cargue.
        "sedes_sin_datos": sedes_sin_datos(conn, dia),
        # El pico por hora de las consultas que pidió una persona, para saber
        # si los topes están bien puestos.
        "picos": topes.picos_del_dia(conn, dia),
        # Capacidad: lo que se mide en el momento del resumen.
        "servidor": leer_servidor(conn),
        "ses": leer_ses(),
        "sns": leer_sns(os.environ.get("SES_SNS_TOPIC_ARN")),
        "respaldo": leer_respaldo(),
        # Cuántas publicaciones de edictos hay en el archivo y cuánto ocupan
        # (R8): lo que no se mira crece sin que nadie lo note.
        "archivo_edictos": archivo_edictos.estado_archivo(),
        # Estado y no contador: mirando cómo está el archivo, no
        # sumando los saltos que se detectaron.
        "edictos_perdidas": archivo_edictos.perdidas_en_la_ventana(conn),
        # Los dos huecos que no se cierran solos: los días
        # que agotaron los reintentos y cuánto atraso lleva el archivo.
        "edictos_sin_reintentos": archivo_edictos.sin_reintentos(conn, dia),
        "edictos_atraso": archivo_edictos.atraso_del_archivo(conn, dia),
        "edictos_leidas_sin_archivo": archivo_edictos.leidas_sin_archivo(conn, dia),
        "edictos_trabados": bot_repo.rastreos_trabados(conn, ahora),
        # Las circulares nuevas de la Suprema Corte, un día por semana.
        "circulares": revisar_circulares(conn, dia),
    }


def revisar_circulares(conn, dia, session=None):
    """Un pedido por semana al listado de circulares, y la marca al día.

    Va colgado del resumen y no de un timer propio: el resumen es el único
    canal de alertas que hay, y un timer más es una cosa más que
    puede morirse en silencio.

    NUNCA LANZA ni mueve la marca si no pudo leer: el resumen sale todos los
    días aunque el Poder Judicial no conteste.
    """
    if not circulares.toca_mirar(dia):
        return None
    previa = metricas.ultimo(conn, metricas.CIRCULARES_MARCA)
    if session is None:
        import requests
        session = requests.Session()
    texto = circulares.leer(session, {"User-Agent": worker_chequeo.USER_AGENT})
    metricas.contar(conn, dia, metricas.PEDIDOS_PJ)
    if texto is None:
        return {"error": True, "previa": previa}
    nuestras, total = circulares.nuevas(texto, previa)
    marca = circulares.marca(texto, previa)
    metricas.maximo(conn, dia, metricas.CIRCULARES_MARCA, marca)
    return {"error": False, "previa": previa, "nuestras": nuestras,
            "total": total, "marca": marca}


def seccion_circulares(datos):
    """Qué se imprime, y qué no.

    Solo los títulos de los temas declarados. Del resto va el número y nada
    más: los títulos nombran personas —ascensos, ceses, designaciones— y esta
    es la lista de lo que PASA, nunca la de lo que se tapa.

    El total va siempre, aunque no haya ninguna nuestra, y es lo que delata
    que el patrón dejó de reconocer: si el total sube semana tras semana y las
    nuestras son siempre cero, el que cambió es el listado.
    """
    c = datos.get("circulares")
    if c is None:
        return []
    if c["error"]:
        return ["CIRCULARES: no pudimos leer el listado del Poder Judicial esta "
                "semana. Se vuelve a mirar el lunes que viene.", ""]
    if not c["previa"]:
        return _envuelto(
            "CIRCULARES: primera lectura del listado. No se reporta ninguna como "
            "nueva, porque serían las veinte de la página y no las de esta "
            "semana. Desde el lunes que viene se avisa de lo que salga.") + [""]
    lineas = [f"CIRCULARES NUEVAS: {c['total']}, y {len(c['nuestras'])} de los "
              f"temas que nos tocan"]
    for _, numero, anio, titulo, tema in c["nuestras"]:
        lineas += _envuelto(f"  {numero:03d}/{anio} [{tema}] {titulo}")
    if c["nuestras"]:
        lineas += _envuelto(
            "  Cargar a mano lo que corresponda en calendario.py, con su "
            "circular como fuente.")
    return lineas + [""]


def alerta_sin_datos(c):
    """La alerta que hace que el modo degradado deje de parecerse al normal.

    Dispara por dos caminos distintos, y los dos importan:

    - **Un estado que no conocemos.** Es la señal directa de que el PJ cambió
      algo. Alcanza con UNO: no hay volumen mínimo que justifique ignorarlo.
    - **Demasiadas consultas sin datos.** Cubre lo que la normalización no
      previó: si el WS empieza a contestar algo que sí reconocemos pero que no
      corresponde, o si se cae de una forma que devuelve vacío, el conteo
      salta aunque cada respuesta individual parezca válida.

    Sin esto, que el PJ cambie una cadena apaga los avisos de todo el mundo y
    lo único que pasa es que el resumen dice números más chicos.
    """
    desconocidos = c.get(metricas.ESTADOS_DESCONOCIDOS, 0)
    sin_datos = c.get(metricas.SIN_DATOS, 0)
    chequeados = c.get(metricas.EXPEDIENTES_CHEQUEADOS, 0)
    proporcion = (sin_datos / chequeados) if chequeados else 0

    if not desconocidos and proporcion < politicas.UMBRAL_SIN_DATOS:
        return []

    partes = ["REVISAR: EL WS DEL PJ PUEDE HABER CAMBIADO"]
    if desconocidos:
        partes += _envuelto(
            f"{desconocidos} consultas devolvieron un estado que el sistema no "
            f"reconoce. El literal está en el log del worker, buscando "
            f"'estado que no conozco'.")
    if proporcion >= politicas.UMBRAL_SIN_DATOS:
        partes += _envuelto(
            f"{sin_datos} de {chequeados} consultas volvieron sin datos "
            f"({_coma(100 * proporcion)}%). Mientras dure, esos expedientes "
            f"no generan avisos.")
    return partes + [""]


def alerta_vencimiento(c):
    """El campo `vencimiento` viene vacío en todo lo medido, y de eso sale que
    "el sistema no dice de quién es un plazo".

    Si empieza a llegar con contenido, **cambia el producto**: podríamos decir
    de quién es un plazo, que hoy es la limitación más citada del sistema. Sin
    esta alerta el campo se lee, se descarta y nadie lo mira nunca.
    """
    n = c.get(metricas.CON_VENCIMIENTO_MAX, 0)
    if not n:
        return []
    return ["REVISAR: EL WS EMPEZÓ A MANDAR VENCIMIENTOS"] + _envuelto(
        f"{n} movimientos trajeron el campo `vencimiento` con contenido. Vino "
        f"vacío en todo lo medido hasta ahora, y de eso sale que el sistema no "
        f"puede decir de quién es un plazo. Si esto se sostiene, hay que "
        f"revisar esa limitación.") + [""]


def alerta_sin_fecha(c):
    """Movimientos que el WS devolvió con una fecha que no leemos.

    No se guardan ni se avisan: sin fecha no hay día al que asignarlos. Del
    lado de la persona se ve igual que un expediente quieto.
    """
    en_corrida = c.get(metricas.MOVIMIENTOS_SIN_FECHA_MAX, 0)
    en_consultas = c.get(metricas.CONSULTAS_CON_FECHAS_ILEGIBLES, 0)
    if not (en_corrida or en_consultas):
        return []
    return ["REVISAR: EL WS DEVOLVIÓ MOVIMIENTOS CON FECHA ILEGIBLE"] + _envuelto(
        f"En la corrida más grande del día hubo {en_corrida} movimientos con "
        f"una fecha que no se pudo leer, y {en_consultas} consultas de "
        f"personas trajeron alguno. No se guardan ni se avisan. El log del "
        f"worker los nombra buscando 'fecha ilegible'.") + [""]


def alerta_alta_novedades(c):
    """El alta de un expediente que otra persona ya seguía no pudo
    guardar lo nuevo que vio. No se pierde (lo encuentra el worker), pero se
    le avisa también a quien se acaba de dar de alta, que ya lo vio."""
    n = c.get(metricas.ALTA_NOVEDADES_FALLIDAS, 0)
    if not n:
        return []
    return ["REVISAR: EL ALTA NO PUDO GUARDAR LO NUEVO QUE VIO"] + _envuelto(
        f"{n} vez/veces un alta sobre un expediente que otra persona ya seguía "
        f"no pudo guardar los movimientos nuevos de su consulta. No se pierden: "
        f"el worker los encuentra en su corrida y los avisa, pero también a "
        f"quien se acaba de dar de alta, que ya los vio. La traza está en el "
        f"log del bot o de la web: 'el alta no pudo guardar lo nuevo'.") + [""]


def sin_corrida(c, dia):
    """Qué decir cuando el worker no corrió ese día.

    El worker corre de lunes a viernes y una vez el sábado
    (`politicas.DIAS_CON_CORRIDA_WORKER`), así que el resumen del lunes, que
    reporta el domingo, no tiene nada del chequeo. Mostrar ceros ahí sería
    afirmar que se consultó y no había nada: un cero es un resultado y esto es
    una ausencia de medición.

    Y el mismo dato al revés es una alerta. Si no hubo corrida un día en que
    tenía que haberla, el timer no disparó: la máquina apagada, el timer de
    systemd sin habilitar, el proceso muerto al arrancar. Sin esta línea, eso se
    ve igual que un día sin novedades.
    """
    if c.get(metricas.CORRIDAS_WORKER, 0):
        return []
    if dia.weekday() in politicas.DIAS_CON_CORRIDA_WORKER:
        return ["  SIN CORRIDA DEL WORKER, Y ESTE DÍA TENÍA QUE HABER UNA."] + \
            _envuelto("Nadie consultó al PJ. Los números de abajo no son "
                      "cero, son ninguno. Revisar el timer: `systemctl "
                      "list-timers 'expe-*'`.") + [""]
    return ["  Sin corrida: el worker no corre los domingos.",
            "  Los números de abajo son de otros procesos.", ""]


def alerta_calendario(datos):
    """Las dos formas en que el calendario judicial deja de servir.

    Ninguna de las dos se ve del lado del usuario: el número de días hábiles
    simplemente deja de aparecer, y una página con un dato menos se ve igual
    de bien que una completa. Si esto no llega por mail, nadie se entera.

    La primera es la caducidad, que avisa ANTES de llegar: el día que llega,
    el dato desaparece sin que nadie haya decidido nada.

    La segunda es la anomalía: días hábiles en los que no se movió ningún
    expediente del padrón. Es la única señal que tenemos de una feria
    EXTRAORDINARIA, esas que la Corte declara de un día para el otro y que
    ningún calendario cargado en enero puede tener.
    """
    partes = []
    faltan = calendario.por_caducar(datos["dia"])
    if faltan is not None:
        cuando = ("VENCIÓ" if faltan < 0 else f"vence en {faltan} días")
        partes.append(f"REVISAR: EL CALENDARIO JUDICIAL {cuando}")
        partes += _envuelto(
            f"Vigente hasta el {fechas.corta_completa(calendario.VIGENTE_HASTA)}. Hay que "
            f"cargar las ferias del período siguiente desde las circulares de "
            f"la Suprema Corte y mover VIGENTE_HASTA en `calendario.py`. "
            f"Mientras esté vencido, la página no muestra hace cuántos días "
            f"hábiles que el expediente está donde está.")
        partes.append("")

    for corrida in datos.get("anomalias") or []:
        partes.append("REVISAR: DÍAS HÁBILES SIN UN SOLO MOVIMIENTO")
        partes += _envuelto(
            f"Del {fechas.corta_completa(corrida[0])} al {fechas.corta_completa(corrida[-1])} no se movió "
            f"ningún expediente del padrón, y el calendario los da por "
            f"hábiles. Puede ser una feria extraordinaria que no tenemos "
            f"cargada. Mientras esté abierta, la página no muestra el número "
            f"de días hábiles.")
        partes.append("")
    return partes


def alerta_horario(datos):
    """El horario de atención de los juzgados, antes de que venza.

    El mismo mecanismo que el calendario judicial: vencido deja de mostrarse, y
    del lado de la persona un dato que falta no se ve. Avisa todos los días
    desde `politicas.DIAS_AVISO_HORARIO` antes, con el procedimiento entero.
    """
    faltan = juzgados.horario_por_vencer(datos["dia"])
    if faltan is None:
        return []
    cuando = "VENCIÓ" if faltan < 0 else f"vence en {faltan} días"
    return [f"REVISAR: EL HORARIO DE ATENCIÓN DE LOS JUZGADOS {cuando}"] + _envuelto(
        f"Vigente hasta el {fechas.corta_completa(politicas.HORARIO_VIGENTE_HASTA)}, que es una "
        f"fecha estimada: la Circular 030/2026 lo fija hasta el comienzo del "
        f"horario de verano, sin fecha. Buscar la circular del horario nuevo en "
        f"poderjudicial.gub.uy/circulares y, con lo que diga, mover "
        f"HORARIO_ATENCION_PUBLICO, HORARIO_VERIFICADO_EL y "
        f"HORARIO_VIGENTE_HASTA en politicas.py, y revisar OFGECEN_HORARIO contra "
        f"la ficha de la OFGECEN en la guía de oficinas (vence con el mismo "
        f"HORARIO_VIGENTE_HASTA). Mientras esté vencido, el bot y "
        f"la página no muestran el horario de ningún juzgado.") + [""]


def alerta_direcciones(dia):
    """Las direcciones de contacto sin verificar, o con la verificación por
    vencer o vencida (`direcciones.py`).

    Una dirección publicada que rebota es peor que no tener ninguna, y del
    lado de quien escribe no se ve: manda el mail y cree que lo ignoramos. Por
    eso avisa todos los días mientras haga falta, no una vez.
    """
    # Sin el dominio: el pie de este mail promete que no lleva direcciones, y
    # lo que se le agrega se mide contra esa promesa. "contacto"
    # y "hola" alcanzan para saber cuál revisar.
    partes = []
    for d in direcciones.TODAS:
        estado, faltan = direcciones.estado(d, dia)
        if estado == direcciones.VIGENTE:
            continue
        nombre = f"«{d.direccion.split('@')[0]}»"
        if estado == direcciones.SIN_VERIFICAR:
            titulo = f"REVISAR: LA DIRECCIÓN {nombre} SIN VERIFICAR"
            consecuencia = ("Mientras tanto no se publica en /faqs."
                            if d.se_publica else
                            "Ya se usa, así que alguien puede estar escribiendo "
                            "a una dirección que no llega.")
        else:
            cuando = ("VENCIÓ LA VERIFICACIÓN" if estado == direcciones.VENCIDA
                      else f"la verificación vence en {faltan} días")
            titulo = f"REVISAR: LA DIRECCIÓN {nombre}, {cuando}"
            consecuencia = ("Vencida, deja de publicarse en /faqs desde el "
                            "próximo reinicio." if d.se_publica else
                            "Se sigue usando aunque venza.")
        partes.append(titulo)
        partes += _envuelto(
            f"Es para {d.para} y aparece en {d.donde}. Reenvía a {d.reenvia_a}. "
            f"Mandale un mail de prueba desde afuera y, si llega, poné la fecha "
            f"en `verificada_el` en `direcciones.py`. {consecuencia}")
        partes.append("")
    return partes


def alerta_recursos(dia):
    """El directorio de asesoramiento jurídico gratuito, por bloque.

    Cuelga del resumen y no de un timer nuevo, que es el precedente: un
    timer más es una cosa más que puede morirse en silencio, y este es el único
    canal de alertas que hay.

    Dos cosas distintas, y se dicen distinto. Lo que vence es una alerta, porque
    al vencer **se cae un bloque que la persona estaba usando**. Lo que no tiene
    fecha nuestra es un número: se muestra igual, y lo que este conteo evita es
    que el directorio entero quede así para siempre sin que nadie lo note (medir
    el efecto y no la actividad).
    """
    directorio = recursos.cargar()
    if directorio is None:
        return []
    partes = []
    for ident, bloque, quedan in recursos.por_vencer(directorio, dia):
        cuando = "VENCIÓ" if quedan < 0 else f"vence en {quedan} días"
        que = ("los datos de contacto" if bloque == recursos.CONTACTO
               else "el bloque de personas")
        cae = ("la dirección y el teléfono" if bloque == recursos.CONTACTO
               else "los nombres, y la oficina queda")
        partes.append(f"REVISAR: {que.upper()} DE «{ident}» {cuando}")
        partes += _envuelto(
            f"Refrescarlo es correr `scripts/extraer_defensorias.py --comparar "
            f"datos/recursos_legales.json`, mirar el diff y aplicar lo que cambió, "
            f"con la fecha de hoy en `verificado_en.{bloque}`. Vencido deja de "
            f"mostrarse {cae}.") + [""]
    sin = recursos.sin_verificar(directorio)
    if any(sin.values()):
        partes += _envuelto(
            f"Sin verificación nuestra: {sin[recursos.CONTACTO]} de contacto y "
            f"{sin[recursos.PERSONAS]} de personas. Se muestran igual, con su "
            f"fuente al lado: la fecha existe solo cuando alguien nuestro "
            f"comprobó. Si este número no baja nunca, la re-verificación no está "
            f"corriendo.") + [""]
    return partes


def retardo_del_pj(datos):
    """Cuánto tarda el PJ en publicar.

    Cada movimiento guarda la fecha que le pone el PJ y cuándo lo encontramos
    nosotros: la resta es el retardo.

    Es el número que dice si la ventana del worker está bien puesta: con un
    retardo típico de un día, la primera corrida de la mañana es la que
    importa y por eso la ventana arranca a las 8.
    """
    r = datos.get("retardo")
    if not r:
        # Distinto de cero: todavía no hay ningún movimiento encontrado por
        # una corrida. Decirlo es la mitad del valor, porque mientras esta
        # línea diga esto, el camino del aviso no corrió nunca.
        return ["RETARDO DE PUBLICACIÓN DEL PJ",
                "  sin datos todavía: ningún movimiento nuevo encontrado",
                "  por una corrida en los últimos 30 días", ""]
    return ["RETARDO DE PUBLICACIÓN DEL PJ",
            "  días entre la fecha del movimiento y el día que lo vimos",
            _linea("movimientos medidos", r["n"]),
            _linea("mediana (días)", r["mediana"]),
            _linea("mínimo / máximo", f"{r['minimo']} / {r['maximo']}"),
            ""]


def sedes_sin_datos(conn, dia):
    """Las sedes de expedientes seguidos que no tienen datos de contacto.

    «sin datos» es lo que decide `juzgados.ficha`, la misma función con la que
    la página decide si muestra la ficha del juzgado. Una cuenta aparte sería
    una segunda idea de «sin datos», y la persona vería una mientras el resumen
    cuenta la otra.

    Y los nombres van al log, no al mail, por lo mismo que las IUEs de los
    expedientes sin consultar: el pie de este mail promete agregados. El log es
    donde los busca quien va a correr el cruce.
    """
    faltan = [s for s in repo.sedes_seguidas(conn)
              if not juzgados.ficha(conn, dia, sede=s)["tiene_datos"]]
    for sede in faltan:
        log.info("sede seguida sin datos de contacto en la tabla: %s", sede)
    return faltan


def alerta_sedes_sin_datos(datos):
    """Que avise y no que cargue.

    El cruce con la guía sigue siendo a mano, porque un emparejamiento que
    acierta solo en parte y no puede escribir en la tabla sin que nadie lo mire; esto
    hace que alguien se entere de que hay que correrlo.
    """
    faltan = datos.get("sedes_sin_datos") or []
    if not faltan:
        return []
    return ["REVISAR: SEDES SIN DATOS DE CONTACTO",
            f"  {len(faltan)} sede(s) de expedientes seguidos no tienen dirección",
            "  ni teléfono en la tabla, así que la persona ve el nombre y nada",
            "  más. Los nombres están en el log del resumen. El cruce con la",
            "  guía de oficinas se corre a mano: scripts/cruce_guia.py.",
            ""]


def alerta_sin_consultar(datos):
    """Expedientes con suscripción activa que llevan demasiado sin mirarse.

    Del lado de la persona esto no se ve: la pantalla sigue mostrando lo de
    siempre, que es exactamente lo que muestra un expediente quieto. Es la
    falla silenciosa en su forma más pura, y la única manera de agarrarla es
    que alguien del lado nuestro la esté contando.
    """
    filas = datos.get("sin_consultar") or []
    if not filas:
        return []
    # SIN IUEs. El pie de este mail promete que no lleva expedientes
    # concretos, y una lista de IUEs acá lo desmentiría: es agregado del día
    # y va a una casilla de administración. El detalle —cuál es
    # cada uno— va al log del worker, que es donde la IUE sí puede estar y
    # donde lo va a buscar quien esté diagnosticando.
    peor = max((f["horas"] or 0) for f in filas) if filas else 0
    nunca = sum(1 for f in filas if f["ultimo_chequeo_at"] is None)
    partes = ["REVISAR: EXPEDIENTES SIN CONSULTAR",
              f"  {len(filas)} con suscripción activa llevan más de",
              f"  {politicas.HORAS_SIN_CONSULTAR_ALERTA} horas sin"
              " consultarse. Alguien dejó de",
              "  mirarlos, y del lado de la persona eso se ve igual que un",
              "  expediente quieto.",
              _linea("el más viejo (horas)", f"{peor:.0f}")]
    if nunca:
        partes.append(_linea("nunca consultados", nunca))
    partes.append("")
    return partes


def _avisos_enviados(envios):
    return sum(e["n"] for e in envios if e["estado"] == "enviado")


def _avisos_fallidos(envios):
    return sum(e["n"] for e in envios if e["estado"] in ("fallido", "reintentar"))


def asunto(datos):
    """Fecha y los dos números que más importan, para leerlo desde la
    notificación sin abrir: cuántos avisos salieron y cuántos no."""
    return (f"Resumen {fechas.corta_completa(datos['dia'])} · "
            f"{_avisos_enviados(datos['envios'])} avisos · "
            f"{_avisos_fallidos(datos['envios'])} fallidos")


def leer_servidor(conn, disco="/", meminfo="/proc/meminfo"):
    """RAM disponible, disco libre y tamaño de la base, al armar el resumen.

    Lo que no se puede leer queda en None y se muestra como tal: no se inventa.
    """
    datos = {"base_mb": conn.execute(
        "select pg_database_size(current_database())").fetchone()[0] / 1048576,
        "ram_disponible_mb": None, "disco_libre": None}
    try:
        with open(meminfo) as f:
            for linea in f:
                if linea.startswith("MemAvailable:"):
                    datos["ram_disponible_mb"] = int(linea.split()[1]) / 1024
    except OSError:
        pass
    uso = shutil.disk_usage(disco)
    datos["disco_libre"] = uso.free / uso.total
    return datos


def leer_ses(region="sa-east-1"):
    """La cuenta de SES: si salió del sandbox y cuánto se mandó en 24 horas.

    Si no se puede leer, devuelve el motivo. No saber si seguimos en sandbox es
    un dato: en sandbox el correo solo llega a direcciones verificadas a mano,
    así que tiene que verse todos los días hasta que se resuelva.
    """
    try:
        import boto3
        cuenta = boto3.client("sesv2", region_name=region).get_account()
    except Exception as e:
        codigo = getattr(e, "response", {}).get("Error", {}).get("Code")
        return {"error": codigo or type(e).__name__}
    cuota = cuenta.get("SendQuota") or {}
    return {"produccion": bool(cuenta.get("ProductionAccessEnabled")),
            "max_24h": cuota.get("Max24HourSend"),
            "enviados_24h": cuota.get("SentLast24Hours")}


def leer_sns(tema):
    """Si la suscripción de SNS que trae los rebotes y las quejas de SES está
    confirmada. Sin tema, o si no se puede leer, devuelve el motivo.

    Por qué existe. Que el código de `/ses/eventos` exista no
    dice que la suscripción esté confirmada, y una suscripción pendiente no
    falla: solo no llega ningún rebote. Una pendiente trae "PendingConfirmation"
    en vez del ARN. Sin permiso para leerla, se dice que no se pudo verificar.
    """
    if not tema:
        return {"error": "SES_SNS_TOPIC_ARN vacía"}
    partes = tema.split(":")
    region = partes[3] if len(partes) > 3 and partes[3] else "sa-east-1"
    try:
        import boto3
        r = boto3.client("sns", region_name=region).list_subscriptions_by_topic(TopicArn=tema)
    except Exception as e:
        codigo = getattr(e, "response", {}).get("Error", {}).get("Code")
        return {"error": codigo or type(e).__name__}
    subs = r.get("Subscriptions") or []
    confirmadas = [s for s in subs if (s.get("SubscriptionArn") or "").startswith("arn:")]
    return {"suscripciones": len(subs), "confirmadas": len(confirmadas)}


def leer_respaldo(region="sa-east-1", ahora=None):
    """Hace cuántas horas fue la última instantánea de la instancia, y si las
    automáticas están activadas. Si no se puede leer, devuelve el motivo.

    Por qué existe: un respaldo que deja de hacerse no falla: el día que
    hace falta, no está. Cuenta las automáticas terminadas y las manuales
    disponibles. Sin permiso para leer Lightsail dice que no pudo, nunca omite
    la línea.
    """
    from datetime import datetime, timezone
    try:
        import boto3
        ls = boto3.client("lightsail", region_name=region)
        instancias = ls.get_instances().get("instances") or []
        fechas, automaticas, con, sin = [], [], [], []
        for inst in instancias:
            nombre = inst["name"]
            addons = ls.get_instance(instanceName=nombre)["instance"].get("addOns") or []
            prendidas = any(a.get("name") == "AutoSnapshot"
                            and a.get("status") == "Enabled" for a in addons)
            (con if prendidas else sin).append(nombre)
            for s in ls.get_auto_snapshots(resourceName=nombre).get("autoSnapshots") or []:
                if s.get("status") == "Success" and s.get("createdAt"):
                    fechas.append(s["createdAt"])
                    automaticas.append(s["createdAt"])
        for s in ls.get_instance_snapshots().get("instanceSnapshots") or []:
            if s.get("state") == "available" and s.get("createdAt"):
                fechas.append(s["createdAt"])
    except Exception as e:
        codigo = getattr(e, "response", {}).get("Error", {}).get("Code")
        return {"error": codigo or type(e).__name__}
    ahora = ahora or datetime.now(timezone.utc)
    return {"instancias": len(instancias), "con_automaticas": con,
            "sin_automaticas": sin,
            # La fecha de la última AUTOMÁTICA, aparte de
            # `horas`, que es la última de cualquier clase. Con una manual más
            # nueva, «hace 3 horas» no dice si las automáticas siguen corriendo.
            "ultima_automatica": max(automaticas) if automaticas else None,
            "horas": (ahora - max(fechas)).total_seconds() / 3600 if fechas else None}


def capacidad(datos):
    """La sección CAPACIDAD del resumen: qué se rompe primero al crecer, y la señal que lo anticipa.

    No es solo el worker: en este orden mira el worker y el sender, el correo
    (SES), las audiencias, el registro de ataques, el bot y Telegram, la
    máquina (RAM, disco, base), SES y SNS en AWS y los respaldos.

    Cada techo avisa desde `politicas.FRACCION_AVISO_CAPACIDAD`, ANTES de
    tocarse, y cada aviso dice si se mueve con plata, sin costo, o no se mueve.
    """
    c, t = datos["conteos"], datos["totales"]
    umbral = politicas.FRACCION_AVISO_CAPACIDAD
    seguidos = t.get("expedientes_seguidos", 0)
    limite = politicas.MAX_EXPEDIENTES_POR_CORRIDA
    partes = ["CAPACIDAD", _linea("expedientes seguidos", f"{seguidos}/{limite}")]
    alertas = []
    if seguidos >= umbral * limite:
        alertas.append(
            f"ALERTA: {seguidos} expedientes seguidos, y el worker chequea hasta "
            f"{limite} por corrida, y pasado ese número algunos se chequean menos "
            f"seguido que cada {politicas.HORAS_ENTRE_CHEQUEOS} horas. Se sube sin costo en "
            f"politicas.MAX_EXPEDIENTES_POR_CORRIDA, hasta el techo por tiempo.")

    cortadas = c.get(metricas.WORKER_CORRIDAS_INCOMPLETAS, 0)
    partes.append(_linea("worker: corridas cortadas", cortadas))
    if cortadas:
        alertas.append(
            f"ALERTA: {cortadas} corridas del worker dejaron expedientes para la "
            f"siguiente porque no entraron en el tope de {limite} por corrida. "
            f"Esperan a la corrida siguiente y van primeros, pero se chequean menos "
            f"seguido de lo que prometemos. Se sube sin costo en "
            f"politicas.MAX_EXPEDIENTES_POR_CORRIDA.")

    chequeados = c.get(metricas.EXPEDIENTES_CHEQUEADOS, 0)
    ms = c.get(metricas.WORKER_MS, 0)
    # Una corrida dura como mucho la separación entre disparos del timer, no la
    # cadencia de cada expediente. Con la cadencia en dos horas y
    # el timer cada hora, cada corrida chequea más o menos la mitad de los
    # seguidos: el techo de expedientes distintos es lo que cabe en una corrida
    # por las corridas de cada ciclo.
    ventana = (60 * politicas.HORAS_ENTRE_DISPAROS_WORKER
               - politicas.MINUTOS_MARGEN_CHEQUEO) * 60
    corridas_por_ciclo = (politicas.HORAS_ENTRE_CHEQUEOS
                          / politicas.HORAS_ENTRE_DISPAROS_WORKER)
    if chequeados and ms:
        seg = ms / 1000 / chequeados
        caben = int(ventana / seg)
        techo = int(caben * corridas_por_ciclo)
        partes += [_linea("seg. por expediente", _coma(seg)),
                   _linea("caben en una corrida", caben),
                   _linea("expedientes distintos que caben", techo)]
        if seguidos >= umbral * techo:
            alertas.append(
                f"ALERTA: a {_coma(seg)} s por expediente, una corrida deja de "
                f"cerrar antes del disparo siguiente con unos {techo} expedientes, y hoy se "
                f"siguen {seguidos}. Ese techo lo ponen la pausa de un segundo "
                f"entre consultas al PJ y lo que el PJ tarda en contestar: no se "
                f"mueve con plata.")
    else:
        partes.append(_linea("seg. por expediente", "-"))

    cola = c.get(metricas.SENDER_CORRIDAS_CON_COLA, 0)
    partes.append(_linea("sender: corridas con cola", cola))
    if cola:
        alertas.append(
            f"ALERTA: {cola} corridas del sender terminaron con envíos "
            f"esperando: salen de a {politicas.MAX_ENVIOS_POR_CORRIDA} por "
            f"corrida y los últimos llegan tarde. Se sube sin costo en "
            f"politicas.MAX_ENVIOS_POR_CORRIDA.")

    # Los envíos por correo que SES no aceptó. Alerta desde un umbral chico y sin medir.
    ses_fallas = c.get(metricas.SES_FALLAS_API, 0)
    partes.append(_linea("correo: envíos que SES no aceptó", ses_fallas))
    if ses_fallas >= politicas.SES_FALLAS_API_ALERTA_DIA:
        alertas.append(
            f"ALERTA: SES no aceptó {ses_fallas} envíos por correo. Si no son direcciones puntuales, "
            f"puede ser la cuenta (credenciales, cuota o red): los avisos por correo no están saliendo.")

    # Los rebotes permanentes y las quejas que SES avisó por SNS: solo los números.
    partes.append(_linea("correo: rebotes permanentes avisados por SES", c.get(metricas.SES_REBOTES_SNS, 0)))
    partes.append(_linea("correo: quejas avisadas por SES", c.get(metricas.SES_QUEJAS_SNS, 0)))

    # La alarma de los decretos que convocan con fecha y sin hora. Solo se muestra cuando hay.
    sin_hora = c.get(metricas.AUDIENCIA_SIN_HORA, 0)
    if sin_hora > 0:
        partes.append(_linea("audiencia con fecha y sin hora leída", sin_hora))
    # Los recordatorios de audiencia. Los enviados se muestran cuando hay; los VENCIDOS (se les pasó la hora y no salieron) son una ALERTA: sin ella, un sender caído no
    # deja ningún rastro de lo que no mandó, y sería una audiencia.
    recordados = c.get(metricas.RECORDATORIOS_AUDIENCIA_ENVIADOS, 0)
    if recordados > 0:
        partes.append(_linea("recordatorios de audiencia enviados", recordados))
    vencidos = c.get(metricas.RECORDATORIOS_AUDIENCIA_VENCIDOS, 0)
    if vencidos > 0:
        alertas.append(f"ALERTA: {vencidos} recordatorios de audiencia no salieron a tiempo y se descartaron. "
                       f"Revisá el sender: alguien confió en que le avisáramos.")

    # El registro de ataques a la búsqueda por nombre: lo registrado y las
    # conexiones marcadas se muestran cuando hay. Que había que registrar y no había
    # clave es una alerta: sin ella, un ataque no dejaría nada de lo que se decidió
    # guardar, y nadie se enteraría.
    registrados = c.get(metricas.ATAQUE_REGISTRADO, 0)
    if registrados > 0:
        partes.append(_linea("pedidos de ataques registrados", f"{registrados} ({c.get(metricas.ATAQUE_CONEXION_MARCADA, 0)} conexiones marcadas)"))
    no_graba = c.get(metricas.REGISTRO_NO_GRABADO, 0)
    if no_graba > 0:
        alertas.append(f"ALERTA: {no_graba} búsquedas NO dejaron su fila en el registro corto de IP (migración 034 sin aplicar, sin permisos o base caída): el registro tiene huecos.")
    if c.get(metricas.REGISTRO_ALERTA_NO_GRABADA, 0) > 0:
        alertas.append(f"ALERTA: {c[metricas.REGISTRO_ALERTA_NO_GRABADA]} alertas del registro no se pudieron grabar: las filas de las últimas {politicas.HORAS_REGISTRO_BUSQUEDAS} horas se borran a su hora.")
    alertas_reg = c.get(metricas.REGISTRO_ALERTA, 0)
    if alertas_reg > 0:
        partes.append(_linea("alertas del registro de búsquedas", f"{alertas_reg} (se conservan {politicas.ATAQUES_DIAS_DE_VIDA} días las últimas {politicas.HORAS_REGISTRO_BUSQUEDAS} horas)"))
    if c.get(metricas.ATAQUE_SUBRED_MARCADA, 0) > 0:
        partes.append(_linea("subredes marcadas", c[metricas.ATAQUE_SUBRED_MARCADA]))
    sin_clave = c.get(metricas.ATAQUE_SIN_CLAVE, 0)
    no_grabado = c.get(metricas.ATAQUE_NO_GRABADO, 0)
    if no_grabado > 0:
        alertas.append(f"ALERTA: {no_grabado} pedidos de una conexión marcada NO se guardaron (falló la inserción o se llegó al tope de {politicas.ATAQUES_MAX_FILAS_MARCA} filas por conexión). "
                      f"El registro de ataques tiene huecos.")
    if sin_clave > 0:
        alertas.append(f"ALERTA: {sin_clave} pedidos de una conexión marcada NO se registraron porque falta la clave pública del registro de ataques "
                      f"({politicas.ATAQUES_CLAVE_PUBLICA}). Ver el documento del despliegue de la clave.")

    # Los envíos que pide la persona: en el acto / a la cola. Sin alerta,
    # a propósito: «a la cola» es legítimo (un destino de Telegram, un corte
    # blando) y un umbral sería inventado. Lo que muestra es que el despacho en
    # el acto no dejó de funcionar sin que nadie se enterara: si una persona pidió
    # y todo cae a la cola, el cociente lo dice.
    partes.append(_linea("envíos pedidos: en el acto / a la cola",
                         f"{c.get(metricas.ENVIOS_EN_EL_ACTO, 0)}/"
                         f"{c.get(metricas.ENVIOS_EN_EL_ACTO_A_LA_COLA, 0)}"))

    lento = c.get(metricas.BOT_MENSAJE_MS_MAXIMO, 0) / 1000
    partes.append(_linea("bot: mensaje más lento (s)", _coma(lento)))
    if lento > politicas.SEGUNDOS_MENSAJE_LENTO:
        alertas.append(
            f"ALERTA: un mensaje del bot tardó {_coma(lento)} s. El bot atiende "
            f"de a un mensaje: mientras uno espera al PJ, los que vienen detrás "
            f"esperan con él.")

    espera = c.get(metricas.BOT_ESPERA_MS_MAXIMO, 0) / 1000
    partes.append(_linea("bot: espera más larga (s)", _coma(espera)))
    if espera > politicas.SEGUNDOS_MENSAJE_LENTO:
        alertas.append(
            f"ALERTA: alguien esperó {_coma(espera)} s desde que escribió hasta "
            f"que el bot lo atendió. Si el mensaje más lento es corto y la "
            f"espera larga, hubo fila con el PJ contestando bien: es la señal "
            f"para atender mensajes en paralelo.")

    sin_formato = c.get(metricas.TELEGRAM_SIN_FORMATO, 0)
    partes.append(_linea("Telegram: mensajes sin formato", sin_formato))
    if sin_formato:
        alertas.append(
            f"REVISAR: Telegram rechazó el formato de {sin_formato} mensajes, y "
            f"salieron sin negritas. Lo que viene de datos se escapa, así que "
            f"algo armó HTML roto: el detalle está en el log del bot o del "
            f"sender.")

    # La red intermitente se arregla sola y por eso hay que verla. El
    # mensaje salió —eso es lo que hace el reintento—, así que no hay ningún
    # error que mirar: si esto sube, el próximo corte puede durar más que los
    # tres intentos y ahí sí alguien se queda sin su aviso.
    reintentos = c.get(metricas.TELEGRAM_REINTENTOS_RED, 0)
    partes.append(_linea("Telegram: reintentos por red", reintentos))
    if reintentos:
        alertas.append(
            f"REVISAR: hubo {reintentos} reintentos por corte de red al "
            f"escribirle a Telegram. Los mensajes salieron; lo que dice el "
            f"número es que la red estuvo intermitente.")

    # Un bucle que aguanta no deja rastro: con los reintentos, las caídas por un
    # 502 o un 429 no matan al bot y dejan de verse. La línea sale siempre, aunque
    # esté en cero, para que la ausencia de quejas no se lea como salud.
    por_codigo = {k.split(":", 1)[1]: v for k, v in c.items()
                  if k.startswith(metricas.PREFIJO_TELEGRAM_TRANSITORIOS)}
    transitorios = sum(por_codigo.values())
    detalle = ", ".join(f"{cod}: {n}" for cod, n in sorted(por_codigo.items()))
    partes.append(_linea("Telegram: reintentos por respuesta suya",
                         f"{transitorios} ({detalle})" if detalle
                         else transitorios))
    # LOS 4xx son nuestros y se alertan desde el primero: un 429 es Telegram
    # diciendo que pedimos de más, y eso no se arregla esperando a que pase.
    nuestros = sum(n for cod, n in por_codigo.items() if cod.startswith("4"))
    if nuestros:
        alertas.append(
            f"REVISAR: {nuestros} reintentos por un 4xx de Telegram. Un 429 no "
            f"es una tarde mala suya: es que estamos pidiendo de más, y el "
            f"reintento lo tapa sin arreglarlo.")
    if transitorios >= politicas.REINTENTOS_TRANSITORIOS_ALERTA_DIA:
        alertas.append(
            f"REVISAR: {transitorios} reintentos porque Telegram contestó algo "
            f"transitorio. Los mensajes salieron; lo que dice el número es que "
            f"su servicio estuvo degradado, y el próximo corte puede durar más "
            f"que los intentos.")

    # Cuánta gente pide que le expliquemos un movimiento. Es el número
    # del que R3 hace depender qué modelo se usa y dónde corre, y sale sin
    # generar ninguna explicación. **va a dar cero por semanas**, y eso está
    # escrito para que no se lea como una falla: con el producto sin lanzar no
    # hay quién lo apriete, y su valor empieza el día del lanzamiento público.
    pedidos = {k.split(":", 1)[1]: v for k, v in c.items()
               if k.startswith(metricas.PREFIJO_EXPLICACION_PEDIDA)}
    detalle_p = ", ".join(f"{p}: {n}" for p, n in sorted(pedidos.items()))
    partes.append(_linea("explicación pedida",
                         f"{sum(pedidos.values())} ({detalle_p})" if detalle_p
                         else sum(pedidos.values())))

    # El resumen en lenguaje llano: pedidos y cómo terminaron. Sale aunque esté en cero, como la de arriba.
    llano = {k.split(":", 1)[1]: v for k, v in c.items() if k.startswith(metricas.PREFIJO_LLANO_IA)}
    detalle_l = ", ".join(f"{e}: {n}" for e, n in sorted(llano.items()))
    sin_explicar = c.get(metricas.LLANO_PUNTOS_SIN_EXPLICAR, 0)
    if sin_explicar:
        detalle_l += f"; puntos sin explicar: {sin_explicar}"
    partes.append(_linea("en lenguaje llano", f"{sum(llano.values())} ({detalle_l})" if detalle_l
                         else sum(llano.values())))

    # Por qué puerta entró alguien al bot: agregado del día, sin personas.
    entradas = {k.split(":", 1)[1]: v for k, v in c.items()
                if k.startswith(metricas.PREFIJO_ENTRADA_ORIGEN)}
    detalle_e = ", ".join(f"{o}: {n}" for o, n in sorted(entradas.items()))
    partes.append(_linea("entradas al bot por puerta",
                         f"{sum(entradas.values())} ({detalle_e})" if detalle_e
                         else sum(entradas.values())))

    cortes = c.get(metricas.BOT_CORTES_PJ, 0)
    partes.append(_linea("bot: cortes al PJ", cortes))
    if cortes >= politicas.CORTES_PJ_ALERTA_DIA:
        alertas.append(
            f"ALERTA: el bot cortó {cortes} veces las consultas al PJ porque no "
            f"respondía. El problema es el PJ, no el bot: mientras dura cada "
            f"corte, las lecturas muestran lo guardado y los números no se "
            f"buscan.")

    srv = datos.get("servidor") or {}
    ram, disco, base = (srv.get("ram_disponible_mb"), srv.get("disco_libre"),
                        srv.get("base_mb"))
    partes += [_linea("RAM disponible (MB)", "-" if ram is None else int(ram)),
               _linea("disco libre", "-" if disco is None else f"{int(disco * 100)}%"),
               _linea("base (MB)", "-" if base is None else _coma(base))]
    if ram is not None and ram < politicas.MB_RAM_DISPONIBLE_MINIMA:
        alertas.append(f"ALERTA: poca RAM disponible, {int(ram)} MB. Esto sí se "
                       f"mueve con plata: una máquina más grande.")
    if disco is not None and disco < politicas.FRACCION_DISCO_LIBRE_MINIMA:
        alertas.append(f"ALERTA: poco disco libre, {int(disco * 100)}%. Esto sí "
                       f"se mueve con plata.")

    ses = datos.get("ses")
    if ses is not None and "error" in ses:
        partes.append(_linea("SES", "sin leer"))
        alertas.append(
            f"REVISAR: no se pudo leer la cuenta de SES ({ses['error']}). "
            f"Mientras no se lea no sabemos si sigue en sandbox, donde el correo "
            f"solo llega a direcciones verificadas a mano. Falta el permiso "
            f"ses:GetAccount para el usuario del sistema.")
    elif ses is not None:
        enviados, maximo_24h = ses.get("enviados_24h") or 0, ses.get("max_24h") or 0
        partes.append(_linea("SES enviados en 24 h", f"{int(enviados)}/{int(maximo_24h)}"))
        if not ses.get("produccion"):
            alertas.append(
                "ALERTA: SES sigue en sandbox: el correo solo llega a direcciones "
                "verificadas a mano, así que el alta por correo no le funciona a "
                "nadie más. La salida se pide a AWS: no es plata.")
        elif maximo_24h and enviados >= umbral * maximo_24h:
            alertas.append(
                f"ALERTA: SES mandó {int(enviados)} de {int(maximo_24h)} correos "
                f"permitidos en 24 horas. Más cuota se pide a AWS: no es plata.")

    sns = datos.get("sns")
    if sns is not None and "error" in sns:
        partes.append(_linea("SNS de rebotes", "sin leer"))
        alertas.append(
            f"REVISAR: no se pudo leer la suscripción de SNS de rebotes y quejas "
            f"({sns['error']}). Mientras no se lea no sabemos si AWS nos avisa "
            f"los rebotes. Si es falta de permiso, es sns:ListSubscriptionsByTopic "
            f"para el usuario del sistema.")
    elif sns is not None:
        partes.append(_linea("SNS de rebotes confirmadas",
                             f"{sns['confirmadas']}/{sns['suscripciones']}"))
        if not sns["confirmadas"]:
            alertas.append(
                "ALERTA: la suscripción de SNS de rebotes y quejas no está "
                "confirmada: AWS no nos avisa ningún rebote ni queja. Se confirma "
                "en la consola de SNS, con Solicitar confirmación.")

    resp = datos.get("respaldo")
    if resp is not None and "error" in resp:
        partes.append(_linea("último respaldo", "sin leer"))
        alertas.append(
            f"REVISAR: no se pudo leer si hay respaldo de la base ({resp['error']}). "
            f"Mientras no se lea no sabemos si existe. Si es falta de permiso, son "
            f"las lecturas de Lightsail de la política expe-lectura-resumen.")
    elif resp is not None:
        horas = resp.get("horas")
        partes.append(_linea("último respaldo (horas)",
                             "ninguno" if horas is None else int(horas)))
        # Las dos líneas salen siempre, no solo cuando algo falla: una pieza que
        # habla únicamente al romperse se lee igual que una que nadie miró. Sin la
        # palabra «instantánea» a propósito: es la que usan las alertas de abajo, y
        # un test las distingue por su ausencia.
        ultima = resp.get("ultima_automatica")
        partes.append(_linea(
            "último respaldo automático",
            "ninguno" if ultima is None else
            fechas.con_hora(ultima.astimezone(politicas.TZ))))
        if resp.get("con_automaticas") and not resp.get("sin_automaticas"):
            estado = "activado"
        elif resp.get("con_automaticas"):
            estado = "activado, salvo " + ", ".join(resp["sin_automaticas"])
        else:
            estado = "APAGADO"
        partes.append(_linea("respaldos automáticos (add-on)", estado))
        # Dos hechos distintos: ninguna instancia con automáticas es una alerta, y
        # alguna sin ellas (una copia temporal) es otra. Con una sola bandera, una
        # copia temporal diría que no hay respaldo de la base, que es falso y es la
        # alerta que se deja de leer.
        if not resp.get("con_automaticas"):
            alertas.append(
                "ALERTA: las instantáneas automáticas de Lightsail no están "
                "activadas en NINGUNA instancia, y sin ellas no hay respaldo "
                "periódico de la base. Se activan en la consola de Lightsail, "
                "pestaña Snapshots de la instancia.")
        elif resp.get("sin_automaticas"):
            alertas.append(
                "REVISAR: sin instantáneas automáticas, " +
                ", ".join(resp["sin_automaticas"]) + ". Las demás sí tienen, así "
                "que el respaldo de la base está. Si es una copia de prueba, "
                "acordate de borrarla: cuesta por hora y tiene datos reales.")
        if horas is None:
            alertas.append(
                "ALERTA: la instancia no tiene ninguna instantánea. Si se pierde "
                "el disco, se pierde la base.")
        elif horas > politicas.HORAS_SIN_RESPALDO_ALERTA:
            alertas.append(
                f"ALERTA: la última instantánea tiene {int(horas)} horas. Las "
                f"automáticas corren una vez por día, a las 05:00: la de hoy no "
                f"se hizo.")

    for a in alertas:
        partes += _envuelto(a)
    partes.append("")
    return partes


def seccion_edictos(datos):
    """El archivo de edictos y los días del día (R8).

    Cada día es uno de tres, y solo el que no pudimos leer es un hueco: un edicto
    de ese día no se encuentra hasta leerlo. Por eso alerta, igual que un número
    de publicación que falta.
    """
    c = datos["conteos"]
    archivo = datos.get("archivo_edictos") or {}
    partes = ["EDICTOS"]
    # Prendido o apagado, todos los días. Apagado también se dice: una línea que
    # solo aparece prendido no distingue apagado de "la línea se rompió".
    if politicas.EDICTOS_ACTIVO and politicas.EDICTOS_PRENDIDO_EL:
        estado = f"prendido desde el {fechas.corta_completa(politicas.EDICTOS_PRENDIDO_EL)}"
    elif politicas.EDICTOS_ACTIVO:
        estado = "prendido, solo en prueba"
    else:
        estado = "apagado"
    partes.append(_linea("seguimiento", estado))
    if archivo.get("error"):
        partes.append(_linea("archivo", f"sin leer ({archivo['error']})"))
    else:
        vieja = archivo.get("mas_vieja")
        partes += [_linea("publicaciones guardadas", archivo.get("publicaciones", 0)),
                   _linea("archivo (MB)", _coma(archivo.get("bytes", 0) / 1_000_000)),
                   _linea("la más vieja", f"{fechas.corta_completa(vieja)}" if vieja else "-")]
    no_leidas = c.get(metricas.EDICTOS_NO_LEIDAS, 0)
    # Las perdidas son un estado del archivo, no un contador del día: salen de
    # mirar cómo está el archivo, así que no cuentan dos veces la misma pérdida y
    # bajan solas cuando un día sin leer se recupera. Que el número baje de un día
    # para otro es correcto.
    perdidas = datos.get("edictos_perdidas", 0)
    partes += [_linea("días leídos", c.get(metricas.EDICTOS_LEIDAS, 0)),
               _linea("días sin publicación", c.get(metricas.EDICTOS_SIN_PUBLICACION, 0)),
               _linea("días que no pudimos leer", no_leidas),
               _linea("publicaciones perdidas", perdidas),
               _linea("hábil sin publicación",
                      c.get(metricas.EDICTOS_HABIL_SIN_PUBLICACION, 0)),
               _linea("inhábil con publicación",
                      c.get(metricas.EDICTOS_INHABIL_CON_PUBLICACION, 0))]
    if no_leidas or perdidas:
        partes.append("  HAY PUBLICACIONES SIN LEER: un edicto de esos días no se")
        partes.append("  encuentra hasta leerlas.")
    # Un título de grupo que no conocemos: los edictos de ese grupo
    # salen sin tipo en la página, que es el lado seguro. Hay que sumar su huella.
    desconocidos = c.get(metricas.EDICTOS_TITULOS_DESCONOCIDOS, 0)
    partes.append(_linea("títulos de tipo desconocido", desconocidos))
    if desconocidos:
        partes.append("  HAY UN TIPO DE EDICTO QUE NO CONOCEMOS: esos edictos salen sin")
        partes.append("  tipo hasta sumar su huella a edictos.TIPOS_DE_EDICTO.")
    # Las entradas sin corte de firma. Una entrada sin corte no muestra su
    # texto en la página, y su búsqueda mira también la firma: si la
    # proporción sube, cambió la forma de las firmas del Poder Judicial.
    entradas = c.get(metricas.EDICTOS_ENTRADAS, 0)
    sin_corte = c.get(metricas.EDICTOS_SIN_CORTE_FIRMA, 0)
    por_ciento = 100 * sin_corte / entradas if entradas else 0
    partes.append(_linea("entradas sin corte de firma",
                         "sin publicaciones" if not entradas
                         else f"{sin_corte} de {entradas} ({por_ciento:.1f}%)"))
    if por_ciento >= politicas.POR_CIENTO_SIN_CORTE_FIRMA_ALERTA:
        partes += _envuelto(
            "  ALERTA: cambió la forma de las firmas. Esas entradas no muestran "
            "su texto en la página, y al buscarlas se mira también la firma, "
            "así que el nombre de quien despacha los edictos coincide.")
    # Los dos que no se cierran solos, y van aparte de la línea de arriba a
    # propósito. "Sin leer" es casi siempre algo que todavía
    # no pasó: la corrida siguiente lo reintenta. Estos dos no.
    agotados = datos.get("edictos_sin_reintentos", 0)
    atraso = datos.get("edictos_atraso")
    partes.append(_linea("días que agotaron los reintentos", agotados))
    partes.append(_linea("atraso del archivo (días)",
                         "sin archivo" if atraso is None else atraso))
    if agotados:
        partes += _envuelto(
            f"  ALERTA: {agotados} día(s) agotaron los {politicas.INTENTOS_DIA_EDICTOS} "
            f"reintentos y NO se van a recuperar solos. Es el único agujero "
            f"definitivo de la ventana: un edicto publicado esos días no lo "
            f"encuentra ningún rastreo. Se llenan a mano con `llenar`.")
    if (politicas.EDICTOS_ACTIVO and atraso is not None
            and atraso > politicas.DIAS_ATRASO_ARCHIVO_ALERTA):
        partes += _envuelto(
            f"  ALERTA: el archivo lleva {atraso} días sin registrar un día nuevo. "
            f"La bajada se pone al día sola hasta "
            f"{politicas.DIAS_PONERSE_AL_DIA_EDICTOS} días; pasado eso lo que "
            f"falte sale de su alcance y hay que volver al llenado a mano. "
            # Pasado el plazo, la cuenta daría días negativos.
            + (f"Quedan {politicas.DIAS_PONERSE_AL_DIA_EDICTOS - atraso} días."
               if atraso < politicas.DIAS_PONERSE_AL_DIA_EDICTOS
               else "Ya pasó ese plazo: lo que falte se llena a mano con `llenar`."))
    # La fila dice "leida" y el PDF no está en disco. Las dos
    # mitades del archivo —la contabilidad y los archivos— se leen por separado
    # y no se comparan solas: "cuántas publicaciones hay" sale del disco y las
    # tres cuentas del día salen de las filas, cada una coherente consigo misma.
    # Degrada bien, porque la tanda manda el día a `dias_por_releer`,
    # y miente igual: el resumen cuenta como archivo lo que no está.
    sin_archivo = datos.get("edictos_leidas_sin_archivo") or []
    partes.append(_linea("días «leída» sin su PDF en disco", len(sin_archivo)))
    if sin_archivo:
        partes += _envuelto(
            f"  ALERTA: {len(sin_archivo)} día(s) figuran leídos y su publicación "
            f"no está en el archivo. La más vieja es del "
            f"{fechas.corta_completa(sin_archivo[0])}. Un rastreo sobre esos días no "
            f"encuentra nada y los manda a releer, así que el archivo cubre "
            f"menos de lo que dice. Se recuperan con `llenar`.")
    tandas = c.get(metricas.EDICTOS_TANDAS_CORRIDAS, 0)
    bajadas_fallidas = c.get(metricas.EDICTOS_BAJADAS_FALLIDAS, 0)
    partes += [_linea("tandas corridas", tandas),
               _linea("bajadas de la noche que fallaron", bajadas_fallidas)]
    # Solo con el seguimiento prendido: apagado, la tanda no corre nunca y la
    # alerta saldría todos los días, que es cómo una alerta deja de leerse.
    if politicas.EDICTOS_ACTIVO and not tandas:
        partes.append("  LA TANDA NO CORRIÓ: no se leyó nada nuevo ni se hizo ningún")
        partes.append("  rastreo. No es lo mismo que correr y no encontrar nada.")
    if bajadas_fallidas:
        partes.append("  LA BAJADA DE LA NOCHE FALLÓ: la tanda corrió sobre lo que ya")
        partes.append("  había en el archivo.")
    iues_fallidos = c.get(metricas.EDICTOS_IUES_FALLIDOS, 0)
    if iues_fallidos:
        # Sin esta línea, el camino por expediente podría fallar todas las noches
        # y el resumen diría «avisos de edictos por expediente 0», igual que un día
        # tranquilo.
        partes += _envuelto(
            f"  ALERTA: el camino de edictos por expediente falló {iues_fallidos} veces: quien sigue "
            f"un expediente no recibió los avisos de edictos de ese expediente. El de nombre corrió "
            f"igual. El motivo está en el log de expe-edictos.")
    por_tope = c.get(metricas.EDICTOS_RASTREOS_POR_TOPE, 0)
    partes += [_linea("rastreos hechos", c.get(metricas.EDICTOS_RASTREOS_HECHOS, 0)),
               _linea("rastreos postergados por el tope", por_tope),
               _linea("rastreos esperando el archivo", c.get(metricas.EDICTOS_RASTREOS_SIN_ARCHIVO, 0)),
               _linea("seguimientos sin Telegram",
                      c.get(metricas.EDICTOS_SEGUIMIENTOS_SIN_DESTINO, 0)),
               # A cuántas personas les dijimos que todavía no pudimos buscar
               # Va aparte de "esperando el archivo": esperar sin
               # saberlo y esperar avisada son dos hechos distintos.
               _linea("avisos de demora a la persona",
                      c.get(metricas.EDICTOS_AVISOS_DEMORA, 0))]
    # El camino por IUE, aparte del de nombre. Son dos cosas
    # distintas y un contador para las dos no las separa: el de nombre
    # tiene tope del día, y este no tiene tope; los dos miran los doce
    # meses del archivo. Y se cuenta como los demás: un día sin avisos y
    # un día en que el camino no corrió dan cero los dos.
    iue_sin_archivo = c.get(metricas.EDICTOS_IUE_SIN_ARCHIVO, 0)
    partes += [_linea("búsquedas hacia atrás por expediente",
                      c.get(metricas.EDICTOS_IUE_RASTREOS, 0)),
               _linea("avisos de edictos por expediente",
                      c.get(metricas.EDICTOS_IUE_AVISOS, 0)),
               _linea("apariciones nuevas de un edicto ya avisado",
                      c.get(metricas.EDICTOS_IUE_APARICIONES, 0)),
               _linea("expedientes esperando los doce meses", iue_sin_archivo)]
    if iue_sin_archivo:
        partes.append("  HAY EXPEDIENTES ESPERANDO EL ARCHIVO: su búsqueda hacia atrás")
        partes.append("  no se hizo, y el alta les dijo que les íbamos a avisar.")
    # La búsqueda al pedirla. Corre cada minuto, así que una
    # falla que se repite no la ve nadie si no se cuenta, y pasado el tope deja
    # de intentar: desde ahí la persona espera a la tanda de la noche.
    # Un derivado que está y no se pudo leer, alertado desde el primero: el error
    # se loguea en cada búsqueda, y sin esta línea ningún instrumento lo levanta.
    ilegibles = c.get(metricas.EDICTOS_LECTURA_FALLIDA, 0)
    partes.append(_linea("derivados ilegibles en el archivo", ilegibles))
    if ilegibles:
        partes += _envuelto(
            f"  ALERTA: {ilegibles} vez/veces un derivado que ESTÁ en el archivo "
            f"no se pudo leer. No es un día que el Poder Judicial no nos dio: es "
            f"el archivo inconsistente, y la búsqueda se corta a propósito para "
            f"no entregar un resultado parcial como «no encontramos». Se arregla "
            f"con scripts/precomputar_edictos.py; el motivo está en el log.")
    # El conteo del lenguaje. Con el interruptor apagado la línea no aparece, para no sumar ruido a un resumen que se lee todos los días.
    if politicas.LENGUAJE_ACTIVO or c.get(metricas.LENGUAJE_PALABRAS) or c.get(metricas.LENGUAJE_FORMULAS):
        partes.append(_linea("lenguaje (palabras, fórmulas)",
                             f"{c.get(metricas.LENGUAJE_PALABRAS, 0)} y {c.get(metricas.LENGUAJE_FORMULAS, 0)}"))
    # Las líneas guardadas de la coincidencia. Los dos
    # números juntos, y hacen falta los dos: sin el de las usadas, «ninguna
    # línea vieja» se lee igual que «ninguna línea guardada», y el segundo es el
    # de los avisos que no tienen la línea guardada (medir el efecto y no la
    # actividad).
    usadas = c.get(metricas.EDICTOS_LINEA_USADA, 0)
    viejas = c.get(metricas.EDICTOS_LINEA_VIEJA, 0)
    partes += [_linea("páginas mostradas leyendo la línea guardada", usadas),
               _linea("líneas guardadas que ya no eran su entrada", viejas)]
    if viejas:
        partes += _envuelto(
            f"  ALERTA: {viejas} vez/veces la línea guardada de una coincidencia no "
            f"era la entrada esperada, así que la página la leyó por página, más "
            f"lento. **Nada falla y por eso se cuenta**: lo que significa es que el "
            f"precomputado se regeneró y las líneas quedaron viejas. Se arregla con "
            f"scripts/rellenar_lineas_edictos.py.")
    fallidas = c.get(metricas.EDICTOS_RASTREOS_FALLIDOS, 0)
    partes.append(_linea("búsquedas al pedirlas que fallaron", fallidas))
    if fallidas >= politicas.MAX_FALLAS_RASTREOS_DIA:
        partes += _envuelto(
            f"  ALERTA: la búsqueda al pedirla falló {fallidas} veces y dejó de "
            f"intentar por hoy. Los rastreos pedidos quedan para la tanda de la "
            f"noche. El motivo está en el log de expe-edictos-pedidas.")
    elif fallidas:
        partes += _envuelto(
            f"  ALERTA: la búsqueda al pedirla falló {fallidas} vez/veces. Se "
            f"reintenta al minuto siguiente; el motivo está en el log de "
            f"expe-edictos-pedidas.")
    # Los rastreos trabados son una alerta y no una línea, porque una línea no
    # se lee. Mientras está pendiente, la persona activó el seguimiento y no
    # recibe nada, con un texto que le dijo que le íbamos a escribir.
    trabados = datos.get("edictos_trabados") or []
    partes.append(_linea(f"rastreos trabados (+{politicas.HORAS_RASTREO_TRABADO} h)",
                         len(trabados)))
    if trabados:
        partes += _envuelto(
            f"  ALERTA: {len(trabados)} rastreo(s) llevan más de "
            f"{politicas.HORAS_RASTREO_TRABADO} horas sin resolverse, y la tanda "
            f"corre una vez por día: a esta altura ya hubo dos corridas. El más "
            f"viejo se pidió el {fechas.corta_completa(trabados[0][1].date())}. Esas "
            f"personas activaron el seguimiento y NO ESTÁN RECIBIENDO NADA. Por "
            f"qué lo dicen las líneas de arriba: la tanda que no corrió, el "
            f"archivo que no cubre la ventana, o el tope del día.")
    if por_tope:
        partes.append("  SE ALCANZÓ EL TOPE DE RASTREOS DEL DÍA: puede ser un abuso")
        partes.append("  repartido en varias cuentas (R8, medida 4).")
    partes.append("")
    return partes


def consultas_de_personas(datos):
    """Las consultas al PJ que pidió una persona, y los dos topes por hora.

    Los topes son para ENTERARSE, no para proteger: por eso sale
    siempre el pico del día, se haya alcanzado o no. Si nadie llega ni cerca,
    se bajan; si se alcanzan, la alerta lo dice. Agregado del día, sin de quién
    ni de qué expediente.
    """
    c = datos["conteos"]
    picos = datos.get("picos") or {}
    lineas = ["CONSULTAS AL PJ QUE PIDIÓ UNA PERSONA",
              _linea("consultas", c.get(metricas.CONSULTAS_DE_PERSONAS, 0)),
              _linea("pico en una hora",
                     f"{picos.get('global', 0)}/{politicas.MAX_CONSULTAS_PJ_HORA}"),
              _linea("pico de una cuenta",
                     f"{picos.get('por_usuario', 0)}/"
                     f"{politicas.MAX_CONSULTAS_IUE_USUARIO_HORA}")]
    afuera_global = c.get(metricas.TOPE_CONSULTAS_GLOBAL, 0)
    afuera_cuenta = c.get(metricas.TOPE_CONSULTAS_USUARIO, 0)
    if afuera_global:
        lineas += _envuelto(
            f"ALERTA: se alcanzó el tope global y {afuera_global} consultas "
            "quedaron afuera. Puede ser uso real que creció o un programa "
            "repartido en muchas cuentas: el tope lo hace visible, no lo "
            "impide.")
    if afuera_cuenta:
        lineas += _envuelto(
            f"ALERTA: {afuera_cuenta} consultas de número quedaron afuera por "
            "el tope de una cuenta.")
    # Las consultas sin cuenta del alta por web. Solo si hubo: con la llave apagada (producción hoy) no suman renglones.
    sin_cuenta = c.get(metricas.CONSULTAS_SIN_CUENTA, 0)
    afuera_ip = c.get(metricas.TOPE_SIN_CUENTA_IP, 0)
    afuera_cupo = c.get(metricas.TOPE_SIN_CUENTA, 0)
    afuera_dia = c.get(metricas.TOPE_BUSQUEDA_NOMBRE_DIA, 0)
    afuera_ip_dia = c.get(metricas.TOPE_BUSQUEDA_NOMBRE_IP_DIA, 0)
    techo_avisado = c.get(metricas.BUSQUEDA_NOMBRE_TECHO_AVISADO, 0)
    if sin_cuenta or afuera_ip or afuera_cupo or afuera_dia or afuera_ip_dia or techo_avisado:
        lineas += [_linea("consultas sin cuenta", sin_cuenta),
                   _linea("sin cuenta, afuera por la IP", afuera_ip),
                   _linea("sin cuenta, afuera por el cupo", afuera_cupo),
                   _linea("búsquedas por nombre, afuera por el tope del día", afuera_dia),
                   _linea("búsquedas por nombre, afuera por la conexión del día", afuera_ip_dia),
                   _linea("búsquedas por nombre, el día llegó al número de aviso", techo_avisado)]
    lineas.append("")
    return lineas


def mails_de_la_web(datos):
    """Los mails que dispara la web sin cuenta de por medio: la verificación
    del alta y el link nuevo, con su tope global por hora.

    Son los que un programa puede usar para bombardear casillas ajenas y
    quemar la reputación del dominio en SES. Sale el pico aunque no se
    alcance, igual que en las consultas: los topes son para enterarse.
    """
    c = datos["conteos"]
    picos = datos.get("picos") or {}
    lineas = ["MAILS QUE SE PIDEN DESDE LA WEB",
              _linea("pico verificación/hora",
                     f"{picos.get('mails_verificacion', 0)}/"
                     f"{politicas.MAX_MAILS_VERIFICACION_HORA}"),
              _linea("pico link nuevo/hora",
                     f"{picos.get('mails_renovacion', 0)}/"
                     f"{politicas.MAX_MAILS_RENOVACION_HORA}"),
              _linea("altas frenadas: trampa", c.get(metricas.ALTAS_FRENADAS_TRAMPA, 0)),
              _linea("altas frenadas: sin hora", c.get(metricas.ALTAS_FRENADAS_SIN_HORA, 0)),
              _linea("altas frenadas: rápido", c.get(metricas.ALTAS_FRENADAS_RAPIDO, 0))]
    for clave, que in ((metricas.TOPE_MAILS_VERIFICACION, "de verificación"),
                       (metricas.TOPE_MAILS_RENOVACION, "de link nuevo")):
        afuera = c.get(clave, 0)
        if afuera:
            lineas += _envuelto(
                f"ALERTA: se alcanzó el tope de mails {que} y {afuera} "
                "pedidos quedaron afuera. Puede ser uso real que creció o un "
                "programa: el tope lo hace visible, no lo impide.")
    lineas.append("")
    return lineas


def formulario_de_contacto(datos):
    """Cuántos mensajes salieron por el formulario y cuántos frenó cada filtro. Salen siempre, también en cero: son el
    número para decidir si un filtro sobra."""
    c = datos["conteos"]
    filas = [("enviados", metricas.CONTACTO_ENVIADOS),
             ("frenados: trampa", metricas.CONTACTO_FRENADO_TRAMPA),
             ("frenados: sin hora", metricas.CONTACTO_FRENADO_SIN_HORA),
             ("frenados: rápido", metricas.CONTACTO_FRENADO_RAPIDO)]
    filas += [(f"frenados: suma {que}", metricas.contacto_frenado_suma(motivo))
              for que, motivo in (("vacía", suma_firmada.FALTA), ("mal", suma_firmada.INCORRECTA),
                                  ("vencida", suma_firmada.VENCIDA), ("repetida", suma_firmada.USADA),
                                  ("inválida", suma_firmada.INVALIDA))]
    filas += [("frenados: prueba de trabajo", metricas.CONTACTO_FRENADO_PRUEBA),
              ("frenados: tope por conexión", metricas.CONTACTO_FRENADO_TOPE_IP),
              ("frenados: tope del día", metricas.CONTACTO_FRENADO_TOPE_DIA)]
    return ["FORMULARIO DE CONTACTO", *(_linea(etiqueta, c.get(clave, 0)) for etiqueta, clave in filas), ""]


def cuerpo(datos):
    c, t = datos["conteos"], datos["totales"]
    enviados = _avisos_enviados(datos["envios"])
    partes = [f"Resumen del {fechas.corta_completa(datos['dia'])}", ""]

    partes += ["ALTAS",
               _linea("pedidas", c.get(metricas.ALTAS_PEDIDAS, 0)),
               _linea("confirmadas", c.get(metricas.ALTAS_CONFIRMADAS, 0)),
               _linea("vencidas sin confirmar", c.get(metricas.ALTAS_VENCIDAS, 0)),
               _linea("movs. nuevos vistos al dar de alta", c.get(metricas.ALTA_MOVIMIENTOS_NUEVOS, 0)),
               ""]

    activas = t["suscripciones_activas"]
    usuarios = t["usuarios_activos"]
    partes += ["USO",
               _linea("suscripciones activas", activas),
               _linea("usuarios activos", usuarios),
               _linea("expedientes seguidos", t["expedientes_seguidos"]),
               _linea("expedientes por persona",
                      _coma(activas / usuarios) if usuarios else "-"),
               ""]

    partes += ["BAJAS",
               _linea("por comando", c.get(metricas.BAJAS_COMANDO, 0)),
               _linea("por link", c.get(metricas.BAJAS_LINK, 0)),
               _linea("por inactividad", c.get(metricas.BAJAS_INACTIVIDAD, 0)),
               ""]

    partes.append("AVISOS")
    detectados, cuadrados = datos.get("cuadre", (0, 0))
    partes.append(_linea("detectados / enviados", f"{detectados} / {cuadrados}"))
    if detectados != cuadrados:
        partes.append(f"ALERTA: {detectados - cuadrados} aviso(s) detectado(s) que no salieron. "
                      "Mirá `python -m cuadre_avisos --dias 2` en el servidor.")
    if datos["envios"]:
        for e in datos["envios"]:
            partes.append(_linea(f"{e['motivo']} · {e['estado']}", e["n"]))
    else:
        partes.append(_linea("ninguno", 0))
    partes.append("")

    consultas = c.get(metricas.CONSULTAS_PEDIDAS, 0)
    partes += ["CONSULTAS CON ABOGADO",
               _linea("pedidas", consultas),
               _linea("cada 100 avisos",
                      _coma(100 * consultas / enviados) if enviados else "-"),
               ""]

    # La cobertura del glosario: de los decretos que se abrieron con su texto,
    # en cuántos el glosario resaltó algo. SIN ALERTA, a propósito: no hay un umbral
    # decidido, y uno inventado sería una regla sacada de un caso. Cuenta
    # aperturas y no decretos distintos (R2), y un día sin ninguna se lee «-», no un
    # porcentaje de cero sobre cero.
    glosario_abiertos = c.get(metricas.GLOSARIO_DECRETOS_ABIERTOS, 0)
    glosario_con = c.get(metricas.GLOSARIO_DECRETOS_CON_TERMINOS, 0)
    partes += ["GLOSARIO",
               _linea("decretos abiertos con su texto", glosario_abiertos),
               _linea("con algún término resaltado", glosario_con),
               _linea("cobertura (%)",
                      _coma(100 * glosario_con / glosario_abiertos)
                      if glosario_abiertos else "-"),
               _linea("términos resaltados", c.get(metricas.GLOSARIO_TERMINOS, 0)),
               ""]

    partes.append("PODER JUDICIAL")
    partes += sin_corrida(c, datos["dia"])
    partes += [
               _linea("corridas del worker",
                      c.get(metricas.CORRIDAS_WORKER, 0)),
               # Los pedidos de verdad, contados donde se hacen, y no los
               # expedientes chequeados, que dejan afuera las
               # variantes del número, el número escrito en el bot, la
               # búsqueda del alta y el texto de cada decreto: una métrica que
               # mide otra cosa es peor que no tenerla, porque se decide con
               # ella. Los chequeos van aparte, con su nombre.
               _linea("consultas al PJ", c.get(metricas.PEDIDOS_PJ, 0)),
               *([f"  (desde el {fechas.corta_completa(politicas.PEDIDOS_PJ_DESDE)} cuenta cada "
                  f"pedido, con las variantes, el bot, el alta y los decretos: "
                  f"sube respecto de antes y no es una falla)"]
                 if politicas.PEDIDOS_PJ_DESDE <= datos["dia"]
                 < politicas.PEDIDOS_PJ_DESDE + timedelta(days=politicas.DIAS_AVISO_CAMBIO_METRICA)
                 else []),
               _linea("expedientes chequeados",
                      c.get(metricas.EXPEDIENTES_CHEQUEADOS, 0)),
               _linea("lecturas de personas", c.get(metricas.LECTURAS_PJ, 0)),
               *([f"  (desde el {fechas.corta_completa(politicas.METRICAS_POR_CORRIDA_DESDE)} los "
                  f"chequeados son solo del worker y los movimientos se miden "
                  f"por corrida: no se comparan con los días anteriores)"]
                 if politicas.METRICAS_POR_CORRIDA_DESDE <= datos["dia"]
                 < politicas.METRICAS_POR_CORRIDA_DESDE + timedelta(days=politicas.DIAS_AVISO_CAMBIO_METRICA)
                 else []),
               _linea("cadencia del worker (h)",
                      c.get(metricas.WORKER_HORAS) or "-"),
               _linea("fallos del WS", c.get(metricas.FALLOS_WS, 0)),
               # Un expediente que deja de aparecer puede ser una migración
               # del PJ. Varios el mismo día no son casualidad: es un cambio
               # del lado de ellos, y acá se ve.
               _linea("dejaron de aparecer",
                      c.get(metricas.DESAPARICIONES, 0)),
               # Separado de la desaparición a propósito: mientras no sepamos
               # si el WS distingue una de otra, este número es la
               # única forma de contestarlo. Si en meses nunca sube, el WS
               # devuelve no se encuentra también para las reservas.
               _linea("pasaron a reserva",
                      c.get(metricas.RESERVAS, 0)),
               _linea("consultas sin datos", c.get(metricas.SIN_DATOS, 0)),
               # La brecha entre lo que el WS devuelve y lo que guardamos: son
               # movimientos que comparten hash con otro del mismo día. Es una
               # decisión consciente, y se mide para que deje de
               # ser invisible.
               _linea("movs. repetidos en el día (corrida)",
                      c.get(metricas.MOVIMIENTOS_REPETIDOS_MAX, 0)),
               _linea("movs. sin fecha (corrida)",
                      c.get(metricas.MOVIMIENTOS_SIN_FECHA_MAX, 0)),
               ""]

    partes += seccion_edictos(datos)
    partes += consultas_de_personas(datos)
    partes += mails_de_la_web(datos)
    partes += formulario_de_contacto(datos)
    partes += capacidad(datos)
    partes += retardo_del_pj(datos)
    partes += alerta_sin_consultar(datos)
    partes += alerta_sedes_sin_datos(datos)

    partes += alerta_calendario(datos)
    partes += alerta_horario(datos)
    partes += alerta_direcciones(datos["dia"])
    partes += alerta_recursos(datos["dia"])
    partes += seccion_circulares(datos)
    partes += alerta_sin_datos(c)
    partes += alerta_vencimiento(c)
    partes += alerta_sin_fecha(c)
    partes += alerta_alta_novedades(c)

    partes.append("TIPOS DE MOVIMIENTO DESCONOCIDOS")
    if datos["tipos_urgentes"]:
        partes.append("  PARA CLASIFICAR YA. Mientras no estén en el")
        partes.append("  diccionario, avisan en los tres niveles y degradan")
        partes.append("  MENOS hasta volverlo MAS:")
        for x in datos["tipos_urgentes"]:
            partes.append(f"    {x['tipo']}: {x['veces']} apariciones en "
                          f"{x['expedientes_distintos']} expedientes")
    if datos["tipos_nuevos"]:
        partes.append("  nuevos hoy:")
        for x in datos["tipos_nuevos"]:
            partes.append(f"    {x['tipo']}: {x['veces']} apariciones en "
                          f"{x['expedientes_distintos']} expedientes")
    if not datos["tipos_urgentes"] and not datos["tipos_nuevos"]:
        partes.append("  ninguno")

    partes += ["", "Todos los números son agregados del día. Este resumen no "
               "lleva direcciones,", "IUEs ni expedientes concretos."]
    return "\n".join(partes)


def correr(conn, transporte, remitente, admin, dia=None):
    dia = dia or (datetime.now(politicas.TZ).date() - timedelta(days=1))
    datos = juntar(conn, dia)
    mensaje = mod_transporte.armar_mensaje_simple(remitente, admin,
                                                  asunto(datos), cuerpo(datos))
    resultado = transporte.enviar(mensaje)
    if not resultado.ok:
        log.error("el resumen del %s no salió: %s", dia, resultado.error)

    # MAIL APARTE, todos los días hasta que se resuelva. Una línea adentro de
    # un mail de métricas se pasa por alto, y esto no es una métrica: es una
    # tarea concreta con un procedimiento. Va a los dos lados, no a uno u
    # otro: el mail para que la tarea se vea, la línea del resumen para que el
    # resumen no diga que todo está bien cuando no lo está.
    aviso = calendario_vencido.enviar(transporte, remitente, admin, dia)

    return {"dia": dia, "enviado": resultado.ok, "aviso_calendario": aviso}


def main():
    ap = argparse.ArgumentParser(description="Resumen diario por mail.")
    ap.add_argument("--dia", help="AAAA-MM-DD; por defecto, ayer")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    # Y no corre en una instancia que no es la declarada. Es la guarda que
    # distingue una COPIA RESTAURADA: el `instance-id` de la metadata no viaja con
    # el disco. Sin la variable no frena nada (una máquina de desarrollo y el banco no la declaran).
    codigo = maquina.exigir_instancia()
    if codigo:
        return codigo

    faltan = [v for v in ("DATABASE_URL", "REMITENTE", "ADMIN_EMAIL")
              if not os.environ.get(v)]
    if faltan:
        print(f"Faltan variables: {', '.join(faltan)}", file=sys.stderr)
        return 1

    dia = date.fromisoformat(args.dia) if args.dia else None
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        total = correr(conn, mod_transporte.TransporteSES(),
                       os.environ["REMITENTE"], os.environ["ADMIN_EMAIL"], dia)
    log.info("listo: %s", total)
    return 0 if total["enviado"] else 1


if __name__ == "__main__":
    sys.exit(main())

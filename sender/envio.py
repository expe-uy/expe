#!/usr/bin/env python3
"""
Sender: consume la cola de `envios` y manda.

Proceso aparte del worker. La cola va separada del scraping, así que si el
proveedor de mail falla se reintenta el envío sin volver a consultar al PJ.

No decide a quién avisar ni cuándo: eso ya lo resolvió el worker al encolar.
Acá se arma el texto, se generan los tokens y se manda.

Uso:
    DATABASE_URL=... BASE_URL=https://ej.uy REMITENTE=avisos@ej.uy \
        python3 -m sender.envio --dry-run
"""

import enlaces
import argparse
import errores
import fechas
import logging
import os
import sys
from dataclasses import dataclass
import time as time_mod
from datetime import datetime, time, timedelta

import psycopg

import audiencias_db
import dias
import juzgados
import maquina
import marcado
import metricas
import politicas
from scripts.movimientos import clasificar, es_archivo
from inactividad import repositorio as inactividad_repositorio
from sender import confirmar_nombres as sender_confirmar
from sender import edictos as sender_edictos
from sender import recordatorios as sender_recordatorios
from sender import repositorio as repo
from sender import transporte
import textos

log = logging.getLogger("sender")

# Puede pasar legítimamente: la persona bajó su nivel entre que el worker
# encoló y el sender mandó, y ahora ningún movimiento del lote pasa el filtro.
SIN_VISIBLES = "sin movimientos visibles para el nivel de la suscripción"


@dataclass
class Armado:
    """Las piezas del aviso, antes de que cada canal las convierta en mensaje."""
    asunto: str
    cuerpo: str
    link_baja: str
    link_vista: str = ""
    hay_decreto: bool = False
    # El correo de borrar todo sale SIN cabeceras de baja (`armar_mensaje_simple`): no es un aviso del que haya que darse de baja.
    sin_baja: bool = False
    # En Telegram la dirección con token va en un botón de URL y no escrita (el lector la deletrea). `(texto, dirección)`.
    boton_url: tuple = None
    # Si el teclado lleva además «Menos avisos» y «Dejar de seguir»: no corresponden en una renovación ni en un aviso de inactividad.
    con_acciones: bool = True


def _boton(botones, motivo, url, con_acciones=True):
    """Los campos de `Armado` para el botón de URL de Telegram; vacío en el correo, que sí escribe el enlace."""
    if not botones:
        return {}
    return {"boton_url": (textos.BOTON_DEL_MOTIVO[motivo], url), "con_acciones": con_acciones}


def _link(base, ruta, token):
    return f"{base.rstrip('/')}/{ruta}/{token}"


def _meses_entre(desde, hasta):
    if desde is None:
        return 0
    return (hasta.year - desde.year) * 12 + (hasta.month - desde.month)


def armar(conn, d, base_url, canal="email"):
    """Devuelve un `Armado`, o None si no hay nada que decir.

    `canal` decide qué partes del cuerpo se arman como texto y cuáles quedan
    para los botones. Es la misma partición que usa CONSULTA: el texto
    neutral es compartido, la llamada a la acción cambia según el canal.
    """
    botones = canal == "telegram"
    # Uno solo por suscripción, reusado siempre: no vence y es idempotente.
    token_baja = repo.token_de_baja(conn, d["suscripcion_id"])
    link_baja = _link(base_url, "b", token_baja)
    vence_vista = (datetime.now(politicas.TZ)
                   + timedelta(days=politicas.TOKEN_VISTA_DIAS))
    # «Tus expedientes» al pie de todo correo: la entrada a la página de la cuenta, que es el índice de quien entra por
    # correo (en Telegram, `/expedientes`). El token sale de ESTA cuenta (el usuario del envío, nunca la dirección) y
    # vence siempre. No va en el de borrar todo, que confirma que no quede nada.
    enlace_cuenta = None
    if not botones and d["motivo"] != textos.BORRAR:
        enlace_cuenta = _link(base_url, "m", repo.token_de_cuenta(
            conn, d["usuario_id"], vence_vista, minimo_dias=politicas.DIAS_MINIMOS_ENLACE_CUENTA))

    if d["motivo"] == textos.MOVIMIENTO:
        if d.get("corrido"):
            # El aviso corrido trae también lo del día anterior que llegó después de que ese aviso salió.
            movs = repo.movimientos_del_corrido(conn, d["expediente_id"], d["fecha_lote"], str(politicas.TZ),
                                                d.get("optin_at"), d["suscripcion_id"], d["destino_id"])
        else:
            movs = repo.movimientos_del_lote(conn, d["expediente_id"], d["fecha_lote"],
                                             str(politicas.TZ), d.get("optin_at"))
        # Una línea por DÍA, no por movimiento: `tipo` registra por dónde pasó
        # el expediente, y siete movimientos son un día de tránsito interno,
        # no siete novedades. El nivel decide qué días se muestran.
        jornadas = dias.agrupar(movs, d["nivel"])
        if not jornadas:
            return None
        # El aviso llega sin que nadie lo pida, así que va corto y sin
        # recorrido. En Telegram, además, sin la sangría del mail: es de ancho
        # fijo y Telegram no la mantiene.
        render = dias.render_bot if botones else dias.render_mail
        # El texto del decreto no viaja en el mail (R2 y R3): solo cambia la
        # invitación a leerlo en la página, y en singular o plural según
        # cuántas resoluciones haya.
        cta = dias.cta(jornadas)

        # Dónde está ahora, la misma línea que el bot y la página. Se calcula
        # sobre los días que el aviso muestra, no sobre el lote crudo: un aviso en
        # MENOS no puede decir «ahora está en Mesa De Giro» nombrando un día que el
        # nivel acaba de filtrar. En la página la ubicación mira todo el expediente,
        # porque es una lectura que la persona pidió y el nivel gobierna lo que
        # empujamos, no lo que puede ver. Los días hábiles no van en el aviso
        # (`_linea_ubicacion`).
        mostrados = [m for m in movs
                     if any(m["fecha"] == j.fecha for j in jornadas)]
        # Qué día cuenta la línea de ubicación (se arma abajo, con la explicación de cada oficina), de las mismas dos
        # funciones que la arman: dos ideas de «el último día» serían dos días distintos.
        _ub = dias.donde_esta(mostrados) or dias.paso_por(mostrados)
        ubicacion_fecha = _ub[1] if _ub else None
        # Y el día de esa ubicación, en presente, igual que en la página y el
        # bot. Se vuelve a agrupar porque la ubicación sale de los días que
        # se muestran, y esos salen de agrupar.
        jornadas = dias.agrupar(movs, d["nivel"],
                                actual=dias.donde_esta(mostrados))
        # Sin la línea propia de una oficina que ya está en la lista, solo en
        # telegram. "El 11/09 pasó por Mesa De Giro y
        # Notificaciones" y tres renglones abajo "Pasó por la oficina de
        # Notificaciones" es el mismo dato dos veces. En el correo no: ahí la
        # línea propia lleva la explicación de la oficina, y se perdería.
        if botones:
            paso = dias.paso_por(mostrados)
            if paso:
                for jornada in jornadas:
                    if jornada.fecha != paso[1]:
                        continue
                    # Las claves salen de `recorrido`, el nombre crudo del poder judicial, y no de la frase:
                    # un nombre ya escrito para leer («la oficina Oficios») no está en el diccionario, y el
                    # filtro no sacaría nada sin que nada fallara.
                    claves = {clasificar(n)["clave"]
                              for n in jornada.recorrido} - {"", None}
                    jornada.lineas = jornada.lineas[:1] + [
                        l for l in jornada.lineas[1:] if l.clave not in claves]
        # Y sin repetir lo que la línea de ubicación acaba de decir: el título de
        # un día sin decreto es su recorrido, y saldría dos veces con dos fechas.
        # Se omite el título de ese día, no el día (`dias.render_mail`), y solo si
        # no trae decreto, porque ahí el título es la resolución.
        def _sin_titulo(j):
            return j.fecha == ubicacion_fecha and not j.decretos

        bloques = [(render(j, marcar=True, sin_titulo=_sin_titulo(j)) if botones
                    else render(j, sin_titulo=_sin_titulo(j)))
                   for j in jornadas]
        # Un día que se queda sin título y sin líneas no deja un bloque vacío.
        bloques = [b for b in bloques if b]
        # Qué es cada oficina que nombra la línea de ubicación: entre paréntesis en la frase o en un renglón propio
        # debajo (`_linea_ubicacion`). En el correo, sin las que su día ya explica en un renglón propio (Archivo, el
        # casillero de audiencias); el bot no escribe esos detalles.
        # Los nombres, como los elige `_linea_ubicacion`: el recorrido del día si lo hay, si no la oficina donde está.
        _paso = dias.paso_por(mostrados)
        _donde = None if _paso else dias.donde_esta(mostrados)
        nombrados = _paso[0] if _paso else ([_donde[0]] if _donde else [])
        explicaciones = []
        if nombrados:
            ya = (set() if botones else
                  set().union(*(dias.claves_explicadas_en_el_correo(j, _sin_titulo(j)) for j in jornadas)))
            explicaciones = dias.explicaciones_del_aviso(nombrados, ya)
        ubicacion = _linea_ubicacion(mostrados, marcar=botones, consultado=d.get("ultimo_chequeo_at"),
                                     explicaciones=explicaciones)
        # La audiencia que cita una resolución del aviso, si el worker la leyó: va al final de la lista.
        bloques += _lineas_de_audiencia(conn, d["expediente_id"], jornadas)
        lista = (marcado.unir("\n\n", bloques) if botones
                 else "\n\n".join(bloques))
        hay_decreto = any(j.decretos for j in jornadas)
        token = repo.crear_token(conn, d["suscripcion_id"], "vista",
                                 vence_vista, envio_id=d["id"])
        link_vista = _link(base_url, "v", token)
        # En Telegram el link va en un botón: fuera del texto, y además un
        # botón de URL no genera vista previa ni con las previews activas.
        asunto, cuerpo = textos.armar(
            textos.MOVIMIENTO, None if botones else link_baja, canal=canal, enlace_cuenta=enlace_cuenta,
            # SIN SUBRAYADO: el alias no es la primera línea, así que no es
            # el título del aviso, y el subrayado está reservado para los títulos. Queda la negrita,
            # que es lo que la persona busca en el mensaje.
            alias=_alias(d["alias"], botones), lista=lista, expediente=_expediente(d),
            ubicacion=ubicacion,
            # En Telegram la llamada a la acción ES el botón: dejar además la
            # línea "entrá acá:" la deja apuntando a nada.
            cta="" if botones else cta,
            link="" if botones else "\n" + link_vista)
        # El asunto dice si el juzgado escribió algo o si solo se movió (`html_correo` mira los dos).
        asunto = textos.asunto_movimiento(hay_decreto)
        return Armado(asunto, cuerpo, link_baja, link_vista,
                      hay_decreto=hay_decreto)

    if d["motivo"] == textos.RENOVACION:
        # El envío de renovación lleva el `fecha_lote` del aviso original, así
        # que el token nuevo abre exactamente el mismo lote que el link que
        # venció. No lista movimientos: es un reemplazo de link.
        # Solo si ese lote fue de un aviso: la renovación de un enlace que no vino de uno (sin lote, encolada con la fecha
        # de hoy) da un enlace sin aviso, que abre lo último, igual que el vencido.
        token = repo.crear_token(conn, d["suscripcion_id"], "vista", vence_vista,
                                 envio_id=d["id"] if repo.hubo_aviso_del_lote(conn, d["suscripcion_id"], d["fecha_lote"]) else None)
        return Armado(*textos.armar(textos.RENOVACION,
                                    None if botones else link_baja, canal, enlace_cuenta=enlace_cuenta,
                                    alias=_alias(d["alias"], botones), expediente=_expediente(d),
                                    link=_link(base_url, "v", token)),
                      link_baja=link_baja,
                      **_boton(botones, textos.RENOVACION, _link(base_url, "v", token), con_acciones=False))

    if d["motivo"] == textos.DESAPARICION:
        token = repo.crear_token(conn, d["suscripcion_id"], "vista",
                                 vence_vista, envio_id=d["id"])
        # La fecha es la del lote: el día que el worker vio que no estaba, el mismo que sella `estado_avisado_at` y que
        # dice la página de lo último registrado.
        # El correo dice «consultá en el juzgado» y da cómo llegar, con la ficha de la última sede que registramos
        # (y entonces el renglón del expediente va sin el juzgado, como en la reserva). Telegram no la lleva.
        ficha = "" if botones else juzgados.bloque_aviso(_juzgado(conn, d.get("sede")), textos, canal)
        return Armado(*textos.armar(textos.DESAPARICION,
                                    None if botones else link_baja, canal, enlace_cuenta=enlace_cuenta,
                                    alias=_alias(d["alias"], botones), fecha=fechas.corta(d["fecha_lote"]),
                                    expediente=_expediente(d, con_juzgado=not ficha),
                                    juzgado=textos.juzgado_de_la_desaparicion(ficha),
                                    audiencias=_audiencias_que_conociamos(conn, d),
                                    link=_link(base_url, "v", token)),
                      link_baja=link_baja, **_boton(botones, textos.DESAPARICION, _link(base_url, "v", token)))

    if d["motivo"] == textos.BIENVENIDA:
        # Lleva el enlace de baja, que es el motivo por el que existe, y también el del expediente (abajo).
        # El enlace al expediente es un token de vista SIN envío atado: abre el expediente, no un aviso. Va porque quien acaba de darse de alta puede esperar semanas el primer aviso.
        token = repo.crear_token(conn, d["suscripcion_id"], "vista", vence_vista)
        return Armado(*textos.armar(textos.BIENVENIDA,
                                    None if botones else link_baja, canal, enlace_cuenta=enlace_cuenta,
                                    alias=_alias(d["alias"], botones), expediente=_expediente(d),
                                    link=_link(base_url, "v", token)),
                      link_baja=link_baja)

    if d["motivo"] == textos.BORRAR:
        # El enlace que confirma borrar todo. El token se crea AL MANDAR
        # y no al pedir: el plazo corre desde que el correo sale, no desde que
        # entró a la cola. Vence y es de un solo uso, al revés que la baja.
        token = repo.crear_token(
            conn, d["suscripcion_id"], "borrar",
            datetime.now(politicas.TZ) + timedelta(hours=politicas.HORAS_ENLACE_BORRAR),
            envio_id=d["id"])
        # El correo de borrar todo no lleva la baja de «este expediente»: se borra
        # todo, no uno. Sale sin cabeceras de baja (`armar_mensaje_simple`, como la
        # verificación del alta): no es un aviso del que haya que darse de baja.
        return Armado(*textos.armar(textos.BORRAR, None, canal,
                                    link=_link(base_url, "borrar", token)),
                      link_baja=link_baja, sin_baja=True)

    if d["motivo"] == textos.RESERVA:
        # Sin token ni link: durante la reserva no hay nada nuevo que mostrar,
        # y una página con lo viejo se leería como el estado de hoy. Por eso el
        # juzgado va en el cuerpo: es a quien hay que ir o llamar para saber qué pasó.
        # Con la ficha del juzgado al final, el renglón del expediente lleva solo el número: el nombre ya está en la ficha.
        ficha = juzgados.bloque_aviso(_juzgado(conn, d.get("sede")), textos, canal)
        return Armado(*textos.armar(textos.RESERVA,
                                    None if botones else link_baja, canal, enlace_cuenta=enlace_cuenta,
                                    alias=_alias(d["alias"], botones), expediente=_expediente(d, con_juzgado=not ficha),
                                    audiencias=_audiencias_que_conociamos(conn, d),
                                    juzgado=ficha),
                      link_baja=link_baja)

    if d["motivo"] == textos.INACTIVIDAD:
        # Archivado no es lo mismo que inactivo. "No registra
        # movimientos" es cierto y engañoso cuando el último día que guardamos
        # es un pase por Archivo: el expediente no está quieto, y el sistema
        # del Poder Judicial lo dice con un movimiento que tenemos. El motivo
        # de la fila no cambia —sigue siendo `inactividad`—, lo que cambia es
        # cuál de los dos cuerpos se arma.
        motivo = textos.INACTIVIDAD
        if any(es_archivo(t)
               for t in repo.tipos_del_ultimo_dia(conn, d["expediente_id"])):
            motivo = textos.INACTIVIDAD_ARCHIVO
        # El segundo aviso de la vuelta dice que es el segundo, y los dos dicen la misma fecha de baja, salvo que el
        # segundo haya salido tarde (`inactividad.repositorio.fecha_de_baja`, la cuenta del job).
        es_el_segundo = repo.primer_aviso_de_inactividad(conn, d["suscripcion_id"], d["fecha_lote"]) is not None
        fecha_baja = inactividad_repositorio.fecha_de_baja(es_el_segundo, d["fecha_lote"])
        # El job solo encola expedientes con último movimiento (`inactividad.repositorio`): sin fecha el texto diría «es del None».
        if d["ultimo_mov_at"] is None:
            raise ValueError("aviso de inactividad sin último movimiento")
        # El token de seguir vence junto con la fecha límite que anuncia el
        # propio mail, y es de un solo uso.
        token = repo.crear_token(
            conn, d["suscripcion_id"], "seguir",
            datetime.combine(fecha_baja, time.max, tzinfo=politicas.TZ),
            envio_id=d["id"])
        asunto, cuerpo = textos.armar(
            motivo, None if botones else link_baja, canal, enlace_cuenta=enlace_cuenta,
            alias=_alias(d["alias"], botones), expediente=_expediente(d),
            meses=_meses_entre(d["ultimo_mov_at"], d["fecha_lote"]),
            fecha_ultimo=fechas.corta(d["ultimo_mov_at"]),
            fecha_baja=fechas.corta(fecha_baja),
            segundo=textos.INACTIVIDAD_SEGUNDO if es_el_segundo else "",
            link_seguir=_link(base_url, "s", token))
        # El segundo dice que es el último y la fecha de baja, la misma del cuerpo.
        if es_el_segundo:
            asunto = textos.INACTIVIDAD_ASUNTO_SEGUNDO.format(fecha=fechas.corta(fecha_baja))
        return Armado(asunto, cuerpo, link_baja=link_baja,
                      **_boton(botones, motivo, _link(base_url, "s", token), con_acciones=False))

    if d["motivo"] == textos.EDICTOS_YA_ESTABAS:
        # El mensaje a quien ya seguía expedientes cuando edictos se prendió.
        # Va sin token ni link de vista: no hay ningún aviso que mostrar, y una
        # página con el estado de hoy no es lo que este correo dice. (La
        # bienvenida SÍ lleva el enlace del expediente; este correo no.)
        # Va también sin alias, que es lo único que lo distingue de los demás: **no
        # nombra ningún expediente** (R1, y está escrito arriba del texto). Le
        # llega a quien sigue uno o tres, y lo que cambió es el producto.
        # En el correo no lleva la baja de «este expediente», porque no nombra ninguno; la cabecera `List-Unsubscribe` sí queda.
        return Armado(*textos.armar(textos.EDICTOS_YA_ESTABAS, None, canal, enlace_cuenta=enlace_cuenta),
                      link_baja=link_baja)

    raise ValueError(f"motivo desconocido: {d['motivo']!r}")


def _lineas_de_audiencia(conn, expediente_id, jornadas):
    """Las líneas «Esta resolución cita a una audiencia…» de los días del aviso que traen resolución.

    La audiencia NUNCA frena el aviso: si la consulta falla, el aviso sale sin la línea, que es como salía antes. La fecha
    y la hora las guardó el worker (`worker.chequeo.leer_audiencias`) leyendo el texto en memoria; acá no se lee nada del
    Poder Judicial, así que tampoco demora."""
    dias_con_decreto = [j.fecha for j in jornadas if j.decretos]
    if not dias_con_decreto:
        return []
    try:
        with conn.transaction():
            auds = audiencias_db.de_las_resoluciones(
                conn, expediente_id, dias_con_decreto, datetime.now(politicas.TZ).date())
        return [textos.aviso_audiencia(a) for a in auds]
    except Exception as e:
        # Solo la clase: una excepción de la base trae sus valores, y esos no van al log.
        log.warning("expediente %s: la audiencia del aviso no está disponible: %s", expediente_id, type(e).__name__)
        return []


def _audiencias_que_conociamos(conn, d):
    """El párrafo de las audiencias que vienen de la suscripción, para la desaparición y la reserva, o vacío.

    Nunca frena el aviso: que deje de verse un expediente es justo cuando más importa que llegue, así que si la consulta
    falla sale sin el párrafo, como salía antes, y queda la línea en el log."""
    try:
        with conn.transaction():
            auds = audiencias_db.de_la_suscripcion(conn, d["suscripcion_id"], datetime.now(politicas.TZ).date())
        return textos.audiencias_que_conociamos(auds)
    except Exception as e:
        # Solo la clase: una excepción de la base trae sus valores, y esos no van al log.
        log.warning("suscripción %s: las audiencias del aviso no están disponibles: %s", d["suscripcion_id"], type(e).__name__)
        return ""


def _juzgado(conn, sede):
    """La ficha del juzgado para el cuerpo de un aviso, o None. Nunca frena el aviso: si falla, sale sin el juzgado."""
    try:
        return juzgados.ficha(conn, datetime.now(politicas.TZ).date(), sede=sede)
    except Exception as e:
        errores.loguear(log, "aviso sin el juzgado", e)
        return None


def _expediente(d, con_juzgado=True):
    """El renglón del número y el juzgado del cuerpo, de lo que ya está en la base: la carátula no se guarda. Sin
    sede, el número solo; sin número, vacío y el aviso sale como antes."""
    sede = d.get("sede") if con_juzgado else None
    return textos.expediente_del_aviso(d.get("iue"), juzgados.nombre_legible(sede) if sede else None)


def _alias(alias, botones, titulo=False):
    """El alias como va en el canal: marcado en Telegram, tal cual en el mail."""
    if not botones:
        return alias
    negrita = marcado.negrita(alias)
    return marcado.subrayado(negrita) if titulo else negrita


def _linea_ubicacion(movs, marcar=False, consultado=None, explicaciones=()):
    """La línea de dónde está, con qué es cada oficina y, en su propio renglón, cuándo la consultamos. Si el último día es
    solo un decreto no hay ubicación, y va la marca sola; vacío si tampoco hay marca.

    `explicaciones` es la salida de `dias.explicaciones_del_aviso`: la que empieza con «Es …» va entre paréntesis
    después del nombre, en la frase, y las demás en un renglón propio debajo («Nombre: explicación»). Cada oficina se
    nombra una sola vez.

    Devuelve el bloque ya con sus saltos de línea, para que la plantilla no
    tenga que decidir si van o no: un `{ubicacion}` vacío deja el cuerpo sin
    la línea.
    """
    # Varias oficinas el mismo día: el aviso cuenta el recorrido con palabras y
    # en orden («pasó de Mesa De Giro a Casillero Término»). Con una sola, dónde
    # está. La página y /ultimos dicen siempre «Está en».
    paso = dias.paso_por(movs)
    ubicacion = None if paso else dias.donde_esta(movs)
    if not (ubicacion or paso):
        # Sin línea de ubicación la marca va suelta, en su forma de siempre. Con la fecha escrita: el aviso se lee
        # días después y "hoy" sería falso.
        marca = textos.visto(consultado, relativo=False)
        if not marca:
            return ""
        return (marcado.unir("", ["\n", marcado.cursiva(marca), "\n"]) if marcar
                else f"\n{marca}\n")
    nombres, fecha = ([ubicacion[0]], ubicacion[1]) if ubicacion else paso
    plantilla = textos.BOT_DONDE_ESTA if ubicacion else textos.BOT_PASO_POR
    # Qué explicación va en la frase, por clave: la oficina que aparece dos veces en el recorrido la lleva la primera vez.
    en_la_frase, propias = {}, []
    for nombre, explicacion in explicaciones:
        corta = dias.explicacion_en_la_frase(explicacion)
        if corta:
            en_la_frase[clasificar(nombre)["clave"]] = corta
        else:
            propias.append((nombre, explicacion))
    negrita = marcado.negrita if marcar else (lambda n: n)
    decorados = []
    for nombre in nombres:
        corta = en_la_frase.pop(clasificar(nombre)["clave"], None)
        if corta is None:
            decorados.append(negrita(nombre))
        elif marcar:
            decorados.append(marcado.unir("", [negrita(nombre), f" ({corta})"]))
        else:
            decorados.append(f"{nombre} ({corta})")
    # Sin «hace N días hábiles» en el aviso: con la fecha del movimiento, los días
    # hábiles y la fecha en que consultamos, la línea tiene tres tiempos y hay que
    # leerla dos veces. El que sobra es el del medio, una cuenta nuestra. Sale solo
    # en la página, donde contesta lo que más se pregunta: si esto está parado o es
    # normal. `/ultimos` tampoco lo cuenta (`bot/sesion.py` pasa `habiles=""`).
    datos = dict(fecha=fechas.corta(fecha), habiles="")
    mismo = (lambda x: x) if marcar else None
    if marcar:
        linea = marcado.armar(plantilla, oficina=dias.enumerar(decorados, mismo),
                              recorrido=dias.frase_paso(decorados, mismo), **datos)
    else:
        linea = plantilla.format(oficina=dias.enumerar(decorados), recorrido=dias.frase_paso(decorados), **datos)
    renglones = [linea] + [_oficina_explicada(nombre, explicacion, marcar) for nombre, explicacion in propias]
    # La marca de cuándo la consultamos, que es lo que dice que esto es lo último que registramos y no lo último que
    # pasó: en su renglón, al final del bloque y más tenue.
    marca = textos.visto(consultado, relativo=False, aviso=True)
    if marca:
        renglones.append(marcado.cursiva(marca) if marcar else marca)
    if marcar:
        return marcado.unir("", ["\n", marcado.unir("\n", renglones), "\n"])
    return "\n" + "\n".join(renglones) + "\n"


# Vive en `dias`: la ficha del bot escribe la misma línea.
_en_minuscula = dias.en_minuscula


def _oficina_explicada(nombre, explicacion, marcar):
    """El renglón propio de una oficina cuya explicación no entra entre paréntesis en la frase."""
    if marcar:
        return marcado.armar(textos.OFICINA_EXPLICADA, oficina=marcado.negrita(nombre),
                             explicacion=_en_minuscula(explicacion))
    return textos.OFICINA_EXPLICADA.format(oficina=nombre, explicacion=_en_minuscula(explicacion))


def botones_de_aviso(armado, suscripcion_id):
    """Teclado inline del aviso.

    El `callback_data` **lleva la suscripción**: tocar MENOS en el aviso de
    hace tres días tiene que actuar sobre ESE expediente y no sobre el último.
    Y produce exactamente el mismo comando que escribirlo, así que el botón es
    un atajo y no un camino nuevo.
    """
    filas = []
    if armado.link_vista:
        filas.append([{"text": textos.BOTON_VER if armado.hay_decreto
                       else textos.BOTON_VER_DETALLE,
                       "url": armado.link_vista}])
    if armado.boton_url:
        filas.append([{"text": armado.boton_url[0], "url": armado.boton_url[1]}])
        if not armado.con_acciones:
            return filas
    # Un botón por fila. Con la fuente agrandada en un teléfono angosto Telegram corta el rótulo con «…», y «Dejar de seguir» (que saca el
    # expediente de la lista) no queda pegado a «Menos avisos».
    filas.append([{"text": textos.BOTON_MENOS, "callback_data": f"MENOS:{suscripcion_id}"}])
    filas.append([{"text": textos.BOTON_BAJA, "callback_data": f"BAJA:{suscripcion_id}"}])
    return filas


def esperar_turno(canal, ultimo_msg_at, dormir=time_mod.sleep):
    """Respeta el límite por destino del canal.

    Telegram acepta alrededor de 1 mensaje por segundo por chat. Para nuestro
    volumen casi nunca se activa: hace falta que alguien siga dos expedientes
    que se muevan el mismo día. Cuando se activa, dormir menos de un segundo
    es más barato que un 429 y su reintento.

    El mail no tiene límite por destino, así que no hay entrada para `email`.
    """
    minimo = politicas.SEGUNDOS_ENTRE_MENSAJES.get(canal)
    if minimo is None or ultimo_msg_at is None:
        return 0.0
    pasado = (datetime.now(politicas.TZ) - ultimo_msg_at).total_seconds()
    falta = minimo - pasado
    if falta <= 0:
        return 0.0
    dormir(falta)
    return falta


DESTINO_BLOQUEADO = "destino bloqueado"


def procesar(conn, transportes, envio, base_url, remitente):
    d = repo.datos(conn, envio["id"])
    canal = d["destino_tipo"]
    if d["bloqueado_at"] is not None:
        # El destino se bloqueó entre encolar y mandar (un rebote o una queja por SNS, o Telegram que dijo que la
        # persona bloqueó el bot). No se le manda, como en el sender de edictos: a una dirección que rebota no se le
        # vuelve a escribir. Va antes de armar, que emite tokens.
        log.info("envío %s: %s", envio["id"], DESTINO_BLOQUEADO)
        repo.marcar_fallido(conn, envio["id"], DESTINO_BLOQUEADO)
        return "fallido"
    armado = armar(conn, d, base_url, canal)

    if armado is None:
        log.info("envío %s: %s", envio["id"], SIN_VISIBLES)
        repo.marcar_descartado(conn, envio["id"], SIN_VISIBLES)
        return "descartado"

    transp = transportes.get(canal)
    if transp is None:
        # Falla de configuración: hay destinos de un canal sin transporte
        # armado. No se degrada a reintento, que sería reintentar para siempre.
        log.error("no hay transporte para el canal %r", canal)
        repo.marcar_fallido(conn, envio["id"], f"sin transporte para {canal}")
        return "fallido"

    if canal == "telegram":
        mensaje = (d["destino_valor"], armado.cuerpo,
                   botones_de_aviso(armado, d["suscripcion_id"]))
    else:
        if armado.sin_baja:
            mensaje = transporte.armar_mensaje_simple(remitente, d["destino_valor"], armado.asunto, armado.cuerpo)
        else:
            mensaje = transporte.armar_mensaje(remitente, d["destino_valor"],
                                               armado.asunto, armado.cuerpo,
                                               armado.link_baja)

    esperar_turno(canal, d["ultimo_msg_at"])
    resultado = transp.enviar(mensaje)
    if not resultado.ok and canal == "email":
        # SES no aceptó el envío. Se cuenta aparte del estado del envío, que en el resumen sale mezclado.
        metricas.contar(conn, datetime.now(politicas.TZ).date(), metricas.SES_FALLAS_API)
    # Se sella aunque haya fallado: el intento consumió el turno del chat
    # igual, y si falló por rate limit, reintentar en el acto lo empeora.
    repo.marcar_ultimo_mensaje(conn, d["destino_id"])

    if resultado.ok:
        repo.marcar_enviado(conn, envio["id"], resultado.proveedor_id)
        return "enviado"

    if resultado.permanente:
        # No se reintenta: fallaría igual. Y se bloquea solo si es de la persona
        # un error nuestro —un mensaje mal armado, un canal sin
        # configurar— falla este envío y queda en el resumen como fallido, pero
        # no la deja sin avisos para siempre.
        repo.marcar_fallido(conn, envio["id"], resultado.error)
        if resultado.bloquea:
            log.warning("destino %s bloqueado: %s", d["destino_id"], resultado.error)
            repo.bloquear_destino(conn, d["destino_id"])
        else:
            log.warning("envío %s falló sin reintento, destino intacto: %s",
                        envio["id"], resultado.error)
        return "fallido"

    # Una falla blanda incluye el timeout de lectura, en que el proveedor pudo
    # haber aceptado el mensaje: el reintento puede duplicarlo. Es «al menos
    # una vez», como los recordatorios.
    intentos = (envio.get("intentos") or 0) + 1
    if intentos >= politicas.MAX_INTENTOS:
        # Reintentar para siempre es un mail que igual no llega y una IP que se
        # degrada. Si falla blando cuatro veces, no es transitorio.
        log.warning("envío %s agotó los %d intentos: %s",
                    envio["id"], politicas.MAX_INTENTOS, resultado.error)
        repo.marcar_fallido(conn, envio["id"], resultado.error)
        return "fallido"

    espera = politicas.ESPERAS_REINTENTO[intentos - 1]
    log.info("envío %s reintenta en %s (intento %d): %s",
             envio["id"], espera, intentos, resultado.error)
    repo.marcar_reintento(conn, envio["id"], resultado.error, espera)
    return "reintentar"


def correr(conn, transportes, base_url, remitente, limite):
    tomados = repo.reclamar(conn, limite)
    # CON COLA. Los que no entran en el tope quedan
    # `pendiente` y salen en la corrida siguiente, en orden de llegada: no se
    # pierden ni quedan colgados. Pero del lado de la persona son avisos que
    # llegan tarde, así que se cuenta si quedó cola. Se pregunta a la base solo
    # si se agotó el tope: reclamar justo el máximo no prueba que sobre algo.
    if len(tomados) >= limite and repo.hay_envios_esperando(conn):
        metricas.contar(conn, datetime.now(politicas.TZ).date(),
                        metricas.SENDER_CORRIDAS_CON_COLA)
    log.info("%d envíos reclamados", len(tomados))

    total = {}
    for envio in tomados:
        r = _despachar(conn, transportes, envio, base_url, remitente)
        total[r] = total.get(r, 0) + 1
    return total


def _despachar(conn, transportes, envio, base_url, remitente):
    """UN envío ya reclamado: `procesar`, y si revienta, fallido con el motivo.

    Lo comparten la corrida del sender y el despacho en el acto: son la
    misma función y no dos copias, así que lo que pasa con un envío no
    depende de por dónde salió.
    """
    try:
        return procesar(conn, transportes, envio, base_url, remitente)
    except Exception as e:
        errores.loguear(log, "envío %s falló", e, envio["id"])
        repo.marcar_fallido(conn, envio["id"], errores.motivo(e))  # nunca el mensaje entero (DETAIL de la base, direcciones, tokens)
        return "error"


def despachar_ahora(conn, envio_id, transportes, base_url, remitente):
    """Despacha YA un envío de la cola, el que la persona está esperando.

    SON TRES, y los tres los pide la persona: el enlace nuevo, la bienvenida de
    quien acaba de darse de alta y la confirmación de BORRAR TODO. Con el sender
    cada 15 minutos esperarían hasta 15, y el último es lo único
    irreversible: se espera ese correo para seguir. Un aviso de movimiento puede
    esperar, porque nadie lo pidió.

    Es la misma función que usa el sender (`_despachar`), con una sola fila y
    antes. Si el transporte es el de un canal sin configurar, o el destino es de
    otro canal, o el sender ya lo tomó, devuelve None y la fila queda en la cola
    para su corrida: nada se pierde y nada se marca fallido por intentar. Un
    fallo blando vuelve a la cola por el camino habitual (`reintentar`).

    CUENTA cuántos salieron en el acto y cuántos quedaron para la cola, porque
    un despacho que deja de funcionar y un día tranquilo se leen igual.
    Devuelve el resultado de `procesar`, o None si no se despachó.
    """
    canales = [canal for canal, t in transportes.items()
               if not isinstance(t, transporte.TransporteSinConfigurar)]
    tomado = repo.reclamar_uno(conn, envio_id, canales) if canales else None
    resultado = (_despachar(conn, transportes, tomado, base_url, remitente)
                 if tomado else None)
    if resultado == "enviado":
        clave = metricas.ENVIOS_EN_EL_ACTO
    elif resultado in (None, "reintentar"):
        clave = metricas.ENVIOS_EN_EL_ACTO_A_LA_COLA
    else:
        clave = None  # Fallido, descartado o error: ya los cuenta el resumen
    if clave:
        metricas.contar(conn, datetime.now(politicas.TZ).date(), clave)
    return resultado


def _contar(clave, que):
    """Cuenta una vez, con su propia conexión: el transporte no tiene la del
    sender. Falla en silencio a propósito: contar no puede tumbar un envío."""
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
            metricas.contar(conn, datetime.now(politicas.TZ).date(), clave)
    except Exception:
        log.warning("no se pudo contar %s", que)


def _contar_sin_formato():
    """Un aviso de Telegram que salió sin marcas."""
    _contar(metricas.TELEGRAM_SIN_FORMATO, "un aviso de Telegram sin formato")


def _contar_reintento_red():
    """Un reintento por corte de red al escribirle a Telegram."""
    _contar(metricas.TELEGRAM_REINTENTOS_RED,
            "un reintento de Telegram por corte de red")


def despachar_edictos(conn, transportes=None, limite=None):
    """Despacha los avisos de edictos que estén listos, ahora.

    Lo usa la búsqueda al pedirla: resolver el rastreo tarda segundos y el
    mensaje esperaría al sender, que corre cada 15 minutos, así que la persona
    que acaba de pedir la búsqueda esperaría minutos, hasta quince.
    El aviso de un expediente puede esperar;
    este no, porque la persona lo está esperando.

    Es la misma función que usa el sender, no una segunda copia: lo único
    propio es que se la llama antes. Si no hay ningún canal configurado no hace
    nada y el sender lo manda en su corrida, que es el camino habitual.
    """
    transportes = _transportes_de_entorno() if transportes is None else transportes
    if not ("telegram" in transportes or "email" in transportes):
        return {}
    return sender_edictos.correr(
        conn, transportes.get("telegram"), os.environ["BASE_URL"],
        limite or politicas.MAX_ENVIOS_POR_CORRIDA,
        transporte_correo=transportes.get("email"),
        remitente=os.environ.get("REMITENTE"))


def _transportes_de_entorno():
    """Los transportes que el entorno permite armar, sin romperse por los que
    no: un canal sin configurar no arma el suyo, y el otro sigue andando."""
    transportes = {}
    try:
        transportes["email"] = transporte.TransporteSES()
    except Exception as e:
        log.warning("sin transporte de mail (%s)", e)
    if os.environ.get("TELEGRAM_TOKEN"):
        transportes["telegram"] = transporte.TransporteTelegram(
            token=os.environ["TELEGRAM_TOKEN"], al_degradar=_contar_sin_formato,
            al_reintentar=_contar_reintento_red)
    return transportes


def main():
    ap = argparse.ArgumentParser(description="Sender de avisos por mail y por Telegram.")
    ap.add_argument("--limite", type=int, default=politicas.MAX_ENVIOS_POR_CORRIDA)
    ap.add_argument("--dry-run", action="store_true",
                    help="arma los mails y no manda ninguno")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    faltan = [v for v in ("DATABASE_URL", "BASE_URL", "REMITENTE")
              if not os.environ.get(v)]
    if faltan:
        print(f"Faltan variables: {', '.join(faltan)}", file=sys.stderr)
        return 1

    # Una dirección local no llega a una persona (`enlaces.py`).
    motivo = enlaces.revisar_base_url()
    if motivo:
        print(motivo, file=sys.stderr)
        return 1

    if args.dry_run:
        transportes = {"email": transporte.TransporteFalso(),
                       "telegram": transporte.TransporteFalso()}
    else:
        transportes = {}
        # Mismo criterio que Telegram, y por el mismo motivo: un canal sin
        # configurar no arma su transporte, y un sender que manda por el
        # otro canal no tiene por qué caerse por eso. Lo que NO se hace es
        # armarlo igual y descubrirlo al mandar.
        try:
            transportes["email"] = transporte.TransporteSES()
        except Exception as e:
            log.warning("sin transporte de mail (%s). Los envíos de ese "
                        "canal van a quedar FALLIDOS y se ven en el "
                        "resumen diario.", e)

        if os.environ.get("TELEGRAM_TOKEN"):
            transportes["telegram"] = transporte.TransporteTelegram(
                token=os.environ["TELEGRAM_TOKEN"],
                al_degradar=_contar_sin_formato,
                al_reintentar=_contar_reintento_red)

        # Sin NINGÚN canal no hay nada que hacer, y seguir sería el "no mandó
        # y siguió" que no se hace: la cola se marcaría entera
        # como fallida sin que nadie lo pidiera.
        if not transportes:
            print("Ningún canal configurado: ni credenciales de SES ni "
                  "TELEGRAM_TOKEN.", file=sys.stderr)
            return 1

        # Y no se manda desde una máquina que no es la declarada. Una
        # instancia restaurada trae el token y las credenciales adentro, así que
        # sin esto le manda mensajes reales a usuarios reales desde una copia
        # que nadie está mirando. Muere acá, antes de tocar la cola.
        motivo = maquina.revisar()
        if motivo:
            print(motivo, file=sys.stderr)
            return 1

        # Y no corre en una instancia que no es la declarada: la guarda de
        # arriba mira el nombre, esta mira el `instance-id`, que no viaja con el
        # disco. Misma ubicación y mismo motivo: antes de tocar la cola.
        codigo = maquina.exigir_instancia()
        if codigo:
            return codigo

    # En dry-run la conexión NO va en autocommit y se revierte al final. Sin
    # esto el ensayo no manda mails pero igual consume la cola, crea tokens y
    # marca las filas como enviadas, que es peor que no tener dry-run.
    # Lo que falla AFUERA del bucle de cada aviso (la consulta que reclama los de edictos, por ejemplo) hace salir al proceso con 1: la unidad queda
    # fallida y el aviso de caída lo ve. Un `errores.loguear` solo, con salida 0, no lo vería nadie, y los avisos de edictos no tienen métrica que lo cuente.
    fallos = []
    with psycopg.connect(os.environ["DATABASE_URL"],
                         autocommit=not args.dry_run) as conn:
        total = correr(conn, transportes, os.environ["BASE_URL"],
                       os.environ["REMITENTE"], args.limite)
        # Los avisos de edictos, después y aparte: un error ahí no
        # puede frenar los de expedientes, que ya salieron.
        # Los dos canales: alcanza con que haya uno; quien tenga el otro recibe
        # igual, y el que falta se dice en el motivo del fallo.
        if "telegram" in transportes or "email" in transportes:
            try:
                total["edictos"] = sender_edictos.correr(
                    conn, transportes.get("telegram"), os.environ["BASE_URL"],
                    args.limite, transporte_correo=transportes.get("email"),
                    remitente=os.environ.get("REMITENTE"))
            except Exception as e:
                errores.loguear(log, "los avisos de edictos fallaron", e)
                fallos.append("avisos de edictos")
            # Los recordatorios de audiencia, después y aparte: los que la persona pidió con «Recordármela». Un error acá no frena lo que ya salió.
            try:
                total["recordatorios"] = sender_recordatorios.correr(
                    conn, transportes, os.environ["BASE_URL"], os.environ.get("REMITENTE"), limite=args.limite)
            except Exception as e:
                errores.loguear(log, "los recordatorios de audiencia fallaron", e)
                fallos.append("recordatorios de audiencia")
            # La pregunta anual de los nombres vigilados. Borra el nombre de quien no contesta: un error acá tiene que verse.
            try:
                total["nombres"] = sender_confirmar.correr(conn, transportes, os.environ["BASE_URL"], os.environ.get("REMITENTE"))
            except Exception as e:
                errores.loguear(log, "la pregunta anual de los nombres falló", e)
                fallos.append("pregunta anual de los nombres")
        if args.dry_run:
            conn.rollback()
            log.info("dry-run: no se guardó nada y no se mandó nada")

    log.info("listo: %s", total or "nada en la cola")
    if fallos:
        log.error("el sender terminó con fallos en: %s", ", ".join(fallos))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

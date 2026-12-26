#!/usr/bin/env python3
"""
Adaptador de Telegram sobre el núcleo del bot.

**No reimplementa ninguna regla.** El parseo es `bot/comandos.py` y la lógica
es `bot/sesion.py`, los mismos que usa cualquier otro canal. Acá solo se
traduce entre el formato de Telegram y el núcleo.

Usa long polling (`getUpdates`), en desarrollo y en producción: no necesita una URL pública ni HTTPS, y no hay
ningún puerto abierto que alguien pueda llamar haciéndose pasar por Telegram.

Uso:
    DATABASE_URL=... TELEGRAM_TOKEN=... python3 -m telegram.adaptador
"""

import actividad
import alertas
import codigos_inicio
import enlaces
import errores
import esquema
import argparse
import logging
import os
import pathlib
import threading
import time
import sys

import psycopg
import requests

from datetime import datetime, timedelta

import candado
import disyuntor
import maquina
import marcado
import metricas
import politicas
import version

import textos
from bot import comandos
from bot import repositorio as bot_repo
from bot import sesion
from scripts import consulta_expedientes as pj
from telegram import api as mod_api
from telegram import repositorio as repo
from worker import chequeo

log = logging.getLogger("telegram")

# Para los links de la página en los comandos de lectura. Sin esto contestan
# igual, sin link: no se promete una página que no se puede armar.
BASE_URL = os.environ.get("BASE_URL", "")


def enlace_preguntas(base_url):
    """La página COMPLETA de preguntas frecuentes, no una pregunta suelta. Sin
    URL base no hay enlace: uno que no lleva a ningún lado es peor que ninguno."""
    return f"{base_url.rstrip('/')}/faqs" if base_url else None


ENLACE_PREGUNTAS = enlace_preguntas(BASE_URL)


def enlace_privacidad(base_url):
    """La página de privacidad. Sin URL base no hay enlace."""
    return f"{base_url.rstrip('/')}/privacidad" if base_url else None


ENLACE_PRIVACIDAD = enlace_privacidad(BASE_URL)


def enlace_terminos(base_url):
    """La página de términos de uso. Sin URL base no hay enlace."""
    return f"{base_url.rstrip('/')}/terminos" if base_url else None


ENLACE_TERMINOS = enlace_terminos(BASE_URL)

INICIO = "/start"


def _consultar_pj(sesion_http, corte=None):
    """El gancho que el núcleo espera: devuelve la forma NORMALIZADA.

    La normalización la hace `sesion.datos_del_expediente` y no este módulo: la
    respuesta cruda del WS no trae `sede` ni `ultimo_mov_at`.

    Espera lo de una consulta interactiva, no los 30 segundos del worker: el
    bot atiende de a un mensaje, y mientras esta espera, esperan todos.
    Si falla devuelve `sin_respuesta`, que el núcleo dice como tal y no como
    «No encontré ese expediente».

    `corte` es el disyuntor: cada falla y cada éxito se le
    avisan, y el núcleo le pregunta si está abierto antes de llamar.
    """
    def consultar(iue):
        try:
            datos = sesion.datos_del_expediente(
                lambda i: pj.consultar_iue(
                    sesion_http, pj.EP_IUE, i,
                    timeout=politicas.SEGUNDOS_ESPERA_LECTURA), iue)
        except Exception as e:
            log.warning("consulta a %s falló: %s", iue, type(e).__name__)
            if corte is not None and corte.falla():
                log.warning("corte automático abierto: el PJ no responde")
            return {"estado": "", "sin_respuesta": True,
                    "pedidos": getattr(e, "pedidos", 1)}
        if corte is not None:
            corte.exito()
        return datos
    if corte is not None:
        consultar.cortado = corte.cortado
    return consultar


def _refrescar_pj(sesion_http, corte=None):
    """Trae del PJ lo que haya aparecido, antes de contestar una lectura.

    Es el mismo chequeo del worker, no una versión de lectura. `procesar`
    consulta, guarda los movimientos nuevos y encola los avisos que
    correspondan, y eso último es a propósito: si la lectura guardara los
    movimientos sin encolar, el worker no volvería a verlos como nuevos —el
    hash ya estaría— y **mirar el expediente cancelaría el aviso**. Sería el
    peor modo de falla posible acá: la persona se entera de que revisar le
    apaga los avisos cuando deja de recibirlos.

    Que además le llegue el aviso de algo que acaba de leer no molesta: es lo
    que pidió cuando se suscribió.

    `penalizar=False` para que un PJ caído no suba `fallos` por haber mirado,
    y `timeout` corto porque hay alguien esperando.
    """
    def refrescar(conn, exp):
        hoy = datetime.now(politicas.TZ).date()
        r = chequeo.procesar(conn, sesion_http, exp, hoy, penalizar=False,
                             timeout=politicas.SEGUNDOS_ESPERA_LECTURA) or {}
        # `procesar` no levanta cuando el PJ falla: lo devuelve contado.
        if corte is not None:
            if r.get("fallos"):
                if corte.falla():
                    log.warning("corte automático abierto: el PJ no responde")
            else:
                corte.exito()
        # Lo que trajo la consulta vuelve a quien la pidió. Los abogados
        # vienen en la misma respuesta y no se guardan en ningún lado, así que
        # si no se devuelven acá se pierden y habría que volver a consultar
        # para mostrarlos.
        return r
    if corte is not None:
        refrescar.cortado = corte.cortado
    return refrescar


def comandos_del_menu(ayuda=None):
    """El menú nativo, sacado de `textos.BOT_COMANDOS`. No es una segunda lista.

    La lista de comandos es una sola: el menú y la ayuda son dos vistas de ella.

    Telegram pide el comando en minúsculas, sin barra, y una descripción de
    una línea.
    """
    texto = textos.BOT_COMANDOS if ayuda is None else ayuda
    salida = []
    for linea in texto.splitlines():
        # FORMATO COMPACTO: `/comando - descripción` en un renglón.
        # El argumento no va al menú (`/alta - y el número` -> `alta`): tocarlo
        # manda el comando solo, y el bot pregunta lo que falta.
        if not linea.startswith("/") or " - " not in linea:
            continue
        cabeza, _, descripcion = linea.partition(" - ")
        comando = cabeza[1:].split()[0]
        if comando and descripcion.strip():
            salida.append({"command": comando[:32],
                           "description": descripcion.strip()[:256]})
    return salida


# La URL al Poder Judicial es una sola para el bot y el alta web, y el criterio de
# cuándo ofrecerla es del núcleo: dos copias serían dos ideas de a dónde mandamos
# a la persona.
enlace_pj = comandos.enlace_pj


def normalizar_comando(texto):
    """Telegram prefija los comandos con barra: `/ayuda` es `AYUDA`.

    Sacarla es tolerancia de FORMA, del mismo tipo que ignorar tildes: la
    barra es convención del canal, no algo que la persona quiso decir.
    """
    limpio = (texto or "").strip()
    if not limpio.startswith("/"):
        return limpio
    primera, sep, resto = limpio[1:].partition(" ")
    primera = primera.split("@")[0]  # `/Ayuda@mibot` cuando está en un grupo
    # Y el guion bajo es un espacio. Un comando de Telegram no puede tener
    # espacios, así que `BORRAR TODO` se escribe `/borrar_todo` y `QUE ES` se
    # escribe `/que_es`. Traducirlo es forma, igual que la barra: la persona
    # no quiso decir "guion bajo", quiso decir el comando de dos palabras.
    # Va solo en la PRIMERA palabra: el argumento es texto de la persona, y
    # un alias con guion bajo tiene que quedar como lo escribió.
    primera = primera.replace("_", " ")
    return (primera + sep + resto).strip()


def _parsear_callback(dato):
    """`MENOS:123` -> ("MENOS", 123). El id puede faltar."""
    comando, _, sid = (dato or "").partition(":")
    return comando, int(sid) if sid.isdigit() else None


def procesar(conn, api, update, consultar, refrescar_pj=None):
    """Un update. Devuelve el texto respondido, o None si no hubo nada."""
    if "callback_query" in update:
        return _procesar_boton(conn, api, update["callback_query"], consultar,
                               refrescar_pj)
    mensaje = update.get("message") or {}
    texto = mensaje.get("text")
    chat_id = (mensaje.get("chat") or {}).get("id")
    if not texto or chat_id is None:
        return None
    return _procesar_texto(conn, api, chat_id, texto, consultar,
                           refrescar_pj)


def _usuario(conn, chat_id, texto):
    """El usuario del chat, creándolo en su PRIMER mensaje, sea cual sea.

    **El opt-in del canal es el acto de escribirle al bot, no la cadena
    `/start`.** Un `chat_id` no se puede escribir: existe únicamente porque
    esa persona abrió el chat y mandó algo. `/start` es la forma
    canónica porque el cliente de Telegram la manda sola, pero escribir "?" o
    directamente el número de expediente es exactamente el mismo acto, y
    `destinos.optin_texto` guarda el literal de lo que haya escrito.

    No exige la cadena `/start`: si la exigiera, el bot contestaría "pasame el
    número (IUE)", la persona lo pasaría y el bot le repetiría el mismo mensaje.
    El texto pediría algo que el propio bot va a rechazar.
    """
    usuario_id = repo.usuario_por_chat(conn, chat_id)
    if usuario_id is not None:
        return usuario_id, False
    return repo.crear_usuario_con_chat(conn, chat_id, _optin_de(texto)), True


def _optin_de(texto):
    """Lo que se guarda como opt-in. Un `/start` con parámetro guarda
    solo la puerta de la lista cerrada, o `otro`: lo que la persona escribió
    después de `/start` no se persiste."""
    partes = (texto or "").strip().split()
    if len(partes) >= 2 and partes[0].split("@")[0].lower() == INICIO:
        origen = partes[1].lower() if len(partes) == 2 else None
        if origen not in politicas.ORIGENES_START:
            origen = metricas.ORIGEN_OTRO
        return f"{INICIO} {origen}"
    # Lo que se guarda es SIEMPRE una constante, nunca lo que la persona escribió: una cédula escrita después de `/borrar_todo`
    # quedaría en `destinos.optin_texto` (dato personal guardado sin motivo). El comando `/start` solo sí se guarda: es el comando, no un dato suyo.
    if (texto or "").strip().split("@")[0].lower() == INICIO:
        return INICIO
    return textos.OPTIN_TELEGRAM_PRIMER_MENSAJE


def _ver_mis_nombres(respuesta):
    """El botón a la lista de nombres, bajo el mensaje que dice cómo dejar de buscar uno."""
    if textos.EDICTOS_PARA_DEJAR not in str(respuesta):
        return None
    return [[{"text": textos.BOTON_EDICTOS_MIS_NOMBRES, "callback_data": comandos.VIGILAR}]]


def botones_pendientes(conn, usuario_id):
    """Los botones que corresponden a lo que el núcleo dejó pendiente en la conversación: elegir sobre
cuál expediente, confirmar una baja, contestar una pregunta abierta.

    El "Sí" manda `BAJA` con la suscripción explícita, que es justo el camino
    que NO vuelve a preguntar: **el botón convierte la inferencia en
    elección**, que es la condición por la que se pedía confirmar.
    """
    estado = bot_repo.estado(conn, usuario_id)

    # Una lectura esperando que la persona elija sobre cuál expediente. Un
    # botón por suscripción, y cada uno manda `<COMANDO>:<id>`: el mismo
    # camino que escribirlo con el número, no una rama aparte.
    # `eligiendo_id` puesto = ya eligió, y lo que falta es otra cosa. NOMBRE
    # pide dos: si se miraran solo `eligiendo`, después de elegir el
    # expediente la lista volvería a aparecer debajo de "decime qué nombre le
    # pongo", como si la elección no hubiera pasado.
    # El paso de reconocimiento no es una elección de expediente, aunque viaje en
    # el mismo campo: sin este caso, «¿reconocés esa información?» saldría con la
    # lista de expedientes abajo. Y los botones solo salen con la pregunta vigente:
    # el vencimiento vive en el núcleo; el adaptador pregunta, no decide.
    eligiendo = sesion.eleccion_vigente(estado)
    # "Sí" y "No" llevan la marca de la pregunta que contestan.
    marca = sesion.marca_pregunta(estado)

    # /edictos (R8). Los apellidos y los nombres se escriben: sin botones, y
    # sobre todo sin la lista de expedientes de abajo, que no contesta nada.
    # El alias también se escribe: sin esta rama caería en la de abajo,
    # que arma un botón por expediente con el estado como comando, o sea
    # `EDICTOS_ALIAS:7`, que no contesta nada y encima invita a tocarlo.
    # La pregunta del número tampoco se contesta con un botón: el único es «Cancelar», y solo para quien ya sigue
    # alguno (a alguien nuevo no hay nada que cancelarle). Sin esta rama caería en la genérica de abajo, que arma un
    # botón por expediente con `pidiendo_iue` como comando, que no contesta nada.
    if eligiendo == sesion.PIDIENDO_IUE and not bot_repo.suscripciones(conn, usuario_id):
        return None
    # Un solo botón, «Cancelar», en los pasos que se escriben. Sin él
    # se saldría con un comando con barra que el texto no dice, y «hola» pasaría por
    # apellido. Manda NO con la marca de la pregunta, como los demás.
    if eligiendo in (sesion.EDICTOS_APELLIDOS, sesion.EDICTOS_NOMBRES,
                     sesion.EDICTOS_ALIAS, sesion.PIDIENDO_IUE):
        return [[{"text": textos.BOTON_PASO_CANCELAR, "callback_data": f"NO@{marca}"}]]
    # «Dejarlo como "expediente 1"» en la pregunta del nombre del
    # expediente (la del final del alta y la de /alias), que cierra la pregunta.
    if eligiendo == comandos.ALIAS and estado.get("eligiendo_id") is not None:
        sus = next((s for s in bot_repo.suscripciones(conn, usuario_id)
                    if s["id"] == estado["eligiendo_id"]), None)
        if sus is None:
            return None
        return [[{"text": textos.BOTON_ALIAS_DEJAR.format(alias=sus["alias"]),
                  "callback_data": f"NO@{marca}"}]]
    # «¿Querés ver cómo está ahora?» después del nombre del alta: un solo botón, que es el «sí» con la marca de
    # la pregunta, y el núcleo manda el enlace a la página.
    if eligiendo == sesion.VER_AHORA:
        return [[{"text": textos.BOTON_VER_EXPEDIENTE, "callback_data": f"SI@{marca}"}]]
    if eligiendo == sesion.EDICTOS_CONFIRMAR:
        si = {"cambiar": textos.BOTON_EDICTOS_CAMBIAR_SI,
              "buscar": textos.BOTON_BUSCAR_EDICTOS_SI,
              }.get(sesion.edictos_modo(estado), textos.BOTON_EDICTOS_ACTIVAR)
        filas = [[{"text": si, "callback_data": f"SI@{marca}"},
                  {"text": textos.BOTON_EDICTOS_NO, "callback_data": f"NO@{marca}"}]]
        # En la búsqueda, «No, cancelar» no dice cómo corregir. «Corregir el nombre» manda el mismo comando que
        # «Buscar ahora», con la marca de esta pregunta: vuelve a pedir el nombre y no gasta nada (el cupo se cuenta
        # recién al «Sí», en `activar_edictos`).
        if sesion.edictos_modo(estado) == "buscar":
            filas.append([{"text": textos.BOTON_EDICTOS_CORREGIR,
                           "callback_data": f"{comandos.BUSCAR_EDICTOS}@{marca}"}])
        return filas
    if eligiendo == sesion.EDICTOS_SOBRE_BUSQUEDA:
        # TRES BOTONES: activar con el nombre que ya está, usar otro y
        # **borrar el nombre**: una
        # búsqueda suelta ocupa uno de los dos lugares hasta que se borra, y sin
        # esta puerta la persona que llegó al tope no tendría cómo liberarlo
        # desde la pantalla que lo muestra. Cada botón lleva SU fila.
        seg_id = estado.get("eligiendo_id")
        sufijo = f" {seg_id}" if seg_id is not None else ""
        return [[{"text": textos.BOTON_EDICTOS_SEGUIR_ACTIVAR,
                  "callback_data": f"SI@{marca}"},
                 {"text": textos.BOTON_EDICTOS_USAR_OTRO,
                  "callback_data": f"BUSCAR CAMBIAR{sufijo}"}],
                [{"text": textos.BOTON_EDICTOS_BORRAR_NOMBRE,
                  "callback_data": f"BUSCAR APAGAR{sufijo}"}]]
    if eligiendo == sesion.EDICTOS_CUAL:
        # Los dos botones mandan el comando, no un Sí: elegir de la lista ES la
        # elección, y el comando escrito y el botón entran por el mismo camino.
        # Llevan la marca de la pregunta, como el Sí y el No: tocados después de
        # cancelar, o después de contestar, son de una pregunta cerrada y no
        # vuelven a arrancar la búsqueda.
        return [[{"text": textos.BOTON_EDICTOS_CUAL_BUSCAR,
                  "callback_data": f"{comandos.BUSCAR_EDICTOS}@{marca}"}],
                [{"text": textos.BOTON_EDICTOS_CUAL_SEGUIR,
                  "callback_data": f"{comandos.VIGILAR}@{marca}"}]]
    if eligiendo in (sesion.NOMBRES_MENU, sesion.EDICTOS_MENU):
        # La lista de nombres: uno por botón, con su alias y nunca el nombre
        # (R8). El botón lleva la fila porque son varios y un botón es un mensaje
        # congelado en el tiempo. `edictos_menu` es el menú de un solo nombre, que
        # no se guarda: una conversación puede traerlo escrito, y cae en la lista, igual que `EDICTOS_EXPEDIENTE_MENU`.
        vigilados = bot_repo.nombres_vigilados(conn, usuario_id)
        filas = [[{"text": v["alias"], "callback_data": f"VER_NOMBRE {v['id']}"}]
                 for v in vigilados]
        if len(vigilados) < politicas.MAX_NOMBRES_VIGILADOS:
            # Solo con lugar: el tope se dice al intentar el tercero por comando, pero un botón que
            # ofrece algo para contestar que no se puede promete lo que no cumple.
            filas.append([{"text": textos.BOTON_EDICTOS_VIGILAR_OTRO,
                           "callback_data": "BUSCAR OTRO"}])
        return filas
    if eligiendo == sesion.NOMBRE_FICHA:
        # La ficha de un nombre: sus acciones. «Corregir el nombre» solo con el
        # rastreo sin resolver: corrido, reemplazarlo ya no es gratis. Cada botón
        # lleva su fila.
        seg = bot_repo.nombre_vigilado(conn, usuario_id, estado.get("eligiendo_id"))
        if seg is None:
            return []
        fila = []
        if sesion.estado_busqueda(seg) != sesion.BUSQUEDA_HECHA:
            fila.append({"text": textos.BOTON_EDICTOS_CORREGIR,
                         "callback_data": f"BUSCAR CAMBIAR {seg['id']}"})
        # «Cambiar el nombre corto» sale siempre: corregir cambia a quién se busca
        # y esto cómo lo llamamos en los avisos, y el alias no toca ningún límite de
        # R8. Con los dos, el de corregir va primero: el que puede gastar algo no
        # queda escondido detrás del que no.
        fila.append({"text": textos.BOTON_EDICTOS_ALIAS,
                     "callback_data": f"BUSCAR ALIAS {seg['id']}"})
        # Dos filas: tres etiquetas largas en una fila se cortan en un teléfono, y
        # un botón destructivo pegado a otros se toca sin querer. Arriba los dos
        # que editan; abajo, el que saca.
        return [fila, [{"text": textos.BOTON_EDICTOS_DEJAR,
                        "callback_data": f"BUSCAR APAGAR {seg['id']}"}]]
    if eligiendo == sesion.AYUDA_MENU:
        # La ayuda: un botón por fila, y cada uno manda el comando que ya existe, sin marca de pregunta (no
        # contesta ninguna: tocarlo días después hace lo mismo que escribirlo). «Edictos con mi nombre», solo con
        # el seguimiento prendido. «Borrar todo» no va acá: al lado de los demás se lee como una opción
        # más; está en /borrar_todo, que nombra el menú de Telegram.
        filas = [[{"text": textos.BOTON_AYUDA_SEGUIR, "callback_data": comandos.ALTA}],
                 [{"text": textos.BOTON_AYUDA_EXPEDIENTES, "callback_data": "EXPEDIENTES"}]]
        if politicas.EDICTOS_ACTIVO:
            filas.append([{"text": textos.BOTON_AYUDA_EDICTOS, "callback_data": comandos.EDICTOS}])
        return filas
    if eligiendo in (sesion.EXPEDIENTES_MENU, sesion.EDICTOS_EXPEDIENTE_MENU):
        # La lista: elegir uno, y nada más. Un botón por expediente con el alias
        # solo (nunca la IUE, R1), más el de dar de alta otro; las acciones viven
        # en la ficha, donde el contexto es uno solo. El botón lleva su suscripción
        # porque es un mensaje congelado en el tiempo y acá hay varios.
        filas = [[{"text": s["alias"], "callback_data": f"VER_EXPEDIENTE:{s['id']}"}]
                 for s in bot_repo.suscripciones(conn, usuario_id)]
        # El del final manda el comando que ya existe, no un flujo nuevo:
        # `ALTA` pide el número con sus confirmaciones.
        filas.append([{"text": textos.BOTON_EXPEDIENTES_SEGUIR_OTRO,
                       "callback_data": "ALTA"}])
        return filas
    if eligiendo == sesion.EXPEDIENTE_FICHA:
        # La ficha de uno: sus acciones. **Sin el alias en los botones**,
        # porque el contexto es un solo expediente y además es el título: la
        # regla pide nombrar sobre cuál se actúa **cuando en la
        # misma pantalla hay varios**, y acá no los hay.
        # Los dos mandan comandos que ya existen, con la suscripción que la
        # ficha eligió: `BAJA` confirma nombrando el alias y `ULTIMOS` es la
        # lectura de siempre. Un solo flujo por hecho.
        sus_id = estado.get("eligiendo_id")
        sus = next((s for s in bot_repo.suscripciones(conn, usuario_id)
                    if s["id"] == sus_id), None)
        if sus is None:
            return []
        # Ver los movimientos, recibir menos avisos (solo si recibe todos; el alta no lo nombra) y
        # dejar de seguirlo. Un botón por fila, y el que deja de seguir al final (lo destructivo no va pegado).
        filas = []
        filas.append([{"text": textos.BOTON_EXPEDIENTE_MOVIMIENTOS,
                       "callback_data": f"ULTIMOS:{sus_id}"}])
        if sus.get("nivel") != comandos.MENOS:
            filas.append([{"text": textos.BOTON_MENOS, "callback_data": f"MENOS:{sus_id}"}])
        filas.append([{"text": textos.BOTON_EXPEDIENTE_BAJA,
                       "callback_data": f"BAJA:{sus_id}"}])
        return filas
    if eligiendo == sesion.EDICTOS_REENVIAR:
        # Un solo botón y ningún «No»: no es una pregunta, es un
        # ofrecimiento al lado de una respuesta, y no contestarlo es lo normal.
        return [[{"text": textos.BOTON_EDICTOS_VER_DE_NUEVO,
                  "callback_data": "BUSCAR_EDICTOS REENVIAR"}]]
    if eligiendo == sesion.EDICTOS_APAGAR:
        # Los botones de /borrar_nombre, también para los de apagar de un chat
        # anterior: es la misma operación.
        return [[{"text": textos.BOTON_BORRAR_NOMBRE_SI, "callback_data": f"SI@{marca}"},
                 {"text": textos.BOTON_BORRAR_NOMBRE_NO, "callback_data": f"NO@{marca}"}]]

    if eligiendo == sesion.RECONOCE:
        # Un botón por fila. Con la fuente agrandada en un teléfono angosto Telegram corta el rótulo con «…» si van de a dos.
        return [[{"text": textos.BOTON_RECONOZCO, "callback_data": f"SI@{marca}"}],
                [{"text": textos.BOTON_NO_SEGURO, "callback_data": f"NO@{marca}"}]]

    # Un estado con solo `iue_pendiente` (compatibilidad con chats anteriores,
    # ver `bot.sesion`) el núcleo lo atiende como el reconocimiento, así que lleva
    # sus mismos botones.
    # Va después de RECONOCE porque el reconocimiento escribe los dos campos.
    if sesion.pregunta_vigente(estado) and estado.get("iue_pendiente"):
        # Un botón por fila. Con la fuente agrandada en un teléfono angosto Telegram corta el rótulo con «…» si van de a dos.
        return [[{"text": textos.BOTON_RECONOZCO, "callback_data": f"SI@{marca}"}],
                [{"text": textos.BOTON_NO_SEGURO, "callback_data": f"NO@{marca}"}]]

    if eligiendo and estado.get("eligiendo_id") is None:
        cmd = eligiendo
        return [[{"text": s["alias"], "callback_data": f"{cmd}:{s['id']}"}]
                for s in bot_repo.suscripciones(conn, usuario_id)]

    confirmacion = sesion.confirmacion_vigente(conn, bot_repo, estado)
    # Borrar todo con botones: la fricción es el botón que dice lo que hace, no
    # retipear el comando (cualquier otro texto repetiría la pantalla entera). El
    # botón de otra sesión de borrado no borra: «Sí» lleva la marca de la pregunta.
    if confirmacion == "borrar":
        return [[{"text": textos.BOTON_BORRAR_SI, "callback_data": f"SI@{marca}"},
                 {"text": textos.BOTON_BORRAR_NO, "callback_data": f"NO@{marca}"}]]
    if confirmacion == "menos":
        # «Sí» manda el mismo `MENOS:<id>` del botón, que con la pregunta armada para ese expediente cambia el
        # nivel; «No» la cancela. Un botón por fila, como la baja.
        sid = estado["confirmacion_id"]
        return [[{"text": textos.BOTON_MENOS_SI, "callback_data": f"MENOS:{sid}"}],
                [{"text": textos.BOTON_MENOS_NO, "callback_data": f"NO@{marca}"}]]
    if confirmacion != "baja":
        return None
    sid = estado["confirmacion_id"]
    # Un botón por fila (el rótulo se corta con el texto agrandado), y el destructivo no queda pegado al que lo cancela.
    return [[{"text": textos.BOTON_BAJA_SI, "callback_data": f"BAJA:{sid}"}],
            [{"text": textos.BOTON_BAJA_NO, "callback_data": f"NO@{marca}"}]]


def _enlace_edicto(base_url):
    """Le da al núcleo cómo armar el enlace de un edicto, sin que sepa la URL.

    **No crea ningún token, al revés que `_enlace_vista`**, y es la diferencia
    que importa: el de edictos lo crea el sender al despachar el aviso,
    así que acá lo único que se hace es escribir la dirección del que ya se
    mandó y sigue vigente. Crear uno nuevo sería un reenvío sin el mensaje del
    reenvío y sin contarlo.
    """
    if not base_url:
        return None

    def armar(token, ancla=None):
        # El ancla lleva al bloque de ese edicto: varios edictos pueden
        # compartir el token del aviso, y sin ella las dos líneas prometen dos
        # destinos y llevan al mismo.
        return (f"{base_url.rstrip('/')}/e/{token}"
                + (f"#e-{ancla}" if ancla else ""))

    return armar


def _enlace_vista(conn, base_url):
    """Le da al núcleo cómo armar un link de la página, sin que sepa la URL.

    Reusa el token de vista de la suscripción en vez de crear uno por comando:
    cada token es una credencial viva, y pedir DECRETOS tres veces no tiene
    por qué dejar tres.
    """
    if not base_url:
        return None

    def armar(suscripcion_id, seccion="decretos"):
        """`seccion` elige a qué parte de la página lleva.

        El MISMO token para las dos: es la credencial de la suscripción, no
        del comando, y crear uno por sección serían dos credenciales vivas
        para mirar lo mismo.
        """
        vence = (datetime.now(politicas.TZ)
                 + timedelta(days=politicas.TOKEN_VISTA_DIAS))
        token = bot_repo.token_de_vista(conn, suscripcion_id, vence)
        cola = f"/{seccion}" if seccion else ""
        return f"{base_url.rstrip('/')}/v/{token}{cola}"
    return armar


def origen_del_start(texto):
    """La puerta de un `/start <origen>`, o None si no es un start con
    parámetro. Un origen fuera de `politicas.ORIGENES_START` es `otro`: la
    clave de la métrica no sale de lo que escribió alguien."""
    partes = (texto or "").strip().split()
    if len(partes) != 2 or partes[0].split("@")[0].lower() != INICIO:
        return None
    origen = partes[1].lower()
    return origen if origen in politicas.ORIGENES_START else metricas.ORIGEN_OTRO


def codigo_del_start(texto):
    """El código de un `/start c_<código>`, o None si no es un start con un código de esa forma."""
    partes = (texto or "").strip().split()
    if len(partes) != 2 or partes[0].split("@")[0].lower() != INICIO:
        return None
    return codigos_inicio.en_el_start(partes[1])


def _canjear_codigo(conn, texto):
    """`(tipo, dato)` del código del `/start`, o None si no hay código o no vale (vencido, usado o inexistente, sin distinguir)."""
    codigo = codigo_del_start(texto)
    if codigo is None:
        return None
    return codigos_inicio.canjear(conn, codigo, datetime.now(politicas.TZ))


def _procesar_texto(conn, api, chat_id, texto, consultar, refrescar_pj=None):
    usuario_id, recien_creado = _usuario(conn, chat_id, texto)
    actividad.anotar(conn, usuario_id)

    # Un `/start c_<código>` retoma el pedido que la web ya validó. Un código que no vale cae en el `/start` común, sin decir
    # que hubo un error. El código canjeado cuenta como la puerta de la que vino (`expediente` o `edictos`).
    desde_codigo = None
    if codigo_del_start(texto) is not None:
        desde_codigo = _canjear_codigo(conn, texto)
        if desde_codigo is None:
            texto = INICIO
        else:
            metricas.contar(conn, datetime.now(politicas.TZ).date(), metricas.entrada_origen(desde_codigo[0]))
            if desde_codigo[0] == codigos_inicio.EXPEDIENTE:
                # Lo mismo que si hubiera escrito el número, con la confirmación «¿Es tu expediente?» incluida.
                texto = desde_codigo[1]

    origen = origen_del_start(texto) if desde_codigo is None else None
    if origen is not None:
        # Agregado del día por puerta; no se guarda nada de la cuenta.
        metricas.contar(conn, datetime.now(politicas.TZ).date(),
                        metricas.entrada_origen(origen))
        # La puerta de edictos arranca el flujo de `/edictos`; todas las demás (portada, expediente, otro)
        # arrancan como `/start`, o sea pidiendo el número del expediente.
        texto = "/edictos" if origen == "edictos" else INICIO

    comando = normalizar_comando(texto)

    # La bienvenida va en dos casos, y en ninguno más: el `/start` explícito,
    # y el primer mensaje de alguien que escribió algo que no es un comando.
    # Ese segundo caso reemplaza al "no entendí", que es una mala forma de
    # saludar a quien acaba de llegar.
    #
    # Lo que NO hace es tragarse el mensaje: si el primer mensaje es una IUE,
    # se consulta; si es "?", se contesta la ayuda. Contestar la bienvenida a
    # todo el primer mensaje dejaría sin salida a quien manda el número
    # directamente.
    recien_llegado_sin_comando = (
        recien_creado
        and comandos.parsear(comando).nombre == comandos.DESCONOCIDO)

    if desde_codigo is not None and desde_codigo[0] == codigos_inicio.EDICTOS:
        nombre = desde_codigo[1]
        respuesta = sesion.edictos_con_nombre(conn, bot_repo, usuario_id, nombre["apellidos"], nombre["nombres"])
        if recien_creado:
            respuesta = marcado.unir("\n\n", [textos.BOT_NO_SOMOS_PJ, respuesta])
    elif comando.upper() == "START" or recien_llegado_sin_comando:
        # El núcleo anota que estamos pidiendo el número: el texto
        # lleva el enlace a `/faqs`, que es del canal, y el estado lo
        # decide el núcleo, que es lo que después distingue un número mal
        # escrito de un número suelto.
        # A quien vuelve con expedientes, su lista; quien recién llega no tiene ninguno.
        respuesta = (sesion.pedir_numero if recien_creado else sesion.bienvenida)(
            conn, bot_repo, usuario_id, textos.pedir_iue(BASE_URL))
    else:
        respuesta = sesion.responder(
            conn, bot_repo, usuario_id, comando, consultar,
            enlace_vista=_enlace_vista(conn, BASE_URL),
            enlace_edicto=_enlace_edicto(BASE_URL),
            enlace_pj=enlace_pj, refrescar_pj=refrescar_pj,
            enlace_preguntas=ENLACE_PREGUNTAS, enlace_privacidad=ENLACE_PRIVACIDAD,
            enlace_terminos=ENLACE_TERMINOS,
            # Con barra es un comando sin dudas; sin barra, con NOMBRE
            # esperando la palabra, es el nombre.
            explicito=(texto or "").strip().startswith("/"))
        # Dos puertas no mostrarían «No somos el Poder Judicial» (`/start edictos`, que va directo a la pregunta de edictos, y el número pegado
        # como primer mensaje, que va directo a «Encontramos un expediente»): es el malentendido caro del producto. En el primer mensaje de la persona,
        # sea cual sea la respuesta, va esa línea antes. La bienvenida, que ya la lleva, no pasa por acá.
        if recien_creado:
            respuesta = marcado.unir("\n\n", [textos.BOT_NO_SOMOS_PJ, respuesta])

    botones = botones_pendientes(conn, usuario_id) if usuario_id else None
    api.enviar(chat_id, respuesta, botones or _ver_mis_nombres(respuesta))
    return respuesta


def _procesar_boton(conn, api, callback, consultar, refrescar_pj=None):
    chat_id = ((callback.get("message") or {}).get("chat") or {}).get("id")
    comando, suscripcion_id = _parsear_callback(callback.get("data"))
    comando, _, marca = comando.partition("@")
    usuario_id = repo.usuario_por_chat(conn, chat_id) if chat_id else None

    if usuario_id is None:
        api.responder_callback(callback["id"])
        return None
    actividad.anotar(conn, usuario_id)

    # Un botón es un mensaje congelado en el tiempo. "Sí" y
    # "No" contestan UNA pregunta: si la marca no es la de la pregunta
    # abierta, el botón es de otra, y no se ejecuta. Un botón sin marca
    # de pregunta, de un chat anterior, tampoco.
    # Los de la elección de edictos llevan marca igual; los mismos comandos sin
    # marca vienen de otros botones (las listas, las fichas) y no contestan una pregunta.
    if comando in (comandos.SI, comandos.NO) or (
            marca and comando in (comandos.BUSCAR_EDICTOS, comandos.VIGILAR)):
        estado_boton = bot_repo.estado(conn, usuario_id)
        if not marca or marca != str(sesion.marca_pregunta(estado_boton)):
            api.responder_callback(callback["id"])
            # Venció es otra cosa que «es de otra pregunta»: si el botón es
            # el de la última pregunta y ya no vale, se dice y se le da el camino.
            repetir = sesion.pregunta_vencida(estado_boton, marca)
            respuesta = (textos.BOT_PREGUNTA_VENCIDA.format(comando=repetir)
                         if repetir else textos.BOT_BOTON_VIEJO)
            api.enviar(chat_id, respuesta)
            return respuesta

    # EL callback_data viene del cliente y no es confiable. Sin esto,
    # cualquiera que edite el dato de un botón le da de baja la suscripción a
    # otra persona.
    if suscripcion_id is not None and not repo.pertenece(conn, usuario_id,
                                                         suscripcion_id):
        log.warning("callback con suscripción ajena: chat %s pidió %s",
                    chat_id, suscripcion_id)
        api.responder_callback(callback["id"])
        api.enviar(chat_id, textos.BOT_NO_ENTENDI)
        return textos.BOT_NO_ENTENDI

    respuesta = sesion.responder(conn, bot_repo, usuario_id, comando,
                                 consultar, suscripcion_id=suscripcion_id,
                                 enlace_vista=_enlace_vista(conn, BASE_URL),
                                 enlace_edicto=_enlace_edicto(BASE_URL),
                                 enlace_pj=enlace_pj,
                                 enlace_preguntas=ENLACE_PREGUNTAS, enlace_privacidad=ENLACE_PRIVACIDAD,
            enlace_terminos=ENLACE_TERMINOS,
                                 refrescar_pj=refrescar_pj,
                                 # Un botón es un comando sin dudas: con NOMBRE
                                 # esperando la palabra, tocar "Menos avisos"
                                 # de un aviso viejo no puede volverse el nombre.
                                 explicito=True)
    api.responder_callback(callback["id"])
    api.enviar(chat_id, respuesta, botones_pendientes(conn, usuario_id) or _ver_mis_nombres(respuesta))
    return respuesta


# Un fallo en un paso de la conversación nunca es silencioso.
# Si un error (por ejemplo, un `permission denied` al armar la confirmación de `/vigilar`)
# solo va al log, la persona escribe y no recibe nada, y la conversación se pierde sin que nadie lo diga. Son DOS avisos, para dos personas distintas:
# a quien escribió, que algo falló y que puede volver a intentar; a quien opera,
# QUÉ falló y DÓNDE. **No lleva el traceback entero** (puede traer valores de
# alguien): la clase del error y el archivo y la línea de nuestro código.
TEXTO_FALLO_UPDATE = ("Expe: un mensaje del bot falló ({clase}) en {lugar}, a "
                      "las {hora}. Mirá el journal de expe-telegram.")
_FALLOS_AVISADOS = {}


def _lugar_del_fallo(exc):
    """`archivo.py:línea` del último tramo del traceback que es NUESTRO código."""
    raiz = pathlib.Path(__file__).resolve().parent.parent
    lugar = "?"
    tb = exc.__traceback__
    while tb is not None:
        ruta = pathlib.Path(tb.tb_frame.f_code.co_filename).resolve()
        if raiz in ruta.parents and ".venv" not in ruta.parts:
            lugar = f"{ruta.name}:{tb.tb_lineno}"
        tb = tb.tb_next
    return lugar


def _avisar_del_fallo(api, update, exc, ahora=time.monotonic):
    """Le dice a la persona que algo falló y le avisa a quien opera. No lanza."""
    chat_id = ((update.get("message") or {}).get("chat") or {}).get("id")
    if chat_id is None:
        chat_id = (((update.get("callback_query") or {}).get("message") or {})
                   .get("chat") or {}).get("id")
    if chat_id is not None:
        try:
            api.enviar(chat_id, textos.BOT_ALGO_FALLO)
        except Exception as e:
            log.error("no se pudo decirle a la persona que falló (%s)",
                      type(e).__name__)
    clase, lugar = type(exc).__name__, _lugar_del_fallo(exc)
    ultimo = _FALLOS_AVISADOS.get((clase, lugar))
    espera = politicas.HORAS_ENTRE_AVISOS_CAIDA * 3600
    if ultimo is not None and ahora() - ultimo < espera:
        # El silencio del tope deja rastro.
        log.info("fallo de un update ya avisado hace menos de %sh, no se "
                 "repite: %s en %s", politicas.HORAS_ENTRE_AVISOS_CAIDA,
                 clase, lugar)
        return
    _FALLOS_AVISADOS[(clase, lugar)] = ahora()
    alertas.avisar(TEXTO_FALLO_UPDATE.format(
        clase=clase, lugar=lugar,
        hora=f"{datetime.now(politicas.TZ):%H:%M}"))


def correr(conectar, api, consultar, vueltas=None, refrescar_pj=None,
           corte=None, dormir=time.sleep, latido=None):
    """Bucle de long polling. `vueltas` limita las iteraciones, para los tests.

    Un corte de red no tira el bot: se espera y se vuelve a pedir. Tampoco lo
    que Telegram contesta y se arregla esperando: sus 5xx y el 429, que trae
    cuánto esperar. El 409 sí lo tira: es otro proceso con el mismo token, y
    morir ahí evita turnarse los mensajes con él.
    """
    desde, n = None, 0
    while vueltas is None or n < vueltas:
        n += 1
        try:
            updates = api.actualizaciones(desde)
        except mod_api.TelegramError as e:
            if not (e.de_red or e.transitorio):
                raise
            log.warning("sin respuesta de Telegram (%s); reintento en %s s",
                        e, politicas.SEGUNDOS_TRAS_CORTE_DE_RED)
            dormir(politicas.SEGUNDOS_TRAS_CORTE_DE_RED)
            continue
        if latido:
            latido()
        for update in updates:
            desde = update["update_id"] + 1
            with conectar() as conn:
                # Se marca ANTES de procesar. Si se marcara después, un update
                # que hace fallar el proceso vuelve en cada vuelta y el bucle
                # no avanza nunca. Se pierde ese update y se gana que el bot
                # siga vivo; la persona puede reescribir, el bot colgado no se
                # arregla solo.
                if repo.update_ya_visto(conn, update["update_id"]):
                    continue
                inicio = time.monotonic()
                # La espera de la persona, que incluye la fila. El mensaje más
                # lento no la ve: con diez mensajes rápidos en el mismo
                # segundo, ninguno es lento y el último esperó a los nueve.
                # Solo los mensajes traen fecha; un botón trae la del mensaje
                # donde está, que puede ser de hace días.
                escrito = (update.get("message") or {}).get("date")
                espera_ms = (max(0, int((time.time() - escrito) * 1000))
                             if escrito else None)
                try:
                    procesar(conn, api, update, consultar, refrescar_pj)
                except Exception as e:
                    errores.loguear(log, "update %s falló", e, update["update_id"])
                    _avisar_del_fallo(api, update, e)
                # El mensaje más lento del día. El bot
                # atiende de a uno: mientras uno espera al PJ, los demás esperan
                # detrás. Si la métrica no se puede escribir, el bot sigue.
                try:
                    hoy = datetime.now(politicas.TZ).date()
                    metricas.maximo(conn, hoy, metricas.BOT_MENSAJE_MS_MAXIMO,
                                    int((time.monotonic() - inicio) * 1000))
                    if espera_ms is not None:
                        metricas.maximo(conn, hoy, metricas.BOT_ESPERA_MS_MAXIMO,
                                        espera_ms)
                    aperturas = corte.tomar_aperturas() if corte else 0
                    if aperturas:
                        metricas.contar(conn, hoy, metricas.BOT_CORTES_PJ,
                                        aperturas)
                except Exception:
                    log.warning("no se pudo registrar la duración del update")


def _latido(conectar, reloj=time.time):
    """Anota que Telegram contestó un `getUpdates`, como mucho cada `SEGUNDOS_ENTRE_LATIDOS_BOT`. Lo lee el vigía.
    Si no puede anotar, lo dice en el log, el bot sigue y se reintenta en la vuelta siguiente."""
    anotado = None

    def marcar():
        nonlocal anotado
        ahora = reloj()
        if anotado is not None and ahora - anotado < politicas.SEGUNDOS_ENTRE_LATIDOS_BOT:
            return
        try:
            with conectar() as conn:
                metricas.maximo(conn, datetime.now(politicas.TZ).date(), metricas.BOT_ULTIMO_GETUPDATES, int(ahora))
        except Exception as e:
            log.warning("no se pudo anotar que Telegram contestó (%s)", type(e).__name__)
            return
        anotado = ahora
    return marcar


def _contador(conectar, clave):
    """Cuenta un hecho del día con su propia conexión, para quien no tiene la
    base a mano (la API de Telegram). Si no puede, lo dice en el log."""
    def contar():
        try:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(), clave)
        except Exception:
            log.warning("no se pudo contar %s", clave)
    return contar


def main():
    ap = argparse.ArgumentParser(description="Bot de Telegram, long polling.")
    ap.add_argument("--vueltas", type=int, help="para probar: corta el bucle")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    faltan = [v for v in ("DATABASE_URL", "TELEGRAM_TOKEN")
              if not os.environ.get(v)]
    if faltan:
        print(f"Faltan variables: {', '.join(faltan)}", file=sys.stderr)
        return 1

    # Una dirección local no llega a una persona (`enlaces.py`).
    motivo = enlaces.revisar_base_url()
    if motivo:
        print(motivo, file=sys.stderr)
        return 1

    # Y el esquema también es configuración (`esquema.py`): sin esto, una
    # migración que falta se ve como un `UndefinedColumn` lejos del arranque.
    # Acá muere con el nombre de la migración que falta.
    motivo = esquema.revisar_al_arrancar()
    if motivo:
        print(motivo, file=sys.stderr)
        return 1

    # Y no atiende desde una máquina que no es la declarada. El bot
    # existe para mandar mensajes, así que acá no hay nada que salvar: no
    # arranca. Una copia restaurada trae el token adentro.
    motivo = maquina.revisar()
    if motivo:
        print(motivo, file=sys.stderr)
        return 1
    # Y no corre en una instancia que no es la declarada. Es la guarda que
    # distingue una COPIA RESTAURADA: el `instance-id` de la metadata no viaja con
    # el disco. Sin la variable no frena nada (una máquina de desarrollo y el banco no la declaran).
    codigo = maquina.exigir_instancia()
    if codigo:
        return codigo

    # Y no arranca un segundo con el mismo token. Dos
    # procesos se repartirían los mensajes de las personas.
    # La conexión se retiene mientras el proceso viva: el candado se va con
    # ella, así que `_candado` no es una variable de más.
    _candado, motivo = candado.conectar_y_tomar(
        os.environ["DATABASE_URL"], quien="otro proceso de este bot")
    if motivo:
        print(motivo, file=sys.stderr)
        return 1

    # El banco dice qué tiene distinto de producción, en la primera
    # línea útil del log: un comportamiento de prueba no se confunde con uno real.
    distinto = politicas.diferencias_prueba()
    if distinto:
        log.warning("ENTORNO DE PRUEBA, distinto de producción: %s", "; ".join(distinto))

    api = mod_api.API(os.environ["TELEGRAM_TOKEN"])
    api.verificar()  # Si el token no sirve, muere acá
    api.publicar_comandos(comandos_del_menu())
    api.publicar_descripciones(textos.BOT_DESCRIPCION_CORTA, textos.BOT_DESCRIPCION)

    # Qué versión está corriendo este proceso. `systemd` lo mantiene vivo y no lo reinicia cuando
    # cambia el código, así que el bot podría contestar con textos de hace horas: queda en el log.
    marca = version.Version()
    hilo = threading.Thread(
        target=version.esperar_y_avisar, args=("telegram.adaptador",),
        kwargs={"version": marca}, daemon=True)
    hilo.start()

    dsn = os.environ["DATABASE_URL"]
    # Identificable, igual que el worker y la web.
    chequeo.identificar_user_agent()
    http = requests.Session()
    corte = disyuntor.Disyuntor()
    consultar = _consultar_pj(http, corte)
    conectar = lambda: psycopg.connect(dsn, autocommit=True)  # noqa: E731
    api.al_degradar = _contador(conectar, metricas.TELEGRAM_SIN_FORMATO)
    api.al_reintentar = _contador(conectar, metricas.TELEGRAM_REINTENTOS_RED)
    # POR CÓDIGO, para que el número diga de quién es el problema: una
    # tarde mala de Telegram son 5xx, y un 429 sostenido somos nosotros pidiendo
    # de más. Un solo contador no los separa.
    api.al_reintentar_transitorio = lambda codigo: _contador(
        conectar, metricas.telegram_reintento_transitorio(codigo))()
    correr(conectar, api, consultar,
           args.vueltas, refrescar_pj=_refrescar_pj(http, corte), corte=corte, latido=_latido(conectar))
    return 0


if __name__ == "__main__":
    sys.exit(main())

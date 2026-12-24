"""
Aplica un comando ya parseado.

No interpreta nada: `bot/comandos.py` decidió qué comando es, y acá se
ejecuta. Lo que no se reconoció contesta la ayuda, siempre.
"""

import errores
import fuentes_pj
import importlib.util
import fechas
import json
import logging

import psycopg

from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote

import juzgados
import marcado
import metricas
import re
import sedes
import topes

import politicas

import textos
import dias
import edictos
from bot import comandos
from bot import repositorio
from worker import reglas

log = logging.getLogger("bot")

# El paso de la conversación en que estamos, guardado en `conversaciones`.
# El SI del reconocimiento y el SI del alta son el mismo comando: sin esto,
# contestar que sí a "¿lo reconocés?" daría de alta el expediente.
RECONOCE = "RECONOCE"

# Los pasos de /edictos (R8), en `conversaciones.eligiendo`. Lo ya contestado
# (el modo, los apellidos, los nombres) viaja en `eligiendo_arg` como JSON y
# vence con la pregunta: nada se guarda en `edictos_seguimientos` hasta el "Sí".
EDICTOS_APELLIDOS = "EDICTOS_APELLIDOS"
EDICTOS_NOMBRES = "EDICTOS_NOMBRES"
# El nombre corto con el que el aviso lo va a nombrar. Es el tercer paso del alta del seguimiento, y la respuesta
# es texto libre como los otros dos.
# No se pide en la búsqueda suelta, y el motivo va acá: `/buscar_edictos` no
# deja seguimiento, así que su aviso es uno y llega minutos después de pedirla
# —la persona sabe perfectamente de qué es—. El alias existe para los avisos que
# llegan **sin que nadie los pida**, meses después, y donde con dos nombres no
# habría forma de saber cuál. Ahí usa el automático de `activar_edictos`.
EDICTOS_ALIAS = "EDICTOS_ALIAS"
EDICTOS_CONFIRMAR = "EDICTOS_CONFIRMAR"
EDICTOS_APAGAR = "EDICTOS_APAGAR"
# La lista de nombres vigilados y la ficha de uno.
# La lista no lleva `eligiendo_id`, igual que `EXPEDIENTES_MENU`: cada botón
# trae su propia fila, porque son varios y un botón es un mensaje congelado en
# el tiempo. La ficha sí, que es lo que deja que sus botones no tengan
# que repetir el alias.
NOMBRES_MENU = "NOMBRES_MENU"
NOMBRE_FICHA = "NOMBRE_FICHA"
# El paso de «Cambiar el nombre corto» de la ficha: la fila ya
# está elegida en `eligiendo_id`, así que lo único que falta es el alias.
NOMBRE_ALIAS = "NOMBRE_ALIAS"
# Prender el seguimiento SOBRE una búsqueda ya pedida. Es su propio paso
# y no el de confirmar: acá no hay nombre que preguntar —ya está guardado— así
# que el "Sí" no tiene que mirar ningún dato de la conversación.
EDICTOS_SOBRE_BUSQUEDA = "EDICTOS_SOBRE_BUSQUEDA"
# `/Edictos` a secas: cuál de los dos. No es un Sí/No, así que no entra
# en `_SI_O_NO`: se contesta con uno de los dos botones, que mandan el comando.
EDICTOS_CUAL = "EDICTOS_CUAL"
# El ofrecimiento de mandar de nuevo el enlace de un resultado. No es una pregunta, igual que el menú: es un botón que se ofrece
# al lado de «ya pediste tu búsqueda», y cualquier otra cosa lo descarta. Existe
# como estado porque los botones de una respuesta del bot salen del estado
# (`adaptador.botones_pendientes`), y el ofrecimiento solo tiene sentido si hay
# un resultado que mandar, que es lo que la pantalla ya miró.
EDICTOS_REENVIAR = "EDICTOS_REENVIAR"
# La lista de expedientes con sus acciones. No lleva
# `eligiendo_id`: cada botón trae su propia suscripción, porque son varios y
# un botón es un mensaje congelado en el tiempo.
EXPEDIENTES_MENU = "EXPEDIENTES_MENU"
# La ficha de un expediente. Sí lleva `eligiendo_id`: acá
# ya se eligió cuál, y es lo que hace que los botones no tengan que repetir el
# alias. Es un menú y no una pregunta, así que cualquier otra cosa lo descarta.
EXPEDIENTE_FICHA = "EXPEDIENTE_FICHA"
# La ayuda: «¿Qué querés hacer?» con cuatro botones. Es un menú y no una pregunta, igual que la lista de
# expedientes: existe como estado porque los botones salen del estado (`adaptador.botones_pendientes`), y cualquier
# otra cosa lo descarta.
AYUDA_MENU = "AYUDA_MENU"
# Después del nombre del alta, «¿Querés ver cómo está ahora?» con el botón «Ver el expediente», que es el «sí»
# (manda el enlace a la página). Lleva la suscripción en `eligiendo_id`. Es un ofrecimiento, como `EDICTOS_REENVIAR`:
# sí lo acepta, no lo cierra, y cualquier otra cosa lo descarta. Solo sale después del nombre del ALTA: la pregunta
# del nombre del alta lleva la suscripción también en `confirmacion_id` (sin `confirmacion`, así que no es una
# confirmación), que es lo que la distingue de la de /alias, donde ver el expediente no viene a cuento.
VER_AHORA = "VER_AHORA"

# --- Compatibilidad con chats anteriores -----------------------------------------
# Un botón es un mensaje congelado en el tiempo, y una conversación guardada
# puede traer un paso que el bot no escribe: esto los atiende para que nadie
# quede con un botón muerto.
# - `EDICTOS_MENU` y `EDICTOS_EXPEDIENTE_MENU`: el bot no los guarda; el
#   adaptador los trata como `NOMBRES_MENU` y `EXPEDIENTES_MENU`.
# - Un estado con solo `iue_pendiente`: se atiende como el reconocimiento
#   (`_pregunta_abierta` y `_confirmar_alta`).
# - Los botones de apagar el nombre: van a la confirmación de `/borrar_nombre`.
# - El botón y el comando del interruptor de edictos por expediente: los
#   contesta `_atender_edictos_expediente`.
EDICTOS_MENU = "EDICTOS_MENU"
EDICTOS_EXPEDIENTE_MENU = "EDICTOS_EXPEDIENTE_MENU"
# Lo que `parsear` puede devolver para un texto que, con «¿Cómo querés llamarlo?»
# abierta, sigue siendo el alias: todo lo que no es un comando.
_PUEDE_SER_ALIAS = frozenset({comandos.DESCONOCIDO, comandos.IUE,
                              comandos.IUE_INVALIDA, comandos.IUE_AMBIGUA})
# Los estados donde la respuesta es texto libre, como ALIAS esperando el alias.
_EDICTOS_ESCRITOS = frozenset({EDICTOS_APELLIDOS, EDICTOS_NOMBRES,
                               EDICTOS_ALIAS, NOMBRE_ALIAS})
_EDICTOS = _EDICTOS_ESCRITOS | {EDICTOS_CONFIRMAR, EDICTOS_MENU, EDICTOS_APAGAR,
                                EDICTOS_SOBRE_BUSQUEDA, EDICTOS_CUAL,
                                EDICTOS_REENVIAR, NOMBRES_MENU, NOMBRE_FICHA}

# Los estados del Poder Judicial tienen UNA definición, la del worker (`worker/reglas.py`), que normaliza tildes,
# mayúsculas y espacios: una segunda copia que compare exacto diría que no existe un número que sí existe
# («Datos del Expediente»).


def estado_ok(estado):
    """¿El estado que devolvió el web service es «datos del expediente»? Normalizado, como en el worker."""
    return bool(estado) and reglas.clasificar_estado(estado) == reglas.ESTADO_OK


def estado_reserva(estado):
    """¿Es «el expediente mantiene reserva»? Normalizado, como en el worker."""
    return bool(estado) and reglas.clasificar_estado(estado) == reglas.ESTADO_RESERVA


def _eleccion_escrita(conn, repo, usuario_id, estado, texto):
    """(texto, suscripción) si el texto contesta "¿de cuál de tus expedientes?".

    Sirven el número de la lista y el nombre exacto, con la tolerancia de forma
    del resto del parser: mayúsculas, tildes y espacios. Un número fuera de la
    lista se pasa igual al comando, que contesta que no está en la lista; eso
    es mejor que el error de formato de expediente.

    No cubre el reconocimiento del alta, que se contesta sí o no, ni ALIAS
    esperando el alias, donde el texto es el alias nuevo.
    """
    eligiendo = eleccion_vigente(estado)
    if (eligiendo in (None, RECONOCE, PIDIENDO_IUE) or eligiendo in _EDICTOS
            or estado.get("eligiendo_id") is not None):
        return None
    limpio = " ".join((texto or "").split())
    activas = repo.suscripciones(conn, usuario_id)
    if limpio.isdigit():
        n = int(limpio)
        if eligiendo == comandos.ALIAS:
            return ((comandos.ALIAS, activas[n - 1]["id"])
                    if 1 <= n <= len(activas) else None)
        return f"{eligiendo} {n}", None
    clave = reglas.normalizar(limpio)
    coinciden = [s for s in activas if reglas.normalizar(s["alias"]) == clave]
    if len(coinciden) != 1:
        return None
    if eligiendo == comandos.ALIAS:
        return comandos.ALIAS, coinciden[0]["id"]
    return f"{eligiendo} {activas.index(coinciden[0]) + 1}", None


# Las preguntas que se contestan sí o no: el reconocimiento y la confirmación
# del alta, y las dos confirmaciones destructivas.
_SI_O_NO = frozenset({RECONOCE, "alta", "baja", "borrar", "menos", EDICTOS_CONFIRMAR,
                      EDICTOS_APAGAR, VER_AHORA})

# El bot pidió el número. Es el
# único lugar donde un número mal escrito se lee como un intento de alta.
# Fuera de acá no se asume nada: «123» o «2-345» sueltos contestan lo mismo que
# cualquier otro texto que no sea un comando. Suponer que un número suelto es
# un alta es una inferencia nuestra —la persona puede estar queriendo cualquier
# otra cosa—, y el bot tiene muchos comandos.
PIDIENDO_IUE = "pidiendo_iue"

# Qué quería hacer la persona, y con qué comando vuelve a empezar, para el
# texto que dice que dejamos de preguntar. Son texto de cara al usuario
# aunque vivan acá: "dejar de seguir" y no "dar de baja", igual que el
# botón (tests/test_textos.py, y el test de abajo en test_bot).
_PARA_VOLVER = {
    comandos.BAJA: ("dejar de seguir un expediente", "baja"),
    comandos.ULTIMOS: ("ver los últimos días de un expediente", "ultimos"),
    comandos.DECRETOS: ("ver las resoluciones de un expediente", "decretos"),
    comandos.JUZGADO: ("ver el juzgado de un expediente", "juzgado"),
    comandos.MAS: ("recibir todos los avisos de un expediente", "mas"),
    comandos.MENOS: ("recibir menos avisos de un expediente", "menos"),
    comandos.CONSULTA: ("anotarte para consultar con un abogado", "consulta"),
    comandos.ALIAS: ("ponerle nombre a un expediente", "alias"),
    RECONOCE: ("seguir un expediente", "alta"),
    "alta": ("seguir un expediente", "alta"),
    "baja": ("dejar de seguir un expediente", "baja"),
    "menos": ("recibir menos avisos de un expediente", "menos"),
    "borrar": ("borrar todo", "borrar_todo"),
    PIDIENDO_IUE: ("seguir un expediente", "alta"),
    EDICTOS_APELLIDOS: ("activar el seguimiento de edictos", "buscar"),
    EDICTOS_NOMBRES: ("activar el seguimiento de edictos", "buscar"),
    EDICTOS_ALIAS: ("activar el seguimiento de edictos", "buscar"),
    EDICTOS_CONFIRMAR: ("activar el seguimiento de edictos", "buscar"),
    EDICTOS_APAGAR: ("apagar el seguimiento de edictos", "buscar"),
    # El cambio de alias vuelve a `/vigilar`, igual que el resto de la ficha
    # es desde donde se llega a este paso.
    NOMBRE_ALIAS: ("cambiar el nombre corto de un nombre que vigilás", "buscar"),
    EDICTOS_SOBRE_BUSQUEDA: ("activar el seguimiento de edictos", "buscar"),
    EDICTOS_CUAL: ("hacer algo con los edictos", "edictos"),
}
# Los tres pasos que comparten las dos entradas: con `modo` en "buscar", lo que
# hay que volver a escribir es el otro comando, y no /edictos.
_PARA_VOLVER_BUSCAR = ("buscar tu nombre en las publicaciones anteriores",
                       "buscar_edictos")


def _que_pregunta(estado, pendiente):
    """Qué pregunta nuestra está esperando respuesta, o None.

    La confirmación destructiva, si hay; si no, el comando que espera que la
    persona elija, o "alta" para el "¿lo sigo?".
    """
    if pendiente:
        return pendiente
    if not pregunta_vigente(estado):
        return None
    return estado.get("eligiendo") or "alta"


def _pregunta_de_nuevo(conn, repo, usuario_id, estado, abierta, enlace_pj, enlace_privacidad=None):
    """El mismo texto de la pregunta, para repetirla después de un error."""
    if abierta == "borrar":
        return _confirmar_borrado(conn, repo, usuario_id, enlace_privacidad)
    if abierta == "baja":
        return textos.BOT_BAJA_CONFIRMAR.format(
            alias=repo.alias_de(conn, estado["confirmacion_id"]))
    if abierta == "menos":
        return _menos_confirmar(repo.alias_de(conn, estado["confirmacion_id"]))
    return _repetir_pregunta(conn, repo, usuario_id, estado, enlace_pj)


def _pregunta_cancelada(accion, comando):
    """El texto de «dejamos de preguntar». El alta suma el camino de quien no sabe dónde está el número."""
    texto = textos.BOT_PREGUNTA_CANCELADA
    return texto.format(accion=accion, comando=comando)


def _respuesta_invalida(p, abierta):
    """Una respuesta que no contesta la pregunta abierta.

    La primera vez, por qué no sirve y la pregunta de nuevo. A la segunda se
    deja de preguntar y se dice cómo volver a empezar: repetir la pregunta sin
    límite dejaría a la persona enganchada.
    """
    if p.repo.sumar_intento(p.conn, p.usuario_id) >= politicas.INTENTOS_PREGUNTA:
        p.repo.guardar_estado(p.conn, p.usuario_id)
        accion, comando = _PARA_VOLVER[abierta]
        return _pregunta_cancelada(accion, comando)
    if abierta == "borrar":
        # Una línea, no la pantalla entera. Repetir el
        # mensaje completo ante cualquier texto daría pantallas idénticas
        # una tras otra. La pregunta sigue abierta y los botones
        # siguen colgados del estado, así que lo único que falta es señalarlos.
        return textos.BOT_BORRAR_TOCA_UN_BOTON
    if abierta == RECONOCE:
        # Lo mismo que arriba: repetir el bloque entero con el enlace al Poder
        # Judicial ante cualquier texto llenaría el chat. El
        # enlace va la primera vez, que es cuando la persona todavía duda.
        return textos.BOT_RECONOCES_TOCA_UN_BOTON
    elif abierta in _SI_O_NO:
        error = textos.BOT_CONTESTA_SI_O_NO
    else:
        error = textos.BOT_ELEGI_DE_LA_LISTA
    pregunta = _pregunta_de_nuevo(p.conn, p.repo, p.usuario_id, p.estado,
                                  abierta, p.enlace_pj, p.enlace_privacidad)
    # Con `marcado.unir` y no con un f-string: la pregunta viene con marcas (la
    # lista de BORRAR TODO lleva el alias en negrita) y una f-string la vuelve
    # texto común, que el canal escapa: la persona leería `<b>Cautelar
    # Perimetral</b>` en la pantalla donde decide si borra todo.
    return marcado.unir("\n\n", [error, pregunta])


def contar_fechas_ilegibles(conn, datos):
    """Cuenta una consulta de una persona que trajo movimientos con una fecha
    que no leemos. En pantalla la línea se omite; acá se cuenta, porque es el
    web service devolviendo algo que no entendemos."""
    datos = datos or {}
    ilegibles = (datos.get("movimientos_ws") or 0) - len(datos.get("movimientos") or [])
    if ilegibles > 0:
        metricas.contar(conn, _hoy(), metricas.CONSULTAS_CON_FECHAS_ILEGIBLES)


def _item_lista(n, s):
    """Un renglón de la lista de expedientes, con la fecha solo si la hay.

    Sin el estado de edictos: con el interruptor
    fuera no hay dos estados que distinguir, así que el renglón diría lo mismo
    en todos.
    """
    fecha = fechas.corta(s["ultimo_mov_at"])
    alias = marcado.negrita(s["alias"])
    if fecha is None:
        return marcado.armar(textos.BOT_LISTA_ITEM_SIN_FECHA, n=n, alias=alias, iue=s["iue"])
    return marcado.armar(textos.BOT_LISTA_ITEM, n=n, alias=alias, iue=s["iue"], fecha=fecha)


def _hoy():
    from datetime import datetime
    return datetime.now(politicas.TZ).date()


def confirmacion_vigente(conn, repo, estado):
    """Qué confirmación está pendiente, si no venció.

    **Una confirmación vieja no es una confirmación.** Sin vencimiento, un
    `BORRAR TODO` de hace un mes sigue armado y el segundo intento borra sin
    preguntar, creyendo la persona que recién está preguntando.
    """
    if not estado.get("confirmacion") or not estado.get("confirmacion_at"):
        return None
    limite = timedelta(minutes=politicas.MINUTOS_CONFIRMACION)
    if datetime.now(politicas.TZ) - estado["confirmacion_at"] > limite:
        return None
    return estado["confirmacion"]


def pregunta_vigente(estado):
    """Si hay una pregunta nuestra esperando respuesta, y todavía no venció.

    `confirmacion`, `eligiendo` e `iue_pendiente` vencen: sin vencimiento,
    cualquier cosa que la persona escriba horas después se toma como la respuesta
    a una pregunta que ya no se acuerda de haber recibido, y el fallback que
    acepta una palabra suelta como alias se apoya en esto.

    El sello es `actualizado_at`, y no un campo nuevo: `guardar_estado` pisa el
    estado entero, así que cada escritura arma exactamente una pregunta —y el
    sello es el de esa pregunta— o limpia todo. Hay test de las dos direcciones.

    El plazo es el mismo de las confirmaciones: alcanza para contestar y no
    alcanza para olvidarse de que quedó armada.
    """
    if not (estado.get("eligiendo") or estado.get("iue_pendiente")):
        return False
    sello = estado.get("actualizado_at")
    if sello is None:
        # Sin sello no se puede afirmar que sea reciente, y ante la duda la
        # pregunta se da por vencida: volver a preguntar es barato, actuar
        # sobre una respuesta que no lo es, no.
        return False
    limite = timedelta(minutes=_minutos_de_vigencia(estado))
    return datetime.now(politicas.TZ) - sello <= limite


# Las preguntas de alta, que valen 24 HORAS. Son las que
# CONFIRMAN un alta con botones o con un «sí», y se pueden deshacer: el
# seguimiento de edictos, el reconocimiento del expediente y el «¿lo sigo?».
# Quedan afuera a propósito los pasos en que se ESCRIBE (apellidos, nombres,
# elegir expediente) y las confirmaciones que destruyen (`confirmacion`, que
# tiene su propio plazo): ver el comentario de `politicas.MINUTOS_CONFIRMACION_ALTA`.
_ALTAS = frozenset({EDICTOS_CONFIRMAR, RECONOCE})


def _minutos_de_vigencia(estado):
    """Cuánto vale la pregunta abierta: 24 horas si confirma un alta, diez
    minutos para todo lo demás."""
    if estado.get("iue_pendiente") or estado.get("eligiendo") in _ALTAS:
        return politicas.MINUTOS_CONFIRMACION_ALTA
    return politicas.MINUTOS_CONFIRMACION


def pregunta_vencida(estado, marca):
    """El comando con que volver a empezar, si `marca` es la de la ÚLTIMA pregunta
    de alta y esa pregunta venció. None si el botón es de otra cosa.

    Distingue «venció» de «es de otra pregunta»: a quien toca el botón de la
    pregunta que acaba de recibir, «ese botón es de una pregunta que ya no está
    abierta» le suena a que algo se rompió. La marca es el momento en que se armó
    la pregunta, y el estado sobrevive al vencimiento: si la marca del botón
    coincide con la del estado y la pregunta ya no vale, es esa pregunta, y se le
    dice cómo repetirla. Si no coincide, es un botón de una pregunta anterior.

    El comando sale del estado y **no viaja en el botón** (R1 y R8): el dato de un
    botón queda guardado en los servidores de Telegram.
    """
    sello = estado.get("actualizado_at")
    if sello is None or not marca or marca != str(int(sello.timestamp())):
        return None
    return alta_vencida(estado)


def alta_vencida(estado):
    """El comando con que volver a empezar, si la pregunta guardada es de alta y
    venció; None si sigue abierta o si no es de alta.

    Lo usan el botón (con su marca, en `pregunta_vencida`) y el «sí» escrito:
    sin esto, un «sí» escrito pasado el plazo contestaba «no tenés nada
    pendiente», que la persona lee como que su respuesta se perdió.
    """
    if estado.get("actualizado_at") is None or pregunta_vigente(estado):
        return None
    if estado.get("eligiendo") == EDICTOS_CONFIRMAR:
        return "/buscar_edictos" if edictos_modo(estado) == "buscar" else "/buscar"
    if estado.get("iue_pendiente") or estado.get("eligiendo") == RECONOCE:
        return "/alta"
    return None


def marca_pregunta(estado):
    """Qué pregunta está abierta, como un número: el momento en que se armó.

    Un botón es un mensaje congelado en el tiempo. "Sí" y "No"
    no dicen a qué contestan, así que llevan esta marca, y el adaptador los
    rechaza si no coincide con la pregunta abierta. Sin esto, un "Sí, seguilo"
    de hace días, tocado con una baja por confirmar, daría de baja el
    expediente. No lleva la IUE: el dato del botón queda guardado
    en Telegram. None si no hay nada abierto.
    """
    sello = estado.get("actualizado_at")
    abierta = pregunta_vigente(estado) or estado.get("confirmacion")
    return int(sello.timestamp()) if (sello and abierta) else None


def eleccion_vigente(estado):
    """El comando que está esperando que la persona elija, si no venció."""
    return estado.get("eligiendo") if pregunta_vigente(estado) else None


def direccion_de_sede(conn, sede):
    """La dirección de la sede para el paso 1, o None.

    Sale de la tabla de sedes (`sedes.py`), con la localidad al final si la
    dirección no la nombra. Nunca rompe el alta: si la consulta falla, se
    loggea y la pantalla sale con el nombre solo.
    """
    try:
        d = sedes.direccion_de(conn, sede)
    except Exception as e:
        errores.loguear(log, "no se pudo leer la dirección de la sede", e)
        return None
    if not d:
        return None
    return sedes.direccion_con_localidad(d)


def info_encontrado(datos, fecha, direccion=None, parrafos=False):
    """Lo que se encontró, cada dato en su línea: el bloque del paso 1.

    Lo usan el bot y la web, así los dos canales muestran lo mismo en el mismo
    orden. La sede va en su línea, con su dirección abajo cuando
    la tengamos; la carátula y la fecha, cada una en la suya.

    `direccion` sale de `direccion_de_sede`, sobre la tabla de sedes. Sin
    dirección va solo el nombre: una sede que no mapea no es un error. Y sin
    sede no queda un renglón vacío arriba.

    La IUE NO va: la persona la acaba de escribir, y lo que le sirve para
    reconocer el expediente es lo que no sabía.
    """
    # El nombre entero, no la abreviatura del web service.
    # "Jdo.Ldo. Rocha 2ºT" es la forma del Poder Judicial, y esta es la primera
    # vez que la persona ve el juzgado de su expediente. `nombre_legible`
    # devuelve el original cuando la forma no se reconoce: preferimos la
    # abreviatura a un nombre inventado.
    sede = "\n".join(l for l in (juzgados.nombre_legible(datos.get("sede")),
                                 direccion) if l)
    # Sin carátula (el WS la mandó vacía) la línea no sale: un «»» vacío se
    # leería como una falla nuestra.
    caratula = datos.get("caratula")
    lineas = [textos.ENCONTRADO_CARATULA.format(caratula=caratula)] if caratula else []
    if fecha:
        lineas.append(textos.ENCONTRADO_ULTIMO.format(fecha=fecha))
    elif datos.get("movimientos_ws") == 0:
        # Solo con el listado vacío. Si trae movimientos y ninguna fecha se
        # pudo leer, decir que no hay sería falso: la línea se omite.
        lineas.append(textos.ENCONTRADO_SIN_MOVIMIENTOS)
    # En el chat (`parrafos=True`), cada dato en su párrafo. Con un renglón de corte la carátula larga
    # envuelve y «Último movimiento» queda pegado a ella. La web los deja en el mismo <p>, separados por <br>.
    if parrafos:
        return "\n\n".join(p for p in (sede, *lineas) if p)
    bloque = "\n".join(lineas)
    return "\n\n".join(p for p in (sede, bloque) if p)


def _pj_con_texto(plantilla, url):
    """La plantilla con un enlace con texto al Poder Judicial, no la URL cruda.

    Los caminos al sistema del Poder Judicial no escriben la dirección entera:
    son 69 caracteres que nadie lee y que en un chat se parecen a un enlace que
    no hay que abrir. Va el rótulo, sin flecha (ningún enlace del bot la lleva,
    ver el comentario de `textos.PJ_VERIFICAR`).

    Una sola función para los tres, porque tres `marcado.enlace` escritos al lado
    de cada texto serían tres rótulos en cuanto alguien cambie uno.

    Y DEVUELVE `Marcado`: el `<a>` no puede pasar por `str.format`, que lo
    escaparía y dejaría la etiqueta a la vista.
    """
    return marcado.armar(plantilla, link=marcado.enlace(
        textos.PJ_VERIFICAR, url))


def _reconoces(iue, enlace_pj):
    """La pregunta del paso 1, sola: lo de expe primero. El camino al Poder Judicial llega con «No estoy seguro»
    (`_atender_no`, `BOT_NO_RECONOCE`), que es cuando sirve para salir de dudas.

    Una sola función para las dos veces que sale —la primera y cuando se
    repite— porque dos redacciones de la misma pregunta serían dos preguntas,
    y los botones solo pueden acompañar a una. Recibe el número y el enlace para que las dos llamadas sigan iguales.

    Antes de la pregunta, qué hace «No estoy seguro»; la pregunta queda al final, pegada a los botones.
    """
    return f"{textos.BOT_RECONOCES_NO_SEGURO}\n\n{textos.BOT_RECONOCES}"


def _repetir_pregunta(conn, repo, usuario_id, estado, enlace_pj=None):
    """La pregunta que quedó abierta, otra vez.

    Cada rama devuelve EXACTAMENTE el mismo texto que la primera vez. No es
    ahorro: es que la respuesta y los botones que la acompañan tienen que
    decir lo mismo, y el adaptador arma los botones a partir del estado. Dos
    redacciones de la misma pregunta serían dos preguntas.
    """
    eligiendo = estado.get("eligiendo")

    if eligiendo == RECONOCE:
        return _reconoces(estado.get("iue_pendiente"), enlace_pj)

    if eligiendo in _EDICTOS:
        return _edictos_pregunta(conn, repo, usuario_id, estado)

    if eligiendo == VER_AHORA:
        return textos.BOT_VER_AHORA_PREGUNTA

    if eligiendo == comandos.ALIAS and estado.get("eligiendo_id") is not None:
        alias = repo.alias_de(conn, estado["eligiendo_id"])
        return textos.BOT_NOMBRE_SIN_ARGUMENTO.format(
            alias=alias, tope=politicas.MAX_ALIAS)

    if eligiendo:
        return (textos.BOT_CUAL_EXPEDIENTE_CONSULTA if eligiendo == comandos.CONSULTA
                else textos.BOT_CUAL_EXPEDIENTE)

    # Solo `iue_pendiente` (compatibilidad con chats anteriores): se trata
    # como el reconocimiento, que es la única pregunta del alta.
    return _reconoces(estado.get("iue_pendiente"), enlace_pj)


def _dar_de_baja(conn, repo, usuario_id, suscripcion_id, alias=None):
    repo.baja(conn, suscripcion_id)
    metricas.contar(conn, _hoy(), metricas.BAJAS_COMANDO)
    repo.guardar_estado(conn, usuario_id)  # Limpia lo que estuviera pendiente
    return textos.BOT_BAJA_HECHA.format(
        alias=alias or repo.alias_de(conn, suscripcion_id))


def _y(partes):
    """«a», «a y b», «a, b y c», SIN perder las marcas.

    Con `+` el `Marcado` se vuelve texto común y el canal lo escapa: la persona
    lee `<b>cautelar</b>`. Todo lo que junta pedazos va por `marcado.unir`.
    """
    if len(partes) == 1:
        return partes[0]
    return marcado.unir(" y ", [marcado.unir(", ", partes[:-1]), partes[-1]])


def _expedientes_que_borra(alias):
    """La línea de los expedientes, en una sola viñeta y sin repetir la palabra.

    El alias automático ya empieza con «Expediente», y la persona puede elegir
    uno que también, con su artículo o sin él: «El expediente Expediente 1» y
    «El expediente El expediente de Juan» no. Con alguno así, ese va solo y los
    demás llevan su «el expediente» cada uno.
    """
    repite = [bool(re.match(r"(?:(?:el|los)\s+)?expedientes?\b", a, re.IGNORECASE)) for a in alias]
    if not any(repite):
        return marcado.armar(
            textos.BOT_BORRAR_ITEM_EXPEDIENTE if len(alias) == 1
            else textos.BOT_BORRAR_ITEM_EXPEDIENTES,
            alias=_y([marcado.negrita(a) for a in alias]))
    partes = []
    for i, (a, r) in enumerate(zip(alias, repite)):
        plantilla = "{alias}" if r else textos.BOT_BORRAR_ITEM_EXPEDIENTE
        if i == 0 and r:
            a = a[0].upper() + a[1:]
        elif i:
            plantilla = plantilla[0].lower() + plantilla[1:]
        partes.append(marcado.armar(plantilla, alias=marcado.negrita(a)))
    return _y(partes)


def _que_borra(activas, nombres=(), con_correo=True):
    """Qué se va a borrar, LISTADO y no contado.

    El número de expedientes se verifica de un vistazo pero no alcanza: es la
    única acción irreversible del sistema, y la persona tiene que ver cuáles pierde.

    Con la lista delante, alguien que en realidad quería dar de baja uno solo
    se da cuenta ahí. Eso es lo que `BOT_BORRAR_ALTERNATIVA` intenta prevenir
    con una frase, y la lista lo hace mostrando.

    Sin la fecha del último movimiento: no ayuda a decidir.
    Y nunca la IUE.

    La lista se arma, no es texto fijo: los expedientes salen de las
    suscripciones activas y el nombre de edictos solo si hay seguimiento. Sin
    expedientes la lista no queda vacía: el correo, el contacto y los enlaces
    se borran igual.
    """
    filas = []
    if activas:
        # Una sola viñeta para los expedientes, en plural cuando son varios.
        # Se arma según cuántos haya, como las demás
        # líneas: nada de «El/Los». El tope es 3, así que la lista es corta.
        filas.append(_expedientes_que_borra([s["alias"] for s in activas]))
    # Un renglón por nombre: BORRAR TODO se lleva los dos, y mostrar
    # solo uno —o ninguno, que es lo que daría `seguimiento_edictos`
    # devolviendo None cuando hay varios— sería no decir qué se pierde en la
    # única acción irreversible del sistema. Es la pantalla que la
    # persona abrió a propósito, así que el nombre puede salir (R1).
    for nombre in nombres:
        filas.append(marcado.armar(
            textos.BOT_BORRAR_ITEM_EDICTOS,
            nombre=marcado.negrita(_edictos_nombre(nombre))))
    # El correo y el contacto van siempre: no dependen de que siga ningún
    # expediente, y son lo que la persona dio. A quien solo tiene Telegram no se
    # le habla de un correo que nunca dio.
    filas.append(textos.BOT_BORRAR_ITEM_CONTACTO if con_correo else textos.BOT_BORRAR_ITEM_CONTACTO_TELEGRAM)
    # Las filas se unen con `marcado.unir` y la viñeta se pega con `marcado.armar`:
    # con "\n".join o con `+` el `Marcado` vuelve a texto común, el canal lo escapa
    # y la persona lee `<b>alias</b>`. Los enlaces van debajo y sin viñeta: son la
    # consecuencia, no una cosa que se borre; el renglón en blanco los separa.
    con_vineta = [marcado.armar("{v}{f}", v=textos.VINETA, f=f) for f in filas]
    final = [textos.BOT_BORRAR_ITEM_ENLACES] if con_correo else []
    return marcado.unir("\n", [textos.BOT_BORRAR_TITULO, "", *con_vineta, *([""] + final if final else [])])


def _nombres_completos(conn, repo, usuario_id):
    """Los nombres que vigila la cuenta, CON el nombre, para las pantallas que
    la persona abrió a propósito y tienen que decir qué se pierde.

    Dos pasos y no una sola consulta: `nombres_vigilados` no devuelve el nombre
    a propósito (R8), para que ninguna lista pueda mostrarlo por descuido, y el
    que sí lo trae filtra por cuenta. Con el tope de dos son tres consultas
    chicas, y ningún camino nuevo trae el nombre sin pasar por el filtro.
    """
    return [n for n in (repo.nombre_vigilado(conn, usuario_id, v["id"])
                        for v in repo.nombres_vigilados(conn, usuario_id)) if n]


def _confirmar_borrado(conn, repo, usuario_id, enlace_privacidad=None):
    """La confirmación de BORRAR TODO, una sola vez para los dos caminos que la
    muestran: el primer pedido y la pregunta repetida. Armada con
    `marcado.armar`, que es lo que deja pasar la negrita de la lista."""
    import audiencias_db
    activas = repo.suscripciones(conn, usuario_id)
    nombres = (_nombres_completos(conn, repo, usuario_id)
               if politicas.EDICTOS_ACTIVO else [])
    # Las dos salidas, cada una solo si aplica: mandar a /baja a quien no sigue
    # nada, o a /edictos a quien no lo tiene prendido, es mandarlo a una pared.
    salidas = [x for x, hay in
               ((textos.BOT_BORRAR_ALTERNATIVA, activas),
                (textos.BOT_BORRAR_ALTERNATIVA_EDICTOS, nombres)) if hay]
    return marcado.armar(
        textos.BOT_BORRAR_CONFIRMAR,
        cuantos=_que_borra(activas, nombres, repo.tiene_correo(conn, usuario_id)),
        # Las audiencias que vienen, para que se las anote antes de borrar; sin ninguna, sin el bloque.
        audiencias=textos.borrar_audiencias(audiencias_db.del_usuario(conn, usuario_id, _hoy())),
        # Las salidas y, al final, los derechos en una línea con el enlace a /privacidad, que va siempre.
        cierre=marcado.unir("\n\n", [*([" ".join(salidas)] if salidas else []),
                                       textos.borrar_tus_derechos(enlace_privacidad)]))


def objetivo(conn, repo, usuario_id, explicito=None):
    """Sobre qué suscripción actúa un comando sin número.

    Con `explicito` (un botón) es esa. Sin él, la última avisada; y si nunca
    avisamos nada pero sigue un solo expediente, ese, porque no hay ambigüedad
    posible.
    """
    if explicito is not None:
        return {"id": explicito, "alias": None}
    sus = repo.ultima_avisada(conn, usuario_id)
    if sus is not None:
        return sus
    activas = repo.suscripciones(conn, usuario_id)
    return activas[0] if len(activas) == 1 else None


def objetivo_pedido(conn, repo, usuario_id, cmd):
    """La suscripción sobre la que actúa un comando que acepta número o nombre.

    Las dos formas son exactas: el número es la posición de EXPEDIENTES y el
    nombre es la cadena que la persona eligió y que ve en esa misma lista. No
    hay coincidencia parcial ni parecido: o es el nombre o no lo es.

    Devuelve (suscripcion, error). Una de las dos es None.
    """
    activas = repo.suscripciones(conn, usuario_id)
    if not activas:
        return None, textos.BOT_LISTA_VACIA

    if cmd.posicion is not None:
        if not 1 <= cmd.posicion <= len(activas):
            return None, textos.BOT_FUERA_DE_RANGO.format(total=len(activas))
        return activas[cmd.posicion - 1], None

    if cmd.argumento:
        sus = repo.por_alias(conn, usuario_id, cmd.argumento)
        if sus is None or not sus.get("activa", True):
            return None, textos.BOT_NOMBRE_DESCONOCIDO.format(
                nombre=cmd.argumento)
        return next((a for a in activas if a["id"] == sus["id"]), None), None

    # Sin número ni nombre. Con UNA sola suscripción no hay nada que elegir.
    if len(activas) == 1:
        return activas[0], None

    # Con más de una no se infiere: se pregunta con botones, uno por
    # suscripción. Acá el "último avisado" sería adivinar sobre una lectura
    # que la persona pidió a propósito, y contestarle con el expediente
    # equivocado no se nota: los dos son listas plausibles de movimientos.
    # El botón manda `<COMANDO>:<id>`, o sea el mismo camino que escribirlo
    # con el número. Elegir es elegir, venga del teclado o del botón.
    repo.guardar_estado(conn, usuario_id, eligiendo=cmd.nombre, eligiendo_arg=None)
    return None, (textos.BOT_CUAL_EXPEDIENTE_CONSULTA if cmd.nombre == comandos.CONSULTA
                  else textos.BOT_CUAL_EXPEDIENTE)


def pj_cortado(gancho):
    """¿El adaptador tiene el corte automático abierto?

    El núcleo no sabe del corte: pregunta al gancho, si lo trae. Se pregunta
    ANTES de gastar los topes por hora, que cuentan consultas al PJ y no
    mensajes que ni llegaron a salir.
    """
    cortado = getattr(gancho, "cortado", None)
    return bool(cortado and cortado())


def refrescar(conn, repo, expediente_id, refrescar_pj=None):
    """Consulta el PJ antes de contestar una lectura que la persona pidió.

    Por qué existe: la última consulta del worker puede ser de horas atrás, y el PJ puede haber
    publicado en el medio (por ejemplo, un decreto que prorroga una audiencia). **Leer de nuestra base
    es leer una foto vieja, y en una lectura que la persona pidió a propósito
    eso es lo único que no puede pasar.**

    Es lo mismo que ya hace la página con el texto del decreto: cuando alguien
    abre, se va a buscar. Una consulta por lectura pedida por un humano no es
    polling.

    Las dos guardas:

    1. **Piso de tiempo.** Si el expediente se consultó hace menos de
       `politicas.MINUTOS_ENTRE_LECTURAS`, no se vuelve a consultar. Un botón
       que se puede tocar veinte veces sí es polling.
    2. **El fallo no se propaga.** Si el PJ no contesta, se sigue con lo
       guardado; la lectura NUNCA devuelve un error. Y no sube `fallos`, que
       es exponencial: tres lecturas con el PJ caído dejarían el expediente
       ocho horas sin chequearse por haberlo mirado.

    Devuelve lo que trajo la consulta, o None si no se consultó: los abogados
    vienen en la misma respuesta y no se guardan en ningún lado, así que o los
    devuelve esta función o habría que consultar de nuevo para mostrarlos. No decide qué mostrar: eso
    lo siguen haciendo las funciones de abajo leyendo la base, que para
    entonces está al día.
    """
    if refrescar_pj is None or pj_cortado(refrescar_pj):
        return None
    desde = (datetime.now(politicas.TZ)
             - timedelta(minutes=politicas.MINUTOS_ENTRE_LECTURAS))
    exp = repo.expediente_para_refrescar(conn, expediente_id, desde)
    if exp is None:
        return None
    # Con el tope global alcanzado no se consulta, y la lectura contesta con
    # lo guardado y la fecha de cuándo lo vimos, igual que si el PJ no
    # contestara.
    if topes.permitir_consulta(conn) is not None:
        return None
    try:
        return refrescar_pj(conn, exp) or {}
    except Exception as e:
        # A propósito se traga todo: la lectura tiene que contestar igual.
        # Lo que el PJ no dio hoy lo va a dar el worker, que sí registra el
        # fallo y lo reporta en el resumen.
        errores.loguear(log, "lectura: no se pudo refrescar el expediente %s",
                        e, expediente_id)
        return None


def lineas_abogados(traido):
    """La línea de los abogados, o vacío si la consulta no los trajo.

    Van los nombres que figuran, sin decir de qué lado. El
    web service trae dos campos y el mapeo de cuál es de cada parte no está
    confirmado por una fuente (ver `textos.BOT_ABOGADO`): decirlo al revés
    mostraría al abogado de la contraparte como propio. Lo que sí sirve, y no
    depende del lado, es que figura alguien: el demandado sin patrocinio al que
    le figura un abogado que no sabe que tiene.

    Solo aparecen cuando se consultó, y eso es a propósito: no se guardan (son
    nombres de terceros que no son usuarios del sistema), así que en una
    lectura que no volvió a consultar no hay nada que mostrar. La ausencia de
    la línea no afirma que no haya abogado, igual que el teléfono del juzgado
    que no tenemos.

    En los avisos no van (R1): el nivel gobierna el empuje, no la lectura, y un
    aviso aparece en la pantalla bloqueada de alguien que puede estar
    conviviendo con la contraparte.
    """
    actor, demandado = (traido or {}).get("abogados") or ((), ())
    nombres = list(dict.fromkeys((*actor, *demandado)))
    if not nombres:
        return []
    uno_o_varios = textos.BOT_ABOGADO if len(nombres) == 1 else textos.BOT_ABOGADOS
    return [marcado.armar(uno_o_varios, nombres=", ".join(nombres))]


def listar_decretos(conn, repo, sus, enlace=None, refrescar_pj=None):
    """Las resoluciones del expediente, con un link para leer el texto.

    Un solo link, no uno por decreto. Cada token es una credencial: un mensaje
    con dieciocho tokens son dieciocho credenciales sueltas en un chat. La
    página los lista y trae el texto del que la persona toque, así que además
    abrir la lista no dispara dieciocho consultas al PJ de golpe.

    Los números salen de nuestra base; el texto nunca se guarda (R2). Pero
    antes se va a buscar al PJ lo que haya aparecido desde la última consulta
    (`refrescar`), porque una resolución nueva es justo lo que la persona
    viene a ver.
    """
    traido = refrescar(conn, repo, sus["expediente_id"], refrescar_pj)
    # Una de más, para saber si recortamos: pedir justo el tope no
    # distingue «son 50» de «hay 51».
    tope = politicas.DECRETOS_EN_EL_BOT
    filas = repo.decretos(conn, sus["expediente_id"], limite=tope + 1)
    if not filas:
        return textos.BOT_DECRETOS_VACIO.format(alias=sus["alias"])
    hay_mas = len(filas) > tope
    filas = filas[:tope]

    # Una resolución por renglón, en letra común: el bloque monoespaciado con números alineados se leía mal con lector
    # de pantalla. Fecha y número ya van juntos en cada renglón, así que no hace falta alinear nada.
    lista = marcado.unir("\n", [
        marcado.armar(textos.BOT_DECRETOS_ITEM, fecha=marcado.negrita(fechas.corta(f["fecha"])),
                      numero=dias.numero_para_leer(f["decreto"]))
        for f in filas])
    abogados = lineas_abogados(traido)
    partes = [marcado.armar(textos.BOT_DECRETOS_TITULO,
                            alias=marcado.subrayado(marcado.negrita(sus["alias"]))),
              *(["", *abogados] if abogados else []),
              "", lista]
    if hay_mas:
        # Lo que recortamos se dice, y «para ver todos» solo si hay a
        # dónde mandar: sin enlace queda la primera oración, que es cierta sola.
        aviso = marcado.armar(textos.BOT_DECRETOS_TOPE, tope=tope)
        if enlace:
            aviso = marcado.unir(" ", [aviso,
                                       marcado.enlace(textos.BOT_DECRETOS_VER_TODAS, enlace)])
        partes += ["", aviso]
    elif enlace:
        partes += ["", textos.BOT_DECRETOS_CTA if len(filas) == 1
                   else textos.BOT_DECRETOS_CTA_VARIOS,
                   marcado.enlace(textos.BOT_DECRETOS_VER, enlace)]
    return marcado.unir("\n", partes)


def linea_donde_esta(movs, visto_at):
    """Dónde está el expediente hoy, con la marca de cuándo consultamos en el
    mismo renglón, o None si el último día no dice un lugar.

    La forma del alta: «Está en X desde el 05/10/26. Consultado hoy 07:33.», dos oraciones con
    su punto final.
    La frase de la ubicación es la MISMA constante que `/ultimos`
    (`BOT_ULTIMOS_ESTA_EN`) y la marca sale de `visto(ficha=True)`, la misma
    que usa la ficha de la página: un hecho, un texto.

    Solo la confirmación del alta la usa; `/ultimos` arma su propio bloque.

    None cuando el último día no tiene ubicación ni oficinas —un decreto solo—:
    ahí no hay un lugar que afirmar, y cada llamador decide qué hacer. `/ultimos`
    pone la marca suelta; el alta no pone nada, porque un texto que tranquiliza
    afirma una ausencia.
    """
    ubicacion = dias.donde_esta(movs)
    # Varias oficinas el último día: el recorrido en orden.
    paso = None if ubicacion else dias.paso_por(movs)
    if not (ubicacion or paso):
        return None
    nombres, fecha = ([ubicacion[0]], ubicacion[1]) if ubicacion else paso
    # Sin los días hábiles: con la fecha en la misma línea
    # compiten, y el número está en la página. La marca dice cuándo
    # consultamos, que es lo que sostiene que esto es lo último que
    # registramos.
    # Sin consulta registrada no hay marca. La sellan el bot y la web al dar de
    # alta, porque el alta guarda lo que consultó; queda sin marca solo el
    # expediente que entró sin consulta, hasta la primera corrida del worker.
    oficina_b, dia = dias.enumerar(nombres, marcado.negrita), fechas.corta(fecha)
    plantilla = textos.BOT_ULTIMOS_ESTA_EN if ubicacion else textos.BOT_PASO_POR
    linea = marcado.armar(plantilla, oficina=oficina_b,
                          recorrido=dias.frase_paso(nombres, marcado.negrita),
                          fecha=dia, habiles="")
    # En el mismo renglón que la línea que afirma: sola se leería como un
    # movimiento más. Con su punto, porque son dos oraciones.
    consultado = textos.visto(visto_at, ficha=True)
    if not consultado:
        return linea
    return marcado.unir(" ", [linea, marcado.cursiva(consultado + ".")])


def bloque_donde_esta(conn, repo, expediente_id):
    """Dónde está el expediente, con la última revisión, para el alta.

    Los movimientos se leen de la BASE, igual que /ultimos, y no de la
    respuesta cruda del Poder Judicial: el alta acaba de guardarlos, y así la
    línea sale de la misma fuente y con la misma forma que en /ultimos.

    Vacío si no hay un lugar que decir. Se junta con `marcado.unir` y no con
    `+`: la línea es un `Marcado`, y juntarla con texto común la aplana.
    """
    movs = repo.dias_con_actividad(conn, expediente_id, politicas.DIAS_ULTIMOS)
    linea = linea_donde_esta(movs, repo.visto_at(conn, expediente_id))
    return "" if linea is None else linea


def nombre_del_juzgado(conn, sede):
    """El nombre completo del juzgado para /ultimos: el de la tabla de
    sedes si la tiene, y si no el que manda el Poder Judicial, escrito entero.

    La tabla guarda el nombre del listado de autoridades, que es el que mejor
    se expande («Jdo.Paz Dptal. Cap. 3 T» → «Juzgado de Paz Departamental de la
    Capital de 3º Turno»); el del web service a veces no se deja expandir.
    """
    fila = None
    try:
        fila = sedes.datos_de(conn, sede)
    except Exception as e:  # La ficha es un agregado: sin tabla, el nombre de siempre
        errores.loguear(log, "no se pudo leer la tabla de sedes", e)
    return juzgados.nombre_completo(fila, sede)


def bloque_ultimos_donde_esta(movs, visto_at, linea_caido="", desaparecido=(False, None)):
    """«Consultado hoy a las HH:MM.» y, pegado abajo, «Está en X desde el
    DD/MM/AAAA.». La hora de la consulta acompaña a la línea que
    afirma dónde está.

    «está en» sale del orden del día: la dirección
    está confirmada, así que es la última oficina del último día,
    tenga una o varias. Si el día termina en un decreto, va el recorrido.
    """
    lineas = []
    if desaparecido[0]:
        # Dejó de aparecer: «Consultado hoy» y «está en» afirmarían una consulta que no lo trajo. Va lo que pasó y lo último registrado.
        return marcado.unir("\n", [marcado.negrita(textos.desaparecido_desde(desaparecido[1])), textos.DESAPARECIDO_QUE_HACER,
                                    textos.DESAPARECIDO_LO_ULTIMO])
    if visto_at is not None:
        lineas.append(marcado.cursiva(textos.visto(visto_at, ultimos=True)))
    # Con el Poder Judicial caído, la línea que lo dice va pegada a la marca de la consulta.
    if linea_caido:
        lineas.append(marcado.cursiva(linea_caido))
    ubicacion = dias.donde_esta(movs)
    paso = None if ubicacion else dias.paso_por(movs)
    if ubicacion:
        lineas.append(marcado.armar(textos.BOT_ULTIMOS_ESTA_EN,
                                    oficina=marcado.negrita(ubicacion[0]),
                                    fecha=fechas.corta(ubicacion[1])))
    elif paso:
        lineas.append(marcado.armar(textos.BOT_PASO_POR,
                                    recorrido=dias.frase_paso(paso[0], marcado.negrita),
                                    fecha=fechas.corta(paso[1]), habiles=""))
    return marcado.unir("\n", lineas) if lineas else None


def _enlace_de_resolucion(sus, enlace_vista):
    """Cómo abrir las resoluciones de un día desde `/ultimos`.

    **La misma credencial en cada renglón, no una por renglón**: `token_de_vista`
    reusa el token de la suscripción, así que diez renglones con «ver» son diez
    direcciones con el mismo token y no diez credenciales vivas. Esa es la
    diferencia con lo que `DECRETOS` evita llevando UN solo enlace, y
    acá no se puede decir lo contrario —que una resolución necesita un token por día—,
    porque no es cierto.

    Una resolución lleva a SU página; un día con varias, a la lista, porque no hay
    forma de elegir una por la persona. El número viene de nuestra base y la
    página lo valida contra el expediente del token antes de pedirle nada al
    Poder Judicial.
    """
    if not enlace_vista:
        return None

    def armar(numeros):
        if len(numeros) == 1:
            return enlace_vista(sus["id"], "decreto/" + quote(numeros[0], safe="/"))
        return enlace_vista(sus["id"], "decretos")
    return armar


def _enlace_del_dia(sus, enlace_edicto, enlace_decreto=None):
    """Qué día de la lista de `/ultimos` tiene página que abrir, y cuál.

    EL EDICTO, cuyo enlace **ya existe** —lo creó el sender al despachar el
    aviso—, y LA RESOLUCIÓN, que lleva a su página con el token de
    vista de siempre (`_enlace_de_resolucion`). El orden es el de `hecho_de`: si el
    día tiene un edicto, ese es el hecho que se enlaza.
    """
    def armar(dia):
        if dia.edicto is not None:
            if dia.edicto.get("token") and enlace_edicto:
                return enlace_edicto(dia.edicto["token"], dia.edicto.get("ancla"))
            return None
        if dia.decretos and enlace_decreto:
            return enlace_decreto([n for n in dia.decretos if n])
        return None
    return armar


def listar_ultimos_dias(conn, repo, sus, enlace=None, refrescar_pj=None,
                        enlace_edicto=None, enlace_decreto=None):
    """Los últimos días CON ACTIVIDAD, no los últimos movimientos.

    `tipo` registra por dónde pasó el expediente, así que tres movimientos
    pueden ser un solo día de tránsito interno y se leerían como tres
    novedades. Usa `dias.py`, el mismo módulo que el mail y la
    página: una segunda versión sería una segunda idea de qué es una novedad.

    Va en nivel MAS a propósito. El nivel gobierna lo que EMPUJAMOS, no lo que
    la persona puede pedir: alguien en MENOS que escribe ULTIMOS está pidiendo
    ver, y devolverle menos de lo que hay sería filtrarle su propio
    expediente.
    """
    traido = refrescar(conn, repo, sus["expediente_id"], refrescar_pj)
    movs = repo.dias_con_actividad(conn, sus["expediente_id"],
                                   politicas.DIAS_ULTIMOS)
    jornadas = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    if not jornadas:
        return textos.BOT_ULTIMOS_VACIO.format(alias=sus["alias"])
    # `con_recorrido`: la persona pidió VER. En la página el recorrido está
    # plegado y se abre; en un chat no hay dónde plegar, así que sin esto "el
    # expediente estuvo en trámite" resume un día y no deja ver qué pasó.
    titulo = marcado.subrayado(marcado.negrita(sus["alias"]))
    partes = [marcado.armar(textos.BOT_ULTIMOS_CABECERA, alias=titulo,
                            sede=nombre_del_juzgado(conn, sus["sede"]))
              if sus.get("sede") else
              marcado.armar(textos.BOT_ULTIMOS_CABECERA_SIN_SEDE, alias=titulo)]
    # Sin subtítulo de rango: enmarcaría el mensaje con las fechas de los
    # MOVIMIENTOS, y la lista cronológica también trae edictos.
    # Junto a la sede: son los datos de quién es quién en el expediente, no una
    # novedad del día.
    partes += lineas_abogados(traido)
    visto_at = repo.visto_at(conn, sus["expediente_id"])
    bloque = bloque_ultimos_donde_esta(
        movs, visto_at, fuentes_pj.linea(conn, fuentes_pj.EXPEDIENTES, visto_at), repo.desaparecido(conn, sus["expediente_id"]))
    if bloque:
        partes.append(bloque)
    # Una sola lista cronológica: movimientos, resoluciones y edictos
    # mezclados por fecha, que es la misma historia que la página muestra. Es una lista y no tres bloques —el resumen, las oficinas y los
    # edictos— porque la persona tendría que cruzarlos.
    # **el nivel no filtra nada acá**: `/ultimos` va en MAS a propósito, porque
    # el nivel gobierna lo que empujamos y no lo que la persona puede pedir.
    jornadas = dias.con_edictos(
        dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs)),
        repo.edictos_del_expediente(conn, sus["id"]))
    lista = dias.render_ultimos_bot(
        jornadas, enlace_de=_enlace_del_dia(sus, enlace_edicto, enlace_decreto))
    if lista:
        partes.append(lista)
    # El chat muestra los últimos días; la página tiene todo.
    # Guardamos el expediente entero, pero el bot corta en
    # `politicas.DIAS_ULTIMOS` porque un mensaje con doscientos días es
    # ilegible. Sin este link, lo que la persona ve es lo único que cree que
    # hay: el corte se convierte en el límite del producto sin decirlo, que es
    # lo que hace la app oficial del PJ.
    # Un solo enlace, y su texto dice a dónde va.
    if enlace:
        partes += [marcado.enlace(textos.BOT_ULTIMOS_CTA, enlace)]
    return marcado.unir("\n\n", partes)


def pedir_consulta(conn, repo, suscripcion_id):
    """Anota interés en consultar con un abogado.

    Vive en el núcleo como el resto de los comandos y solo la usa el comando CONSULTA.

    Idempotente: repetirlo no crea otra fila y responde lo mismo.
    """
    if repo.pedir_consulta(conn, suscripcion_id):
        metricas.contar(conn, _hoy(), metricas.CONSULTAS_PEDIDAS)
    return textos.BOT_CONSULTA_ANOTADA


def _caratula(caratula):
    """La carátula entera, con el HTML sacado.

    El WS la devuelve con `<br>` crudos. Si viene vacía, devuelve
    vacío: no se inventa un "sin datos" que ocupe el lugar de lo que servía
    para reconocer el expediente, y la línea no sale.
    """
    return " ".join(re.sub(r"<[^>]+>", " ", caratula or "").split())


def datos_del_expediente(consultar_ws, iue):
    """Normaliza la respuesta del WS a lo que este núcleo espera.

    Vive acá y no en cada adaptador: este módulo lee `datos["sede"]` y
    `datos["ultimo_mov_at"]`, que NO son campos del WS y se derivan de la lista
    de movimientos. Si un canal pasara la respuesta cruda, las dos claves
    vendrían vacías y la persona no vería la sede ni la fecha, que son con lo que
    reconoce si el expediente es el suyo.
    """
    datos = consultar_ws(iue) or {}
    movs = datos.get("movimientos") or []
    filas = reglas.filas_de(movs)
    return {
        "estado": datos.get("estado") or "",
        "sede": reglas.sede_actual(movs),
        "ultimo_mov_at": max((f[0] for f in filas), default=None),
        # Cuántos devolvió el WS ANTES de descartar los de fecha ilegible: es
        # lo único que distingue un listado vacío de uno que no pudimos leer.
        "movimientos_ws": len(movs),
        "iue": datos.get("iue_consultada") or iue,
        # La carátula entera: sale solo en la pantalla
        # «¿Es tu expediente?», después de probar el canal, y no se guarda: vive
        # en esta respuesta y en el mensaje que la muestra.
        "caratula": _caratula(datos.get("caratula")),
        # Cuántos pedidos le hizo al PJ esta consulta, para contarlos.
        "pedidos": datos.get("pedidos", 1),
        # Las filas ya traducidas, no la respuesta cruda: el núcleo tampoco ve
        # los abogados ni el origen.
        "movimientos": filas,
    }


# --- Una función por comando -------------------------------------------------
# Una función por comando, para que un comando nuevo no entre en el medio de otro.
# `responder` hace lo que es de todos (parsear, leer el estado, BORRAR TODO y
# cancelar lo pendiente) y despacha por nombre de comando. Cada función recibe
# un `Pedido` y devuelve el texto. Lo que no es ningún comando lo contesta
# `_sin_comando`.

@dataclass
class Pedido:
    """Lo que un comando necesita para contestar. Los adaptadores no lo ven:
    siguen llamando a `responder` con la misma firma."""
    conn: object
    repo: object
    usuario_id: int
    texto: str
    cmd: object
    estado: dict
    pendiente: object
    consultar: object
    suscripcion_id: object = None
    enlace_vista: object = None
    # Cómo armar el enlace de un edicto ya avisado, con el mismo
    # criterio que `enlace_vista`: lo arma el adaptador, porque el núcleo no
    # sabe la URL base. **No crea ningún token**: usa el que el sender ya
    # mandó, mientras esté vigente.
    enlace_edicto: object = None
    enlace_pj: object = None
    refrescar_pj: object = None
    enlace_preguntas: object = None
    # El enlace a la página de privacidad, que arma el adaptador (el núcleo no sabe la URL base).
    enlace_privacidad: object = None
    # Si el texto vino con barra o desde un botón. El «sí» del alta lo necesita para guardar como
    # opt-in el texto del botón y no «SI».
    explicito: bool = False
    # El enlace a la página de términos de uso, que arma el adaptador como el de privacidad.
    enlace_terminos: object = None


def _atender_audiencias(p):
    """AUDIENCIAS: las audiencias que los decretos convocan, con alias, número, fecha, hora y el decreto que las citó. Sin carátula."""
    import audiencias_db
    return textos.audiencias_lista(audiencias_db.del_usuario(p.conn, p.usuario_id, _hoy()))


def _atender_ayuda(p):
    """«¿Qué querés hacer?», la lista de comandos y los botones que arma el adaptador desde `AYUDA_MENU`."""
    p.repo.guardar_estado(p.conn, p.usuario_id, eligiendo=AYUDA_MENU)
    return ayuda()


def ayuda():
    """El texto de la ayuda: qué es expe en una línea, la pregunta de los botones y la lista de comandos (la misma del
    menú de Telegram: quien no encuentra el menú la ve acá, B1131), con la línea del banco de pruebas si este es el banco."""
    return con_entorno(f"{textos.BOT_AYUDA_QUE_ES}\n\n{textos.BOT_AYUDA}\n\n{textos.BOT_COMANDOS}")


def con_entorno(texto):
    """El texto con la línea del banco de pruebas, si este es el banco:
    así un comportamiento de prueba no se confunde con uno real."""
    distinto = politicas.diferencias_prueba()
    if not distinto:
        return texto
    return marcado.unir("\n\n", [texto, marcado.cursiva(
        textos.BOT_ENTORNO_PRUEBA.format(diferencias="; ".join(distinto)))])


def _atender_alta(p):
    """/alta sin número: pide el número y ANOTA que lo está pidiendo.

    Sin esa marca no hay forma de distinguir «123» contestando esta pregunta
    de «123» suelto, y los dos recibirían la pantalla del
    formato.
    """
    if p.cmd.argumento:
        # `/alta hola`: escribió el comando, así que el formato con el ejemplo
        # es la respuesta. Y se sigue esperando el número.
        p.repo.guardar_estado(p.conn, p.usuario_id, eligiendo=PIDIENDO_IUE)
        return textos.BOT_IUE_MAL_FORMADA
    p.repo.guardar_estado(p.conn, p.usuario_id, eligiendo=PIDIENDO_IUE)
    return textos.BOT_ALTA_SIN_NUMERO


def bienvenida(conn, repo, usuario_id, texto):
    """`/start`: a quien ya sigue expedientes, su lista con un saludo; a quien no, el pedido del número."""
    if repo.suscripciones(conn, usuario_id):
        lista = responder(conn, repo, usuario_id, "EXPEDIENTES", None, explicito=True)
        return con_entorno(marcado.unir("\n\n", [textos.BOT_HOLA_DE_NUEVO, lista]))
    return pedir_numero(conn, repo, usuario_id, texto)


def pedir_numero(conn, repo, usuario_id, texto):
    """La bienvenida, anotando que el bot está pidiendo el número.

    El texto lo trae el adaptador porque lleva el enlace a `/faqs`, que es
    del canal; lo que decide el núcleo es el estado, que es lo que después
    distingue un número mal escrito de un número suelto.
    """
    repo.guardar_estado(conn, usuario_id, eligiendo=PIDIENDO_IUE)
    return con_entorno(texto)


def _atender_iue(p):
    """Un número de expediente: arranca el alta con la pregunta de si es el suyo."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    cmd = p.cmd
    consultar = p.consultar
    enlace_pj = p.enlace_pj

    # Cada número es una consulta al PJ, y el tope de 3 frena altas, no
    # consultas: sin un tope propio, una sola cuenta podría recorrer números
    # y ver sede, fecha y carátula de cada uno, aun siguiendo ya tres.
    if pj_cortado(consultar):
        return textos.BOT_PJ_SIN_RESPUESTA
    bloqueo = topes.permitir_consulta(conn, usuario_id)
    if bloqueo == topes.BLOQUEO_USUARIO:
        return textos.BOT_CONSULTAS_TOPE_USUARIO
    if bloqueo == topes.BLOQUEO_GLOBAL:
        return textos.BOT_CONSULTAS_TOPE_GLOBAL
    datos = consultar(cmd.argumento)
    metricas.contar(conn, _hoy(), metricas.PEDIDOS_PJ,
                    (datos or {}).get("pedidos", 1))
    contar_fechas_ilegibles(conn, datos)
    if (datos or {}).get("sin_respuesta"):
        return textos.BOT_PJ_SIN_RESPUESTA
    estado_ws = (datos or {}).get("estado") or ""
    if estado_reserva(estado_ws):
        return textos.BOT_RESERVA
    if not estado_ok(estado_ws):
        link = enlace_pj(cmd.argumento) if enlace_pj else None
        return (_pj_con_texto(textos.BOT_NO_ENCONTRADO, link) if link
                else textos.BOT_NO_ENCONTRADO_SIN_LINK)

    # La carátula y la pregunta de reconocimiento, «¿Es el que estás
    # buscando?»: el «sí» a esa pregunta es el que da de alta (`_atender_si`).
    info = (f"{textos.BOT_ENCONTRADO_TITULO}\n\n"
            + info_encontrado(datos, fechas.corta(datos.get("ultimo_mov_at")),
                              direccion_de_sede(conn, datos.get("sede")), parrafos=True))

    # Si ya lo sigue, se dice acá y no después de las dos preguntas del
    # reconocimiento. Como con el tope, la consulta se contesta igual y lo que no se
    # ofrece es seguirlo: `/alta <número>` y el número solo son el mismo comando, y
    # quien escribe un número que ya sigue está preguntando qué pasó con él. Va
    # antes del tope porque es más específico: con tres seguidos, a quien escribe
    # uno de esos le sirve más saber cuál es.
    # Se compara la IUE canónica, que es lo que el parser devuelve y lo que la
    # tabla guarda. Una variante que canonice distinto no coincide y sigue el
    # camino de siempre: se pierde el atajo, no se rompe nada.
    suscripciones = repo.suscripciones(conn, usuario_id)
    ya = next((s for s in suscripciones if s["iue"] == cmd.argumento), None)
    if ya is not None:
        return f"{info}\n\n{textos.BOT_YA_LO_SEGUIS.format(alias=ya['alias'])}"

    # La consulta puntual no consume cupo, así que se responde igual; lo
    # que no se ofrece es seguirlo.
    if len(suscripciones) >= politicas.TOPE_EXPEDIENTES:
        # Con la elección de BAJA abierta: el adaptador pone un botón por expediente, y cada uno pide la
        # confirmación de siempre.
        repo.guardar_estado(conn, usuario_id, eligiendo=comandos.BAJA)
        return f"{info}\n\n{textos.BOT_TOPE.format(tope=politicas.TOPE_EXPEDIENTES)}"

    # `eligiendo` marca en qué paso estamos. Sin esto, el SI del
    # reconocimiento y el SI del alta son el mismo comando y darían de
    # alta un expediente que la persona todavía no confirmó reconocer.
    repo.guardar_estado(conn, usuario_id, iue_pendiente=cmd.argumento,
                        eligiendo=RECONOCE)
    # `marcado.unir` Y NO f-STRING: `_reconoces` devuelve `Marcado` cuando hay
    # enlace al Poder Judicial.
    return marcado.unir("\n\n", [info, _reconoces(cmd.argumento, enlace_pj)])


def _atender_si(p):
    """SI: confirma lo que está pendiente: el alta, la baja, borrar todo o una pregunta de edictos."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    texto = p.texto
    estado = p.estado
    pendiente = p.pendiente
    consultar = p.consultar
    if eleccion_vigente(estado) == EDICTOS_CONFIRMAR:
        return _edictos_confirmado(p)
    if eleccion_vigente(estado) == VER_AHORA:
        return _ver_ahora(p)
    if eleccion_vigente(estado) == EDICTOS_APAGAR:
        return _edictos_apagado(p)
    if eleccion_vigente(estado) == EDICTOS_SOBRE_BUSQUEDA:
        return _edictos_sobre_busqueda(p)
    # El botón «Sí, borrar todo»: su texto es la confirmación, y la marca de la
    # pregunta impide que un botón de otra sesión de borrado borre algo (el
    # adaptador lo rechaza antes de llegar acá).
    if pendiente == "borrar":
        repo.borrar_todo(conn, usuario_id)
        return textos.BOT_BORRADO
    # --- Confirmación del alta ---------------------------------------------
    # Una sola confirmación: el «sí» a «¿Es el que estás buscando?» da de alta. Un estado con solo
    # `iue_pendiente` se atiende igual (compatibilidad con chats anteriores).
    if not _en_el_alta(estado):
        if pendiente == "baja":
            return _dar_de_baja(conn, repo, usuario_id, estado["confirmacion_id"])
        if pendiente == "menos":
            return _bajar_a_menos(conn, repo, usuario_id, estado["confirmacion_id"])
        repetir = None if pendiente else alta_vencida(estado)
        if repetir:
            return textos.BOT_PREGUNTA_VENCIDA.format(comando=repetir)
        return textos.BOT_NADA_QUE_CONFIRMAR
    iue = estado["iue_pendiente"]
    if not iue:
        return textos.BOT_NADA_QUE_CONFIRMAR
    # El opt-in es la pregunta más lo que la persona tuvo delante: el texto del botón si lo
    # tocó, lo que escribió si lo escribió. «SI» a secas no dice a qué dijo que sí.
    respuesta = textos.BOTON_RECONOZCO if p.explicito else texto.strip()
    optin = f"{textos.BOT_RECONOCES}\n> {respuesta}"
    # Se vuelve a consultar, y no es un gasto de más: entre la pregunta y
    # el SI pueden pasar minutos, y esto es lo que queda guardado. Además
    # es la respuesta que la persona está confirmando, así que guardar la
    # de hace un rato sería guardar otra cosa.
    #
    # Pasa por el tope global y no por el de la cuenta: confirmar el número
    # que ya se buscó no es recorrer números. Con el global alcanzado la
    # pregunta queda armada, y un SI en un rato la contesta.
    # Sin respuesta del PJ la pregunta queda armada, igual que con el
    # tope: un SI en unos minutos la contesta.
    if pj_cortado(consultar):
        return textos.BOT_PJ_SIN_RESPUESTA
    if topes.permitir_consulta(conn) is not None:
        return textos.BOT_CONSULTAS_TOPE_GLOBAL
    datos = consultar(iue) or {}
    metricas.contar(conn, _hoy(), metricas.PEDIDOS_PJ, datos.get("pedidos", 1))
    if datos.get("sin_respuesta"):
        return textos.BOT_PJ_SIN_RESPUESTA
    try:
        nueva = repo.alta(conn, usuario_id, iue,
                          datos.get("iue") or iue, datos.get("sede"),
                          optin, datos.get("ultimo_mov_at"),
                          datos.get("movimientos") or [])
    except psycopg.errors.CheckViolation:
        # El tope de 3 lo impone el trigger, no este código.
        repo.guardar_estado(conn, usuario_id, eligiendo=comandos.BAJA)
        return textos.BOT_TOPE.format(tope=politicas.TOPE_EXPEDIENTES)
    repo.guardar_estado(conn, usuario_id)
    if nueva is None:
        # Ya la está siguiendo. El alias sale de la lista de activas, y
        # está garantizado que aparece: si `alta` no devolvió fila es
        # porque hay una activa para este expediente. Por eso no hay un
        # valor de repuesto, que se imprimiría como si fuera el alias.
        ya = next(s for s in repo.suscripciones(conn, usuario_id)
                  if s["iue"] == iue)
        return textos.BOT_YA_LO_SEGUIS.format(alias=ya["alias"])
    log.info("alta de suscripción %s", nueva["id"])
    if nueva.get("revivida"):
        # Vuelve con el nombre que ya tenía. Callarlo deja a la persona
        # creyendo que arranca de cero, y renombrando algo que ya tenía
        # nombre.
        return textos.BOT_ALTA_REVIVIDA.format(alias=nueva["alias"])
    # El cupo se cuenta DESPUÉS del alta: la persona quiere saber cuántos
    # sigue ahora, no cuántos seguía antes de este.
    subs = repo.suscripciones(conn, usuario_id)
    expediente_id = next(s["expediente_id"] for s in subs if s["id"] == nueva["id"])
    # El cupo, solo cuando queda un lugar.
    cupo = (textos.BOT_ALTA_QUEDA_UNO.format(tope=politicas.TOPE_EXPEDIENTES)
            if politicas.TOPE_EXPEDIENTES - len(subs) == 1 else "")
    promesa = (textos.BOT_ALTA_HECHA + " " + textos.BOT_ALTA_EDICTOS if politicas.EDICTOS_ACTIVO
               else textos.BOT_ALTA_HECHA)
    instalar = _instalar_del_alta(p.enlace_preguntas) if len(subs) == 1 else ""
    hecha = marcado.unir("\n\n", [p for p in (promesa,
                                               bloque_donde_esta(conn, repo, expediente_id), cupo, instalar) if p])
    # El alta termina preguntando el nombre, con el estado ALIAS abierto sobre la suscripción nueva:
    # lo que escriba es el nombre (`responder` lo convierte en `ALIAS …`), un comando lo descarta y queda el
    # automático, y la pregunta vence a los diez minutos.
    # `confirmacion_id` marca que es la pregunta del ALTA: con el nombre puesto, se ofrece ver el expediente.
    repo.guardar_estado(conn, usuario_id, eligiendo=comandos.ALIAS,
                        eligiendo_id=nueva["id"], confirmacion_id=nueva["id"])
    return marcado.unir("\n\n", [hecha, textos.BOT_ALTA_ALIAS_PREGUNTA.format(alias=nueva["alias"])])


def _instalar_del_alta(enlace_preguntas):
    """La línea de instalar del final del alta, la misma de «Listo, ya está» por correo: los dos enlaces van a la
    pregunta frecuente de cómo instalarlo. Sale solo con el primer expediente que se sigue, no con cada uno después.
    Sin la dirección de las preguntas no hay enlace que dar, y no sale. La coma separa sin que el lector de pantalla
    lea un símbolo, que es lo que hace la barra decorativa de la web."""
    if not enlace_preguntas:
        return ""
    base = f"{enlace_preguntas}?abrir={textos.ANCLA_FAQ_INSTALAR}#"
    return marcado.unir(" ", [textos.ALTA_INSTALAR_LINEA, marcado.unir(", ", [
        marcado.enlace(textos.ALTA_INSTALAR_ANDROID, base + textos.ANCLA_FAQ_ANDROID),
        marcado.enlace(textos.ALTA_INSTALAR_IPHONE, base + textos.ANCLA_FAQ_IPHONE)])])


def _alias_del_alta(estado, suscripcion_id):
    """Si la pregunta del nombre que estaba abierta es la del final del alta, para esa suscripción."""
    return (eleccion_vigente(estado) == comandos.ALIAS
            and not estado.get("confirmacion")
            and estado.get("eligiendo_id") is not None
            and estado.get("eligiendo_id") == estado.get("confirmacion_id") == suscripcion_id)


def _y_ver_ahora(conn, repo, usuario_id, recibo, suscripcion_id):
    """El recibo del nombre del alta y, detrás, «¿Querés ver cómo está ahora?», con la pregunta abierta."""
    repo.guardar_estado(conn, usuario_id, eligiendo=VER_AHORA, eligiendo_id=suscripcion_id)
    return f"{recibo}\n\n{textos.BOT_VER_AHORA_PREGUNTA}"


def _ver_ahora(p):
    """El «sí» a «¿Querés ver cómo está ahora?»: el enlace a la página del expediente, el mismo /v/<token> de los
    avisos, con qué se ve ahí. La segunda oración, solo con el resumen en lenguaje llano prendido."""
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    sus_id = p.estado.get("eligiendo_id")
    repo.guardar_estado(conn, usuario_id)
    # La suscripción tiene que seguir activa y ser de esta persona: entre la pregunta y el botón pudo darla de baja.
    if not any(s["id"] == sus_id for s in repo.suscripciones(conn, usuario_id)):
        return textos.BOT_NADA_QUE_CONFIRMAR
    if not p.enlace_vista:
        return textos.BOT_VER_DESPUES
    linea = textos.BOT_VER_AHORA_ENLACE
    if politicas.LLANO_IA_ACTIVO:
        linea += " " + textos.BOT_VER_AHORA_IA
    return f"{p.enlace_vista(sus_id, '')}\n\n{linea}"


def _en_el_alta(estado):
    """La única pregunta del alta está abierta: el reconocimiento vigente, o un estado con
    solo `iue_pendiente` (compatibilidad con chats anteriores)."""
    return (eleccion_vigente(estado) == RECONOCE
            or (not estado.get("eligiendo") and bool(estado.get("iue_pendiente"))
                and pregunta_vigente(estado)))


def _atender_no(p):
    """NO: no reconoce el expediente del alta, o cancela lo pendiente."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    estado = p.estado
    pendiente = p.pendiente
    enlace_pj = p.enlace_pj
    if eleccion_vigente(estado) == comandos.ALIAS and estado.get("eligiendo_id") is not None:
        # «Dejarlo como "expediente 1"». Cierra la pregunta del alias y
        # dice cómo queda, que es lo único que la persona quiere saber.
        alias = repo.alias_de(conn, estado["eligiendo_id"])
        repo.guardar_estado(conn, usuario_id)
        if not alias:
            return textos.BOT_NADA_QUE_CONFIRMAR
        recibo = _con_que_sigue(textos.BOT_ALIAS_DEJADO, alias)
        if _alias_del_alta(estado, estado["eligiendo_id"]):
            return _y_ver_ahora(conn, repo, usuario_id, recibo, estado["eligiendo_id"])
        return recibo
    if eleccion_vigente(estado) == VER_AHORA:
        # «No» a ver el expediente: queda todo como está, y se dice cómo verlo después.
        repo.guardar_estado(conn, usuario_id)
        return textos.BOT_VER_DESPUES
    # El «Cancelar» de la pregunta del número: el estado ya lo limpió el despacho, que suelta toda pregunta que no
    # se contesta sí o no.
    if eleccion_vigente(estado) == PIDIENDO_IUE:
        return textos.BOT_ALTA_CANCELADA
    if eleccion_vigente(estado) in (EDICTOS_CONFIRMAR, EDICTOS_APAGAR,
                                    EDICTOS_SOBRE_BUSQUEDA, EDICTOS_APELLIDOS,
                                    EDICTOS_NOMBRES, EDICTOS_ALIAS):
        modo = edictos_modo(estado)
        paso = eleccion_vigente(estado)
        # La fila se lee antes de limpiar el estado, que es donde viaja su id.
        seg = _seguimiento_en_curso(conn, repo, usuario_id, estado)
        repo.guardar_estado(conn, usuario_id)
        if paso == EDICTOS_APAGAR:
            return (textos.BUSCAR_EDICTOS_BORRAR_CANCELADO
                    if seg and seg["solo_busqueda"]
                    else textos.EDICTOS_APAGAR_CANCELADO)
        if paso == EDICTOS_SOBRE_BUSQUEDA:
            return textos.EDICTOS_SOBRE_BUSQUEDA_NO
        if modo == "cambiar":
            if _edictos_datos(estado).get("seguir"):
                return textos.EDICTOS_CAMBIO_CANCELADO_SIN_SEGUIMIENTO
            return textos.EDICTOS_CAMBIO_CANCELADO
        if modo == "buscar":
            return textos.BUSCAR_EDICTOS_NO_PEDIDA
        return textos.EDICTOS_NO_ACTIVADO
    if _en_el_alta(estado):
        # No lo reconoce. La fuente oficial resuelve la duda mejor que
        # nosotros, así que se la manda ahí en vez de insistir.
        iue = estado["iue_pendiente"]
        repo.guardar_estado(conn, usuario_id)
        link = enlace_pj(iue) if (enlace_pj and iue) else None
        return (_pj_con_texto(textos.BOT_NO_RECONOCE, link) if link
                else textos.BOT_NO_RECONOCE_SIN_LINK)

    if pendiente == "borrar":
        repo.guardar_estado(conn, usuario_id)
        return textos.BOT_BORRAR_CANCELADO
    if pendiente == "baja":
        repo.guardar_estado(conn, usuario_id)
        return textos.BOT_BAJA_CANCELADA
    if pendiente == "menos":
        alias = repo.alias_de(conn, estado["confirmacion_id"])
        repo.guardar_estado(conn, usuario_id)
        return textos.BOT_MENOS_CANCELADO.format(alias=alias)
    # Sin nada pendiente, el «no» no tiene a qué contestar.
    return textos.BOT_NADA_QUE_CONFIRMAR


def _atender_que_es(p):
    """El enlace a las preguntas frecuentes, no las preguntas."""
    # Una sola versión, en la web: son muchas preguntas en grupos, y en un chat
    # no hay índice ni dónde plegar. El bot señala y la página explica. El enlace lo arma el adaptador, que sabe
    # la URL base.
    return textos.preguntas(p.enlace_preguntas)


def _atender_privacidad(p):
    """El enlace a la página de privacidad, no la lista (un solo lugar para lo que se guarda y sus plazos)."""
    return textos.privacidad(p.enlace_privacidad)


def _atender_terminos(p):
    """El enlace a la página de términos de uso, como `/privacidad`."""
    return textos.terminos(p.enlace_terminos)


def _atender_lista(p):
    """La lista de expedientes que sigue."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    activas = repo.suscripciones(conn, usuario_id)
    if not activas:
        # Sin botones acá, a propósito: el texto pide el número de expediente, y
        # un botón «Seguir uno» abriría el mismo flujo que ese número ya abre.
        repo.guardar_estado(conn, usuario_id)
        return textos.BOT_LISTA_VACIA
    # El estado primero y las acciones después.
    # Los botones los arma el adaptador desde este estado, uno por expediente
    # más el del final, que **dispara `ALTA`**, que ya existe con sus
    # confirmaciones: un solo flujo por hecho. La baja sale de la ficha.
    repo.guardar_estado(conn, usuario_id, eligiendo=EXPEDIENTES_MENU)
    filas = [_item_lista(i, s)
             for i, s in enumerate(activas, 1)]
    # Sin pie: `BAJA` a secas ya muestra los expedientes con botones, y con una
    # sola suscripción hablar de números es ruido. Sin «seguís N de 3»: la lista
    # ya muestra cuántos sigue.
    return marcado.unir("\n", [marcado.subrayado(textos.BOT_LISTA_TITULO), "", *filas])


def _ficha_expediente(p, sus):
    """La pantalla de UN expediente: su alias, su último movimiento y si le
    miramos los edictos. Deja el estado para que el adaptador arme las acciones.

    **Es el segundo paso de «lista → UNO → ACCIONES»**. Con el estado y las
    acciones de todos a la vez, tres expedientes serían siete botones donde
    cada uno tiene que explicar sobre cuál actúa. Acá el contexto es uno solo.

    **Vuelve acá después de cada acción, no a la lista**: quien entró a este
    expediente sigue en este expediente, y lo que quiere ver es cómo quedó.
    """
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    repo.guardar_estado(conn, usuario_id, eligiendo=EXPEDIENTE_FICHA,
                        eligiendo_id=sus["id"])
    lineas = [marcado.subrayado(marcado.negrita(sus["alias"])), ""]
    que_paso = _ficha_que_paso(conn, repo, sus["expediente_id"])
    if que_paso:
        lineas += que_paso
    else:
        # Sin movimientos en la base (un expediente que entró sin consulta, hasta la primera corrida) queda la
        # fecha sola, como antes.
        fecha = fechas.corta(sus["ultimo_mov_at"])
        if fecha is not None:
            lineas.append(marcado.armar(textos.BOT_EXPEDIENTE_FICHA_MOVIMIENTO, fecha=fecha))
    if politicas.EDICTOS_ACTIVO:
        # Qué hacemos con este expediente, y no en qué estado está un
        # interruptor: seguir un expediente es todo.
        lineas.append(textos.BOT_EXPEDIENTE_FICHA_AVISOS)
    return marcado.unir("\n", lineas)


def _ficha_que_paso(conn, repo, expediente_id):
    """Qué fue el último día y dónde está, para la ficha. Lista de renglones, vacía sin movimientos.

    De la BASE, como el alta (`bloque_donde_esta`): abrir la ficha no le pide nada al Poder Judicial. La línea de
    dónde está es la misma del alta; debajo, qué es cada oficina que nombra, con la misma selección del aviso
    (`dias.explicaciones_del_aviso`: sin las que hablan de un plazo, que quedan en la página). Si el último día
    trajo una resolución, va primero: es lo que la persona quiere saber de ese día.
    """
    movs = repo.dias_con_actividad(conn, expediente_id, politicas.DIAS_ULTIMOS)
    if not movs:
        return []
    renglones = []
    jornadas = dias.agrupar(movs, "MAS", actual=dias.donde_esta(movs))
    ultimo = jornadas[0] if jornadas else None
    if ultimo is not None and ultimo.decretos:
        n = len(ultimo.decretos)
        plantilla = (textos.BOT_EXPEDIENTE_FICHA_RESOLUCION if n == 1
                     else textos.BOT_EXPEDIENTE_FICHA_RESOLUCIONES)
        renglones.append(marcado.armar(plantilla, fecha=fechas.corta(ultimo.fecha), n=n,
                                       boton=textos.BOTON_EXPEDIENTE_MOVIMIENTOS))
    linea = linea_donde_esta(movs, repo.visto_at(conn, expediente_id))
    if linea is not None:
        renglones.append(linea)
        # Las oficinas que nombra esa línea, elegidas como ella: dónde está, y si no hay un lugar, el recorrido.
        donde = dias.donde_esta(movs)
        paso = None if donde else dias.paso_por(movs)
        nombrados = [donde[0]] if donde else (paso[0] if paso else [])
        renglones += [marcado.armar(textos.OFICINA_EXPLICADA, oficina=marcado.negrita(nombre),
                                    explicacion=dias.en_minuscula(explicacion))
                      for nombre, explicacion in dias.explicaciones_del_aviso(nombrados)]
    return renglones


def _atender_ver_expediente(p):
    """El botón de la lista que abre la ficha de un expediente."""
    if p.suscripcion_id is None:
        # Un botón sin suscripción no se adivina: la lista es la
        # respuesta, porque es donde se elige.
        return _atender_lista(p)
    sus = next((a for a in p.repo.suscripciones(p.conn, p.usuario_id)
                if a["id"] == p.suscripcion_id), None)
    if sus is None:
        return textos.BOT_LISTA_VACIA
    return _ficha_expediente(p, sus)


def _atender_nivel(p):
    """MAS y MENOS: el nivel de avisos."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    cmd = p.cmd
    suscripcion_id = p.suscripcion_id
    # --- Nivel --------------------------------------------------------------
    # El mismo criterio que los otros: con varios se pregunta con botones, porque
    # cambiarle el nivel al expediente equivocado no se nota (los avisos siguientes
    # llegan, solo que del otro). El aviso trae los botones MAS y MENOS con la
    # suscripción en el `callback_data`, así que desde ahí es un toque.
    if suscripcion_id is not None:
        sus = next((a for a in repo.suscripciones(conn, usuario_id)
                    if a["id"] == suscripcion_id), None)
        error = None if sus else textos.BOT_LISTA_VACIA
    else:
        sus, error = objetivo_pedido(conn, repo, usuario_id, cmd)
    if error:
        return error
    # El BOTÓN «Menos avisos» (el de la ficha y el del aviso, y el de «¿de cuál?») pregunta antes, diciendo qué
    # sigue llegando; el «Sí» vuelve por acá con la misma suscripción, como el de la baja, y ahí cambia. Se compara
    # contra `confirmacion_id`: una pregunta armada para otro expediente no se dispara con este botón. Si ya recibe
    # menos, no hay nada que perder y no se pregunta. Escrito, `/menos` cambia de una: la persona eligió el comando.
    if (cmd.nombre == comandos.MENOS and suscripcion_id is not None and sus.get("nivel") != comandos.MENOS
            and not (confirmacion_vigente(conn, repo, p.estado) == "menos"
                     and p.estado.get("confirmacion_id") == sus["id"])):
        repo.guardar_estado(conn, usuario_id, confirmacion="menos", confirmacion_id=sus["id"])
        return _menos_confirmar(sus["alias"])
    if cmd.nombre == comandos.MENOS:
        return _bajar_a_menos(conn, repo, usuario_id, sus["id"], sus["alias"])
    repo.guardar_estado(conn, usuario_id)
    repo.cambiar_nivel(conn, sus["id"], cmd.nombre)
    return textos.BOT_NIVEL_MAS.format(alias=sus["alias"])


def _menos_confirmar(alias):
    """La pregunta del botón «Menos avisos», con lo que MENOS sigue avisando armado desde la tabla de niveles."""
    return textos.BOT_MENOS_CONFIRMAR.format(alias=alias, avisa=reglas.lo_que_avisa(reglas.MENOS))


def _bajar_a_menos(conn, repo, usuario_id, suscripcion_id, alias=None):
    """Baja el nivel a MENOS y devuelve el recibo, con la vuelta a la vista."""
    repo.guardar_estado(conn, usuario_id)
    repo.cambiar_nivel(conn, suscripcion_id, comandos.MENOS)
    if alias is None:
        alias = repo.alias_de(conn, suscripcion_id)
    # El recibo nombra lo que MENOS avisa de verdad, armado desde la tabla de niveles.
    return textos.BOT_NIVEL_MENOS.format(alias=alias, avisa=reglas.lo_que_avisa(reglas.MENOS))


def _atender_alias(p):
    """ALIAS: el alias de un expediente."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    cmd = p.cmd
    estado = p.estado
    suscripcion_id = p.suscripcion_id
    # --- Alias --------------------------------------------------------------
    # ALIAS necesita DOS cosas: cuál expediente y qué alias. Se piden de
    # a una, en el orden en que vengan, y la que ya se sabe espera en
    # `conversaciones`: escribir ALIAS a secas muestra la lista.
    pendiente_nombre = eleccion_vigente(estado) == comandos.ALIAS
    nuevo_alias = cmd.argumento or (
        estado.get("eligiendo_arg") if pendiente_nombre else "") or ""
    elegida = suscripcion_id or (
        estado.get("eligiendo_id") if pendiente_nombre else None)

    if nuevo_alias and comandos.parece_posicion(nuevo_alias):
        # "2" como nombre volvería ambiguo a `DECRETOS 2`. Es la misma
        # razón por la que el alias no puede ser una IUE: la frontera es
        # reconocer forma, y una cadena con dos lecturas no tiene forma.
        return textos.BOT_ALIAS_PARECE_NUMERO
    if nuevo_alias and comandos.contiene_iue(nuevo_alias):
        # El alias viaja en el cuerpo del aviso y la IUE no viaja nunca.
        return textos.BOT_ALIAS_PARECE_IUE

    activas = repo.suscripciones(conn, usuario_id)
    if not activas:
        return textos.BOT_LISTA_VACIA

    # Falta saber cuál. Con una sola no hay nada que elegir; con varias se
    # pregunta con botones, igual que DECRETOS y ULTIMOS. Renombrar el
    # expediente equivocado no se nota: los avisos siguientes llegan con
    # un nombre plausible.
    if elegida is None:
        if len(activas) > 1:
            repo.guardar_estado(conn, usuario_id, eligiendo=comandos.ALIAS,
                                eligiendo_arg=nuevo_alias or None)
            return textos.BOT_CUAL_EXPEDIENTE
        elegida = activas[0]["id"]

    sus = next((a for a in activas if a["id"] == elegida), None)
    if sus is None:
        return textos.BOT_LISTA_VACIA

    # Falta la palabra. Se pide nombrando el expediente, para que la
    # persona sepa a cuál le está poniendo nombre.
    if not nuevo_alias:
        repo.guardar_estado(conn, usuario_id, eligiendo=comandos.ALIAS,
                            eligiendo_id=sus["id"])
        return textos.BOT_NOMBRE_SIN_ARGUMENTO.format(
            alias=sus["alias"], tope=politicas.MAX_ALIAS)

    # Dos expedientes no pueden quedar con el mismo alias. La base lo impide (`unique (usuario_id, alias)`), pero eso sería una excepción donde hace
    # falta una pregunta; además «¿De cuál?» mostraría dos botones iguales que el lector de pantalla no distingue. Es el mismo chequeo y el mismo texto que el
    # alias de un nombre de edictos (`alias_valido`), sin distinguir mayúsculas. La pregunta queda abierta: el siguiente texto es el alias de nuevo.
    otro = repo.por_alias(conn, usuario_id, nuevo_alias)
    if otro is not None and otro["id"] != sus["id"]:
        return textos.EDICTOS_ALIAS_REPETIDO
    repo.guardar_estado(conn, usuario_id)
    repo.poner_alias(conn, sus["id"], nuevo_alias)
    recibo = _con_que_sigue(textos.BOT_ALIAS_PUESTO, nuevo_alias)
    if _alias_del_alta(estado, sus["id"]):
        return _y_ver_ahora(conn, repo, usuario_id, recibo, sus["id"])
    return recibo


def _con_que_sigue(plantilla, alias):
    """El recibo del nombre y, detrás, qué sigue: «Te escribimos por acá cuando haya novedades.»."""
    return f"{plantilla.format(alias=alias)} {textos.BOT_ALIAS_QUE_SIGUE}"


def _atender_baja(p):
    """BAJA: dejar de seguir un expediente."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    cmd = p.cmd
    estado = p.estado
    suscripcion_id = p.suscripcion_id
    # --- Baja ---------------------------------------------------------------
    # Elegida por número de la lista: la persona dijo cuál.
    if cmd.posicion is not None:
        activas = repo.suscripciones(conn, usuario_id)
        if not 1 <= cmd.posicion <= len(activas):
            return textos.BOT_BAJA_FUERA_DE_RANGO
        sus = activas[cmd.posicion - 1]
        return _dar_de_baja(conn, repo, usuario_id, sus["id"], sus["alias"])

    # Elegida por botón: el callback_data trae la suscripción, y quien
    # llama ya validó que sea suya.
    # El botón también confirma: está pegado a otros dos y se toca sin leer, y una
    # baja accidental deja a alguien sin enterarse de su juicio y sin enterarse de
    # que dejó de enterarse. El «Sí» vuelve por este mismo camino con la misma
    # suscripción, y ahí ejecuta. Se compara contra `confirmacion_id`: con una
    # confirmación armada para otro expediente, este botón no puede dispararla.
    if suscripcion_id is not None:
        ya_confirmo = (
            confirmacion_vigente(conn, repo, estado) == "baja"
            and estado.get("confirmacion_id") == suscripcion_id)
        if ya_confirmo:
            return _dar_de_baja(conn, repo, usuario_id, suscripcion_id)
        alias = repo.alias_de(conn, suscripcion_id)
        repo.guardar_estado(conn, usuario_id, confirmacion="baja",
                            confirmacion_id=suscripcion_id)
        return textos.BOT_BAJA_CONFIRMAR.format(alias=alias)

    # CON VARIAS: se pregunta cuál, con un botón por expediente. El botón
    # manda `BAJA:<id>`, o sea el camino de arriba, que no vuelve a
    # preguntar: **el botón convierte la inferencia en elección**, y en el
    # botón se lee el nombre, que es exactamente lo que diría la
    # confirmación.
    activas = repo.suscripciones(conn, usuario_id)
    if len(activas) > 1:
        repo.guardar_estado(conn, usuario_id, eligiendo=comandos.BAJA)
        return textos.BOT_CUAL_EXPEDIENTE

    # INFERIDA: una sola suscripción, o "la última avisada". Acá sí se
    # confirma, y nombrando el expediente, porque la persona no eligió.
    sus = objetivo(conn, repo, usuario_id)
    if sus is None:
        return textos.BOT_BAJA_SIN_REFERENCIA
    alias = sus["alias"] or repo.alias_de(conn, sus["id"])
    repo.guardar_estado(conn, usuario_id, confirmacion="baja",
                        confirmacion_id=sus["id"])
    return textos.BOT_BAJA_CONFIRMAR.format(alias=alias)


def _atender_lectura(p):
    """DECRETOS, ULTIMOS y JUZGADO: las lecturas."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    cmd = p.cmd
    suscripcion_id = p.suscripcion_id
    enlace_vista = p.enlace_vista
    refrescar_pj = p.refrescar_pj
    # --- Lecturas: decretos y últimos días ----------------------------------
    # Las dos son de SOLO LECTURA y no consumen cupo. Aceptan el número de la
    # lista o el nombre, y con más de un expediente preguntan con botones en
    # vez de inferir: contestar con el expediente equivocado no se nota,
    # porque las dos respuestas son listas de movimientos plausibles.
    if suscripcion_id is not None:
        # Vino de un botón: la persona ya eligió.
        sus = next((a for a in repo.suscripciones(conn, usuario_id)
                    if a["id"] == suscripcion_id), None)
        error = None if sus else textos.BOT_LISTA_VACIA
    else:
        sus, error = objetivo_pedido(conn, repo, usuario_id, cmd)
    if error:
        return error
    repo.guardar_estado(conn, usuario_id)
    if cmd.nombre == comandos.JUZGADO:
        # El juzgado donde está: la sede actual, con sus datos de la tabla.
        return juzgados.texto_bot(
            sus["alias"], juzgados.ficha(conn, _hoy(), sede=sus.get("sede")), textos)
    if cmd.nombre == comandos.DECRETOS:
        # El link lo arma el adaptador: el núcleo no sabe la URL base ni
        # tiene por qué. Si el canal no puede dar uno, la lista sale igual
        # y sin prometer nada que no exista.
        enlace = enlace_vista(sus["id"]) if enlace_vista else None
        return listar_decretos(conn, repo, sus, enlace, refrescar_pj)
    return listar_ultimos_dias(
        conn, repo, sus,
        enlace_vista(sus['id'], '') if enlace_vista else None,
        refrescar_pj, p.enlace_edicto, _enlace_de_resolucion(sus, enlace_vista))


def _atender_consulta(p):
    """CONSULTA: anotar interés en hablar con un abogado."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    cmd = p.cmd
    suscripcion_id = p.suscripcion_id
    # --- Consulta con abogado -----------------------------------------------
    # El quinto y último con el mismo criterio. Acá el objetivo equivocado
    # tampoco se nota, y encima se anota en `derivaciones`, que es la
    # tabla con la que vamos a hablar con los consultorios: un dato mal
    # atribuido ahí es peor que uno que falta.
    if suscripcion_id is not None:
        sus = next((a for a in repo.suscripciones(conn, usuario_id)
                    if a["id"] == suscripcion_id), None)
        error = None if sus else textos.BOT_LISTA_VACIA
    else:
        sus, error = objetivo_pedido(conn, repo, usuario_id, cmd)
    if error:
        # Sin expedientes no hay qué anotar, pero sí qué decirle. Sin la derivación, quien pidió un abogado recibiría solo «pasanos un número» y ni la mención de
        # la Defensoría. Se le da igual la derivación, y después lo que falta para seguir uno.
        if error == textos.BOT_LISTA_VACIA:
            return marcado.unir("\n\n", [textos.BOT_CONSULTA_DERIVACION, error])
        return error
    repo.guardar_estado(conn, usuario_id)
    return pedir_consulta(conn, repo, sus["id"])


def _atender_seguir(p):
    """SEGUIR: mantener activo un expediente quieto."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    cmd = p.cmd
    # --- Seguir -------------------------------------------------------------
    sus = repo.por_alias(conn, usuario_id, cmd.argumento)
    if sus is None:
        return textos.BOT_SEGUIR_SIN_REFERENCIA
    repo.reactivar(conn, sus["id"])
    return textos.BOT_SEGUIR_HECHO.format(alias=sus["alias"])


def _atender_borrar(p):
    """BORRAR TODO, en dos pasos. Se atiende ANTES de cancelar lo pendiente:
    su propia confirmación es justamente lo que se está contestando."""
    conn = p.conn
    repo = p.repo
    usuario_id = p.usuario_id
    estado = p.estado
    pendiente = p.pendiente
    if pendiente == "borrar":
        repo.borrar_todo(conn, usuario_id)
        return textos.BOT_BORRADO
    repo.guardar_estado(conn, usuario_id,
                        iue_pendiente=estado["iue_pendiente"],
                        confirmacion="borrar")
    return _confirmar_borrado(conn, repo, usuario_id, p.enlace_privacidad)


def _sin_comando(p):
    """Lo que no es ningún comando y no contesta ninguna pregunta abierta.

    No se adivina. Las preguntas abiertas se resuelven en `responder`, con la
    misma regla para todas; acá no queda ninguna.
    """
    return textos.BOT_NO_ENTENDI


_ATENCION = {
    comandos.AYUDA: _atender_ayuda,
    comandos.AUDIENCIAS: _atender_audiencias,
    comandos.ALTA: _atender_alta,

    comandos.IUE: _atender_iue,
    comandos.SI: _atender_si,
    comandos.NO: _atender_no,
    comandos.QUE_ES: _atender_que_es,
    comandos.PRIVACIDAD: _atender_privacidad,
    comandos.TERMINOS: _atender_terminos,
    comandos.LISTA: _atender_lista,
    comandos.VER_EXPEDIENTE: _atender_ver_expediente,
    comandos.MAS: _atender_nivel,
    comandos.MENOS: _atender_nivel,
    comandos.ALIAS: _atender_alias,
    comandos.BAJA: _atender_baja,
    comandos.DECRETOS: _atender_lectura,
    comandos.ULTIMOS: _atender_lectura,
    comandos.JUZGADO: _atender_lectura,
    comandos.CONSULTA: _atender_consulta,
    comandos.SEGUIR: _atender_seguir,
    comandos.EDICTOS: None,  # Se completa abajo, con las funciones de /edictos
}


# --- /Edictos (R8) -------------------------------------------------------------
# Activar, ver, cambiar el nombre y apagar. Mientras `politicas.EDICTOS_ACTIVO`
# sea False se contesta como un comando que no existe: no se ofrece algo que el
# sistema no hace.

def _edictos_datos(estado):
    try:
        return json.loads(estado.get("eligiendo_arg") or "{}")
    except ValueError:
        return {}


def edictos_modo(estado):
    """"activar", "cambiar" o "buscar": el adaptador lo usa para el botón del Sí.

    Las tres entradas comparten la máquina de pasos: se
    piden los apellidos y los nombres igual, y lo único que cambia por modo es
    el texto de la confirmación, qué hace el Sí y qué se contesta al final. Una
    segunda máquina serían dos ideas de cómo se pregunta un nombre.
    """
    return _edictos_datos(estado).get("modo")


def _edictos_nombre(datos):
    """Nombres y después apellidos, como se dice en voz alta."""
    return f"{datos['nombres'].strip()} {datos['apellidos'].strip()}"


def _edictos_guardar(p, paso, datos):
    p.repo.guardar_estado(p.conn, p.usuario_id, eligiendo=paso,
                          eligiendo_arg=json.dumps(datos, ensure_ascii=False))


def _edictos_confirmacion(conn, repo, usuario_id, datos):
    _, aviso = edictos.validar(datos["apellidos"], datos["nombres"])
    advertencia = (textos.EDICTOS_UN_SOLO_APELLIDO
                   if aviso == edictos.UN_SOLO_APELLIDO else "")
    nombre = _edictos_nombre(datos)
    if datos.get("modo") == "cambiar":
        # El texto sale del estado de la búsqueda: con la búsqueda hecha,
        # que el historial ya se revisó; sin búsqueda con este seguimiento, que
        # se mira desde hoy. Pendiente no llega acá: el cambio se frena antes.
        seg = _seguimiento_de_datos(conn, repo, usuario_id, datos)
        plantilla = (textos.EDICTOS_CAMBIO_CONFIRMAR
                     if seg and estado_busqueda(seg) == BUSQUEDA_HECHA
                     else textos.EDICTOS_CAMBIO_CONFIRMAR_SIN_BUSQUEDA)
        return marcado.armar(plantilla, nombre=nombre, advertencia=advertencia)
    if datos.get("modo") == "buscar":
        confirmar = marcado.armar(textos.BUSCAR_EDICTOS_CONFIRMAR, nombre=nombre,
                                  advertencia=advertencia)
        if not datos.get("otra"):
            return confirmar
        # Otra búsqueda sobre la fila que ya existe: lo que se pierde se dice antes del «sí».
        seg = _seguimiento_de_datos(conn, repo, usuario_id, datos)
        partes = [textos.EDICTOS_OTRA_ENLACE_ANTERIOR]
        if seg and not seg["solo_busqueda"]:
            partes.insert(0, textos.EDICTOS_OTRA_PASA_SEGUIMIENTO)
        # Cuántas le quedan, en presente y contando esta: es cierto en el momento
        # en que lo lee, y es el número sobre el que decide si gastarla ahora.
        # En la confirmación de la primera no va, a propósito: esa frase no lleva el reemplazo.
        quedan, _ = _cupo_edictos(conn, repo, usuario_id)
        if quedan:
            partes.append(textos.EDICTOS_CUPO_QUEDA if quedan == 1
                          else textos.EDICTOS_CUPO_QUEDAN.format(n=quedan))
        return marcado.unir("\n\n", partes + [confirmar])
    quedan, _ = _cupo_edictos(conn, repo, usuario_id)
    busqueda = (textos.EDICTOS_BUSQUEDA_HACIA_ATRAS if quedan
                else textos.EDICTOS_BUSQUEDA_SOLO_NUEVAS)
    # Un solo párrafo de homónimos, con la variante por cantidad de apellidos.
    return marcado.armar(textos.EDICTOS_CONFIRMAR, nombre=nombre,
                         busqueda=busqueda,
                         homonimos=textos.homonimos(
                             aviso == edictos.UN_SOLO_APELLIDO))


BUSQUEDA_PENDIENTE, BUSQUEDA_HECHA, SIN_BUSQUEDA = "pendiente", "hecha", "sin"


# Sin límites en el banco de pruebas (`politicas.LIMITES_EDICTOS`). Los
# tres límites de R8 se apagan acá y en la tanda, con el mismo código: lo que
# cambia es el valor de la política.
def _disparar_busqueda():
    """La búsqueda que se acaba de pedir arranca AHORA y no en la corrida
    siguiente del timer. Corre en otro proceso: el bot
    atiende de a un mensaje.

    No es obligatoria: si no se puede, el timer la hace en su minuto, así que
    esto nunca frena la respuesta que la persona está esperando.
    """
    try:
        import tanda_edictos
        tanda_edictos.disparar_busqueda()
    except Exception:
        log.warning("no se pudo disparar la búsqueda de edictos; la hace el timer")


def _busquedas_trabadas(conn, repo, usuario_id, ahora=None):
    """Si hay búsquedas de OTRAS personas esperando hace horas.

    Sin ningún proceso de edictos corriendo, el rastreo queda pendiente para
    siempre y «te escribimos acá» sería una promesa que no se cumple. No hay
    actividad que medir, así que lo que se mira es qué quedó sin hacer.

    La definición de «trabado» es la del resumen, importada y no copiada: dos
    serían dos ideas de lo mismo, una en la pantalla y otra en el correo.

    Se excluye a la persona que está pidiendo: su propio pedido acaba de
    guardarse, y contarlo haría que el primer pedido después de horas se avisara
    a sí mismo como demorado.

    Lo que no verifica, y va escrito porque es lo fácil de leer de más: que exista un
    proceso programado. Mira el efecto —pedidos viejos sin resolver—, así que
    una máquina apagada, un timer que falla y uno que nadie instaló se ven
    igual, que es lo que hay que saber; y un sistema sano con un pedido de hace
    horas también entra, que es el falso positivo aceptado: decir «puede
    demorar» cuando no demora cuesta menos que prometer lo que no va a pasar.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    return any(fila[0] != usuario_id
               for fila in repo.rastreos_trabados(conn, ahora))


def _cupo_edictos(conn, repo, usuario_id, ahora=None):
    """(cuántas búsquedas por nombre le quedan, cuándo se libera la próxima).

    La búsqueda hacia atrás tiene un cupo por cuenta, que sale de la tabla de
    tramos (`politicas.TRAMOS_BUSQUEDAS_EDICTOS`).

    Dos límites y una sola cuenta: el tramo fija el promedio y el día fija la
    ráfaga (`politicas.MAX_BUSQUEDAS_EDICTOS_DIA`). Los dos salen de la misma
    lista de fechas, que es la que guarda `edictos_busquedas`, y la lógica vive en
    `edictos` porque la comparten el bot y la tanda.

    La fecha de liberación es la del límite que está frenando, no la más lejana
    de los dos: si lo que se gastó es el día, la próxima es mañana aunque el tramo
    tenga cupo, y decir la del tramo sería mandarla a esperar semanas por algo que
    se libera a medianoche.

    Sin límites (banco), quedan siempre.
    """
    if not politicas.LIMITES_EDICTOS:
        return politicas.MAX_BUSQUEDAS_EDICTOS_DIA, None
    ahora = ahora or datetime.now(politicas.TZ)
    hechas = repo.busquedas_edictos(conn, usuario_id)
    quedan, libre = edictos.busquedas_restantes(hechas, ahora)
    if quedan and edictos.busquedas_del_dia(hechas, ahora) >= politicas.MAX_BUSQUEDAS_EDICTOS_DIA:
        local = ahora.astimezone(politicas.TZ)
        return 0, local + timedelta(days=1)
    return quedan, libre


def _sin_cupo(conn, repo, usuario_id, seg, libre):
    """Que por ahora no quedan búsquedas, con la fecha en que vuelve.

    La línea del seguimiento va solo si está prendido: sin él no hay ningún
    nombre que estemos mirando, y decir que le escribimos igual sería falso.
    """
    partes = [textos.BUSCAR_EDICTOS_SIN_CUPO.format(
        fecha=fechas.corta(libre.astimezone(politicas.TZ)))]
    if seg and not seg["solo_busqueda"]:
        partes.append(textos.BUSCAR_EDICTOS_SIN_CUPO_SIGUE)
    return _con_volver_a_ver(conn, repo, usuario_id, marcado.unir("\n\n", partes))


def _puede_repetir(seg):
    """Sin límites, una búsqueda ya terminada se puede volver a pedir."""
    return (not politicas.LIMITES_EDICTOS and seg["solo_busqueda"]
            and estado_busqueda(seg) == BUSQUEDA_HECHA)


def _nota_prueba(texto):
    """Un texto que anuncia un límite, con la salvedad del banco: sin
    ella, que el límite no corra se lee como un error."""
    if politicas.LIMITES_EDICTOS:
        return texto
    return marcado.unir("\n\n", [texto, textos.PRUEBA_SIN_LIMITES])


def estado_busqueda(seg):
    """En qué está la búsqueda hacia atrás de este seguimiento."""
    if seg["rastreo_pedido_at"] and not seg["rastreo_hecho_at"]:
        return BUSQUEDA_PENDIENTE
    return BUSQUEDA_HECHA if seg["rastreo_hecho_at"] else SIN_BUSQUEDA


def _cambio_en_curso(conn, repo, seg):
    """Que no se puede cambiar el nombre con la búsqueda pendiente."""
    plantilla = (textos.EDICTOS_CAMBIO_BUSQUEDA_EN_CURSO
                 if repo.ventana_edictos_cubierta(conn, _hoy())
                 else textos.EDICTOS_CAMBIO_BUSQUEDA_EN_CURSO_SIN_ARCHIVO)
    return marcado.armar(plantilla, nombre=_edictos_nombre(seg))


def _edictos_pregunta(conn, repo, usuario_id, estado):
    """La pregunta de /edictos que quedó abierta, con el mismo texto."""
    paso = estado.get("eligiendo")
    if paso == EDICTOS_APELLIDOS:
        return textos.EDICTOS_PREGUNTA_APELLIDOS
    if paso == EDICTOS_NOMBRES:
        return textos.EDICTOS_PREGUNTA_NOMBRES
    if paso == EDICTOS_ALIAS:
        return textos.EDICTOS_PREGUNTA_ALIAS
    if paso == EDICTOS_APAGAR:
        seg = _seguimiento_en_curso(conn, repo, usuario_id, estado)
        return _edictos_apagar_confirmar(seg) if seg else ""
    if paso == EDICTOS_CUAL:
        return _nota_prueba(textos.EDICTOS_CUAL)
    if paso == EDICTOS_CONFIRMAR:
        return _edictos_confirmacion(conn, repo, usuario_id, _edictos_datos(estado))
    seg = _seguimiento_en_curso(conn, repo, usuario_id, estado)
    if paso == EDICTOS_SOBRE_BUSQUEDA:
        return (marcado.armar(textos.EDICTOS_SEGUIR_OFRECER,
                              nombre=_edictos_nombre(seg)) if seg else "")
    # Los menús no se repiten como preguntas (son botones), y la ficha de un
    # nombre es el único que queda con contenido propio.
    return ""


def _edictos_apagar_confirmar(seg):
    """La confirmación de borrar el nombre, la de /borrar_nombre y la de
    los botones de apagar de chats anteriores, que es la misma operación.

    El texto es el aprobado, y se le suma lo que se pierde SOLO cuando
    se pierde (R8): los enlaces con lo que encontramos, si mandamos
    alguno; y la búsqueda sin resolver, que no se hará.
    """
    partes = [marcado.armar(textos.BORRAR_NOMBRE_CONFIRMAR, nombre=_edictos_nombre(seg))]
    pendiente = seg["rastreo_pedido_at"] and not seg["rastreo_hecho_at"]
    if pendiente:
        partes.append(_nota_prueba(textos.BUSCAR_EDICTOS_BORRAR_PENDIENTE))
    if seg["rastreo_hecho_at"] or not seg["solo_busqueda"]:
        partes.append(textos.BORRAR_NOMBRE_ENLACES)
    # Sin límites es falso: borrar el nombre sí la devuelve.
    if seg["rastreo_hecho_at"] and politicas.LIMITES_EDICTOS:
        partes.append(textos.BORRAR_NOMBRE_NO_DEVUELVE)
    return marcado.unir("\n\n", partes)


def _edictos_tope(conn, repo, usuario_id, ahora=None):
    """El texto del tope de cambios con la fecha en que se libera, o None.

    La fecha sale de lo guardado: con N cambios en la ventana y un tope de M, se
    vuelve a poder cuando sale de la ventana el cambio número N-M+1, contando
    desde el más viejo.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    ventana = timedelta(days=politicas.DIAS_VENTANA_CAMBIOS_NOMBRE)
    cambios = repo.cambios_nombre_edictos(conn, usuario_id, ahora - ventana)
    if not politicas.LIMITES_EDICTOS or len(cambios) < politicas.MAX_CAMBIOS_NOMBRE_EDICTOS:
        return None
    libre = cambios[len(cambios) - politicas.MAX_CAMBIOS_NOMBRE_EDICTOS] + ventana
    return textos.EDICTOS_TOPE_CAMBIOS.format(
        fecha=fechas.corta(libre.astimezone(politicas.TZ)))


def tope_de_cambios(conn, repo, usuario_id):
    """El texto del tope de cambios para quien anotó un nombre y no se pudo.

    `_edictos_tope` arma la fecha desde lo guardado; si no diera nada (otra
    sesión liberó un cambio en el medio), queda la misma oración sin fecha.
    """
    return (_edictos_tope(conn, repo, usuario_id)
            or textos.EDICTOS_TOPE_CAMBIOS.split(" Podrás")[0])


def _atender_edictos_expediente(p):
    """Un botón o un comando del interruptor de edictos por expediente, de un
    chat anterior (compatibilidad con chats anteriores).

    No hay interruptor: seguir un expediente incluye los avisos de
    movimientos y de edictos, así que no hay nada que activar ni desactivar. Pero
    un botón es un mensaje congelado en el tiempo, y el que quedó en una pantalla
    de ayer manda este comando: se lo lleva a la lista en vez de contestarle «no
    entendí». No está en la ayuda ni lo arma ningún botón, y no cambia nada.
    """
    if not politicas.EDICTOS_ACTIVO:
        return textos.BOT_NO_ENTENDI
    return _atender_lista(p)


def _lista_nombres(p):
    """Los nombres que vigila, con el alias de cada uno.

    **El mismo patrón que `/expedientes`**: lista, tocar uno, ficha con
    sus acciones. Y el renglón lleva **solo el alias**: el único otro dato sería
    si la búsqueda hacia atrás ya corrió, y eso vive en la ficha, que es donde
    está el botón que depende de él.

    **El nombre no sale acá** (R8): esta pantalla puede quedar en el chat, y
    `nombres_vigilados` no lo devuelve justamente para que no pueda salir por
    descuido.
    """
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    vigilados = repo.nombres_vigilados(conn, usuario_id)
    repo.guardar_estado(conn, usuario_id, eligiendo=NOMBRES_MENU)
    # `marcado.armar` y no una f-string: la negrita del alias es `Marcado`, y una
    # f-string la aplana a texto común.
    filas = [marcado.armar("{n}. {alias}", n=i, alias=marcado.negrita(v["alias"]))
             for i, v in enumerate(vigilados, 1)]
    return marcado.unir("\n", [marcado.subrayado(textos.EDICTOS_LISTA), "", *filas])


def alias_de_expediente(conn, repo, usuario_id, texto, excluir=None):
    """(alias, error) del nombre que la persona le pone a un expediente al darlo de alta por correo; alias None si lo dejó
    vacío, y entonces va el automático.

    Las reglas son las del comando ALIAS del bot, con sus mismas piezas: no puede parecer un número de la lista
    (`comandos.parece_posicion`), no puede llevar un número de expediente (`comandos.contiene_iue`: el alias viaja en
    los avisos y la IUE nunca) y no puede repetir el de otro expediente de la cuenta (`repo.por_alias`, sin distinguir
    mayúsculas). `usuario_id` None es una cuenta que todavía no existe: no tiene nada que repetir. `excluir` es el
    expediente que se renombra: dejarle el mismo nombre no es repetir otro.
    """
    alias = "".join(c for c in (texto or "") if c.isprintable()).strip()[:politicas.MAX_ALIAS].strip()
    if not alias:
        return None, None
    if comandos.parece_posicion(alias):
        return alias, textos.BOT_ALIAS_PARECE_NUMERO
    if comandos.contiene_iue(alias):
        return alias, textos.BOT_ALIAS_PARECE_IUE
    otro = repo.por_alias(conn, usuario_id, alias) if usuario_id is not None else None
    if otro is not None and otro["id"] != excluir:
        return alias, textos.EDICTOS_ALIAS_REPETIDO
    return alias, None


def alias_valido(conn, repo, usuario_id, texto, excluir=None):
    """El alias recortado, o el texto de por qué no sirve. Una sola definición.

    **La usan el alta, el cambio y la web**: el
    hecho es el mismo —un alias no puede ser un número ni una IUE, ni repetir
    otro de la cuenta— y dos copias divergirían. Los textos son **los
    mismos que el alias de un expediente**, por lo mismo.

    **Recibe `conn`, `repo` y `usuario_id` en vez del `Pedido` del bot**, que es
    lo que la deja compartir: la web no tiene un `Pedido`, y copiar la validación
    para la página sería tener dos ideas de qué alias sirve.

    `excluir` es la fila que se está renombrando: sin eso, dejar el alias igual
    contestaría «ya estás usando ese nombre corto», que es cierto y describe
    otra cosa.
    """
    # Sin caracteres de control (CR, LF, tabuladores): el alias viaja a un `.ics` y a mensajes. Se sacan antes de recortar.
    alias = "".join(c for c in texto if c.isprintable()).strip()[:politicas.MAX_ALIAS].strip()
    if comandos.parece_posicion(alias):
        return alias, textos.BOT_ALIAS_PARECE_NUMERO
    if comandos.contiene_iue(alias):
        return alias, textos.BOT_ALIAS_PARECE_IUE
    # Repetido se mira antes del insert: el unique por cuenta lo rechazaría con
    # una excepción, y eso es un 500 donde hace falta una pregunta.
    for v in repo.nombres_vigilados(conn, usuario_id):
        if v["alias"] == alias and v["id"] != excluir:
            return alias, textos.EDICTOS_ALIAS_REPETIDO
    return alias, None


def _ficha_nombre(p, seg):
    """La pantalla de UN nombre vigilado: su alias, el nombre y sus acciones.

    **El nombre se muestra, y eso no toca R1**: es una pantalla que la persona
    abrió a propósito, igual que la confirmación de `/borrar_nombre`, y es donde
    ve a qué nombre corresponde el alias que el aviso sí puede decir. Lo que R1
    prohíbe es que viaje en un aviso, que llega sin que nadie lo pida.

    **Vuelve acá después de cada acción, no a la lista**: quien entró a
    este nombre sigue en este nombre.

    **Una búsqueda suelta no es un nombre que vigilamos**, y decir «miramos cada
    publicación nueva» de ella sería falso. Ocupa un lugar del tope igual
    —es una fila— y por eso tiene su ficha, pero con el ofrecimiento de siempre:
    prenderla, usar otro nombre o borrarla.
    """
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    if seg["solo_busqueda"]:
        repo.guardar_estado(conn, usuario_id, eligiendo=EDICTOS_SOBRE_BUSQUEDA,
                            eligiendo_id=seg["id"])
        return marcado.armar(textos.EDICTOS_SEGUIR_OFRECER,
                             nombre=_edictos_nombre(seg))
    repo.guardar_estado(conn, usuario_id, eligiendo=NOMBRE_FICHA,
                        eligiendo_id=seg["id"])
    # Sin un elemento vacío entre el título y el texto: `unir("\n\n",...)` ya pone
    # el renglón en blanco, y el vacío de más daría tres.
    partes = [marcado.subrayado(marcado.negrita(seg["alias"])),
              marcado.armar(textos.EDICTOS_FICHA, nombre=_edictos_nombre(seg))]
    if estado_busqueda(seg) == BUSQUEDA_PENDIENTE:
        # Solo con la búsqueda sin resolver: decir que llega aparte cuando ya
        # llegó sería contar como futuro algo que pasó.
        partes.append(textos.EDICTOS_FICHA_BUSQUEDA_APARTE.format(
            ventana=textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)))
    return marcado.unir("\n\n", partes)


def _atender_ver_nombre(p):
    """El botón de la lista que abre la ficha de un nombre vigilado."""
    if not politicas.EDICTOS_ACTIVO:
        return textos.BOT_NO_ENTENDI
    seg_id = p.cmd.argumento
    seg = (p.repo.nombre_vigilado(p.conn, p.usuario_id, int(seg_id))
           if seg_id and seg_id.isdigit() else None)
    if seg is None:
        # Un botón sin fila no se adivina: la lista es la respuesta,
        # porque es donde se elige.
        return _atender_vigilar(p)
    return _ficha_nombre(p, seg)


def _atender_vigilar(p):
    """/vigilar: la lista de nombres vigilados, o el alta del primero.

    **La pantalla de entrada es la lista**: con
    dos nombres posibles, un menú que habla de «este nombre» no dice de cuál. Con
    ninguno hace lo de siempre, que es pedirlo. Y con uno también es la lista:
    es donde está «Vigilar otro nombre», y sin ella no habría cómo agregar el
    segundo (el tope es de dos a la vez, no de uno).

    **Las acciones traen la fila** (`cambiar:7`, `APAGAR:7`): un botón es un
    mensaje congelado en el tiempo, y el de ayer no puede actuar sobre
    «el nombre que el estado tenga hoy». Sin el número —un botón viejo,
    sin fila— se usa el único nombre que haya, y con varios no se actúa.
    """
    if not politicas.EDICTOS_ACTIVO:
        return textos.BOT_NO_ENTENDI
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    accion, _, sid = (p.cmd.argumento or "").partition(":")
    seg = None
    if sid.isdigit():
        seg = repo.nombre_vigilado(conn, usuario_id, int(sid))
        if seg is None:
            # Un botón de un nombre que ya no está no se adivina: la lista
            # es la respuesta, porque es donde se elige.
            accion = ""
    elif accion in ("APAGAR", "CAMBIAR", "ALIAS"):
        seg = _seguimiento_en_curso(p.conn, p.repo, p.usuario_id, p.estado)
    # Borrar va antes de la guarda de `solo_busqueda`: con una búsqueda pedida,
    # quien no quería el seguimiento tiene que poder borrar su nombre (R8).
    if seg and accion == "APAGAR":
        repo.guardar_estado(conn, usuario_id, eligiendo=EDICTOS_APAGAR,
                            eligiendo_id=seg["id"])
        return _edictos_apagar_confirmar(seg)
    if seg and accion == "ALIAS":
        # «Cambiar el nombre corto». **No pasa por los
        # límites de R8 ni por `_edictos_tope`**, al revés que CAMBIAR: lo que
        # esos límites frenan es rotar nombres BUSCADOS, y el alias no cambia qué
        # se busca. Tampoco espera a que la búsqueda termine, por lo mismo.
        repo.guardar_estado(conn, usuario_id, eligiendo=NOMBRE_ALIAS,
                            eligiendo_id=seg["id"])
        return marcado.armar(textos.EDICTOS_PREGUNTA_ALIAS_NUEVO, alias=seg["alias"])
    if seg and accion == "CAMBIAR":
        # «Corregir el nombre» y «usar otro nombre» entran
        # por acá: cambian el nombre de ESA fila con los límites de siempre, y
        # el costo se dice en su propia confirmación.
        if estado_busqueda(seg) == BUSQUEDA_PENDIENTE:
            repo.guardar_estado(conn, usuario_id)
            return _cambio_en_curso(conn, repo, seg)
        tope = _edictos_tope(conn, repo, usuario_id)
        if tope:
            repo.guardar_estado(conn, usuario_id)
            return tope
        _edictos_guardar(p, EDICTOS_APELLIDOS,
                         {"modo": "cambiar", "seguir": bool(seg["solo_busqueda"]),
                          "seg": seg["id"]})
        return textos.EDICTOS_PREGUNTA_APELLIDOS
    # «Vigilar otro nombre» de la lista, y el tope de nombres por cuenta.
    if accion == "OTRO":
        tope = _tope_nombres(conn, repo, usuario_id)
        if tope:
            # El botón no sale con el cupo lleno, pero el comando escrito y uno
            # congelado en un mensaje de ayer llegan igual.
            repo.guardar_estado(conn, usuario_id)
            return tope
        _edictos_guardar(p, EDICTOS_APELLIDOS, {"modo": "activar"})
        return textos.EDICTOS_PREGUNTA_APELLIDOS
    vigilados = repo.nombres_vigilados(conn, usuario_id)
    if len(vigilados) == 1 and vigilados[0]["solo_busqueda"]:
        # Una búsqueda pedida no es un seguimiento, y acá no se vuelve a pedir
        # el nombre: se ofrece prender el seguimiento sobre el pedido que
        # ya existe. Sin preguntar si quiere: escribir el
        # comando ya lo dijo.
        seg = repo.nombre_vigilado(conn, usuario_id, vigilados[0]["id"])
        return _ficha_nombre(p, seg)
    if vigilados:
        return _lista_nombres(p)
    _edictos_guardar(p, EDICTOS_APELLIDOS, {"modo": "activar"})
    return textos.EDICTOS_PREGUNTA_APELLIDOS


def edictos_con_nombre(conn, repo, usuario_id, apellidos, nombres):
    """El nombre que llegó por un código de la web: sigue la máquina de `/edictos`, sin pedir de nuevo lo ya escrito.

    Pasa por los mismos frenos que el camino escrito (el interruptor, el tope de nombres y el nombre ya vigilado), y el «Sí» de la
    confirmación es el de siempre, así que la búsqueda y el seguimiento cuentan en todos los topes de R8 (`activar_edictos`) igual
    que si la persona hubiera escrito el nombre. Lo único que se salta es repetir las dos preguntas del nombre.
    """
    if not politicas.EDICTOS_ACTIVO:
        return textos.BOT_NO_ENTENDI
    tope = _tope_nombres(conn, repo, usuario_id)
    if tope:
        repo.guardar_estado(conn, usuario_id)
        return tope
    if repo.ya_vigila_el_nombre(conn, usuario_id, apellidos, nombres):
        repo.guardar_estado(conn, usuario_id)
        return textos.EDICTOS_YA_VIGILADO
    datos = {"modo": "activar", "apellidos": apellidos, "nombres": nombres}
    repo.guardar_estado(conn, usuario_id, eligiendo=EDICTOS_ALIAS,
                        eligiendo_arg=json.dumps(datos, ensure_ascii=False))
    return textos.EDICTOS_PREGUNTA_ALIAS


def _seguimiento_en_curso(conn, repo, usuario_id, estado):
    """La fila de nombre de la que habla una conversación de edictos, o None.

    Tres orígenes, en este orden: `eligiendo_id` (la ficha y la confirmación de
    borrar lo guardan), el `seg` de los datos de la conversación (el flujo de
    corregir y el de otra búsqueda, que usan `eligiendo_arg` y no tienen dónde
    poner el id) y, sin ninguno, la única que haya. **Con varias y sin elección
    devuelve None**: elegir una al azar no se vería. Cada camino que la recibe en
    None hace lo mismo que sin seguimiento, y el que corresponde lleva a la
    lista, que es donde se elige.
    """
    seg_id = estado.get("eligiendo_id")
    if seg_id is None:
        seg_id = _edictos_datos(estado).get("seg")
    if seg_id is not None:
        return repo.nombre_vigilado(conn, usuario_id, seg_id)
    return repo.seguimiento_edictos(conn, usuario_id)


def _seguimiento_de_datos(conn, repo, usuario_id, datos):
    """El nombre vigilado que señalan los datos de la conversación (`seg`), o el único que haya."""
    seg_id = datos.get("seg")
    if seg_id is not None:
        return repo.nombre_vigilado(conn, usuario_id, seg_id)
    return repo.seguimiento_edictos(conn, usuario_id)


def _tope_nombres(conn, repo, usuario_id):
    """El texto del tope de nombres vigilados, o None si todavía queda lugar.

    **NO LLEVA `_nota_prueba`**: esa nota dice que en el banco el límite no
    corre, y este SÍ corre ahí. Es un tope de producto y no uno de los tres de R8 que el banco apaga; probar
    el tercer nombre es justo lo que hace falta poder hacer.
    """
    if repo.cuantos_nombres_vigilados(conn, usuario_id) < politicas.MAX_NOMBRES_VIGILADOS:
        return None
    return textos.EDICTOS_TOPE_NOMBRES.format(
        n=textos.nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS))


def _edictos_escrito(p, paso):
    """Los apellidos o los nombres, escritos sin barra."""
    datos = _edictos_datos(p.estado)
    texto = " ".join((p.texto or "").split())[:120]
    # El alias va primero y no pasa por la prueba de las letras: esa es
    # de los apellidos y los nombres, donde un texto sin letras no es un nombre.
    # Un alias sin letras —«2», o una IUE— es justo lo que se rechaza con su texto
    # y se vuelve a pedir; cortar la pregunta antes dejaría a la persona sin saber
    # por qué ese alias no servía.
    if paso == NOMBRE_ALIAS:
        # Cambiar el alias de un nombre que ya se vigila: un paso
        # solo, porque la fila ya está elegida —se entró por su ficha— y lo
        # único que falta es el alias nuevo. **No toca el nombre vigilado ni la
        # búsqueda**, así que no pasa por los límites de R8: lo que esos límites
        # frenan es rotar nombres BUSCADOS, y acá no cambia qué se busca.
        seg = _seguimiento_en_curso(p.conn, p.repo, p.usuario_id, p.estado)
        if seg is None:
            # El nombre dejó de estar entre que se pidió y que contestó.
            return _atender_vigilar(p)
        alias, error = alias_valido(p.conn, p.repo, p.usuario_id, texto,
                                    excluir=seg["id"])
        if error:
            return error
        p.repo.cambiar_alias_vigilado(p.conn, p.usuario_id, seg["id"], alias)
        # Vuelve a la ficha, no a la lista: quien entró a este nombre
        # sigue en este nombre. Y el recibo dice el alias NUEVO, que es lo que
        # va a leer en los avisos.
        seg = p.repo.nombre_vigilado(p.conn, p.usuario_id, seg["id"])
        return marcado.unir("\n\n", [
            marcado.armar(textos.EDICTOS_ALIAS_CAMBIADO, alias=alias),
            _ficha_nombre(p, seg)])
    if paso == EDICTOS_ALIAS:
        # El nombre corto, con la validación que ya existe para el alias de un
        # expediente y **sus mismos textos**: el hecho es el mismo —un alias no
        # puede ser un número ni una IUE— y dos redacciones serían dos hechos.
        # Lo que no se comparte es la pregunta: la del expediente nombra
        # el alias viejo y acá todavía no hay ninguno.
        alias, error = alias_valido(p.conn, p.repo, p.usuario_id, texto)
        if error:
            return error
        datos["alias"] = alias
        _edictos_guardar(p, EDICTOS_CONFIRMAR, datos)
        return _edictos_confirmacion(p.conn, p.repo, p.usuario_id, datos)
    if not edictos.palabras(texto):
        if p.repo.sumar_intento(p.conn, p.usuario_id) >= politicas.INTENTOS_PREGUNTA:
            p.repo.guardar_estado(p.conn, p.usuario_id)
            accion, comando = (_PARA_VOLVER_BUSCAR if datos.get("modo") == "buscar"
                               else _PARA_VOLVER[paso])
            return _pregunta_cancelada(accion, comando)
        return (textos.EDICTOS_SIN_APELLIDOS if paso == EDICTOS_APELLIDOS
                else textos.EDICTOS_SIN_NOMBRES)
    if paso == EDICTOS_APELLIDOS:
        datos["apellidos"] = texto
        _edictos_guardar(p, EDICTOS_NOMBRES, datos)
        return textos.EDICTOS_PREGUNTA_NOMBRES
    datos["nombres"] = texto
    # Ya vigilado se contesta acá, antes de pedir el alias: «nadie tiene que elegir un nombre corto para
    # algo que ya tiene». Compara NORMALIZADO, así que agarra el mismo nombre
    # escrito con otra tilde o en minúscula, que el unique dejaría pasar.
    # Y el unique sigue siendo la red: entre esta pregunta y el `insert` hay
    # tiempo, y la carrera no es argumento contra el chequeo previo —es
    # argumento a favor de mantener la red—.
    if p.repo.ya_vigila_el_nombre(p.conn, p.usuario_id, datos["apellidos"],
                                  datos["nombres"],
                                  excepto=datos.get("seg")):
        p.repo.guardar_estado(p.conn, p.usuario_id)
        return textos.EDICTOS_YA_VIGILADO
    if datos.get("modo") == "cambiar":
        # Lo que vio al confirmar, para compararlo al «sí».
        seg = _seguimiento_en_curso(p.conn, p.repo, p.usuario_id, p.estado)
        datos["busqueda"] = estado_busqueda(seg) if seg else None
    if datos.get("modo") == "activar":
        # El alias se pide antes de la confirmación, y no después del «sí»: así
        # el «sí» confirma todo junto y no queda un nombre vigilado sin alias,
        # que es con lo que el aviso lo va a nombrar.
        _edictos_guardar(p, EDICTOS_ALIAS, datos)
        return textos.EDICTOS_PREGUNTA_ALIAS
    _edictos_guardar(p, EDICTOS_CONFIRMAR, datos)
    return _edictos_confirmacion(p.conn, p.repo, p.usuario_id, datos)


def _edictos_confirmado(p):
    """El "Sí" de la confirmación: activa o cambia el nombre."""
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    datos = _edictos_datos(p.estado)
    repo.guardar_estado(conn, usuario_id)
    if not datos.get("apellidos") or not datos.get("nombres"):
        return textos.BOT_NADA_QUE_CONFIRMAR
    seg = _seguimiento_de_datos(conn, repo, usuario_id, datos)
    quedan, libre = _cupo_edictos(conn, repo, usuario_id)
    if datos.get("modo") == "buscar" and datos.get("otra"):
        # Al «sí» se vuelve a mirar: si mientras tanto se gastó el cupo o
        # hay una búsqueda corriendo, no se aplica y se muestra el estado real.
        if not seg or estado_busqueda(seg) != BUSQUEDA_HECHA:
            return _buscar_edictos_ya(conn, repo, usuario_id, seg, libre) if seg \
                else textos.BOT_NADA_QUE_CONFIRMAR
        if not quedan:
            return _sin_cupo(conn, repo, usuario_id, seg, libre)
        repo.nueva_busqueda_edictos(conn, seg["id"], datos["apellidos"], datos["nombres"])
        _disparar_busqueda()
        return textos.EDICTOS_OTRA_PEDIDA
    if datos.get("modo") == "buscar":
        if seg and _puede_repetir(seg):
            # En el banco, la búsqueda nueva reemplaza a la terminada: los
            # enlaces de la anterior dejan de andar, como al borrar el nombre.
            repo.apagar_edictos(conn, usuario_id, seg["id"])
            seg = None
        if seg:
            return _buscar_edictos_ya(conn, repo, usuario_id, seg, libre)
        # El tope de nombres también cuenta a la búsqueda suelta: es una fila, y
        # queda hasta que la borren. Se vuelve a mirar al «sí» porque entre la
        # pregunta y la respuesta la cuenta pudo llenarse.
        tope = _tope_nombres(conn, repo, usuario_id)
        if tope:
            return tope
        if not quedan:
            return _sin_cupo(conn, repo, usuario_id, seg, libre)
        try:
            repo.activar_edictos(conn, usuario_id, datos["apellidos"],
                                 datos["nombres"], True, solo_busqueda=True)
        except repositorio.TopeDeCambios:
            return tope_de_cambios(conn, repo, usuario_id)
        _disparar_busqueda()
        # Lo mismo que en el alta del seguimiento: con el archivo a
        # medias la búsqueda no arranca, y decir «te escribimos cuando la
        # terminemos» sería prometer algo que hoy no está por pasar.
        if not repo.ventana_edictos_cubierta(conn, _hoy()):
            return textos.BUSCAR_EDICTOS_PEDIDA_SIN_ARCHIVO
        if _busquedas_trabadas(conn, repo, usuario_id):
            return textos.BUSCAR_EDICTOS_PEDIDA_DEMORADA
        return textos.BUSCAR_EDICTOS_PEDIDA
    if datos.get("modo") == "cambiar":
        if not seg:
            return textos.BOT_NADA_QUE_CONFIRMAR
        # Al «sí» se vuelve a mirar el estado: si la búsqueda cambió
        # desde que se mostró la confirmación, no se aplica y se muestra la
        # pantalla del estado real. Con la búsqueda pendiente, que no se puede.
        actual = estado_busqueda(seg)
        if actual == BUSQUEDA_PENDIENTE:
            return _cambio_en_curso(conn, repo, seg)
        if actual != datos.get("busqueda"):
            datos["busqueda"] = actual
            _edictos_guardar(p, EDICTOS_CONFIRMAR, datos)
            return _edictos_confirmacion(conn, repo, usuario_id, datos)
        tope = _edictos_tope(conn, repo, usuario_id)
        if tope:
            return tope
        # Siempre desde hoy: pendiente no llega acá, así que el nombre nuevo
        # mira las publicaciones que salgan a partir de hoy, que es lo que dice
        # la confirmación en los dos estados que quedan.
        repo.cambiar_nombre_edictos(conn, seg["id"], datos["apellidos"],
                                    datos["nombres"], True)
        if datos.get("seguir") and seg.get("solo_busqueda"):
            repo.seguir_ademas_de_buscar(conn, seg["id"])
            return _seguimiento_activado(seg)
        return textos.EDICTOS_CAMBIADO
    # El tope se vuelve a mirar al «sí»: un «Sí» congelado de una alta
    # abierta antes de que la cuenta se llenara no puede crear el tercero, y el
    # tope vive en la puerta pero no solo ahí.
    tope = _tope_nombres(conn, repo, usuario_id)
    if tope:
        return tope
    alias = datos.get("alias")
    if alias and any(v["alias"] == alias
                     for v in repo.nombres_vigilados(conn, usuario_id)):
        # El unique lo rechazaría con una excepción, y eso es un 500 donde hace
        # falta una pregunta: se vuelve a pedir el alias.
        _edictos_guardar(p, EDICTOS_ALIAS, datos)
        return textos.EDICTOS_ALIAS_REPETIDO
    estado = edictos_activar(conn, repo, usuario_id, datos["apellidos"],
                             datos["nombres"], alias=alias)
    if estado == ACTIVADO_TOPE_CAMBIOS:
        return tope_de_cambios(conn, repo, usuario_id)
    return _TEXTO_ACTIVADO[estado]


# Los cuatro estados de una activación. La activación
# decide QUÉ pasó y cada canal dice cómo: el bot habla de «acá» y la web no
# puede, así que la decisión vive una sola vez y el texto, en cada borde.
ACTIVADO, ACTIVADO_SOLO_NUEVAS = "activado", "solo_nuevas"
ACTIVADO_SIN_ARCHIVO, ACTIVADO_DEMORADO = "sin_archivo", "demorado"
# El quinto, y es el de la red: el unique rechazó el nombre porque la
# cuenta ya lo vigila. Entra acá y no en un `except` de cada canal para que la
# decisión siga viviendo una sola vez: el bot y la página del enlace
# dicen lo mismo sin repetir la lógica.
ACTIVADO_YA_VIGILADO = "ya_vigilado"
# Dejó de vigilar un nombre y ya usó los cambios de la ventana.
ACTIVADO_TOPE_CAMBIOS = "tope_cambios"
_TEXTO_ACTIVADO = {
    ACTIVADO: textos.EDICTOS_ACTIVADO,
    ACTIVADO_SOLO_NUEVAS: textos.EDICTOS_ACTIVADO_SOLO_NUEVAS,
    ACTIVADO_SIN_ARCHIVO: textos.EDICTOS_ACTIVADO_SIN_ARCHIVO,
    ACTIVADO_DEMORADO: textos.EDICTOS_ACTIVADO_DEMORADO,
    ACTIVADO_YA_VIGILADO: textos.EDICTOS_YA_VIGILADO,
}


def edictos_activar(conn, repo, usuario_id, apellidos, nombres, alias=None):
    """Activa el seguimiento de un nombre y dice en qué estado quedó.

    La usan el bot y la página del enlace: una sola idea de qué se
    hace al confirmar —cupo, rastreo, disparo, archivo a medias, búsquedas
    trabadas—, y dos maneras de contarlo.

    El alias es opcional: el bot y la web lo piden y lo pasan; sin alias la
    fila toma el que le pone el repositorio.
    """
    quedan, _ = _cupo_edictos(conn, repo, usuario_id)
    con_rastreo = bool(quedan)
    try:
        repo.activar_edictos(conn, usuario_id, apellidos, nombres, con_rastreo,
                             alias=alias)
    except repositorio.YaVigilado:
        # La red del unique, y lo que sube es una excepción SIN DATOS: la de
        # psycopg trae el nombre en su `DETAIL` y no puede llegar a un log (R8).
        return ACTIVADO_YA_VIGILADO
    except repositorio.TopeDeCambios:
        return ACTIVADO_TOPE_CAMBIOS
    if con_rastreo:
        _disparar_busqueda()
    if not con_rastreo:
        return ACTIVADO_SOLO_NUEVAS
    # Con el archivo sin cubrir la ventana se dice acá, en el momento. La tanda deja el rastreo pendiente hasta que el archivo esté
    # completo, y eso puede tardar días: prometerle a la persona «cuando
    # terminemos la búsqueda» sería anunciarle algo que hoy no está por pasar.
    if not repo.ventana_edictos_cubierta(conn, _hoy()):
        return ACTIVADO_SIN_ARCHIVO
    if _busquedas_trabadas(conn, repo, usuario_id):
        return ACTIVADO_DEMORADO
    return ACTIVADO


def _edictos_sobre_busqueda(p):
    """El "Sí" de prender el seguimiento sobre una búsqueda ya pedida."""
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    seg = _seguimiento_en_curso(p.conn, p.repo, p.usuario_id, p.estado)
    repo.guardar_estado(conn, usuario_id)
    if not seg or not seg["solo_busqueda"]:
        return textos.BOT_NADA_QUE_CONFIRMAR
    repo.seguir_ademas_de_buscar(conn, seg["id"])
    return _seguimiento_activado(seg)


def _seguimiento_activado(seg):
    """«Listo», y que el resultado llega aparte si la búsqueda sigue pendiente."""
    if seg["rastreo_pedido_at"] and not seg["rastreo_hecho_at"]:
        return marcado.unir("\n\n", [textos.EDICTOS_SOBRE_BUSQUEDA_ACTIVADO,
                                       textos.EDICTOS_SOBRE_BUSQUEDA_APARTE])
    return textos.EDICTOS_SOBRE_BUSQUEDA_ACTIVADO


def _buscar_edictos_ya(conn, repo, usuario_id, seg, libre):
    """Qué se le contesta a quien pide una búsqueda y ya tiene una.

    Dos estados y dos textos: pedida y todavía sin resolver, donde algo
    va a llegar, y ya resuelta, donde no queda nada que esperar.
    """
    if seg["rastreo_pedido_at"] and not seg["rastreo_hecho_at"]:
        # Pendiente no lleva el ofrecimiento: el aviso está en camino, y
        # ofrecer mandarlo de nuevo sería ofrecer adelantar lo que ya sale.
        return marcado.armar(textos.BUSCAR_EDICTOS_YA_PEDIDA,
                             nombre=_edictos_nombre(seg))
    if not seg["solo_busqueda"]:
        # Con el seguimiento ya activo, no se ofrece prenderlo.
        return _con_volver_a_ver(conn, repo, usuario_id, marcado.armar(
            textos.BUSCAR_EDICTOS_YA_SIGUE, nombre=_edictos_nombre(seg)))
    # SIN CUPO: acá solo se llega con la búsqueda resuelta y el cupo gastado,
    # porque con cupo lo que se ofrece es otra búsqueda y no esta pantalla.
    return _sin_cupo(conn, repo, usuario_id, seg, libre)


def _con_volver_a_ver(conn, repo, usuario_id, texto):
    """El ofrecimiento de mandar de nuevo el enlace, si hay uno que mandar.

    Quien encontró un edicto y perdió el enlace tiene cómo volver a ver lo que
    ya le dimos, en vez de leer solo que su búsqueda está gastada.

    Solo si hay resultado y quedan reenvíos: sin eso el texto ofrecería algo que
    el botón no puede cumplir.
    """
    aviso = repo.ultimo_resultado_edictos(conn, usuario_id)
    if not aviso or aviso["reenvios"] >= politicas.MAX_REENVIOS_ENLACE_EDICTOS:
        return texto
    repo.guardar_estado(conn, usuario_id, eligiendo=EDICTOS_REENVIAR)
    return marcado.unir("\n\n", [texto, textos.BUSCAR_EDICTOS_VOLVER_A_VER])


def _atender_buscar_edictos(p):
    """/buscar_edictos: la búsqueda hacia atrás, sin prender nada.

    Son dos comandos porque son dos pedidos distintos: mirar si ya salió un
    edicto con su nombre y enterarse si sale uno nuevo. Los dos gastan del mismo
    cupo de búsquedas hacia atrás (R8, `_cupo_edictos`), y el texto lo dice antes.
    """
    if not politicas.EDICTOS_ACTIVO:
        return textos.BOT_NO_ENTENDI
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    seg = repo.seguimiento_edictos(conn, usuario_id)
    if p.cmd.argumento == "REENVIAR":
        # Volver a mandar el enlace. No mira el seguimiento: lo que se
        # reenvía es un resultado que ya se entregó, y el aviso es su única
        # condición. Si no hay ninguno —o ya se mandó `MAX_REENVIOS` veces— no se
        # promete nada: la escritura y el chequeo van en la misma sentencia.
        repo.guardar_estado(conn, usuario_id)
        if repo.reenviar_resultado_edictos(
                conn, usuario_id, politicas.MAX_REENVIOS_ENLACE_EDICTOS):
            return textos.EDICTOS_REENVIADO
        return textos.EDICTOS_ENLACE_NUEVO_TOPE
    if p.cmd.argumento:
        # Con argumento es un botón de un aviso viejo («Sí, es este» o «probar
        # otro nombre») que no tiene a qué contestar. Un botón es un mensaje
        # congelado, así que se dice qué pasó.
        repo.guardar_estado(conn, usuario_id)
        return textos.BUSCAR_EDICTOS_BOTON_VIEJO
    quedan, libre = _cupo_edictos(conn, repo, usuario_id)
    if seg is None:
        # Sin fila única puede ser que no haya ninguna o que haya varias: con
        # varias, una búsqueda nueva sería otra fila y el tope de nombres la
        # frena. Elegir a cuál reemplazar sería elegir por la persona.
        tope = _tope_nombres(conn, repo, usuario_id)
        if tope:
            repo.guardar_estado(conn, usuario_id)
            return tope
    if seg and not _puede_repetir(seg):
        # Con cupo, escribir el comando es pedir otra búsqueda. De a una
        # por vez: con la búsqueda pendiente no se ofrece otra, porque el
        # nombre nuevo descartaría en silencio el resultado del anterior.
        if quedan and estado_busqueda(seg) == BUSQUEDA_HECHA:
            _edictos_guardar(p, EDICTOS_APELLIDOS,
                             {"modo": "buscar", "otra": True, "seg": seg["id"]})
            return textos.EDICTOS_PREGUNTA_APELLIDOS
        return _buscar_edictos_ya(conn, repo, usuario_id, seg, libre)
    if not quedan:
        return _sin_cupo(conn, repo, usuario_id, seg, libre)
    _edictos_guardar(p, EDICTOS_APELLIDOS, {"modo": "buscar"})
    return textos.EDICTOS_PREGUNTA_APELLIDOS


def _edictos_apagado(p):
    """El "Sí" de apagar: borra ESE nombre y sus avisos.

    La fila sale del estado: la confirmación la guardó con su
    `eligiendo_id`, así que el «sí» actúa sobre el nombre que la pantalla
    nombró. Sin eso, con dos vigilados borraría el que el estado tuviera.
    """
    seg = _seguimiento_en_curso(p.conn, p.repo, p.usuario_id, p.estado)
    p.repo.guardar_estado(p.conn, p.usuario_id)
    if not seg:
        return textos.BOT_NADA_QUE_CONFIRMAR
    solo_busqueda = seg["solo_busqueda"]
    p.repo.apagar_edictos(p.conn, p.usuario_id, seg["id"])
    # «Quedó desactivado» sería falso para quien nunca activó nada.
    return (textos.BUSCAR_EDICTOS_BORRADO if solo_busqueda
            else textos.EDICTOS_APAGADO)


def _atender_edictos(p):
    """/edictos a secas: cuál de los dos.

    Solo pregunta cuando hay dos caminos. Con el seguimiento activo, o con una
    búsqueda ya pedida, no queda nada que elegir: preguntar sería un paso vacío
    sobre algo que el estado ya contesta. Y con el rastreo gastado, buscar no
    es una opción. Se pregunta exactamente cuando habríamos elegido por la
    persona, que es la misma regla de `BAJA` y de `ALIAS`.
    """
    if not politicas.EDICTOS_ACTIVO:
        return textos.BOT_NO_ENTENDI
    conn, repo, usuario_id = p.conn, p.repo, p.usuario_id
    if repo.cuantos_nombres_vigilados(conn, usuario_id):
        return _atender_vigilar(p)
    if not _cupo_edictos(conn, repo, usuario_id)[0]:
        return _atender_vigilar(p)
    repo.guardar_estado(conn, usuario_id, eligiendo=EDICTOS_CUAL)
    return _nota_prueba(textos.EDICTOS_CUAL)


_ATENCION[comandos.EDICTOS] = _atender_edictos
_ATENCION[comandos.VIGILAR] = _atender_vigilar
_ATENCION[comandos.VER_NOMBRE] = _atender_ver_nombre
_ATENCION[comandos.EDICTOS_EXPEDIENTE] = _atender_edictos_expediente
_ATENCION[comandos.BUSCAR_EDICTOS] = _atender_buscar_edictos


def _atender_borrar_nombre(p):
    """/borrar_nombre: borra el nombre y apaga el seguimiento
    si estaba prendido. No toca los expedientes ni la cuenta. Confirma con
    botones, y es la misma operación que el apagar de siempre (R8).

    **Con varios nombres muestra la lista**: borrar «el nombre» sin
    decir cuál es elegir por la persona, y borrar es lo irreversible. Con
    uno solo no hay nada que elegir y confirma ese directamente.
    """
    if not politicas.EDICTOS_ACTIVO:
        return textos.BOT_NO_ENTENDI
    vigilados = p.repo.nombres_vigilados(p.conn, p.usuario_id)
    if not vigilados:
        p.repo.guardar_estado(p.conn, p.usuario_id)
        return textos.BORRAR_NOMBRE_SIN
    if len(vigilados) > 1:
        return _lista_nombres(p)
    seg = p.repo.nombre_vigilado(p.conn, p.usuario_id, vigilados[0]["id"])
    p.repo.guardar_estado(p.conn, p.usuario_id, eligiendo=EDICTOS_APAGAR,
                          eligiendo_id=seg["id"])
    return _edictos_apagar_confirmar(seg)


_ATENCION[comandos.BORRAR_NOMBRE] = _atender_borrar_nombre


def responder(conn, repo, usuario_id, texto, consultar, suscripcion_id=None,
              enlace_vista=None, enlace_pj=None, refrescar_pj=None,
              enlace_edicto=None,
              explicito=False, enlace_preguntas=None, enlace_privacidad=None, enlace_terminos=None):
    """Devuelve el texto de la respuesta. `consultar(iue)` pega al WS del PJ.

    `suscripcion_id` es para los botones de Telegram: el `callback_data` del
    aviso lleva la suscripción, así que tocar MENOS en el aviso de hace tres
    días actúa sobre ESE expediente y no sobre el último avisado.

    Cuando falta, se mantiene el comportamiento de "el último avisado", que es
    lo que necesita el comando escrito, donde no hay forma de ser preciso.

    `explicito` es True cuando el texto es un comando sin dudas: vino con
    barra, o desde un botón. Solo importa con ALIAS esperando el alias,
    donde "ayuda" escrito a secas es un nombre y "/ayuda" es el comando.

    Quien llama tiene que haber validado la pertenencia. El `callback_data`
    viene del cliente y no es confiable: `telegram/adaptador.py` verifica que
    la suscripción sea del dueño del chat antes de llegar acá.
    """
    cmd = comandos.parsear(texto)
    estado = repo.estado(conn, usuario_id)
    pendiente = confirmacion_vigente(conn, repo, estado)

    p = Pedido(conn, repo, usuario_id, texto, cmd, estado, pendiente,
               consultar, suscripcion_id, enlace_vista, enlace_edicto,
               enlace_pj, refrescar_pj, enlace_preguntas, enlace_privacidad, explicito,
               enlace_terminos=enlace_terminos)

    # --- Una pregunta abierta: la misma regla para todas ---------
    # Con una pregunta abierta, la misma regla para todas:
    # 1. Un comando válido se atiende, y descarta la pregunta.
    # 2. La respuesta válida se reconoce por su forma: el número de la lista o
    # el nombre en "¿de cuál?", sí o no en el alta y las confirmaciones.
    # 3. La primera respuesta inválida dice por qué y repite la pregunta; la
    # segunda deja de preguntar y dice cómo volver a empezar.
    abierta = _que_pregunta(estado, pendiente)

    # Nombre esperando la palabra: todo texto escrito sin barra es el nombre,
    # aunque el parser lo reconozca como comando ("ayuda"). Es la única
    # pregunta donde cualquier palabra es una respuesta válida. Con barra, o
    # desde un botón, es un comando.
    # Pero un comando sin barra no es el nombre: «menos», «mas», «ayuda» o «no»
    # son justo lo que enseñan las preguntas frecuentes. Lo que no es un
    # comando —«gracias», «el de la casa»— sigue siendo el nombre, y una IUE o un
    # número también, para que `alias_valido` los rechace con su texto.
    if (abierta == comandos.ALIAS and estado.get("eligiendo_id") is not None
            and not explicito and cmd.nombre != comandos.ALIAS
            and cmd.nombre in _PUEDE_SER_ALIAS
            and (texto or "").strip()):
        return responder(conn, repo, usuario_id, f"ALIAS {texto.strip()}",
                         consultar, suscripcion_id=suscripcion_id,
                         enlace_vista=enlace_vista, enlace_pj=enlace_pj,
                         enlace_edicto=enlace_edicto,
                         refrescar_pj=refrescar_pj, explicito=True,
                         enlace_preguntas=enlace_preguntas, enlace_privacidad=enlace_privacidad,
                         enlace_terminos=enlace_terminos)

    # /Edictos esperando los apellidos o los nombres: igual que ALIAS, todo
    # texto escrito sin barra es la respuesta, aunque se lea como un comando
    # ("Juzgado" es un apellido). Con barra, o desde un botón, es un comando.
    if abierta in _EDICTOS_ESCRITOS and not explicito and (texto or "").strip():
        return _edictos_escrito(p, abierta)

    # El menú de /edictos no es una pregunta: son dos botones. Cualquier otra
    # cosa lo descarta, así no quedan colgados de la respuesta siguiente.
    if abierta == EDICTOS_MENU and cmd.nombre != comandos.EDICTOS:
        repo.guardar_estado(conn, usuario_id)
        abierta = None

    # Las listas de expedientes y de nombres y sus fichas tampoco: son menús de
    # botones, y lo que la persona escriba con uno abierto no lo contesta. No
    # entran a `_PARA_VOLVER` (un menú no se repite), así que dejarlos abiertos
    # haría reventar el bot con un `KeyError` al segundo texto cualquiera.
    if abierta in (EXPEDIENTES_MENU, EDICTOS_EXPEDIENTE_MENU, EXPEDIENTE_FICHA,
                   NOMBRES_MENU, NOMBRE_FICHA, AYUDA_MENU):
        repo.guardar_estado(conn, usuario_id)
        abierta = None

    # El ofrecimiento de mandar el enlace de nuevo tampoco es una pregunta
    # es un botón al lado de una respuesta. Cualquier otra cosa lo
    # descarta, así no queda colgado del mensaje siguiente.
    if abierta == EDICTOS_REENVIAR and cmd.nombre != comandos.BUSCAR_EDICTOS:
        repo.guardar_estado(conn, usuario_id)
        abierta = None
    # «¿Querés ver cómo está ahora?», lo mismo: sí o no la contestan, cualquier otra cosa la descarta.
    if abierta == VER_AHORA and cmd.nombre not in (comandos.SI, comandos.NO):
        repo.guardar_estado(conn, usuario_id)
        abierta = None

    if cmd.nombre == comandos.BORRAR:
        return _atender_borrar(p)

    # El número mal escrito, solo dentro del flujo. Acá el
    # bot acaba de pedir el número, así que un número mal escrito es un intento
    # de alta y lo que corresponde es el formato con el ejemplo.
    # Fuera de este estado, ese mismo texto contesta como cualquier otro que no
    # es un comando: suponer que un número suelto es un alta es una inferencia
    # nuestra. La pregunta queda abierta y vence sola.
    if abierta == PIDIENDO_IUE and cmd.nombre in (comandos.IUE_INVALIDA,
                                                  comandos.IUE_AMBIGUA):
        return (textos.BOT_IUE_AMBIGUA if cmd.nombre == comandos.IUE_AMBIGUA
                else textos.BOT_IUE_MAL_FORMADA)
    # Lo que no es un número tampoco corta la pregunta: se dice qué esperamos y se sigue esperando, hasta el
    # «Cancelar», un comando o el vencimiento. Ni siquiera se intenta leer como una elección de la lista.
    if abierta == PIDIENDO_IUE and cmd.nombre == comandos.DESCONOCIDO:
        return textos.BOT_ESPERAMOS_EL_NUMERO

    # "2", o el nombre, contestan "¿de cuál?": con la pregunta abierta, el número
    # de la lista o el nombre (sin importar mayúsculas ni tildes) es la elección,
    # igual que tocar el botón, y no un número de expediente mal escrito. No es
    # adivinar: hay una pregunta nuestra guardada.
    if abierta and cmd.nombre in (comandos.DESCONOCIDO, comandos.IUE_INVALIDA):
        eleccion = _eleccion_escrita(conn, repo, usuario_id, estado, texto)
        if eleccion is not None:
            texto_elegido, elegida_id = eleccion
            return responder(conn, repo, usuario_id, texto_elegido, consultar,
                             suscripcion_id=elegida_id,
                             enlace_vista=enlace_vista, enlace_pj=enlace_pj,
                             enlace_edicto=enlace_edicto,
                             refrescar_pj=refrescar_pj, explicito=True,
                             enlace_preguntas=enlace_preguntas, enlace_privacidad=enlace_privacidad,
                         enlace_terminos=enlace_terminos)
        return _respuesta_invalida(p, abierta)

    # SI y NO contestan las preguntas de sí o no; cualquier otro comando
    # descarta la pregunta, y así tampoco quedan botones colgados.
    contesta = cmd.nombre in (comandos.SI, comandos.NO) and abierta in _SI_O_NO
    if abierta and not contesta:
        repo.guardar_estado(conn, usuario_id)
        p.pendiente = None

    return _ATENCION.get(cmd.nombre, _sin_comando)(p)


# --- El interruptor de edictos -----------------------------------------------
# `politicas.EDICTOS_ACTIVO` prende las preguntas de edictos en `/faqs`. El
# interruptor no puede ser solo el texto: prendido sin que el seguimiento
# exista, la página y el bot ofrecen algo que el bot no sabe hacer. La funcionalidad manda sobre el interruptor, y no al revés: con el
# interruptor prendido y algo faltante, el proceso no arranca.
# Va acá porque todo proceso que muestra la FAQ importa este módulo: la web,
# que es la única que la muestra. Un test lo exige, porque un proceso nuevo que la mostrara sin pasar
# por acá se saltearía el guardia sin que nada falle.
# Lo que no cubre, para que no se lea de más: verifica que exista el módulo del
# seguimiento, que exista el comando y que el parser lo reconozca. No puede
# verificar que la sesión lo atienda bien ni que la web tenga su panel: eso lo
# ejercen los tests de la sesión y de la web.
def faltantes_de_edictos():
    """Lo que falta para que se pueda ofrecer el seguimiento de edictos."""
    faltan = []
    if importlib.util.find_spec("edictos") is None:
        faltan.append("el módulo `edictos`, que lee las publicaciones")
    if not hasattr(comandos, "EDICTOS"):
        faltan.append("el comando EDICTOS en `bot/comandos.py`")
    # Sin la barra: es la forma que llega al núcleo, porque la saca el adaptador
    # (`telegram.adaptador.normalizar_comando`).
    elif comandos.parsear("edictos").nombre != comandos.EDICTOS:
        faltan.append("que el parser reconozca /edictos")
    if not hasattr(comandos, "BUSCAR_EDICTOS"):
        faltan.append("el comando BUSCAR_EDICTOS en `bot/comandos.py`")
    elif comandos.parsear("buscar_edictos").nombre != comandos.BUSCAR_EDICTOS:
        faltan.append("que el parser reconozca /buscar_edictos")
    if not hasattr(comandos, "VIGILAR"):
        faltan.append("el comando VIGILAR en `bot/comandos.py`")
    elif comandos.parsear("buscar").nombre != comandos.VIGILAR:
        faltan.append("que el parser reconozca /buscar")
    # Las preguntas dicen cuántos días de publicaciones guardamos: con la
    # ventana sin fijar, ese número no está decidido (R8).
    if not politicas.VENTANA_EDICTOS_FIJADA:
        faltan.append("la ventana del archivo de edictos, fijada con su origen")
    return faltan


if politicas.EDICTOS_ACTIVO and faltantes_de_edictos():
    raise RuntimeError(
        "politicas.EDICTOS_ACTIVO está prendido y el seguimiento de edictos no "
        "está completo. Falta: " + "; ".join(faltantes_de_edictos()))

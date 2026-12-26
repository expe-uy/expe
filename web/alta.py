"""
Alta web: la puerta de entrada de la web.

Sin esto el sistema hace todo menos lo primero, que es que alguien se pueda
dar de alta. El correo entrante no se parsea.

Las reglas NO se reimplementan acá: el formato de IUE y sus variantes salen de
`bot/comandos.py` y `scripts/`, los estados del expediente y el tope de 3
salen de `bot/sesion.py`, y el alias automático sale de `bot/repositorio.py`.
Este módulo es un adaptador, no una segunda versión del bot.

Nada se escribe en las tablas reales hasta que se verifica el mail. Si el alta
creara usuario y destino de entrada, cualquiera podría ocupar la casilla de
otro y dejarla inutilizable para su dueño.

Y nada se le pregunta al poder judicial hasta que se verifica el mail
(contra la automatización). Si el formulario consultara al PJ con cada número
antes de pedir nada, un programa podría recorrer números de expediente usando
nuestro servidor, con nuestro User-Agent, y ver sede, fecha y principio de
carátula de cada uno. Lo que está en juego no es el fragmento, que el PJ
muestra entero a cualquiera, sino que nosotros seamos el scraper. Así, cada
consulta le cuesta a quien la pide una casilla real y
un clic, y además pasa por el tope global de `topes.py`.

El orden en la web:

1. El formulario pide dirección y número, validado solo el formato.
2. Sale el mail de verificación, que dice que todavía no buscamos.
3. Con el link, la consulta al PJ y los tres pasos de reconocimiento.
4. La confirmación, que recién ahí escribe en las tablas reales.

El bot consulta antes y no es otro criterio: en los dos canales se consulta
después de probar el canal, y en Telegram el canal queda probado con el primer
mensaje.
"""

import errores
import fechas
import juzgados
import logging
import re
import secrets
import time
from datetime import datetime, timedelta

import psycopg
from flask import Blueprint, abort, g, redirect, render_template, request

import archivo_edictos
import ataques
import codigos_inicio
import registro_busquedas
from worker import reglas
import edictos
import edictos_sin_cuenta
import metricas
import politicas
import prueba_de_trabajo
import textos
import topes
from bot import comandos, sesion
from bot import repositorio as bot_repo
from scripts import consulta_expedientes as pj
from sender import transporte as mod_transporte
from web import repositorio as repo

log = logging.getLogger("web.alta")

# El plazo vive en politicas.py, que es de donde lo toma también el barrido.
HORAS_VERIFICACION = politicas.HORAS_VERIFICACION_ALTA

# Contadores diarios agregados, sin datos de nadie. Sirven para revisar los
# plazos más adelante con números en vez de con intuición.
PEDIDAS, CONFIRMADAS = metricas.ALTAS_PEDIDAS, metricas.ALTAS_CONFIRMADAS

def _clase_del_error(error):
    """De lo que SES contestó, solo el código o la clase: el mensaje entero puede repetir la dirección (un log es almacenamiento)."""
    texto = str(error or "")
    m = re.match(r"\s*([A-Z][A-Za-z0-9]{2,})\s*(?:[:(]|$)", texto) or re.search(r"\b(\d{3})\b", texto)
    return m.group(1) if m else "sin código"


# Chequeo de forma, no de existencia. Quien valida de verdad es el mail que
# mandamos: si la dirección no existe, el link no se usa nunca.
# La parte local no puede traer `[ ] < >,;: " \\`: con ellos una dirección se leería como el enlace `[x](url)@…` de las páginas que la repiten.
RE_EMAIL = re.compile(r"^[^@\s\[\]()<>,;:\"\\]+@[^@\s.\[\]()<>,;:\"\\]+\.[^@\s\[\]()<>,;:\"\\]+$")
_SIGNO_QUE_NO_VA = re.compile(r"[\[\]()<>,;:\"\\]")


def error_del_correo(email):
    """Qué le falta a una dirección que `RE_EMAIL` no acepta, para decírselo a la persona en vez de «revisala».

    Va de lo más visible a lo más fino. Lo que queda al final, con una sola @, sin espacios ni signos y con algo de
    cada lado, solo puede fallar en `RE_EMAIL` porque después de la @ no hay «nombre, punto y algo»: el servicio está
    incompleto. Llamarla con una dirección que `RE_EMAIL` acepta no tiene sentido."""
    if not email:
        return textos.ALTA_EMAIL_VACIO
    if re.search(r"\s", email):
        return textos.ALTA_EMAIL_CON_ESPACIO
    arrobas = email.count("@")
    if arrobas == 0:
        return textos.ALTA_EMAIL_SIN_ARROBA
    if arrobas > 1:
        return textos.ALTA_EMAIL_VARIAS_ARROBAS
    if _SIGNO_QUE_NO_VA.search(email):
        return textos.ALTA_EMAIL_INVALIDO
    usuario, servicio = email.split("@")
    if not usuario:
        return textos.ALTA_EMAIL_SIN_USUARIO
    if not servicio:
        return textos.ALTA_EMAIL_SIN_SERVICIO
    return textos.ALTA_EMAIL_SERVICIO_INCOMPLETO


def motivo_de_la_prueba(conectar, form, ahora):
    """None si el pedido trae la prueba de trabajo bien resuelta (y la gasta); si no, el texto que dice por qué no salió."""
    with conectar() as conn:
        motivo = prueba_de_trabajo.verificar(conn, form.get("desafio"), form.get("solucion"), ahora)
        if motivo:
            metricas.contar(conn, ahora.date(), metricas.PRUEBA_TRABAJO_RECHAZADA)
    if not motivo:
        return None
    return {prueba_de_trabajo.FALTA: textos.ALTA_PT_SIN_JS,
            prueba_de_trabajo.VENCIDA: textos.ALTA_PT_VENCIDA}.get(motivo, textos.ALTA_PT_INVALIDA)


def _parece_programa(form, ahora=None):
    """Campo trampa lleno, o el formulario mandado demasiado rápido.

    Contra programas ingenuos, y nada más. El campo trampa está
    escondido: una persona no lo ve y un programa que llena todo lo llena. La
    hora viaja en el formulario y se puede falsificar, así que frena a los
    ingenuos y no a uno escrito para esto.

    Sin hora, o con una hora que no es un número o que está en el futuro,
    también se frena: un formulario guardado sin la hora vuelve a mostrarse
    con ella y el segundo intento pasa.
    """
    # Devuelve qué filtro lo frenó, como la clave de su métrica, o None: cada
    # filtro se cuenta aparte.
    if (form.get("sitio") or "").strip():
        return metricas.ALTAS_FRENADAS_TRAMPA
    try:
        desde = int(form.get("desde") or "")
    except ValueError:
        return metricas.ALTAS_FRENADAS_SIN_HORA
    transcurrido = (time.time() if ahora is None else ahora) - desde
    if transcurrido < 0:
        return metricas.ALTAS_FRENADAS_SIN_HORA
    if transcurrido < politicas.SEGUNDOS_MINIMOS_FORMULARIO:
        return metricas.ALTAS_FRENADAS_RAPIDO
    return None


def _datos_del_expediente(sesion_pj, iue):
    """Consulta al PJ reusando `consultar_iue`, que ya prueba las variantes de
    formato de IUE, y normaliza con el núcleo.

    La normalización es del núcleo, y la web y Telegram llaman a lo mismo:
    con una por adaptador, uno solo tendría la traducción.
    """
    # Con el plazo de una consulta interactiva: del otro lado hay alguien
    # que tocó un botón.
    return sesion.datos_del_expediente(
        lambda i: pj.consultar_iue(sesion_pj, pj.EP_IUE, i,
                                   timeout=politicas.SEGUNDOS_ESPERA_LECTURA),
        iue)


def crear_blueprint(conectar, sesion_pj, transporte, remitente, base_url,
                    limitar_ip, mensaje, despachar=None):
    bp = Blueprint("alta", __name__)

    @bp.app_context_processor
    def _desde_formulario():
        # La hora en que se armó el formulario, cada vez que se muestra.
        # Un desafío NUEVO por cada vez que el formulario de la búsqueda por nombre se muestra (la plantilla lo pide por nombre).
        return {"desde_formulario": int(time.time()), "desafio_pow": prueba_de_trabajo.nuevo_desafio}

    def _t(de_hoy, con_resultado_primero):
        """El texto del alta: con «resultado primero» prendido, la variante `_RP` (la persona ya vio el resultado); con la llave apagada, la variante sin resultado previo.
        Los DOS se nombran a la vista (no por `getattr`): el inventario de textos busca los usos por nombre y uno armado a mano parecería huérfano."""
        return con_resultado_primero if politicas.ALTA_RESULTADO_PRIMERO else de_hoy

    def _info(datos):
        # El mismo bloque que manda el bot, sin el título: acá el título es el
        # `<h1>` de la pantalla. Y la misma dirección, de la misma función.
        with conectar() as conn:
            direccion = sesion.direccion_de_sede(conn, datos.get("sede"))
        return sesion.info_encontrado(datos, fechas.corta(datos["ultimo_mov_at"]),
                                      direccion)

    def _con_el_maximo(conn, email):
        """«Ya estás siguiendo el máximo», con la puerta a «Tus expedientes»: quien llegó acá abrió el enlace de su correo,
        así que la dirección es suya. El enlace es una credencial: no se loguea. Sin él, la pantalla sale igual."""
        cuenta = None
        try:
            vence = datetime.now(politicas.TZ) + timedelta(days=politicas.TOKEN_VISTA_DIAS)
            usuario_id = repo.usuario_de_email(conn, email)
            cuenta = f"/m/{bot_repo.token_de_cuenta(conn, usuario_id, vence, minimo_dias=politicas.DIAS_MINIMOS_ENLACE_CUENTA)}"
        except Exception as e:
            log.warning("alta: no se pudo emitir el enlace a la cuenta: %s", type(e).__name__)
        return mensaje(textos.ALTA_TOPE_TITULO, textos.ALTA_TOPE, 409, cuenta=cuenta)

    def _ya_en_el_tope(conn, email):
        """True si esa dirección ya sigue el máximo de expedientes.

        Se pregunta con la dirección ya probada, al abrir el enlace del
        correo. Antes del correo sería un oráculo: cualquiera con la dirección
        de otro averiguaría si sigue el máximo. Y se pregunta
        antes de consultar al PJ, para que nadie haga el recorrido entero y se
        entere al final. El chequeo de la confirmación queda como respaldo
        para dos confirmaciones simultáneas, y el trigger como la autoridad.
        """
        usuario_id = repo.usuario_de_email(conn, email)
        return (usuario_id is not None
                and len(bot_repo.suscripciones(conn, usuario_id))
                >= politicas.TOPE_EXPEDIENTES)

    def _reofrecer(pendiente, token):
        """El enlace venció: se reofrece el mismo expediente en un clic, y el
        correo nuevo vuelve a la misma dirección. Vencido no es una pared.

        Todas las entradas pasan por acá: abrir el enlace vencido, o tocar un
        botón de una pantalla abierta antes de que venciera. Un mensaje sin
        botón que dijera «Te mandamos uno nuevo» sin mandar ningún correo
        afirmaría una acción que el sistema no hizo.
        """
        return render_template(
            "alta_confirmar.html", textos=textos, email=pendiente["email"],
            iue=pendiente["iue"], accion="/alta", ocultos=True,
            token_previo=token, titulo=textos.VERIFICAR_VENCIDO_TITULO,
            info=textos.VERIFICAR_VENCIDO,
            boton=textos.VERIFICAR_VENCIDO_BOTON,
            # Sin la hora, el filtro contra programas frenaba el primer toque de este botón y el correo no salía.
            desde=int(time.time()) - politicas.SEGUNDOS_MINIMOS_FORMULARIO), 410

    def _ya_hecho():
        """El enlace ya se usó. El mismo «Listo, ya está», con «ya quedó hecho» y sin el correo ni el número (no se guardan)."""
        return render_template("alta_listo.html", textos=textos, email="", iue="", enlace_expediente=None, ya_hecho=True)

    def _pendiente_vigente(token):
        """(pendiente, None), o (None, la respuesta que explica por qué no).

        Todos los pasos después del mail cuelgan del mismo token: el número y
        la dirección salen de la fila, no de campos que viajan en el
        formulario, así que nada de lo que la persona está confirmando viene
        del cliente.
        """
        with conectar() as conn:
            pendiente = repo.alta_pendiente(conn, token)
        if pendiente is None:
            return None, mensaje(textos.LINK_INVALIDO_TITULO,
                                 textos.ALTA_LINK_INVALIDO, 404)
        if pendiente.get("usado_at") is not None:
            return None, _ya_hecho()
        if pendiente["vence_at"] < datetime.now(politicas.TZ):
            return None, _reofrecer(pendiente, token)
        return pendiente, None

    # Las puertas de la web: el GET de `/alta` manda a la portada si no hay ningún medio prendido (ni
    # `ALTA_WEB_ACTIVA` ni `BOT_PUBLICO`). Solo el GET redirige, que es por donde se entra. El POST sigue
    # atendiendo, por dos motivos:
    # 1. **Un formulario abierto en otra pestaña.** Quien lo tenga y apriete
    # completa su alta; con el POST redirigiendo perdería lo que escribió sin
    # ninguna explicación.
    # 2. **Sus defensas no cambian** —el pendiente por dirección, el campo
    # trampa, el tiempo mínimo y los topes globales— así que un POST suelto
    # está igual de acotado, y el código y sus tests siguen corriendo.
    # `/alta/verificar/<token>` y lo que cuelga de ella siguen vivos: los
    # correos ya mandados tienen que seguir funcionando, y esa verificación es
    # de un pedido que ya se hizo.
    def _medios(puerta):
        """Por dónde se puede recibir el aviso, según las dos llaves. «ambos»: la página pregunta; «telegram»:
        solo el bot (`BOT_PUBLICO` sin `ALTA_WEB_ACTIVA`); «correo»: el formulario por correo (incluido el caso de
        ninguna llave, que es el de los tests y el del POST con error). `puerta` es el nombre de la puerta para el
        `start` del bot, nunca un dato de nadie (R8)."""
        if politicas.BOT_PUBLICO and politicas.ALTA_WEB_ACTIVA:
            modo = "ambos"
        elif politicas.BOT_PUBLICO:
            modo = "telegram"
        else:
            modo = "correo"
        return {"modo": modo, "bot_url": textos.bot_telegram_url(puerta)}

    def _medios_con_codigo(medios, accion, campos):
        """Con `EXPE_INICIO_CON_CODIGO` prendida, el botón de Telegram es un formulario que POSTea a `accion` con lo ya validado. La
        búsqueda NO crea nada: el código nace recién cuando la persona toca el botón. Sin la llave, o sin el bot entre los medios, queda el
        enlace de siempre (`start=expediente` / `start=edictos`)."""
        if not politicas.INICIO_CON_CODIGO or medios["modo"] not in ("ambos", "telegram"):
            return medios
        return {**medios, "codigo_accion": accion, "codigo_campos": campos}

    def _ir_al_bot(puerta, crear):
        """Redirige al bot con el código de un solo uso, o al enlace común si no se pudo (el código es una comodidad, no un paso que frene).
        Nada de esto se loguea: ni el código ni el dato (R8)."""
        if not politicas.INICIO_CON_CODIGO:
            abort(404)
        codigo = None
        try:
            with conectar() as conn:
                codigo = crear(conn, datetime.now(politicas.TZ))
        except Exception as e:
            log.warning("alta: no se pudo crear el código de inicio: %s", type(e).__name__)
        destino = textos.bot_telegram_url(codigos_inicio.PREFIJO + codigo if codigo else puerta)
        return redirect(destino, code=303)

    def _medios_de_edictos():
        """Los medios del paso siguiente de la búsqueda de edictos. Con las dos puertas apagadas «correo» sería un formulario que POSTea a una ruta que no existe
        (`_edictos_correo_abierto`): en ese caso no hay ningún medio y la página muestra el resultado y nada más."""
        medios = _medios("edictos")
        if medios["modo"] == "correo" and not _edictos_correo_abierto():
            medios = {**medios, "modo": "ninguno"}
        return medios

    @bp.get("/alta")
    def formulario():
        if not (politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO):
            return redirect("/", code=303)
        return render_template("alta.html", textos=textos, email="", iue="",
                               medios=_medios("expediente"),
                               resultado_primero=politicas.ALTA_RESULTADO_PRIMERO)

    @bp.post("/alta/buscar")
    def buscar_primero():
        """«RESULTADO PRIMERO»: el expediente se busca ANTES de pedir el correo, y no se guarda nada.

        Detrás de `ALTA_RESULTADO_PRIMERO`, apagado en producción: sin la llave esta ruta no existe. Va por POST y sin el
        número en la dirección, así que no hay una página por expediente que un buscador o un registro de accesos
        guarde. No escribe nada de lo buscado: ni el número, ni el resultado, ni una métrica que los lleve; solo suben
        contadores por hora y por día que cuentan cuántas veces (`topes`, `metricas`). Y no gasta el tope de las cuentas.
        """
        if not politicas.ALTA_RESULTADO_PRIMERO:
            abort(404)
        # SIN `limitar_ip`: ese tope en memoria, de 10 por hora y por proceso, protege
        # lo que MANDA CORREO (pedir el aviso, abrir el enlace, confirmar). Una búsqueda no manda nada y ya tiene su cupo propio y su tope
        # por IP en la base (`topes.permitir_consulta_sin_cuenta`), que sobreviven a un reinicio: contarla acá haría que un familiar o una
        # oficina que busca varias veces desde una conexión viera «Esperá un momento» sin haber dejado ningún correo.
        iue_cruda = (request.form.get("iue") or "").strip()

        def _volver(error, codigo=400, titulo=None, campo="iue"):
            return render_template(
                "alta.html", textos=textos, error=error, titulo_error=titulo,
                email="", iue=iue_cruda, medios=_medios("expediente"),
                resultado_primero=True, campo_error=campo), codigo

        encontradas = comandos.iues_en(iue_cruda)
        if len(encontradas) > 1:
            return _volver(textos.BOT_IUE_AMBIGUA)
        if not encontradas:
            return _volver(textos.ALTA_IUE_MAL_FORMADA)
        iue = encontradas[0]

        frenada = _parece_programa(request.form)
        if frenada:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(), frenada)
            return _volver(textos.ALTA_FRENADA, campo=None)

        ahora = datetime.now(politicas.TZ)
        huella = topes.huella_ip(request.remote_addr or "?", ahora)
        with conectar() as conn:
            # Mira y no gasta: con el PJ caído no se le cobra el cupo a la persona ni sube la métrica. Se gasta abajo, con la respuesta.
            if topes.mirar_consulta_sin_cuenta(conn, huella, topes.EXPEDIENTE, ahora) is not None:
                # Un solo texto para los dos topes: decir cuál se alcanzó le diría a un programa cómo repartirse.
                return mensaje(textos.ALTA_RP_TOPE_TITULO, textos.ALTA_RP_TOPE_EXPEDIENTE, 429)
        try:
            datos = _datos_del_expediente(sesion_pj, iue)
        except Exception as e:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(),
                                metricas.PEDIDOS_PJ, getattr(e, "pedidos", 1))
            log.warning("alta (resultado primero): el PJ no respondió: %s", type(e).__name__)
            return mensaje(textos.ALTA_CONSULTAS_TOPE_TITULO,
                           textos.ALTA_RP_PJ_SIN_RESPUESTA, 503)
        with conectar() as conn:
            topes.gastar_consulta_sin_cuenta(conn, huella, topes.EXPEDIENTE, ahora)
            metricas.contar(conn, datetime.now(politicas.TZ).date(),
                            metricas.PEDIDOS_PJ, datos.get("pedidos", 1))
            sesion.contar_fechas_ilegibles(conn, datos)
            direccion = sesion.direccion_de_sede(conn, datos.get("sede"))
        if not sesion.estado_ok(datos["estado"]):
            if sesion.estado_reserva(datos["estado"]):
                return _volver(f"{textos.BOT_RESERVA}\n\n{textos.ALTA_BUSCAR_OTRO}",
                               409, textos.ALTA_RESERVA_TITULO)
            # Un solo aviso arriba del campo (el número escrito y qué hacer); el campo conserva lo escrito y queda marcado como erróneo.
            return _volver(textos.ALTA_NO_ENCONTRADO_AVISO.format(iue=iue), 404)
        ultimo = datos.get("ultimo_mov_at")
        return render_template(
            "alta_resultado.html", textos=textos, iue=datos.get("iue") or iue,
            medios=_medios_con_codigo(_medios("expediente"), "/alta/telegram", {"iue": iue}),
            # La ficha (número, juzgado, último movimiento con el año completo) y la carátula con los nombres tapados y el tipo de juicio; entera, recién con el correo verificado. Sin texto de decretos (R2)
            **dict(zip(("caratula", "tipo_juicio"), textos.caratula_tapada(sesion._caratula(datos.get("caratula"))))),
            juzgado="\n".join(filter(None, (juzgados.nombre_legible(datos.get("sede")), direccion))),
            # El formato de fechas es UNO para la persona (`fechas.corta`, dd/mm/aaaa, con el año completo)
            ultimo=fechas.corta(ultimo),
            sin_movimientos=not ultimo and datos.get("movimientos_ws") == 0)

    @bp.post("/alta")
    def pedir():
        """Dirección y número, y sale el mail. Sin consultar al PJ."""
        limitar_ip()
        email = (request.form.get("email") or "").strip().lower()
        iue_cruda = (request.form.get("iue") or "").strip()

        def _volver(error, campo="iue"):
            return render_template("alta.html", textos=textos, error=error,
                                   email=email, iue=iue_cruda,
                                   medios=_medios("expediente"), campo_error=campo), 400

        if not RE_EMAIL.match(email):
            return _volver(error_del_correo(email), campo="email")

        # Misma regla que el bot, y por el mismo motivo: en un formulario el
        # copiado y pegado desde un PDF es todavía más probable.
        encontradas = comandos.iues_en(iue_cruda)
        if len(encontradas) > 1:
            return _volver(textos.BOT_IUE_AMBIGUA)
        if not encontradas:
            return _volver(textos.ALTA_IUE_MAL_FORMADA)
        iue = encontradas[0]

        # No se descarta en silencio. Quien llenó rápido de verdad, o a quien el
        # navegador le completó el campo escondido, tiene que enterarse de que
        # el pedido no salió: si no, espera un mail que no existe.
        frenada = _parece_programa(request.form)
        if frenada:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(), frenada)
            return _volver(textos.ALTA_FRENADA, campo=None)

        sin_prueba = motivo_de_la_prueba(conectar, request.form, datetime.now(politicas.TZ))
        if sin_prueba:
            return _volver(sin_prueba, campo=None)

        token = secrets.token_urlsafe(32)
        ahora = datetime.now(politicas.TZ)
        with conectar() as conn:
            # Barrido oportunista, además del periódico: si una fila ya venció
            # no tiene por qué seguir bloqueando ni existiendo.
            repo.borrar_altas_vencidas(conn, ahora)
            # Un pendiente vigente por dirección. Sin esto el formulario sirve
            # para bombardear una casilla ajena aunque nadie confirme nada.
            ya_pedido = repo.pendiente_vigente(conn, email, ahora)
            if ya_pedido:
                return _reenviar(conn, ya_pedido, email, ahora)
            # Tope global de mails de verificación por hora: contra
            # un programa repartido en muchas IPs y muchas casillas. Va después
            # del pendiente vigente, para que insistir con la misma dirección
            # no lo gaste.
            if not topes.permitir_mail(conn, topes.MAILS_VERIFICACION,
                                       politicas.MAX_MAILS_VERIFICACION_HORA,
                                       metricas.TOPE_MAILS_VERIFICACION):
                return mensaje(textos.ALTA_MAILS_TOPE_TITULO,
                               textos.ALTA_MAILS_TOPE, 503)
            repo.crear_alta_pendiente(
                conn, token, email, iue,
                ahora + timedelta(hours=HORAS_VERIFICACION))
            metricas.contar(conn, ahora.date(), PEDIDAS)
            # Si esto es el reintento de uno vencido, el viejo ya no sirve.
            previo = (request.form.get("token_previo") or "").strip()
            if previo:
                repo.borrar_alta_pendiente(conn, previo)

        # No pasa por la cola de `envios`: todavía no hay suscripción de la
        # cual colgar el envío. Es la única excepción a la separación entre el
        # envío y la consulta, y está acotada a este flujo.
        r = _mandar_verificacion(email, token, False)
        if not r.ok:
            # NO se anuncia como enviado: un "revisá tu mail" dejaría a la
            # persona esperando un correo que no existe, y del lado de ella
            # es idéntico a uno que tardó.
            #
            # Y el pendiente se borra, para que pueda reintentar: si quedara,
            # quedaría bloqueando la dirección por un
            # fallo nuestro.
            log.warning("verificación no salió para el dominio %s: %s", email.rpartition("@")[2], _clase_del_error(r.error))
            with conectar() as conn:
                repo.borrar_alta_pendiente(conn, token)
            # «Probar de nuevo» manda el mismo pedido: el número, la dirección y la hora del formulario que ya pasó el
            # filtro contra programas (con la hora de ahora, un segundo toque rápido se frenaría).
            return mensaje(textos.ALTA_NO_SALIO_TITULO,
                           textos.ALTA_NO_SALIO, 502,
                           reintentar={"accion": "/alta", "campos": (
                               ("iue", iue), ("email", email), ("desde", request.form.get("desde") or ""))})

        return _enviado(email)

    def _mandar_verificacion(email, token, de_edictos, hay=False):
        """El correo de confirmación, el primero y los reenvíos: el mismo enlace y el mismo texto."""
        if not de_edictos:
            asunto = textos.ASUNTO_VERIFICACION
            cuerpo = _t(textos.CUERPO_VERIFICACION, textos.CUERPO_VERIFICACION_RP).format(
                link=f"{base_url.rstrip('/')}/alta/verificar/{token}")
        else:
            link = f"{base_url.rstrip('/')}/edictos/alta/verificar/{token}"
            if hay:
                asunto, cuerpo = textos.EDICTOS_DETALLE_ASUNTO, textos.CUERPO_VERIFICACION_EDICTOS_DETALLE.format(link=link + "/detalle")
            else:
                asunto = textos.ASUNTO_VERIFICACION_EDICTOS
                cuerpo = _t(textos.CUERPO_VERIFICACION_EDICTOS, textos.CUERPO_VERIFICACION_EDICTOS_RP).format(link=link)
        cuerpo = _con_la_cuenta(email, cuerpo)
        return transporte.enviar(mod_transporte.armar_mensaje_simple(remitente, email, asunto, cuerpo))

    def _con_la_cuenta(email, cuerpo):
        """Si la dirección ya tiene cuenta, el correo suma el enlace para entrar. Solo cambia el correo, nunca la pantalla.
        El enlace es una credencial: no se loguea. Si no se puede emitir, el correo sale igual."""
        try:
            with conectar() as conn:
                usuario_id = repo.usuario_de_email(conn, email)
                if usuario_id is None:
                    return cuerpo
                token = bot_repo.token_de_cuenta(conn, usuario_id, None)
        except Exception as e:
            log.warning("alta: no se pudo emitir el enlace a la cuenta: %s", type(e).__name__)
            return cuerpo
        extra = textos.CUERPO_VERIFICACION_YA_TENES_CUENTA.format(link=f"{base_url.rstrip('/')}/m/{token}")
        antes = "Si no lo pediste"
        return cuerpo.replace(antes, f"{extra}\n\n{antes}", 1)

    def _enviado(email, hay=False, aviso=None, codigo=200):
        """La pantalla de «enviado», con el botón que vuelve a mandar el correo."""
        return mensaje(textos.ALTA_PEDIDA_TITULO, textos.ALTA_PEDIDA_A.format(email=email) + "\n\n" + textos.ALTA_PEDIDA, codigo, aviso=aviso,
                       reenviar=(("email", email), ("hay", "1" if hay else "")))

    def _reenviar(conn, pendiente, email, ahora, hay=False):
        """Vuelve a mandar el enlace del pedido que ya está esperando, sin crear otro."""
        tope = topes.permitir_reenvio(conn, email, ahora)
        if tope:
            return _enviado(email, hay, textos.ALTA_REENVIO_PRONTO if tope == topes.PRONTO else textos.ALTA_REENVIO_DIA, 429)
        if not topes.permitir_mail(conn, topes.MAILS_VERIFICACION, politicas.MAX_MAILS_VERIFICACION_HORA,
                                   metricas.TOPE_MAILS_VERIFICACION):
            topes.devolver_reenvio(conn, email, ahora)
            return mensaje(textos.ALTA_MAILS_TOPE_TITULO, textos.ALTA_MAILS_TOPE, 503)
        de_edictos = pendiente["iue"] is None
        r = _mandar_verificacion(email, pendiente["token"], de_edictos, hay and de_edictos)
        if not r.ok:
            log.warning("reenvío de verificación no salió para el dominio %s: %s",
                        email.rpartition("@")[2], _clase_del_error(r.error))
            topes.devolver_reenvio(conn, email, ahora)
            return mensaje(textos.ALTA_NO_SALIO_TITULO, textos.ALTA_NO_SALIO, 502,
                           reintentar={"accion": "/alta/reenviar",
                                       "campos": (("email", email), ("hay", "1" if hay else ""))})
        return _enviado(email, hay, textos.ALTA_REENVIADO)

    @bp.post("/alta/reenviar")
    def reenviar():
        """El botón «Volver a mandar el correo», de las dos altas."""
        limitar_ip()
        email = (request.form.get("email") or "").strip().lower()
        if not RE_EMAIL.match(email):
            return redirect("/", code=303)
        ahora = datetime.now(politicas.TZ)
        with conectar() as conn:
            repo.borrar_altas_vencidas(conn, ahora)
            pendiente = repo.pendiente_vigente(conn, email, ahora)
            if pendiente is None:
                return mensaje(textos.ALTA_SIN_PEDIDO_TITULO, textos.ALTA_SIN_PEDIDO, 410)
            return _reenviar(conn, pendiente, email, ahora, request.form.get("hay") == "1")

    @bp.get("/alta/verificar/<token>")
    def verificar_confirmar(token):
        limitar_ip()
        with conectar() as conn:
            pendiente = repo.alta_pendiente(conn, token)
        if pendiente is None:
            # Pasó la gracia y ya no guardamos el pedido. Tampoco es una
            # pared: se muestra el formulario, aunque haya que tipear.
            return render_template("alta.html", textos=textos, email="", iue="",
                                   error=textos.VERIFICAR_VENCIDO_SIN_DATOS), 410
        if pendiente.get("usado_at") is not None:
            return _ya_hecho()
        if pendiente["vence_at"] < datetime.now(politicas.TZ):
            return _reofrecer(pendiente, token)
        # Con el máximo ya alcanzado se dice acá, apenas se abre el enlace, y
        # sin borrar el pedido: un escáner de correo que abre el enlace solo no
        # puede consumirlo. Lo libera la búsqueda, que es un POST.
        with conectar() as conn:
            if _ya_en_el_tope(conn, pendiente["email"]):
                return _con_el_maximo(conn, pendiente["email"])
        # El enlace lleva directo a la página del expediente: probar el canal es abrir este enlace, y desde acá se ve lo
        # que expe hace. Un escáner de correo que lo abre solo gasta una consulta, con los mismos topes que una persona,
        # y no suscribe a nadie: suscribirse es el POST del «Sí».
        return _mostrar_expediente(token, pendiente)

    @bp.post("/alta/verificar/<token>/buscar")
    def buscar(token):
        """Atiende el botón «Ver mi expediente» de una pantalla de confirmación que quedó abierta en un navegador: muestra el expediente igual que el enlace."""
        limitar_ip()
        pendiente, error = _pendiente_vigente(token)
        if error:
            return error
        return _mostrar_expediente(token, pendiente)

    def _mostrar_expediente(token, pendiente, alias="", error_alias=None):
        """Consulta el expediente y muestra su página con «¿Es tu expediente?»: recién acá, con el correo verificado, se
        consulta al PJ y se muestra el principio de la carátula (R1)."""
        # Con el tope global alcanzado NO se borra el pendiente: el problema
        # es de volumen y es pasajero, así que el mismo link tiene que servir
        # para reintentar.
        with conectar() as conn:
            # El máximo, ANTES de consultar al PJ y de gastar el tope global.
            # Acá sí se libera el pedido: con ese número no hay nada que seguir.
            if _ya_en_el_tope(conn, pendiente["email"]):
                repo.borrar_alta_pendiente(conn, token)
                return _con_el_maximo(conn, pendiente["email"])
            if topes.permitir_consulta(conn) is not None:
                return mensaje(textos.ALTA_CONSULTAS_TOPE_TITULO,
                               textos.ALTA_CONSULTAS_TOPE, 503)

        # Si el PJ no responde, se dice, y el pedido queda vivo: el mismo
        # enlace sirve para reintentar, en vez de un error del servidor. Sin corte automático acá: la web
        # atiende en paralelo, así que una consulta lenta no hace esperar a
        # los demás como en el bot.
        try:
            datos = _datos_del_expediente(sesion_pj, pendiente["iue"])
        except Exception as e:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(),
                                metricas.PEDIDOS_PJ, getattr(e, "pedidos", 1))
            log.warning("alta: el PJ no respondió: %s", type(e).__name__)
            return mensaje(textos.ALTA_CONSULTAS_TOPE_TITULO,
                           textos.ALTA_PJ_SIN_RESPUESTA, 503)
        with conectar() as conn:
            metricas.contar(conn, datetime.now(politicas.TZ).date(),
                            metricas.PEDIDOS_PJ, datos.get("pedidos", 1))
            sesion.contar_fechas_ilegibles(conn, datos)
        if not sesion.estado_ok(datos["estado"]):
            # Acá SÍ se borra: con ese número no hay nada que seguir, y dejar
            # la fila viva le bloquearía a la dirección pedir otro durante
            # horas, por la regla de un pendiente vigente.
            with conectar() as conn:
                repo.borrar_alta_pendiente(conn, token)
            # Y se ofrece el camino, no solo se nombra:
            # vuelve el formulario con la dirección puesta, que es lo que ya
            # hace `otro-numero`, y no deja a la persona buscando la portada
            # justo después de decirle que su número no aparece.
            # Dos textos distintos para dos estados distintos:
            # "no lo encontramos" y "no se puede seguir" no son lo mismo.
            if sesion.estado_reserva(datos["estado"]):
                titulo, codigo = textos.ALTA_RESERVA_TITULO, 409
                cuerpo = (f"{textos.ALTA_NUMERO_BUSCADO.format(iue=pendiente['iue'])}"
                          f"\n\n{textos.BOT_RESERVA}\n\n{textos.ALTA_BUSCAR_OTRO}")
            else:
                # El número va en el título, así que el cuerpo no lo
                # repite.
                # Y dónde encontrarlo, que la portada sí dice y esta no.
                titulo = textos.ALTA_NO_ENCONTRADO_TITULO.format(iue=pendiente["iue"])
                codigo = 404
                cuerpo = (f"{textos.WEB_NO_ENCONTRADO}\n\n"
                          f"{textos.ALTA_AYUDA_IUE}\n\n{textos.ALTA_BUSCAR_OTRO}")
            return render_template("alta.html", textos=textos, iue="",
                                   email=pendiente["email"], error=cuerpo,
                                   titulo_error=titulo), codigo

        # El número se guarda en el formato que aceptó el PJ, que puede no ser
        # el tipeado, y es el que usa la confirmación.
        if datos.get("iue") and datos["iue"] != pendiente["iue"]:
            with conectar() as conn:
                repo.actualizar_iue_pendiente(conn, token, datos["iue"])

        return render_template(
            "alta_reconocer.html", textos=textos, alta_token=token,
            titulo_reconocer=_t(textos.ALTA_RECONOCER_TITULO, textos.ALTA_RECONOCER_TITULO_RP), resultado_primero=politicas.ALTA_RESULTADO_PRIMERO,
            email=pendiente["email"],
            alias=alias, error_alias=error_alias, max_alias=politicas.MAX_ALIAS,
            iue=datos.get("iue") or pendiente["iue"], info=_info(datos)), (409 if error_alias else 200)

    @bp.post("/alta/verificar/<token>/no-seguro")
    def no_seguro(token):
        """PASO 2: no lo reconoce, y la fuente oficial resuelve la duda.

        No se consulta al PJ: no hace falta ningún dato del expediente para
        mandarla a mirarlo, y sería una consulta por cada persona que duda.
        """
        limitar_ip()
        pendiente, error = _pendiente_vigente(token)
        if error:
            return error
        return render_template("alta_no_reconoce.html", textos=textos,
                               alta_token=token, iue=pendiente["iue"],
                               email=pendiente["email"])

    @bp.post("/alta/verificar/<token>/otro-numero")
    def otro_numero(token):
        """Se equivocó de número: se libera la dirección y vuelve al formulario.

        Cambiar el número NO se hace sobre el mismo link. Si se pudiera, una
        casilla verificada serviría para consultar número tras número, que es
        justo lo que poner la consulta detrás del mail vino a cerrar. Otro
        número es otro mail.
        """
        limitar_ip()
        with conectar() as conn:
            pendiente = repo.alta_pendiente(conn, token)
            if pendiente is not None and pendiente.get("usado_at") is not None:
                return _ya_hecho()
            if pendiente is not None:
                repo.borrar_alta_pendiente(conn, token)
        return render_template(
            "alta.html", textos=textos, iue="", error=textos.ALTA_OTRO_NUMERO,
            email=pendiente["email"] if pendiente else "")

    @bp.post("/alta/verificar/<token>")
    def verificar(token):
        limitar_ip()
        with conectar() as conn:
            pendiente = repo.alta_pendiente(conn, token)
            if pendiente is None:
                return mensaje(textos.LINK_INVALIDO_TITULO, textos.ALTA_LINK_INVALIDO, 404)
            if pendiente.get("usado_at") is not None:
                return _ya_hecho()
            if pendiente["vence_at"] < datetime.now(politicas.TZ):
                return _reofrecer(pendiente, token)

            email, iue = pendiente["email"], pendiente["iue"]
            # El nombre que eligió, en el mismo formulario del «sí». Con un error se vuelve a la misma página, con lo que
            # escribió y el porqué: el «sí» no se pierde, se vuelve a tocar.
            alias, error_alias = sesion.alias_de_expediente(conn, bot_repo, repo.usuario_de_email(conn, email),
                                                            request.form.get("alias"))
        if error_alias:
            return _mostrar_expediente(token, pendiente, alias=alias, error_alias=error_alias)
        with conectar() as conn:
            metricas.contar(conn, datetime.now(politicas.TZ).date(), CONFIRMADAS)

            # Recién acá se escribe en las tablas reales.
            usuario_id = repo.usuario_de_email(conn, email)
            if usuario_id is None:
                usuario_id = repo.crear_usuario_con_email(conn, email)
            else:
                repo.verificar_email(conn, email)

            optin = f"{textos.ALTA_CONFIRMAR_BOTON} ({email}, {fechas.con_hora(datetime.now(politicas.TZ))} {politicas.TZ})"

            # El tope se pregunta antes, con la misma regla del núcleo que usa
            # el bot. Así la persona recibe el texto que explica qué pasa y
            # qué hacer, en vez de un error genérico.
            if (len(bot_repo.suscripciones(conn, usuario_id))
                    >= politicas.TOPE_EXPEDIENTES):
                repo.borrar_alta_pendiente(conn, token)
                return _con_el_maximo(conn, email)

            # Lo que el alta consultó se guarda, igual que en el bot: sin movimientos el núcleo no sella
            # `historial_cargado_at`, y la primera corrida del worker marcaría como histórico lo que el Poder
            # Judicial publicó entre el alta y esa corrida, que son novedades reales.
            # Se vuelve a consultar y no es un gasto de más, por lo mismo que
            # en el bot: entre la búsqueda y el "Sí" pueden pasar minutos, y
            # esto es lo que queda guardado.
            # Si el poder judicial no contesta, el alta se hace igual, sin los
            # datos: se pierde la mejora, no la suscripción. Quien confirmó su
            # dirección no puede quedarse sin seguir su expediente porque el
            # Poder Judicial estaba caído en ese segundo.
            datos = {}
            if topes.permitir_consulta(conn) is None:
                try:
                    datos = _datos_del_expediente(sesion_pj, iue)
                    metricas.contar(conn, datetime.now(politicas.TZ).date(),
                                    metricas.PEDIDOS_PJ, datos.get("pedidos", 1))
                except Exception as e:
                    metricas.contar(conn, datetime.now(politicas.TZ).date(),
                                    metricas.PEDIDOS_PJ, getattr(e, "pedidos", 1))
                    log.warning("alta: el PJ no respondió al confirmar: %s",
                                type(e).__name__)
                    datos = {}
            if not sesion.estado_ok(datos.get("estado")):
                datos = {}

            try:
                # El alias automático lo pone el núcleo.
                nueva = bot_repo.alta(conn, usuario_id, iue, datos.get("iue") or iue,
                                      datos.get("sede"), optin,
                                      datos.get("ultimo_mov_at"),
                                      datos.get("movimientos"), alias=alias)
            except psycopg.errors.CheckViolation:
                # El trigger del tope, que es LA AUTORIDAD: la cuenta de
                # arriba puede quedar vieja si dos altas de la misma dirección
                # se confirman a la vez. Mismo texto, porque es el mismo
                # hecho.
                log.info("alta rechazada por el tope (dominio %s)", email.rpartition("@")[2])
                repo.borrar_alta_pendiente(conn, token)
                return _con_el_maximo(conn, email)
            except psycopg.Error as e:
                # Cualquier otro fallo se dice: un "Listo, ya está" le
                # prometería avisos sin que quede ninguna suscripción.
                # Y el pendiente NO se borra, a diferencia de los dos casos de
                # arriba: acá el problema es nuestro y puede ser pasajero, así
                # que el link tiene que seguir sirviendo para reintentar.
                # Borrarlo convertiría un fallo transitorio en una pared.
                errores.loguear(log, "alta falló (dominio %s)", e, email.rpartition("@")[2])
                return mensaje(textos.ALTA_FALLO_TITULO, textos.ALTA_FALLO,
                               500)

            # El correo que deja la salida en la casilla: el primer aviso puede
            # tardar semanas, y ni la pantalla del cierre ni el correo de
            # verificación llevan un enlace para dejar de recibirlos.
            # Si la suscripción ya existía (`nueva` es None) no se manda: no
            # pasó nada nuevo que contar.
            bienvenidas = []
            if nueva is not None:
                hoy = datetime.now(politicas.TZ).date()
                for destino in repo.destinos_verificados(conn, nueva["id"]):
                    bienvenidas.append(repo.encolar_bienvenida(
                        conn, nueva["id"], destino["id"], hoy))

            # «Listo, ya está» con el expediente a un toque. El token de vista se emite acá, con la misma conexión (el correo acaba de verificarse; es el
            # mismo criterio que el del correo de bienvenida: es una credencial, así que no se loguea). Si no se pudo emitir, la pantalla sale sin el
            # botón y el alta no se rompe.
            enlace_expediente = None
            try:
                sus_id = nueva["id"] if nueva is not None else next(
                    (x["id"] for x in bot_repo.suscripciones(conn, usuario_id) if x.get("iue") == iue), None)
                if sus_id is not None:
                    vence = datetime.now(politicas.TZ) + timedelta(days=politicas.TOKEN_VISTA_DIAS)
                    enlace_expediente = f"/v/{bot_repo.token_de_vista(conn, sus_id, vence, minimo_dias=1)}"
            except Exception as e:
                log.warning("alta: no se pudo emitir el enlace al expediente: %s", type(e).__name__)
            repo.marcar_alta_usada(conn, token)
            # En el acto: quien acaba de darse de alta espera el correo que
            # le deja la salida; si el despacho falla sale con el sender.
            if despachar:
                despachar(conn, bienvenidas)

        return render_template("alta_listo.html", textos=textos, email=email, iue=iue,
                               enlace_expediente=enlace_expediente)

    # ------------------------------------------------------------------
    # El alta de edictos por web.
    # La página se ofrece con algún medio prendido (`ALTA_WEB_ACTIVA` o `BOT_PUBLICO`) y con `EDICTOS_ACTIVO`: sin el
    # seguimiento prendido ofrecería algo que el sistema no hace. Si no, el GET redirige a la portada, igual que `/alta`.
    # El formulario por correo, que es lo que recibe el POST, necesita `ALTA_WEB_ACTIVA` (`_edictos_correo_abierto`).
    # En el mismo blueprint y no en otro: es el mismo hecho —un alta pedida por
    # web, esperando que se verifique el correo— y comparte la tabla, el plazo,
    # el barrido, el tope global de correos y el pendiente por dirección. Un
    # blueprint aparte serían dos de cada cosa.
    # Lo que no comparte, y por eso tiene rutas propias: qué se pidió. El alta
    # de expedientes consulta al Poder Judicial y hace los tres pasos de
    # reconocimiento; esta no consulta nada —la búsqueda la resuelve la tanda,
    # leyendo el archivo— así que su confirmación es el nombre a la vista.
    # ------------------------------------------------------------------

    def _edictos_puerta_abierta():
        """La PÁGINA se ofrece con cualquiera de los dos medios prendidos; el FORMULARIO por correo, que es lo
        que recibe el POST, sigue necesitando `ALTA_WEB_ACTIVA` (`_edictos_correo_abierto`)."""
        return (politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO) and politicas.EDICTOS_ACTIVO

    def _edictos_correo_abierto():
        return politicas.ALTA_WEB_ACTIVA and politicas.EDICTOS_ACTIVO

    def _nombre_del_form():
        """Los dos campos, normalizados y validados como los valida el bot.

        La misma normalización y la misma validación, de las mismas funciones:
        qué es un nombre que se puede buscar lo decide `edictos.palabras`, y una
        segunda idea acá dejaría al bot aceptando lo que la web rechaza.
        """
        apellidos = " ".join((request.form.get("apellidos") or "").split())[:120]
        nombres = " ".join((request.form.get("nombres") or "").split())[:120]
        if not edictos.palabras(apellidos) or not edictos.palabras(nombres):
            return None, None
        return apellidos, nombres

    @bp.get("/edictos/alta")
    def edictos_formulario():
        if not _edictos_puerta_abierta():
            return redirect("/", code=303)
        return render_template("alta_edictos.html", textos=textos, error=None,
                               email="", apellidos="", nombres="",
                               medios=_medios("edictos"),
                               resultado_primero=politicas.ALTA_RESULTADO_PRIMERO)

    @bp.post("/edictos/alta/buscar")
    def edictos_buscar_primero():
        """«resultado primero» para edictos (R8): se ve si el nombre aparece ANTES de dejar un correo.

        Los cinco frenos de R8, y dónde está cada uno: (1) no se escribe nada de lo buscado —la búsqueda vive en memoria
        (`edictos_sin_cuenta`) y esta ruta solo cuenta cuántas veces—; (2) cupo propio y tope por IP en la base
        (`topes.permitir_consulta_sin_cuenta`); (3) por POST y sin el nombre en la dirección, y la lista blanca de
        `INDEXABLES` la deja con `noindex`; (4) el aviso de homónimos va arriba, antes del resultado; (5) cada búsqueda lee
        las publicaciones en el momento, sin índice. Detrás de `ALTA_RESULTADO_PRIMERO` y de las llaves del alta de edictos.
        """
        # NO exige `ALTA_WEB_ACTIVA` (la puerta del correo): la búsqueda existe con la llave y con edictos prendidos; lo que el correo necesita
        # para el paso siguiente lo decide `medios` más abajo.
        if not (politicas.ALTA_RESULTADO_PRIMERO and politicas.EDICTOS_ACTIVO):
            abort(404)
        # Sin `limitar_ip`, por lo mismo que `buscar_primero`: la búsqueda ya tiene su tope en la base.
        apellidos, nombres = _nombre_del_form()

        def _volver(error, codigo=400, campo="apellidos"):
            return render_template(
                "alta_edictos.html", textos=textos, error=error, email="",
                apellidos=(request.form.get("apellidos") or "").strip(),
                nombres=(request.form.get("nombres") or "").strip(),
                medios=_medios("edictos"), resultado_primero=True, campo_error=campo), codigo

        if apellidos is None:
            return _volver(textos.EDICTOS_WEB_SIN_NOMBRE)
        frenada = _parece_programa(request.form)
        if frenada:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(), frenada)
            return _volver(textos.ALTA_FRENADA, campo=None)
        ahora = datetime.now(politicas.TZ)
        huella = topes.huella_ip(request.remote_addr or "?", ahora)

        def _ataque(resultado, motivo=None, resolvio=None):
            """Lo que esta conexión hizo, al registro de ataques SI está marcada (o queda marcada por esto). No toca la respuesta nunca."""
            try:
                with conectar() as c:
                    ataques.observar(c, ahora, request.remote_addr or "?", resultado, motivo,
                                     {"apellidos": (request.form.get("apellidos") or "")[:120], "nombres": (request.form.get("nombres") or "")[:120]},
                                     dict(request.headers), request.headers.get("User-Agent"), resolvio)
            except Exception as e:
                log.warning("registro de ataques: %s", type(e).__name__)
                _contar_falla_del_registro(metricas.ATAQUE_NO_GRABADO)

        # La prueba de trabajo va primero de todo (después de validar el nombre): sin una solución válida no se toca ningún tope, no se
        # gasta ningún cupo y no se lee el archivo. Es lo único que se rechaza sin tocar nada más que la fila del desafío.
        with conectar() as conn:
            motivo = prueba_de_trabajo.verificar(conn, request.form.get("desafio"), request.form.get("solucion"), ahora)
            g.prueba_resuelta = not motivo  # Lo lee el registro corto (`after_request`)
            if motivo:
                metricas.contar(conn, ahora.date(), metricas.PRUEBA_TRABAJO_RECHAZADA)
        if motivo:
            _ataque(400, ataques.MOTIVO_PRUEBA, False)
            return _volver({prueba_de_trabajo.FALTA: textos.EDICTOS_PT_SIN_JS,
                            prueba_de_trabajo.VENCIDA: textos.EDICTOS_PT_VENCIDA}.get(motivo, textos.EDICTOS_PT_INVALIDA),
                           campo=None)
        with conectar() as conn:
            # PRIMERO el tope del día por conexión (3 nombres, IPv6 por /64), que es el más estricto, y recién después el cupo
            # de edictos por hora: una conexión que ya agotó su día no gasta el cupo de todos.
            if not topes.permitir_busqueda_nombre_ip_dia(conn, huella, ahora):
                _ataque(429, ataques.MOTIVO_TOPE_IP_DIA, True)
                return mensaje(textos.ALTA_RP_TOPE_TITULO, textos.ALTA_RP_TOPE, 429)
            bloqueo = topes.permitir_consulta_sin_cuenta(conn, huella, topes.EDICTOS, ahora)
            if bloqueo is not None:
                # El cupo de la HORA de todo el sistema agotado no se come uno de los 3 nombres del día de la persona (no se buscó nada).
                if bloqueo == topes.BLOQUEO_SIN_CUENTA:
                    topes.devolver_busqueda_nombre_ip_dia(conn, huella, ahora)
                _ataque(429, ataques.MOTIVO_TOPE_CUPO, True)
                return mensaje(textos.ALTA_RP_TOPE_TITULO, textos.ALTA_RP_TOPE, 429)
            # El invariante del rastreo: un tope GLOBAL por día, que no depende de la cuenta ni de la IP; el mismo texto, sin decir cuál.
            if not topes.permitir_busqueda_nombre_dia(conn, ahora):
                _ataque(429, ataques.MOTIVO_TOPE_GLOBAL, True)
                return mensaje(textos.ALTA_RP_TOPE_TITULO, textos.ALTA_RP_TOPE, 429)
            try:
                busqueda = edictos_sin_cuenta.buscar(
                    conn, archivo_edictos.directorio(), apellidos, nombres, ahora.date())
            except Exception as e:
                # Solo la clase: el nombre buscado no va al log.
                log.warning("edictos sin cuenta: no se pudo buscar: %s", type(e).__name__)
                _ataque(503, None, True)
                return mensaje(textos.ALTA_RP_TOPE_TITULO, textos.EDICTOS_RP_PROBLEMA, 503)
        _ataque(200, None, True)
        _, aviso = edictos.validar(apellidos, nombres)
        return render_template(
            "alta_edictos_resultado.html", textos=textos, apellidos=apellidos, nombres=nombres,
            busqueda=busqueda, un_solo_apellido=(aviso == edictos.UN_SOLO_APELLIDO),
            correo_elegido=request.form.get("medio") == "correo",
            ventana=textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS),
            ventana_en=textos.en_la_ventana(politicas.MESES_NOMBRE_EDICTOS),
            medios=_medios_con_codigo(_medios_de_edictos(), "/edictos/alta/telegram", {"apellidos": apellidos, "nombres": nombres}))

    @bp.post("/alta/telegram")
    def telegram_con_codigo_expediente():
        """El botón «Seguir por Telegram» del resultado de un expediente. Valida de nuevo el número, deja un código de un solo uso
        (15 minutos) y manda al bot. Sin número válido, al enlace común."""
        encontradas = comandos.iues_en((request.form.get("iue") or "").strip())
        if len(encontradas) != 1:
            return _ir_al_bot("expediente", lambda c, ahora: None)
        return _ir_al_bot("expediente", lambda c, ahora: codigos_inicio.crear_de_expediente(c, encontradas[0], ahora))

    @bp.post("/edictos/alta/telegram")
    def telegram_con_codigo_edictos():
        """Lo mismo para una búsqueda por nombre: el nombre se valida con las mismas funciones que el alta y solo vive en la fila del código."""
        apellidos, nombres = _nombre_del_form()
        if apellidos is None:
            return _ir_al_bot("edictos", lambda c, ahora: None)
        return _ir_al_bot("edictos", lambda c, ahora: codigos_inicio.crear_de_nombre(c, apellidos, nombres, ahora))

    @bp.post("/edictos/alta")
    def edictos_pedir():
        """El nombre y la dirección, y sale el correo. Sin buscar nada todavía.

        La búsqueda arranca recién con el correo confirmado, por lo mismo que la
        consulta al Poder Judicial en el alta de expedientes: se consulta después
        de probar el canal.
        """
        if not _edictos_correo_abierto():
            abort(404)
        limitar_ip()
        email = (request.form.get("email") or "").strip().lower()
        apellidos, nombres = _nombre_del_form()
        # «Primero el detalle»: lo manda el formulario del resultado que encontró un edicto. Elige qué se hace en la
        # propia cuenta (mandar el edicto, sin seguir buscando), así que no hace falta que sea confiable.
        hay = request.form.get("hay") == "1"

        def _volver(error, campo="apellidos"):
            return render_template(
                "alta_edictos.html", textos=textos, error=error, email=email, hay=hay,
                # El rótulo con el que llegó desde el resultado: este botón manda un correo, no busca.
                boton=textos.EDICTOS_DETALLE_PASO_BOTON if hay else textos.ALTA_RP_AVISAME_BOTON,
                apellidos=(request.form.get("apellidos") or "").strip(),
                nombres=(request.form.get("nombres") or "").strip(),
                medios=_medios("edictos"), campo_error=campo), 400

        if not RE_EMAIL.match(email):
            return _volver(error_del_correo(email), campo="email")
        if apellidos is None:
            return _volver(textos.EDICTOS_WEB_SIN_NOMBRE)

        # No se descarta en silencio, igual que el de expedientes: quien llenó
        # rápido de verdad tiene que enterarse de que el pedido no salió.
        frenada = _parece_programa(request.form)
        if frenada:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(), frenada)
            return _volver(textos.ALTA_FRENADA, campo=None)

        sin_prueba = motivo_de_la_prueba(conectar, request.form, datetime.now(politicas.TZ))
        if sin_prueba:
            return _volver(sin_prueba, campo=None)

        token = secrets.token_urlsafe(32)
        ahora = datetime.now(politicas.TZ)
        with conectar() as conn:
            repo.borrar_altas_vencidas(conn, ahora)
            # Un pendiente vigente por dirección, contando las dos altas: el
            # tope es de correos a esa casilla, así que pedir un expediente y
            # un nombre serían dos correos por el mismo camino que la tabla
            # existe para cerrar.
            ya_pedido = repo.pendiente_vigente(conn, email, ahora)
            if ya_pedido:
                return _reenviar(conn, ya_pedido, email, ahora, hay)
            if not topes.permitir_mail(conn, topes.MAILS_VERIFICACION,
                                       politicas.MAX_MAILS_VERIFICACION_HORA,
                                       metricas.TOPE_MAILS_VERIFICACION):
                return mensaje(textos.ALTA_MAILS_TOPE_TITULO,
                               textos.ALTA_MAILS_TOPE, 503)
            repo.crear_alta_pendiente_edictos(
                conn, token, email, apellidos, nombres,
                ahora + timedelta(hours=HORAS_VERIFICACION))
            metricas.contar(conn, ahora.date(), PEDIDAS)

        r = _mandar_verificacion(email, token, True, hay)
        if not r.ok:
            # Ni se anuncia como enviado ni queda el pendiente: si quedara,
            # quedaría bloqueando la dirección por un fallo
            # nuestro. **El nombre no va al log** (R8).
            log.warning("verificación de edictos no salió para el dominio %s: %s",
                        email.rpartition("@")[2], _clase_del_error(r.error))
            with conectar() as conn:
                repo.borrar_alta_pendiente(conn, token)
            return mensaje(textos.ALTA_NO_SALIO_TITULO,
                           textos.ALTA_NO_SALIO, 502)

        return _enviado(email, hay)

    def _edictos_pendiente(token):
        """La fila del pedido, o None si venció o no es de edictos.

        Que no sea de edictos importa: un token de alta de expediente abierto en
        esta ruta traería una fila sin nombre, y lo que sigue mostraría una
        confirmación vacía. Con `apellidos` nulo no es de acá.
        """
        with conectar() as conn:
            pendiente = repo.alta_pendiente(conn, token)
        if pendiente is None or pendiente["apellidos"] is None:
            return None
        if pendiente["vence_at"] <= datetime.now(politicas.TZ):
            return None
        return pendiente

    def _edictos_ya_hecho(token):
        """El enlace de edictos ya se usó (doble toque, dos pestañas, volver atrás). `_edictos_pendiente` lo da por inexistente a propósito:
        una fila usada está en blanco, y mostrarla como pedido vigente sería una confirmación vacía."""
        with conectar() as conn:
            pendiente = repo.alta_pendiente(conn, token)
        return (pendiente is not None and pendiente["apellidos"] is not None
                and pendiente.get("usado_at") is not None)

    def _edictos_listo_ya_hecho(detalle=False):
        if detalle:
            return mensaje(textos.EDICTOS_DETALLE_LISTO_TITULO, textos.EDICTOS_DETALLE_YA_HECHO)
        return mensaje(_t(textos.EDICTOS_WEB_LISTO_TITULO, textos.EDICTOS_WEB_LISTO_TITULO_RP), textos.VERIFICADA_YA_HECHO)

    @bp.get("/edictos/alta/verificar/<token>/detalle")
    def edictos_verificar_detalle_confirmar(token):
        return edictos_verificar_confirmar(token, detalle=True)

    @bp.get("/edictos/alta/verificar/<token>")
    def edictos_verificar_confirmar(token, detalle=False):
        """El nombre a la vista, antes de guardar nada.

        Es el paso que frena el error de tipeo, y por eso no se puede saltear:
        la búsqueda hacia atrás es una sola por cuenta (R8), así que un nombre
        mal escrito la gasta sin encontrar nada. El bot hace lo mismo con su
        confirmación.
        """
        if not _edictos_correo_abierto():
            abort(404)
        limitar_ip()
        if _edictos_ya_hecho(token):
            return _edictos_listo_ya_hecho(detalle)
        pendiente = _edictos_pendiente(token)
        if pendiente is None:
            # El enlace venció o el pedido ya se usó. El texto es el de edictos: el de expedientes pide un número.
            # El formulario de esta página manda el correo para que le avisen: no busca.
            return render_template("alta_edictos.html", textos=textos, email="",
                                   apellidos="", nombres="", boton=textos.ALTA_RP_AVISAME_BOTON,
                                   error=textos.VERIFICAR_VENCIDO_SIN_DATOS_EDICTOS), 410
        nombre = f"{pendiente['nombres']} {pendiente['apellidos']}"
        _, aviso = edictos.validar(pendiente["apellidos"], pendiente["nombres"])
        return render_template("alta_edictos_confirmar.html", textos=textos,
                               token=token, nombre=nombre, detalle=detalle,
                               un_solo_apellido=(aviso == edictos.UN_SOLO_APELLIDO))

    @bp.post("/edictos/alta/verificar/<token>/corregir")
    def edictos_corregir(token):
        """La segunda salida del paso del nombre: «El nombre está mal escrito: buscar de nuevo».

        **No activa nada.** Borra el pedido pendiente —que si no queda esperando 48 horas y bloquea la dirección— y vuelve al formulario del nombre. Es un POST y no un
        enlace por lo mismo que el «sí»: borra una fila, y un escáner de correo que hace GET no puede dispararlo. Si el pedido ya no existe, igual vuelve al formulario.
        """
        if not _edictos_correo_abierto():
            abort(404)
        limitar_ip()
        if _edictos_ya_hecho(token):
            return _edictos_listo_ya_hecho()
        if _edictos_pendiente(token) is not None:
            with conectar() as conn:
                repo.borrar_alta_pendiente(conn, token)
        return redirect("/edictos/alta", code=303)

    def _seguimiento_del_nombre(conn, usuario_id, apellidos, nombres):
        """La fila de esa cuenta con ese nombre (sin tildes ni mayúsculas), o None."""
        buscado = (reglas.normalizar(apellidos), reglas.normalizar(nombres))
        for fila in bot_repo.nombres_vigilados(conn, usuario_id):
            seg = bot_repo.nombre_vigilado(conn, usuario_id, fila["id"])
            if seg and (reglas.normalizar(seg["apellidos"]), reglas.normalizar(seg["nombres"])) == buscado:
                return seg
        return None

    @bp.post("/edictos/alta/verificar/<token>/detalle")
    def edictos_verificar_detalle(token):
        return edictos_verificar(token, detalle=True)

    @bp.post("/edictos/alta/verificar/<token>")
    def edictos_verificar(token, detalle=False):
        """El «sí»: crea el usuario, el destino verificado y el seguimiento.

        Con `detalle` («primero el detalle») crea solo la búsqueda: manda el edicto y no busca nada hasta el «sí»
        del correo o de la página del edicto.

        El destino queda verificado porque el correo ya se probó: llegar acá es
        haber abierto el enlace que se mandó a esa dirección, que es exactamente
        lo que `verificado_at` registra.
        """
        if not _edictos_correo_abierto():
            abort(404)
        limitar_ip()
        if _edictos_ya_hecho(token):
            return _edictos_listo_ya_hecho(detalle)
        pendiente = _edictos_pendiente(token)
        if pendiente is None:
            # El formulario de esta página manda el correo para que le avisen: no busca.
            return render_template("alta_edictos.html", textos=textos, email="",
                                   apellidos="", nombres="", boton=textos.ALTA_RP_AVISAME_BOTON,
                                   error=textos.VERIFICAR_VENCIDO_SIN_DATOS_EDICTOS), 410
        email = pendiente["email"]
        nombre = f"{pendiente['nombres']} {pendiente['apellidos']}"
        with conectar() as conn:
            usuario_id = repo.usuario_de_email(conn, email)
            if usuario_id is None:
                usuario_id = repo.crear_usuario_con_email(conn, email)
            previa = _seguimiento_del_nombre(conn, usuario_id, pendiente["apellidos"], pendiente["nombres"])
            buscar = True
            if previa is None:
                # El tope de nombres también vale acá: el alta
                # web es otra puerta al mismo `activar_edictos`, y sin esta guarda
                # una cuenta con dos nombres crearía el tercero por correo. El pedido
                # no se borra: si deja de buscar uno antes de que venza, el mismo
                # enlace sirve.
                if bot_repo.cuantos_nombres_vigilados(conn, usuario_id) >= \
                        politicas.MAX_NOMBRES_VIGILADOS:
                    return mensaje(textos.EDICTOS_WEB_TOPE_TITULO,
                                   textos.EDICTOS_TOPE_NOMBRES.format(
                                       n=textos.nombres_en_palabras(
                                           politicas.MAX_NOMBRES_VIGILADOS)), 409)
                # CON RASTREO: la búsqueda hacia atrás. Sin `detalle`, además los avisos de lo nuevo.
                # `activar_edictos` cuenta el cupo, igual que por el bot. Este camino no pregunta el
                # alias, así que queda el automático (`nombre N`); el de buscar un
                # nombre desde la cuenta sí lo pregunta.
                try:
                    bot_repo.activar_edictos(conn, usuario_id, pendiente["apellidos"],
                                             pendiente["nombres"], True, solo_busqueda=detalle)
                except bot_repo.TopeDeCambios:
                    return mensaje(textos.EDICTOS_WEB_TOPE_TITULO,
                                   sesion.tope_de_cambios(conn, bot_repo, usuario_id), 409)
            elif not detalle:
                # Ya lo buscaba, una vez o siempre: pedir avisos lo prende, sin otra búsqueda.
                bot_repo.seguir_ademas_de_buscar(conn, previa["id"])
                buscar = False
            elif not previa["solo_busqueda"]:
                repo.marcar_alta_usada(conn, token)
                return mensaje(textos.EDICTOS_DETALLE_YA_VIGILADO_TITULO,
                               textos.EDICTOS_DETALLE_YA_VIGILADO.format(email=email))
            elif sesion.estado_busqueda(previa) == sesion.BUSQUEDA_HECHA:
                # El mismo nombre buscado otra vez: la búsqueda se repite sobre esa fila, con el cupo de la cuenta (R8), como en el bot.
                quedan, libre = sesion._cupo_edictos(conn, bot_repo, usuario_id)
                if not quedan:
                    return mensaje(textos.EDICTOS_DETALLE_SIN_CUPO_TITULO,
                                   textos.EDICTOS_DETALLE_SIN_CUPO.format(
                                       fecha=fechas.corta(libre.astimezone(politicas.TZ))), 429)
                bot_repo.nueva_busqueda_edictos(conn, previa["id"], pendiente["apellidos"], pendiente["nombres"])
            metricas.contar(conn, datetime.now(politicas.TZ).date(), CONFIRMADAS)
            repo.marcar_alta_usada(conn, token)
            cubierta = bot_repo.ventana_edictos_cubierta(conn, datetime.now(politicas.TZ).date())
            if detalle:
                texto_detalle = textos.EDICTOS_DETALLE_LISTO
                if not cubierta:
                    texto_detalle = textos.EDICTOS_DETALLE_SIN_ARCHIVO
                elif sesion._busquedas_trabadas(conn, bot_repo, usuario_id):
                    texto_detalle = textos.EDICTOS_DETALLE_DEMORADO
        # Afuera del `with`: la búsqueda corre en otro proceso y tiene que ver la fila ya guardada. Sin esto la hace el timer en su minuto.
        if buscar:
            sesion._disparar_busqueda()
        if detalle:
            return mensaje(textos.EDICTOS_DETALLE_LISTO_TITULO, texto_detalle.format(email=email), instalar=True)
        if not buscar:
            return mensaje(textos.EDICTOS_WEB_VIGILAR_LISTO_TITULO, textos.EDICTOS_OTRO_LISTO, instalar=True)
        # Con «resultado primero», acá llega quien no vio ningún edicto; sin las publicaciones enteras no se afirma.
        listo_rp = textos.EDICTOS_WEB_LISTO_RP if cubierta else textos.EDICTOS_WEB_LISTO_SIN_ARCHIVO_RP
        return mensaje(_t(textos.EDICTOS_WEB_LISTO_TITULO, textos.EDICTOS_WEB_LISTO_TITULO_RP),
                       _t(textos.EDICTOS_WEB_LISTO, listo_rp).format(nombre=nombre, email=email),
                       instalar=True)

    def _contar_falla_del_registro(clave):
        """Cuando lo que falla es ni siquiera poder conectar (la base caída, la migración sin aplicar), la falla se cuenta con una conexión nueva; si tampoco se puede, queda el log."""
        try:
            with conectar() as c:
                metricas.contar(c, datetime.now(politicas.TZ).date(), clave)
        except Exception as e:
            log.warning("registro: tampoco se pudo contar la falla: %s", type(e).__name__)

    @bp.after_request
    def _registro_corto(respuesta):
        """La IP de TODA búsqueda sin cuenta, en el registro corto de 48 horas. SIN el nombre ni la IUE.

        Va acá y no en cada salida: son más de una docena y se les olvidaría una. Cuenta también la que se rechazó antes de buscar (un nombre vacío, un programa, una prueba mala). Nunca cambia la respuesta."""
        if request.method == "POST" and request.path in ("/edictos/alta/buscar", "/alta/buscar"):
            try:
                with conectar() as c:
                    registro_busquedas.registrar(
                        c, datetime.now(politicas.TZ), request.remote_addr or "?",
                        "edictos" if request.path.startswith("/edictos") else "expediente", respuesta.status_code,
                        request.headers.get("User-Agent"), dict(request.headers), getattr(g, "prueba_resuelta", None))
            except Exception as e:
                log.warning("registro corto: %s", type(e).__name__)
                _contar_falla_del_registro(metricas.REGISTRO_NO_GRABADO)
        return respuesta

    return bp

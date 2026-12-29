"""Alta web. Las reglas no se reimplementan: salen de `bot/comandos.py`, `bot/sesion.py` y `bot/repositorio.py`.
Nada se escribe en las tablas reales ni se le pregunta al PJ hasta verificar el correo, para que nadie ocupe la casilla de otro
ni use nuestro servidor como scraper.
1. Se busca y se ve un adelanto, con topes (`topes.py`).
2. Se deja la dirección y sale un correo para entrar.
3. El enlace escribe y abre la cuenta con un POST que la página manda sola (`static/confirmar.js`), así un programa de correo
que abre enlaces (GET) no entra.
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


# Chequeo de forma, no de existencia. Quien valida es el mail que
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
    """Campo trampa lleno o formulario mandado demasiado rápido: frena solo programas ingenuos. Sin hora válida también se frena, y
    el segundo intento pasa.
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


def consultar_o_nada(conn, sesion_pj, iue, usuario_id=None):
    """Lo que el Poder Judicial dice del expediente, o {} si no contestó o no hay lugar para otra consulta (`topes`).
    Con `usuario_id` cuenta además el tope de esa cuenta."""
    if topes.permitir_consulta(conn, usuario_id) is not None:
        return {}
    hoy = datetime.now(politicas.TZ).date()
    try:
        datos = _datos_del_expediente(sesion_pj, iue)
    except Exception as e:
        metricas.contar(conn, hoy, metricas.PEDIDOS_PJ, getattr(e, "pedidos", 1))
        log.warning("alta: el PJ no respondió: %s", type(e).__name__)
        return {}
    metricas.contar(conn, hoy, metricas.PEDIDOS_PJ, datos.get("pedidos", 1))
    sesion.contar_fechas_ilegibles(conn, datos)
    return datos


def buscar_para_la_cuenta(conn, guardar):
    """Guarda un nombre con `guardar()`, que devuelve su id, y hace su búsqueda en el momento: la persona la ve en su
    cuenta y no hace falta otro correo. Devuelve ese id. Si no se puede ahora, queda pendiente y la hace el camino de siempre, que avisa.

    Todo en una transacción, para que nadie más tome la búsqueda mientras se hace (`tanda_edictos.buscar_en_el_momento`)."""
    import tanda_edictos
    with conn.transaction():
        seg_id = guardar()
        try:
            hecha = tanda_edictos.buscar_en_el_momento(conn, seg_id)
        except Exception as e:
            # Solo la clase: el mensaje puede traer el nombre buscado (R8).
            log.warning("edictos: la búsqueda en el momento falló: %s", type(e).__name__)
            hecha = False
    if not hecha:
        # Afuera de la transacción: corre en otro proceso y tiene que ver la fila ya guardada.
        sesion._disparar_busqueda()
    return seg_id


def recibo_de_la_busqueda(conn, usuario_id, seg_id, si_no):
    """La clave de `CUENTA_LISTO` después de buscar un nombre nuevo: «hallado» si ya apareció, o `si_no`."""
    estado = bot_repo.estado_vigilado(conn, usuario_id, seg_id)
    return "hallado" if estado and estado["token"] else si_no


def crear_blueprint(conectar, sesion_pj, transporte, remitente, base_url,
                    limitar_ip, mensaje):
    bp = Blueprint("alta", __name__)

    @bp.app_context_processor
    def _desde_formulario():
        # La hora en que se armó el formulario, cada vez que se muestra.
        # Un desafío NUEVO por cada vez que el formulario de la búsqueda por nombre se muestra (la plantilla lo pide por nombre).
        return {"desde_formulario": int(time.time()), "desafio_pow": prueba_de_trabajo.nuevo_desafio}

    def _entrar(accion):
        """La página del enlace del correo: un botón que la propia página toca (`static/confirmar.js`). Abrirla no hace nada."""
        return render_template("alta_entrar.html", textos=textos, accion=accion)

    def _a_la_cuenta(conn, usuario_id, solapa="", listo=None):
        """A la cuenta, con lo pedido adentro. El enlace es una credencial: no se loguea."""
        cuenta = f"/m/{bot_repo.token_de_cuenta(conn, usuario_id, None)}{solapa}"
        return redirect(f"{cuenta}?listo={listo}" if listo else cuenta, code=303)

    def _con_el_maximo(conn, email):
        """«Ya estás siguiendo el máximo», con la entrada a la cuenta: quien llegó acá abrió el enlace de su correo, así
        que la dirección es suya."""
        cuenta = f"/m/{bot_repo.token_de_cuenta(conn, repo.usuario_de_email(conn, email), None)}"
        return mensaje(textos.ALTA_TOPE_TITULO, textos.ALTA_TOPE, 409, cuenta=cuenta)

    def _ya_en_el_tope(conn, email):
        """True si esa dirección ya sigue el máximo de expedientes.

        Se pregunta con la dirección ya probada. Antes del correo sería un oráculo: cualquiera con la dirección de otro
        averiguaría si sigue el máximo. La autoridad es el trigger, para dos confirmaciones simultáneas.
        """
        usuario_id = repo.usuario_de_email(conn, email)
        return (usuario_id is not None
                and len(bot_repo.suscripciones(conn, usuario_id))
                >= politicas.TOPE_EXPEDIENTES)

    def _reofrecer(pendiente, token):
        """Un enlace vencido reofrece el mismo expediente en un clic y el correo va a la misma dirección. Todas las entradas pasan
        por acá, para no decir que se mandó un correo que no salió.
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
        """El enlace ya se usó. No lleva a la cuenta: un correo viejo no puede abrir lo que «Generar enlace nuevo» cerró."""
        return mensaje(textos.ENLACE_USADO_TITULO, textos.ENLACE_USADO,
                       otro_intento=("/mis-expedientes", textos.ENTRAR_A_MI_CUENTA))

    # El GET de `/alta` manda a la portada si no hay ningún medio prendido; el POST sigue atendiendo, para quien tiene el
    # formulario abierto (sus defensas no cambian). `/alta/verificar/<token>` sigue vivo para los correos ya mandados.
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

    def _pedir_otra_vez_el_correo(error, es_del_correo, email, accion, campos, encabezado, caso, medios):
        """Lo buscado está bien y el correo no se pudo mandar: se pide de nuevo solo el correo."""
        return render_template("alta_correo.html", textos=textos, error=error, es_del_correo=es_del_correo, email=email,
                               accion=accion, campos=campos, encabezado=encabezado, caso=caso, medios=medios), 400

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
            # La ficha (número, carátula, tipo de juicio, juzgado y último movimiento con el año completo), para reconocerlo. Sin texto de decretos (R2)
            **dict(zip(("caratula", "tipo_juicio"), textos.caratula_y_tipo(sesion._caratula(datos.get("caratula"))))),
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
            validas = comandos.iues_en(iue_cruda)
            if politicas.ALTA_RESULTADO_PRIMERO and campo != "iue" and len(validas) == 1:
                campos = {"iue": validas[0]}
                return _pedir_otra_vez_el_correo(
                    error, campo == "email", email, "/alta", campos, textos.TITULO_ALTA, "expediente",
                    _medios_con_codigo(_medios("expediente"), "/alta/telegram", campos))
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

        # No se descarta en silencio. Quien llenó rápido, o a quien el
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
        """El único correo del alta, el primero y los reenvíos: qué se pidió y el botón para entrar a la cuenta. No dice
        cuál expediente ni qué nombre (R1, R8). `hay` viaja en el enlace: con un edicto encontrado se guarda la búsqueda y no se sigue buscando."""
        ruta = f"/edictos/alta/verificar/{token}{'/detalle' if hay else ''}" if de_edictos else f"/alta/verificar/{token}"
        asunto, que = ((textos.ASUNTO_VERIFICACION, textos.VERIFICACION_EXPEDIENTE) if not de_edictos
                       else (textos.ASUNTO_VERIFICACION_EDICTO, textos.VERIFICACION_EDICTO) if hay
                       else (textos.ASUNTO_VERIFICACION_NOMBRE, textos.VERIFICACION_NOMBRE))
        return transporte.enviar(mod_transporte.armar_mensaje_simple(
            remitente, email, asunto, textos.CUERPO_VERIFICACION.format(que=que, link=base_url.rstrip("/") + ruta)))

    def _enviado(email, hay=False, aviso=None, codigo=200):
        """La pantalla de «enviado». Para que vuelva a salir se repite el pedido en el formulario."""
        return mensaje(textos.ALTA_PEDIDA_TITULO, textos.ALTA_PEDIDA_A.format(email=email) + "\n\n" + textos.ALTA_PEDIDA, codigo, aviso=aviso,
                       enviado=True)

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
        """«Probar de nuevo» cuando el correo repetido no salió, de las dos altas."""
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
        return _entrar(f"/alta/verificar/{token}")

    def _no_se_puede_seguir(pendiente, estado):
        """El Poder Judicial contestó que ese número no está o tiene reserva: el formulario, con la dirección puesta."""
        iue = pendiente["iue"]
        if sesion.estado_reserva(estado):
            titulo, codigo = textos.ALTA_RESERVA_TITULO, 409
            cuerpo = f"{textos.ALTA_NUMERO_BUSCADO.format(iue=iue)}\n\n{textos.BOT_RESERVA}\n\n{textos.ALTA_BUSCAR_OTRO}"
        else:
            titulo, codigo = textos.ALTA_NO_ENCONTRADO_TITULO.format(iue=iue), 404
            cuerpo = f"{textos.WEB_NO_ENCONTRADO}\n\n{textos.ALTA_AYUDA_IUE}\n\n{textos.ALTA_BUSCAR_OTRO}"
        return render_template("alta.html", textos=textos, iue="", email=pendiente["email"], error=cuerpo,
                               titulo_error=titulo), codigo

    @bp.post("/alta/verificar/<token>")
    def verificar(token):
        """Entrar por el enlace del correo: la dirección queda probada, el expediente se sigue y se abre la cuenta."""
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
            # El máximo, antes de consultar: con ese pedido no hay nada que hacer, así que se libera.
            if _ya_en_el_tope(conn, email):
                repo.borrar_alta_pendiente(conn, token)
                return _con_el_maximo(conn, email)

            # Lo que el alta consultó se guarda, igual que en el bot: sin movimientos el núcleo no sella
            # `historial_cargado_at`, y la primera corrida del worker marcaría como histórico lo que el Poder Judicial
            # publicó entre el alta y esa corrida, que son novedades reales. Si el Poder Judicial no contesta, el alta
            # se hace igual, sin los datos: el número ya se vio en el adelanto.
            datos = consultar_o_nada(conn, sesion_pj, iue)
            if datos and not sesion.estado_ok(datos.get("estado")):
                repo.borrar_alta_pendiente(conn, token)
                return _no_se_puede_seguir(pendiente, datos.get("estado"))

            ahora = datetime.now(politicas.TZ)
            metricas.contar(conn, ahora.date(), CONFIRMADAS)
            # Recién acá se escribe en las tablas reales.
            usuario_id = repo.usuario_de_email(conn, email)
            if usuario_id is None:
                usuario_id = repo.crear_usuario_con_email(conn, email)
            else:
                repo.verificar_email(conn, email)
            # Lo que la persona leyó y eligió al dejar su dirección, literal.
            modo = _medios("expediente")["modo"]
            leyo = textos.rp_paso("expediente", modo) + (f" {textos.ALTA_OPCION_CORREO}" if modo == "ambos" else "")
            optin = f"{leyo} ({email}, {fechas.con_hora(ahora)} {politicas.TZ})"
            try:
                # El alias automático lo pone el núcleo; se cambia desde la cuenta.
                nueva = bot_repo.alta(conn, usuario_id, iue, datos.get("iue") or iue, datos.get("sede"), optin,
                                      datos.get("ultimo_mov_at"), datos.get("movimientos"))
            except psycopg.errors.CheckViolation:
                # El trigger del tope, que es LA AUTORIDAD: la cuenta de arriba puede quedar vieja si dos altas de la
                # misma dirección se confirman a la vez.
                log.info("alta rechazada por el tope (dominio %s)", email.rpartition("@")[2])
                repo.borrar_alta_pendiente(conn, token)
                return _con_el_maximo(conn, email)
            except psycopg.Error as e:
                # Cualquier otro fallo se dice. El pendiente NO se borra: el problema es nuestro y puede ser pasajero, así
                # que el mismo enlace tiene que servir para reintentar.
                errores.loguear(log, "alta falló (dominio %s)", e, email.rpartition("@")[2])
                return mensaje(textos.ALTA_FALLO_TITULO, textos.ALTA_FALLO, 500)
            repo.marcar_alta_usada(conn, token)
            return _a_la_cuenta(conn, usuario_id, listo="expediente" if nueva is not None else None)

    # ------------------------------------------------------------------
    # El alta de edictos por web, con `ALTA_WEB_ACTIVA` o `BOT_PUBLICO` y con `EDICTOS_ACTIVO`; el POST por correo necesita
    # `ALTA_WEB_ACTIVA`. Comparte tabla, plazo, barrido y topes con el alta de expedientes, pero lee el archivo propio.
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
        if edictos.validar(apellidos, nombres)[0]:
            return None, None
        return apellidos, nombres

    def _error_del_nombre():
        motivo, _ = edictos.validar(request.form.get("apellidos") or "", request.form.get("nombres") or "")
        return textos.EDICTOS_APELLIDO_INCOMPLETO if motivo == edictos.APELLIDO_INCOMPLETO else textos.EDICTOS_WEB_SIN_NOMBRE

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
        """Resultado primero para edictos, con los cinco frenos de R8: nada de lo buscado se escribe (vive en memoria), cupo y tope
        por IP, POST y `noindex`, aviso de homónimos antes del resultado y lectura en el momento, sin índice. Detrás de
        `ALTA_RESULTADO_PRIMERO`.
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
            return _volver(_error_del_nombre())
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
        return render_template(
            "alta_edictos_resultado.html", textos=textos, apellidos=apellidos, nombres=nombres,
            busqueda=busqueda,
            ventana=textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS),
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
        """El nombre y la dirección, y sale el correo. El nombre se guarda recién al entrar desde el correo."""
        if not _edictos_correo_abierto():
            abort(404)
        limitar_ip()
        email = (request.form.get("email") or "").strip().lower()
        apellidos, nombres = _nombre_del_form()
        # «Primero el detalle»: lo manda el formulario del resultado que encontró un edicto. Elige qué se hace en la
        # propia cuenta (mandar el edicto, sin seguir buscando), así que no hace falta que sea confiable.
        hay = request.form.get("hay") == "1"

        def _volver(error, campo="apellidos"):
            if politicas.ALTA_RESULTADO_PRIMERO and campo != "apellidos" and apellidos is not None:
                campos = {"apellidos": apellidos, "nombres": nombres}
                return _pedir_otra_vez_el_correo(
                    error, campo == "email", email, "/edictos/alta", {**campos, **({"hay": "1"} if hay else {})},
                    textos.EDICTOS_WEB_TITULO, "edicto" if hay else "sin-edicto",
                    _medios_con_codigo(_medios("edictos"), "/edictos/alta/telegram", campos))
            return render_template(
                "alta_edictos.html", textos=textos, error=error, email=email, hay=hay,
                # El rótulo con el que llegó desde el resultado: este botón manda un correo, no busca.
                boton=textos.ALTA_RP_AVISAME_BOTON,
                apellidos=(request.form.get("apellidos") or "").strip(),
                nombres=(request.form.get("nombres") or "").strip(),
                medios=_medios("edictos"), campo_error=campo), 400

        if not RE_EMAIL.match(email):
            return _volver(error_del_correo(email), campo="email")
        if apellidos is None:
            return _volver(_error_del_nombre())

        # No se descarta en silencio, igual que el de expedientes: quien llenó
        # rápido tiene que enterarse de que el pedido no salió.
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
        """El enlace de edictos ya se usó (doble toque, dos pestañas, volver atrás). `_edictos_pendiente` lo da por inexistente:
        una fila usada está en blanco."""
        with conectar() as conn:
            pendiente = repo.alta_pendiente(conn, token)
        return (pendiente is not None and pendiente["apellidos"] is not None
                and pendiente.get("usado_at") is not None)

    @bp.get("/edictos/alta/verificar/<token>/detalle")
    def edictos_verificar_detalle_confirmar(token):
        return edictos_verificar_confirmar(token, detalle=True)

    @bp.get("/edictos/alta/verificar/<token>")
    def edictos_verificar_confirmar(token, detalle=False):
        """El mismo enlace que el de un expediente: abrirlo no hace nada, y la página entra sola."""
        if not _edictos_correo_abierto():
            abort(404)
        limitar_ip()
        if _edictos_ya_hecho(token):
            return _ya_hecho()
        pendiente = _edictos_pendiente(token)
        if pendiente is None:
            # El enlace venció o el pedido ya se usó. El texto es el de edictos: el de expedientes pide un número.
            # El formulario de esta página manda el correo para que le avisen: no busca.
            return render_template("alta_edictos.html", textos=textos, email="",
                                   apellidos="", nombres="", boton=textos.ALTA_RP_AVISAME_BOTON,
                                   error=textos.VERIFICAR_VENCIDO_SIN_DATOS_EDICTOS), 410
        return _entrar(f"/edictos/alta/verificar/{token}{'/detalle' if detalle else ''}")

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
        """Entrar por el enlace del correo: la dirección queda probada, el nombre se guarda, se busca y se abre la cuenta.

        Con `detalle` (ya había un edicto) guarda solo la búsqueda: la cuenta muestra el edicto y ofrece avisar si sale
        otro. Sin él, además se sigue buscando todos los días.
        """
        if not _edictos_correo_abierto():
            abort(404)
        limitar_ip()
        if _edictos_ya_hecho(token):
            return _ya_hecho()
        pendiente = _edictos_pendiente(token)
        if pendiente is None:
            # El formulario de esta página manda el correo para que le avisen: no busca.
            return render_template("alta_edictos.html", textos=textos, email="",
                                   apellidos="", nombres="", boton=textos.ALTA_RP_AVISAME_BOTON,
                                   error=textos.VERIFICAR_VENCIDO_SIN_DATOS_EDICTOS), 410
        email, apellidos, nombres = pendiente["email"], pendiente["apellidos"], pendiente["nombres"]
        listo = None if detalle else "nombre"
        with conectar() as conn:
            usuario_id = repo.usuario_de_email(conn, email)
            if usuario_id is None:
                usuario_id = repo.crear_usuario_con_email(conn, email)
            previa = _seguimiento_del_nombre(conn, usuario_id, apellidos, nombres)
            if previa is None:
                # El tope de nombres también vale acá. El pedido no se borra: si deja de buscar uno antes de que venza,
                # el mismo enlace sirve.
                if bot_repo.cuantos_nombres_vigilados(conn, usuario_id) >= politicas.MAX_NOMBRES_VIGILADOS:
                    return _sin_lugar(conn, usuario_id, textos.EDICTOS_TOPE_NOMBRES.format(
                        n=textos.nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS)))
                # El alias queda el automático (`nombre N`); se cambia desde la cuenta.
                try:
                    seg_id = buscar_para_la_cuenta(conn, lambda: bot_repo.activar_edictos(
                        conn, usuario_id, apellidos, nombres, True, solo_busqueda=detalle))
                    listo = recibo_de_la_busqueda(conn, usuario_id, seg_id, listo)
                except bot_repo.TopeDeCambios:
                    return _sin_lugar(conn, usuario_id, sesion.tope_de_cambios(conn, bot_repo, usuario_id))
            elif not detalle:
                # Ya lo buscaba, una vez o siempre: pedir avisos lo prende, sin otra búsqueda.
                bot_repo.seguir_ademas_de_buscar(conn, previa["id"])
            elif (previa["solo_busqueda"] and sesion.estado_busqueda(previa) == sesion.BUSQUEDA_HECHA
                  and sesion._cupo_edictos(conn, bot_repo, usuario_id)[0]):
                # El mismo nombre otra vez: la búsqueda se repite sobre esa fila, con el cupo de la cuenta (R8). Sin cupo,
                # la cuenta muestra la que ya se hizo.
                def repetir():
                    bot_repo.nueva_busqueda_edictos(conn, previa["id"], apellidos, nombres)
                    return previa["id"]
                buscar_para_la_cuenta(conn, repetir)
            metricas.contar(conn, datetime.now(politicas.TZ).date(), CONFIRMADAS)
            repo.marcar_alta_usada(conn, token)
            return _a_la_cuenta(conn, usuario_id, "/edictos", listo)

    def _sin_lugar(conn, usuario_id, motivo):
        """No entra otro nombre: el motivo, y la entrada a la cuenta, que es donde se deja de buscar uno."""
        return mensaje(textos.EDICTOS_WEB_TOPE_TITULO, motivo, 409,
                       cuenta=f"/m/{bot_repo.token_de_cuenta(conn, usuario_id, None)}/edictos")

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

"""
Cliente del Bot API de Telegram, directo sobre HTTP.

Sin librería, por la misma razón que el WS del PJ: la superficie que usamos es
chica y una librería es una dependencia más que se mueve sola.

OJO con el nombre del paquete: si alguien instala `python-telegram-bot`, este
directorio lo tapa. No lo instales; acá no hace falta.
"""

import logging
import re
import time
from dataclasses import dataclass

import requests

import hashlib

import marcado
import politicas
import textos


def huella_del_menu(comandos):
    """Ocho caracteres que identifican QUÉ menú es.

    **Por qué una huella y no los nombres:** el log de un arranque tiene que
    caber en un renglón, y lo que hace falta es poder decir si dos arranques
    publicaron lo mismo, y dos menús distintos pueden tener la misma cantidad de comandos.

    **Incluye el orden**, a propósito: Telegram devuelve el menú en el orden en
    que se publicó, así que dos menús con los mismos comandos en distinto orden
    son distintos para `getMyCommands` y tienen que serlo acá.

    **Y no lleva nada de nadie**: un comando es `/vigilar` y su
    descripción, que son textos nuestros.
    """
    crudo = "|".join(f"{c['command']}:{c.get('description', '')}" for c in comandos)
    return hashlib.sha256(crudo.encode()).hexdigest()[:8]


log = logging.getLogger("telegram.api")

BASE = "https://api.telegram.org"

# A partir de este largo, una línea se considera ENVUELTA y no cortada a
# propósito. Los textos de `textos.py` están escritos para el mail, que es de
# ancho fijo, y ahí el corte a los ~70 es correcto. Telegram usa tipografía
# proporcional y envuelve solo: los cortes duros quedan a mitad de frase.
#
# El largo es la señal que distingue los dos casos. Sangrar no alcanza: la
# lista de expedientes no está sangrada y sus ítems no se pueden unir.
LARGO_ENVUELTA = 60

# El renglón de una lista numerada: «1. », «12. ».
_NUMERADA = re.compile(r"\d+\. ")
# El renglón de la lista de `/ultimos` (`textos.BOT_ULTIMOS_LINEA`): «23/09: …» o «04/09 al 09/09: …».
# **Con la fecha y los dos puntos juntos**, y no solo la fecha, para que un envuelto del
# correo que cae justo antes de un número con punto (`_NUMERADA`) no se lea como un ítem nuevo.
_FECHADA = re.compile(r"\d{2}/\d{2}(?: al \d{2}/\d{2})?: ")
# El renglón que dice un comando para hacer algo: «Con /ultimos ves…».
# Capital y con el comando pegado a «Con»: una frase envuelta del correo no
# empieza así, y el comando es lo que la persona busca con la vista.
_CON_COMANDO = re.compile(r"Con /\w+")
# Telegram rechaza con 400 un mensaje de más de 4096 caracteres, y ese 400
# es PERMANENTE para `_pedir`: no se reintenta. O sea que un texto largo no
# llegaría nunca y la persona no vería ningún error, solo silencio. 4000 y no
# 4096 para no depender de cómo cuenta Telegram los caracteres.
LARGO_MAXIMO = 4000
TIMEOUT_POLL = 50  # Long polling: el server espera hasta 50s
TIMEOUT_HTTP = 60  # Tiene que ser mayor que el de polling


def reflow(texto):
    """Deshace el envuelto del mail, sin tocar la estructura.

    Junta una línea con la siguiente solo si la primera viene LLENA, o sea si
    parece cortada por el ancho y no por decisión. Una línea corta es un
    título, un ítem de lista o un final de párrafo, y ahí el corte es lo que
    la persona tiene que ver.

    Las líneas sangradas no se tocan nunca: la sangría es estructura, y es lo
    que arma la vista por día y las listas de decretos.

    Va acá, en el borde del canal, y no en `textos.py`: los textos se escriben
    para leerse en cualquier canal, y adaptar el ancho al medio es lo mismo que
    armar el MIME para el mail, específico del canal.
    """
    def sangria(l):
        return l[:len(l) - len(l.lstrip())]

    salida = []
    for linea in (texto or "").splitlines():
        # Un renglón se pega al anterior (es el mismo párrafo que Telegram partió) solo si el anterior viene lleno y tiene la
        # misma sangría: la sangría distinta separa la línea del día de su detalle, o un ítem de su encabezado. No se pega
        # si el renglón empieza con una marca de ítem: un comando (la ayuda tiene uno por renglón), «Con /comando», una
        # viñeta, un número con su punto o una fecha seguida de dos puntos. Se decide por la marca y no por el largo, porque un
        # ítem largo (un nombre de oficina, el nombre de edictos de alguien) se tragaría a los siguientes y la lista saldría
        # como un párrafo. El largo y las marcas se miran sobre el texto que se lee, sin etiquetas ni entidades.
        visible = marcado.sin_marcas(linea)
        pegar = (salida and salida[-1] and visible.strip()
                 and not visible.lstrip().startswith("/")
                 and not _CON_COMANDO.match(visible.lstrip())
                 and not visible.lstrip().startswith(textos.VINETA)
                 and not _NUMERADA.match(visible.lstrip())
                 and not _FECHADA.match(visible.lstrip())
                 and len(marcado.sin_marcas(salida[-1])) >= LARGO_ENVUELTA
                 and sangria(salida[-1]) == sangria(linea))
        if pegar:
            salida[-1] = f"{salida[-1]} {linea.lstrip()}"
        else:
            salida.append(linea)
    return "\n".join(salida)


class TelegramError(Exception):
    """`de_red`: no llegamos a Telegram (un corte, un timeout).

    `transitorio`: Telegram contestó, y contestó algo que se arregla esperando
    —un 5xx suyo, o un 429 con su `retry_after`—. **Se reintenta igual que un
    corte de red**, y el motivo está en `politicas.CODIGOS_TRANSITORIOS_TELEGRAM`
    con el número que lo decidió.

    La línea que no se mueve es el 409: es la única respuesta que significa que
    hay otro proceso con el mismo token comiéndose los mensajes, y ahí morir es
    lo que evita perderlos. No es `transitorio` y no lo va a ser.

    `de_red`, `transitorio` y `permanente` son tres estados distintos —no
    llegamos, llegó y se arregla esperando, llegó y no se arregla— y por eso
    son tres banderas; `bloqueado` es aparte: la persona no recibe por este chat.
    """
    def __init__(self, mensaje, permanente=False, de_red=False, bloqueado=False,
                 transitorio=False, codigo=None, espera=None):
        super().__init__(mensaje)
        self.permanente = permanente
        self.de_red = de_red
        # `transitorio`, `codigo` y `espera`: qué contestó Telegram y cuánto
        # pidió esperar. `espera` viene de `parameters.retry_after`, que es un
        # dato de la respuesta y no una cuenta nuestra.
        self.transitorio = transitorio
        self.codigo = codigo
        self.espera = espera
        # `bloqueado`: la PERSONA no recibe por este chat (403, bloqueó el bot).
        # Un 400 es permanente y es nuestro: no bloquea a nadie.
        self.bloqueado = bloqueado


def censurar(texto, token):
    """Saca el token de cualquier texto que vaya a salir de este módulo.

    El token viaja en la URL, así que `requests` lo mete en el mensaje de
    toda excepción de red: un ConnectionError dice "Max retries exceeded with
    url: /bot<token>/getUpdates". De ahí saldría al log con la excepción y a la
    columna `envios.error` por el transporte, que es persistirlo.

    Es la misma clase de problema que el preview de links: la credencial se le
    entrega a un intermediario (acá el log) solo porque el camino era cómodo.
    """
    if not token:
        return texto
    return texto.replace(token, "<TOKEN>")


@dataclass
class API:
    token: str
    sesion: object = None
    # Se llama cada vez que un mensaje sale sin marcas porque Telegram
    # rechazó el formato. Quien tiene la base lo cuenta.
    al_degradar: object = None
    # Lo mismo para cada reintento por corte de red. Sin esto, la red
    # intermitente se arregla sola y nadie se entera de que estuvo así.
    al_reintentar: object = None
    al_reintentar_transitorio: object = None
    # Se inyecta en los tests para no dormir de verdad.
    dormir: object = time.sleep

    def __post_init__(self):
        # La falla de configuración muere al construir, no en el
        # primer mensaje. Un token vacío no puede degradarse a "no mandó".
        if not self.token:
            raise ValueError("falta el token del bot de Telegram")
        self.sesion = self.sesion or requests.Session()
        # `urllib3` en DEBUG loggea la línea de request entera, o sea
        # "POST /bot<token>/getUpdates HTTP/1.1". Nadie lo pone en DEBUG a
        # propósito para ver el token: lo pone para diagnosticar otra cosa.
        logging.getLogger("urllib3").setLevel(logging.INFO)

    def _pedir(self, metodo, datos=None, timeout=TIMEOUT_HTTP, reintentos=None):
        """Un parpadeo de red no se come un mensaje.

        El bucle de `getUpdates` reintenta ante un error de red, y el lado que ESCRIBE también: un `ConnectionError`
        en `sendMessage` que se propagara sería, del lado de la persona, un aviso
        que no llegó, indistinguible de que no haya novedades.

        El reintento va acá y no en `enviar`, a propósito: este es el único
        punto por donde el bot le habla a Telegram, así que cubre también
        `answerCallbackQuery` —sin él, el botón queda cargando— y cualquier
        método que se agregue. Ponerlo en `enviar` sería confiar en que quien
        sume un método se acuerde de la regla, y es la misma regla del preview
        de links.

        Reintenta un error de red y lo transitorio que contesta Telegram (5xx y
        429, `e.transitorio`). Un timeout de lectura es un error de red más,
        aunque Telegram pudo haber recibido el mensaje: el reintento puede
        duplicarlo. Es a propósito, «al menos una vez». Lo demás que contesta no se reintenta: un 400 por
        el formato lo resuelve `enviar` mandando sin marcas, y un 403 bloquea el
        destino.

        `reintentos=0` lo apaga, y lo pide `actualizaciones`: su reintento vive
        en el bucle, que además tiene que volver a entrar para no quedarse sin
        atender mientras espera.
        """
        if reintentos is None:
            reintentos = politicas.REINTENTOS_RED_TELEGRAM
        for intento in range(reintentos + 1):
            try:
                return self._pedir_una_vez(metodo, datos, timeout)
            except TelegramError as e:
                if not (e.de_red or e.transitorio) or intento == reintentos:
                    raise
                # Se cuenta CADA reintento, no solo el que termina mal: si el
                # número sube, la red está intermitente aunque todo llegue, y
                # eso es lo que el resumen tiene que dejar ver antes de que
                # alguien se quede sin un aviso.
                espera = e.espera or politicas.SEGUNDOS_TRAS_CORTE_DE_RED
                if e.transitorio:
                    # Se cuenta por código, no en un solo número: «hubo 30
                    # reintentos» no distingue una tarde mala de Telegram de
                    # algo nuestro que empezó a pedir mal, y son dos cosas
                    # distintas que se arreglan en lados distintos.
                    if self.al_reintentar_transitorio:
                        self.al_reintentar_transitorio(e.codigo)
                elif self.al_reintentar:
                    self.al_reintentar()
                log.warning("sin respuesta de Telegram en %s (%s); reintento "
                            "%d de %d en %s s", metodo, e, intento + 1,
                            reintentos, espera)
                self.dormir(espera)

    def _pedir_una_vez(self, metodo, datos=None, timeout=TIMEOUT_HTTP):
        try:
            r = self.sesion.post(f"{BASE}/bot{self.token}/{metodo}",
                                 json=datos or {}, timeout=timeout)
        except requests.RequestException as e:
            # El mensaje de `requests` trae la URL, y la URL trae el token.
            # No se propaga: se reemplaza por el nombre de la clase, que es
            # todo lo que sirve para diagnosticar. `from None` corta el
            # encadenado, porque el traceback de la original la imprimiría
            # igual.
            raise TelegramError(f"{metodo}: {type(e).__name__}",
                                de_red=True) from None
        cuerpo = r.json() if r.content else {}
        if not cuerpo.get("ok"):
            # 403 "bot was blocked by the user" es el equivalente del rebote
            # duro: no se reintenta, se bloquea el destino.
            permanente = r.status_code in (400, 403)
            transitorio = r.status_code in politicas.CODIGOS_TRANSITORIOS_TELEGRAM
            # Cuánto esperar lo dice telegram cuando lo dice: el 429 trae
            # `parameters.retry_after`, y esperar menos que eso es pedirle otro
            # 429. Se acota, porque es un número que viene de afuera y un valor
            # absurdo dejaría al bot dormido sin atender a nadie.
            espera = (cuerpo.get("parameters") or {}).get("retry_after")
            if not isinstance(espera, (int, float)) or espera <= 0:
                espera = None
            else:
                espera = min(float(espera),
                             politicas.SEGUNDOS_MAX_ESPERA_TELEGRAM)
            # La descripción la escribe Telegram y la repetimos: se censura
            # por las dudas, no porque hoy traiga el token.
            raise TelegramError(
                censurar(f"{metodo}: {r.status_code} "
                         f"{cuerpo.get('description', '')}".strip(),
                         self.token),
                permanente=permanente, bloqueado=r.status_code == 403,
                transitorio=transitorio, codigo=r.status_code, espera=espera)
        return cuerpo["result"]

    def verificar(self):
        """GetMe al arrancar. Si el token no sirve, que muera acá y no cuando
        alguien escriba."""
        yo = self._pedir("getMe", timeout=20)
        log.info("bot @%s conectado", yo.get("username"))
        return yo

    def leer_comandos(self):
        """Lo que Telegram tiene registrado, o None si no se pudo preguntar.

        Para confirmar en vez de dar por hecho: el arranque publica y
        nadie verifica que haya quedado. Es lo mismo que `desplegar.sh` hace con
        `/salud` en vez de confiar en que la web quedó al día.

        DEVUELVE None y no lanza: preguntar es una comodidad del despliegue, y
        un fallo acá no puede tumbar nada. **Quien lo use tiene que distinguir
        None de «no coincide»**, que son dos hechos distintos.
        """
        try:
            return self._pedir("getMyCommands", {}, timeout=20)
        except TelegramError as e:
            log.warning("no se pudo leer el menú de comandos: %s", e)
            return None

    def publicar_comandos(self, comandos):
        """El menú nativo: los comandos que Telegram ofrece al escribir "/".

        Es la otra mitad de que sean tocables. En la ayuda se tocan porque
        Telegram convierte cualquier `/palabra` en enlace; acá aparecen sin
        que la persona tenga que pedir la ayuda primero.

        Se publica al arrancar y no una vez a mano: si viviera en la
        configuración del bot, cambiar un comando en el código lo dejaría
        divergiendo del menú sin que nadie lo viera.

        Un fallo acá NO tumba el bot: el menú es comodidad, y sin él todos los
        comandos se siguen pudiendo escribir.
        """
        try:
            self._pedir("setMyCommands", {"commands": comandos}, timeout=20)
            # Qué publicó, y no solo cuántos: cambiar un comando por otro deja el
            # mismo número, y la huella es lo que dice qué menú quedó.
            log.info("menú de comandos publicado: %d (%s)",
                     len(comandos), huella_del_menu(comandos))
        except TelegramError as e:
            log.warning("no se pudo publicar el menú de comandos: %s", e)

    def publicar_descripciones(self, corta, larga):
        """Lo que Telegram muestra del bot antes de que la persona toque «Iniciar»: la corta en la página de
        `t.me/<bot>`, la larga en el chat vacío. Se publica al arrancar, como el menú, para que el texto salga de
        `textos.py` y cambie con el despliegue en vez de vivir a mano en BotFather.

        Un fallo acá NO tumba el bot (es la ficha, no el servicio), pero se dice cuál de las dos no quedó."""
        for metodo, campo, texto in (("setMyShortDescription", "short_description", corta),
                                     ("setMyDescription", "description", larga)):
            try:
                self._pedir(metodo, {campo: texto}, timeout=20)
                log.info("%s publicada: %d caracteres", metodo, len(texto))
            except TelegramError as e:
                log.warning("no se pudo publicar %s: %s", metodo, e)

    def actualizaciones(self, desde=None):
        datos = {"timeout": TIMEOUT_POLL, "allowed_updates": ["message",
                                                              "callback_query"]}
        if desde is not None:
            datos["offset"] = desde
        # Sin reintento acá: el del bucle es el que corresponde, porque
        # además tiene que volver a entrar para seguir atendiendo.
        return self._pedir("getUpdates", datos, reintentos=0)

    def enviar(self, chat_id, texto, botones=None):
        # Todo mensaje que sale por acá pasa por el reflow y por `partir`: es
        # el único punto por donde escribe el canal, así que no hay forma de
        # mandar algo sin adaptarlo, ni algo que Telegram vaya a rechazar por
        # largo.
        # Todo va como HTML de telegram, y todo lo que no llega
        # como `marcado.Marcado` se escapa (`marcado.py`). Un solo
        # modo para todos los mensajes: con dos, alguien termina mandando
        # marcas por el camino sin formato, o datos sin escapar por el otro.
        trozos = partir(reflow(marcado.a_html(texto)))
        resultado = None
        for i, trozo in enumerate(trozos):
            datos = {
                "chat_id": chat_id,
                "text": trozo,
                "parse_mode": "HTML",
                # SIEMPRE, no solo cuando hay token en el mensaje: ningún token
                # viaja por un canal que resuelva links, y hacerlo condicional es
                # confiar en que quien agregue un mensaje nuevo se acuerde de la regla.
                "link_preview_options": {"is_disabled": True},
            }
            # Los botones van en el ÚLTIMO trozo: contestan lo que se termina
            # de leer, no lo que quedó dos mensajes más arriba.
            if botones and i == len(trozos) - 1:
                datos["reply_markup"] = {"inline_keyboard": botones}
            try:
                resultado = self._pedir("sendMessage", datos)
            except TelegramError as e:
                # Un rechazo por el formato no puede dejar a la persona sin el
                # mensaje. Un 400 se trata como permanente, y sin esto el
                # mensaje desaparecería. Sale el mismo texto sin marcas, y se
                # cuenta: si pasa, algo armó HTML roto.
                if not _rechazo_de_formato(e):
                    raise
                log.warning("Telegram rechazó el formato; el mensaje sale sin marcas: %s", e)
                if self.al_degradar:
                    self.al_degradar()
                datos["text"] = marcado.sin_marcas(trozo)
                del datos["parse_mode"]
                resultado = self._pedir("sendMessage", datos)
        # El del último trozo: el sender guarda su id como el del envío.
        return resultado

    def responder_callback(self, callback_id, texto=None):
        """Telegram deja el botón "cargando" hasta que se responde.

        Ninguna falla de este acuse es fatal. Es cortesía: apaga el reloj del botón, y la persona ya
        recibió su respuesta por el mensaje. Si se propagara, el bot se caería con un
        `400 query is too old`, que es lo que Telegram contesta cuando alguien
        toca un botón viejo. **Y un botón viejo no es un abuso: es un mensaje
        congelado en el tiempo**, o sea algo que el producto ya sabe que
        pasa. Que eso tire el bot es un usuario haciendo algo previsible
        pagando por un detalle nuestro.

        Se registra en WARNING, porque el botón queda girando y eso sí se ve.
        """
        datos = {"callback_query_id": callback_id}
        if texto:
            datos["text"] = texto[:200]
        try:
            return self._pedir("answerCallbackQuery", datos)
        except TelegramError as e:
            log.warning("no se pudo acusar el botón (%s); la respuesta ya "
                        "salió por el mensaje", e)
            return None


def _rechazo_de_formato(error):
    return "can't parse entities" in str(error).lower()


_MARCA = re.compile(r"<(/?)[a-z]+[^>]*>")


def _corte_seguro(renglon, maximo):
    """Dónde cortar un renglón que no entra, sin partir una marca ni una
    entidad: un trozo con `<b>` sin cerrar lo rechaza Telegram."""
    corte, abiertas = maximo, []
    for m in _MARCA.finditer(renglon):
        if m.start() >= corte:
            break
        if m.end() > corte:
            corte = m.start()
            break
        if m.group(1):
            if abiertas:
                abiertas.pop()
        else:
            abiertas.append(m.start())
    if abiertas:
        corte = min(corte, abiertas[0])
    amp = renglon.rfind("&", 0, corte)
    if amp > renglon.rfind(";", 0, corte):
        corte = amp
    # Una marca que empieza en el primer carácter y no entra: se corta igual,
    # y ese trozo sale sin marcas por el reenvío de `enviar`.
    return corte if corte > 0 else maximo


def partir(texto, maximo=LARGO_MAXIMO):
    """Un texto largo en trozos que Telegram acepta, cortando por párrafos.

    Un mensaje largo no falla, desaparece: Telegram lo rechaza con 400, `_pedir`
    lo trata como permanente, y del lado de la persona es un comando que no
    contesta. Pasa con la FAQ, que no entra en un mensaje, y con cualquier texto largo.

    Corta entre párrafos, que es donde el texto ya se corta a propósito. Un
    párrafo solo que no entra se corta por renglones, y un renglón que no
    entra, por caracteres: preferimos un corte feo a un mensaje que no llega.

    Y no deja una pregunta colgada al final de un trozo con la respuesta en el
    siguiente: si el último párrafo termina en "?", pasa al trozo que viene.
    """
    def piezas(parrafo):
        if len(parrafo) <= maximo:
            return [parrafo]
        salida, actual = [], ""
        for renglon in parrafo.split("\n"):
            while len(renglon) > maximo:
                if actual:
                    salida.append(actual); actual = ""
                corte = _corte_seguro(renglon, maximo)
                salida.append(renglon[:corte]); renglon = renglon[corte:]
            candidato = f"{actual}\n{renglon}" if actual else renglon
            if len(candidato) > maximo:
                salida.append(actual); actual = renglon
            else:
                actual = candidato
        if actual:
            salida.append(actual)
        return salida

    trozos, actual = [], []
    for parrafo in texto.split("\n\n"):
        for pieza in piezas(parrafo):
            if actual and len("\n\n".join(actual + [pieza])) > maximo:
                colgada = None
                if len(actual) > 1 and actual[-1].rstrip().endswith("?"):
                    colgada = actual.pop()
                trozos.append("\n\n".join(actual))
                actual = []
                if colgada and len(f"{colgada}\n\n{pieza}") <= maximo:
                    actual = [colgada]
                elif colgada:
                    trozos.append(colgada)
            actual.append(pieza)
    if actual:
        trozos.append("\n\n".join(actual))
    return trozos


def boton_url(texto, url):
    return {"text": texto, "url": url}


def boton(texto, dato):
    return {"text": texto, "callback_data": dato}

"""Cliente del Bot API de Telegram, directo sobre HTTP y sin librería. No instales `python-telegram-bot`: este directorio lo tapa."""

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
    """Ocho caracteres que identifican el menú publicado, para comparar dos arranques en el log. Incluye el orden."""
    crudo = "|".join(f"{c['command']}:{c.get('description', '')}" for c in comandos)
    return hashlib.sha256(crudo.encode()).hexdigest()[:8]


log = logging.getLogger("telegram.api")

BASE = "https://api.telegram.org"

# A partir de este largo, una línea se considera ENVUELTA y no cortada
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
    """Deshace el envuelto del mail: junta una línea con la siguiente solo si viene llena. Las cortas y las sangradas no se tocan.
    Va en el canal y no en `textos.py`.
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
    """`de_red`: no llegamos a Telegram. `transitorio`: contestó algo que se arregla esperando (5xx, 429); se reintenta.
    `permanente` no. El 409 no es transitorio: hay otro proceso con el mismo token y hay que morir. `bloqueado`: la persona no
    recibe por este chat.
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
    """Saca el token de cualquier texto que salga del módulo: viaja en la URL y `requests` lo mete en sus excepciones, que irían al
    log y a `envios.error`.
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
    # Se inyecta en los tests para no dormir.
    dormir: object = time.sleep

    def __post_init__(self):
        # La falla de configuración muere al construir, no en el
        # primer mensaje. Un token vacío no puede degradarse a "no mandó".
        if not self.token:
            raise ValueError("falta el token del bot de Telegram")
        self.sesion = self.sesion or requests.Session()
        # `urllib3` en DEBUG loggea la línea de request entera, o sea
        # "POST /bot<token>/getUpdates HTTP/1.1". Nadie lo pone en DEBUG
        # propósito para ver el token: lo pone para diagnosticar otra cosa.
        logging.getLogger("urllib3").setLevel(logging.INFO)

    def _pedir(self, metodo, datos=None, timeout=TIMEOUT_HTTP, reintentos=None):
        """Reintenta errores de red y lo transitorio (5xx, 429). Es el único punto por donde el bot le habla a Telegram, así cubre
        todo método. Un reintento puede duplicar («al menos una vez»). Lo demás no se reintenta: el 400 de formato lo resuelve
        `enviar` sin marcas y el 403 bloquea. `reintentos=0` lo apaga (`actualizaciones` tiene su bucle).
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
        """Lo que Telegram tiene registrado, o None si no se pudo preguntar (no es lo mismo que «no coincide»). No lanza."""
        try:
            return self._pedir("getMyCommands", {}, timeout=20)
        except TelegramError as e:
            log.warning("no se pudo leer el menú de comandos: %s", e)
            return None

    def publicar_comandos(self, comandos):
        """Publica el menú de comandos al arrancar, para que no diverja del código. Un fallo no tumba el bot."""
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
        # Todo mensaje pasa por el reflow y `partir`, y sale como HTML: lo que no llega como `marcado.Marcado` se escapa.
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
        """Apaga el «cargando» del botón. Ninguna falla es fatal (un botón viejo da 400); se registra en WARNING."""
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
    """Parte un texto largo en trozos que Telegram acepta, por párrafos, renglones o caracteres. Un mensaje largo no falla,
    desaparece. No deja una pregunta separada de su respuesta.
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

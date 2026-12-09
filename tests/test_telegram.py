"""
Adaptador de Telegram.

Lo que se prueba acá es la traducción entre Telegram y el núcleo, no las reglas
del bot: esas ya tienen sus tests y el adaptador no las reimplementa. Lo que sí
es propio de este canal y no puede fallar: el /start como opt-in, la
idempotencia por update_id, y que el callback_data no sea confiable.
"""

import dobles
import pytest
import re
import requests

import textos
from datetime import date, datetime

import politicas


def recien():
    """El sello que pone el repositorio real en cada escritura de estado.

    Los dobles lo tienen que poner porque de ahí sale el vencimiento de la
    pregunta abierta: un doble que lo dejara en None daría "no hay pregunta"
    y los tests pasarían en verde sobre la rama equivocada.
    """
    return datetime.now(politicas.TZ)

from bot import comandos, sesion
from telegram import adaptador, api as mod_api
from sender import transporte


class APIFalsa:
    def __init__(self):
        self.enviados = []
        self.callbacks = []

    def enviar(self, chat_id, texto, botones=None):
        self.enviados.append((chat_id, texto, botones))
        return {"message_id": len(self.enviados)}

    def responder_callback(self, callback_id, texto=None):
        self.callbacks.append(callback_id)


class RepoTelegramFalso:
    def __init__(self, usuarios=None, mias=(1,)):
        self.usuarios = dict(usuarios or {})
        self.mias = set(mias)
        self.vistos = set()
        self.creados = []

    def usuario_por_chat(self, conn, chat_id):
        return self.usuarios.get(chat_id)

    def crear_usuario_con_chat(self, conn, chat_id, optin_texto):
        self.creados.append((chat_id, optin_texto))
        self.usuarios[chat_id] = 77
        return 77

    def update_ya_visto(self, conn, update_id):
        ya = update_id in self.vistos
        self.vistos.add(update_id)
        return ya

    def pertenece(self, conn, usuario_id, suscripcion_id):
        return suscripcion_id in self.mias


class BotRepoFalso:
    def __init__(self):
        self.hecho = []
        self._visto_at = datetime.now(politicas.TZ)
        self.activas = [{"id": 1, "alias": "divorcio", "nivel": "CLAVE",
                         "iue": "999-99999/2099", "sede": "s",
                         "ultimo_mov_at": None}]

    def estado(self, conn, uid):
        return {"iue_pendiente": None, "confirmacion": None,
                "confirmacion_id": None, "confirmacion_at": None,
                "eligiendo": None, "eligiendo_id": None,
                "eligiendo_arg": None, "actualizado_at": recien()}

    def guardar_estado(self, conn, uid, iue_pendiente=None, confirmacion=None,
                       confirmacion_id=None, eligiendo=None,
                       eligiendo_id=None, eligiendo_arg=None):
        self.hecho.append(("estado", iue_pendiente))

    def sumar_intento(self, conn, usuario_id):
        return 1

    def desaparecido(self, conn, expediente_id):
        """Si dejó de aparecer (B743). El real lee `estado` de `expedientes`; los dobles, nunca."""
        return (False, None)

    def visto_at(self, conn, expediente_id):
        """Cuándo miramos el expediente. El real lo lee de `expedientes`.

        Devuelve un momento de verdad y no None: con None la línea de "lo
        miramos tal día" desaparece, y los tests que verifican que SÍ sale
        pasarían en verde sin ejercerla (sección 14).
        """
        return self._visto_at

    def expediente_para_refrescar(self, conn, expediente_id, desde):
        """Sin gancho al PJ no hay refresco, así que nunca hay qué refrescar."""
        return None

    def suscripciones(self, conn, uid):
        return list(self.activas)

    def ultima_avisada(self, conn, uid):
        return None

    def cambiar_nivel(self, conn, sid, nivel):
        self.hecho.append(("nivel", sid, nivel))

    def baja(self, conn, sid):
        self.hecho.append(("baja", sid))

    def alias_de(self, conn, sid):
        return "divorcio"


@pytest.fixture
def montar(monkeypatch):
    def _montar(usuarios=None, mias=(1,)):
        repo = RepoTelegramFalso(usuarios, mias)
        bot_repo = BotRepoFalso()
        monkeypatch.setattr(adaptador, "repo", repo)
        monkeypatch.setattr(adaptador, "bot_repo", bot_repo)
        return APIFalsa(), repo, bot_repo
    return _montar


def mensaje(texto, chat_id=5, update_id=1):
    return {"update_id": update_id,
            "message": {"text": texto, "chat": {"id": chat_id}}}


def toque(dato, chat_id=5, update_id=2):
    return {"update_id": update_id,
            "callback_query": {"id": "cb1", "data": dato,
                               "message": {"chat": {"id": chat_id}}}}


def ws(estado="DATOS DEL EXPEDIENTE"):
    return lambda iue: {"estado": estado, "sede": "s", "ultimo_mov_at": None}


# --- el /start como opt-in --------------------------------------------------

def test_start_crea_el_usuario_y_registra_el_optin(montar):
    api, repo, _ = montar()
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("/start"), ws())
    assert repo.creados == [(5, "/start")]
    assert textos.pedir_iue(adaptador.BASE_URL) in api.enviados[0][1]


def _escritas_de_origen(conn):
    import metricas
    return [p[1] for sql, p in conn.ejecutado
            if "metricas_diarias" in sql and p[1].startswith(
                metricas.PREFIJO_ENTRADA_ORIGEN)]


def test_start_con_portada_cuenta_la_puerta_y_responde_como_start(montar):
    """B320: el `start` es el nombre de la puerta. Sube el contador del día
    por origen y la persona recibe lo mismo que con `/start` a secas."""
    api, repo, _ = montar()
    conn = dobles.ConexionFalsa()
    adaptador.procesar(conn, api, mensaje("/start portada"), ws())
    assert _escritas_de_origen(conn) == ["entrada_origen:portada"]
    assert textos.pedir_iue(adaptador.BASE_URL) in api.enviados[0][1]


def test_el_contador_de_la_puerta_no_lleva_nada_de_la_cuenta(montar):
    api, repo, _ = montar()
    conn = dobles.ConexionFalsa()
    adaptador.procesar(conn, api, mensaje("/start portada", chat_id=4321), ws())
    escritas = [p for sql, p in conn.ejecutado if "metricas_diarias" in sql]
    assert escritas and all("4321" not in str(p) and "77" not in str(p[1:2])
                            for p in escritas)


def test_un_start_desconocido_no_rompe_y_se_cuenta_como_otro(montar):
    api, repo, _ = montar()
    conn = dobles.ConexionFalsa()
    adaptador.procesar(conn, api, mensaje("/start Perez-2020"), ws())
    assert _escritas_de_origen(conn) == ["entrada_origen:otro"]
    assert textos.pedir_iue(adaptador.BASE_URL) in api.enviados[0][1]


def test_el_optin_de_un_start_con_texto_libre_no_guarda_el_texto(montar):
    """B425: el opt-in guarda el nombre de la puerta o `otro`, nunca lo que
    escribió la persona después de `/start`."""
    api, repo, _ = montar()
    conn = dobles.ConexionFalsa()
    adaptador.procesar(conn, api, mensaje("/start Perez-2020 juicio"), ws())
    adaptador.procesar(conn, api, mensaje("/start Gomez-2021", chat_id=999, update_id=2), ws())
    adaptador.procesar(conn, api, mensaje("/start portada", chat_id=998, update_id=3), ws())
    guardados = [t for _, t in repo.creados]
    assert "/start Perez-2020 juicio" not in guardados
    assert all("Perez" not in t and "Gomez" not in t for t in guardados)
    assert guardados[-1] == "/start portada"


def test_start_a_secas_no_cuenta_ninguna_puerta(montar):
    api, repo, _ = montar()
    conn = dobles.ConexionFalsa()
    adaptador.procesar(conn, api, mensaje("/start"), ws())
    assert _escritas_de_origen(conn) == []


def test_start_repetido_no_duplica_el_usuario(montar):
    api, repo, _ = montar(usuarios={5: 77})
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("/start"), ws())
    assert repo.creados == []
    # Ya existía y sigue un expediente: se lo saluda de nuevo con su lista, no se le pide el número.
    assert textos.BOT_HOLA_DE_NUEVO in api.enviados[0][1]


def test_el_primer_mensaje_es_el_optin_aunque_no_sea_start(montar):
    """El opt-in del canal es el ACTO de escribirle al bot, no la cadena
    `/start`. Un chat_id no se puede escribir: existe únicamente porque esa
    persona abrió el chat y mandó algo."""
    api, repo, _ = montar()
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("?"), ws())
    assert len(repo.creados) == 1
    # B607 (1): se guarda una CONSTANTE, nunca el literal de lo que escribió (podía ser una cédula, escrita después de /borrar_todo).
    assert repo.creados[0][1] == textos.OPTIN_TELEGRAM_PRIMER_MENSAJE


def test_B607_el_primer_mensaje_con_un_dato_personal_no_queda_en_el_optin(montar):
    api, repo, _ = montar()
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("mi cedula es 1.234.567-8 y quiero seguir un juicio"), ws())
    assert len(repo.creados) == 1
    guardado = repo.creados[0][1]
    assert guardado == textos.OPTIN_TELEGRAM_PRIMER_MENSAJE and "1.234" not in guardado and "cedula" not in guardado
    assert adaptador._optin_de("/start") == "/start", "el comando solo es el comando, no un dato de la persona"


def test_el_primer_mensaje_con_una_iue_no_se_pierde(montar):
    """EL BUG QUE ESTO ARREGLA. El bot contestaba "pasame el número (IUE)",
    la persona lo pasaba, y le repetía el mismo mensaje porque seguía sin
    existir: el texto pedía algo que el propio bot iba a rechazar."""
    api, repo, _ = montar()

    # UNA IUE QUE NO SIGUE TODAVÍA: el doble arranca con una suscripción a
    # 999-99999/2099, y con esa lo que se ejerce es "ya lo seguís" y no el
    # reconocimiento, que es lo que este test mira.
    adaptador.procesar(dobles.ConexionFalsa(), api,
                       mensaje("999-77777/2099"), ws())

    respuesta = api.enviados[0][1]
    assert textos.pedir_iue(adaptador.BASE_URL) not in respuesta, "se tragó el número"
    # PASO 1: reconocimiento. El "¿lo sigo?" viene después (sección 8).
    assert textos.BOT_RECONOCES in respuesta


def test_a_quien_recien_llega_y_escribe_cualquier_cosa_se_lo_recibe(montar):
    """La bienvenida reemplaza al "no entendí", que es una mala forma de
    saludar a quien acaba de llegar."""
    api, repo, _ = montar()
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("hola"), ws())
    assert textos.pedir_iue(adaptador.BASE_URL) in api.enviados[0][1]
    assert len(repo.creados) == 1


def test_el_que_ya_esta_y_escribe_cualquier_cosa_recibe_la_ayuda(montar):
    """La bienvenida es para la primera vez. Después, lo que no es comando
    contesta la ayuda, como siempre."""
    api, _, _ = montar(usuarios={5: 77})
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("hola"), ws())
    assert api.enviados[0][1] == textos.BOT_NO_ENTENDI


# --- la barra de Telegram es forma, no intención ---------------------------

def test_los_comandos_con_barra_llegan_al_nucleo(montar):
    api, _, _ = montar(usuarios={5: 77})
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("/ayuda"), ws())
    assert api.enviados[0][1] == sesion.ayuda()


def test_lo_que_no_es_comando_sigue_contestando_la_ayuda(montar):
    """Los botones no habilitan conversación libre."""
    api, _, _ = montar(usuarios={5: 77})
    adaptador.procesar(dobles.ConexionFalsa(), api,
                       mensaje("hola, qué hago con esto?"), ws())
    assert api.enviados[0][1] == textos.BOT_NO_ENTENDI


# --- el callback_data no es confiable ---------------------------------------

def test_un_boton_con_suscripcion_ajena_no_hace_nada(montar):
    """Sin esta validación, cualquiera que edite el dato de un botón le da de
    baja la suscripción a otra persona."""
    api, _, bot_repo = montar(usuarios={5: 77}, mias=(1,))
    adaptador.procesar(dobles.ConexionFalsa(), api, toque("BAJA:999"), ws())
    assert bot_repo.hecho == []
    assert api.enviados[0][1] == textos.BOT_NO_ENTENDI
    assert api.callbacks == ["cb1"]


def test_un_boton_propio_actua_sobre_su_expediente(montar):
    # Con «Más avisos», que actúa de un toque: «Menos avisos» pregunta antes desde B931 (test_b931_ficha_y_menos.py).
    api, _, bot_repo = montar(usuarios={5: 77}, mias=(1,))
    adaptador.procesar(dobles.ConexionFalsa(), api, toque("MAS:1"), ws())
    assert ("nivel", 1, "MAS") in bot_repo.hecho
    assert api.callbacks == ["cb1"]


def test_el_callback_siempre_se_responde(montar):
    """Telegram deja el botón cargando hasta que se contesta."""
    api, _, _ = montar(usuarios={}, mias=())
    adaptador.procesar(dobles.ConexionFalsa(), api, toque("MENOS:1"), ws())
    assert api.callbacks == ["cb1"]


# --- idempotencia -----------------------------------------------------------

def test_el_mismo_update_se_procesa_una_sola_vez(montar):
    api, repo, _ = montar(usuarios={5: 77})

    class APIConUpdates(APIFalsa):
        def actualizaciones(self, desde=None):
            return [mensaje("/ayuda", update_id=7)] if desde is None else []

    api = APIConUpdates()
    adaptador.correr(lambda: dobles.ConexionFalsa(), api, ws(), vueltas=2)
    assert len(api.enviados) == 1


def test_un_update_que_falla_no_frena_el_bucle(montar, caplog):
    """Se marca visto ANTES de procesar: si se marcara después, un update que
    hace fallar el proceso vuelve en cada vuelta y el bucle no avanza nunca."""
    api, repo, _ = montar(usuarios={5: 77})

    def explota(iue):
        raise RuntimeError("boom")

    class APIConUpdates(APIFalsa):
        def __init__(self):
            super().__init__()
            self.vueltas = 0

        def actualizaciones(self, desde=None):
            self.vueltas += 1
            return [mensaje("999-99999/2099", update_id=9)] if self.vueltas == 1 else []

    api = APIConUpdates()
    with caplog.at_level("ERROR"):
        adaptador.correr(lambda: dobles.ConexionFalsa(), api, explota, vueltas=3)
    assert api.vueltas == 3          # el bucle siguió


# --- el cliente HTTP --------------------------------------------------------

def test_las_previews_van_desactivadas_siempre():
    """La regla de la sección 6 es que ningún token viaje por un canal que
    resuelva links. Hacerlo condicional es confiar en que quien agregue un
    mensaje nuevo se acuerde."""
    enviado = {}

    class SesionFalsa:
        def post(self, url, json=None, timeout=None):
            enviado.update(json)

            class R:
                content = b"{}"
                status_code = 200

                def json(self):
                    return {"ok": True, "result": {"message_id": 1}}
            return R()

    api = mod_api.API(token="x", sesion=SesionFalsa(), dormir=lambda _: None)
    api.enviar(5, "hola sin token")
    assert enviado["link_preview_options"] == {"is_disabled": True}


def test_un_token_vacio_muere_al_construir():
    with pytest.raises(ValueError):
        mod_api.API(token="", dormir=lambda _: None)


# --- el bloqueo es el rebote duro de este canal -----------------------------

def _api_que_falla(status, descripcion):
    class SesionFalsa:
        def post(self, url, json=None, timeout=None):
            class R:
                content = b"{}"
                status_code = status

                def json(self):
                    return {"ok": False, "description": descripcion}
            return R()
    return mod_api.API(token="x", sesion=SesionFalsa(), dormir=lambda _: None)


def test_bot_bloqueado_es_permanente():
    """403 "bot was blocked by the user" no se reintenta: marca el destino."""
    from sender.transporte import TransporteTelegram

    t = TransporteTelegram(api=_api_que_falla(403, "bot was blocked by the user"))
    r = t.enviar((5, "hola", None))
    assert r.ok is False and r.permanente is True


def test_un_error_transitorio_no_bloquea_a_nadie():
    from sender.transporte import TransporteTelegram

    t = TransporteTelegram(api=_api_que_falla(500, "Internal Server Error"))
    r = t.enviar((5, "hola", None))
    assert r.ok is False and r.permanente is False


def test_un_envio_ok_devuelve_el_message_id():
    from sender.transporte import TransporteTelegram

    api = APIFalsa()
    t = TransporteTelegram(api=api)
    r = t.enviar((5, "hola", [[{"text": "x", "callback_data": "AYUDA"}]]))
    assert r.ok is True and r.proveedor_id == "1"
    assert api.enviados[0][2] == [[{"text": "x", "callback_data": "AYUDA"}]]


# --- el token no sale por ningún lado ---------------------------------------
#
# El token viaja en la URL, así que `requests` lo pone en el mensaje de toda
# excepción de red. De ahí llega al log por `log.exception` y a la columna
# `envios.error` por el transporte. Estos tests ejercen la garantía que los
# comentarios de `telegram/api.py` afirman.

TOKEN_INVENTADO = "123456789:" + "Z" * 35


class SesionQueRevienta:
    """Imita a `requests`: el mensaje de la excepción trae la URL entera."""

    def __init__(self, excepcion=None):
        self.excepcion = excepcion or requests.ConnectionError

    def post(self, url, json=None, timeout=None):
        raise self.excepcion(
            f"HTTPSConnectionPool(host='api.telegram.org', port=443): "
            f"Max retries exceeded with url: {url}")


def test_una_falla_de_red_no_arrastra_el_token():
    api = mod_api.API(token=TOKEN_INVENTADO, sesion=SesionQueRevienta(), dormir=lambda _: None)
    with pytest.raises(mod_api.TelegramError) as e:
        api.verificar()
    assert TOKEN_INVENTADO not in str(e.value)
    assert "ConnectionError" in str(e.value)


@pytest.mark.parametrize("excepcion", [requests.ConnectionError, requests.Timeout,
                                       requests.RequestException])
def test_la_url_de_la_api_no_vuelve_a_ninguna_excepcion(excepcion):
    """LA URL, NO SOLO EL TOKEN (CLAUDE.md, 14.6). Si la URL aparece en el
    mensaje o en el traceback, el reemplazo de la excepción se deshizo, aunque
    hoy el token de la prueba no coincida. Es lo que alguien "simplifica"."""
    import traceback

    api = mod_api.API(token=TOKEN_INVENTADO, sesion=SesionQueRevienta(excepcion), dormir=lambda _: None)
    try:
        api.enviar(5, "hola")
    except mod_api.TelegramError as e:
        mensaje, entero = str(e), traceback.format_exc()
    for texto in (mensaje, entero):
        assert "api.telegram.org" not in texto
        assert "/bot" not in texto


def test_el_traceback_de_una_falla_de_red_no_trae_el_token():
    """`from None` corta el encadenado: sin eso el traceback imprime la
    original, que sí trae la URL."""
    import traceback

    api = mod_api.API(token=TOKEN_INVENTADO, sesion=SesionQueRevienta(), dormir=lambda _: None)
    try:
        api.verificar()
    except mod_api.TelegramError:
        entero = traceback.format_exc()
    assert TOKEN_INVENTADO not in entero


def test_el_transporte_no_guarda_el_token_en_la_columna_error():
    """`envios.error` es una columna: guardar el mensaje entero es persistir
    la credencial en la base."""
    from sender.transporte import TransporteTelegram

    api = mod_api.API(token=TOKEN_INVENTADO, sesion=SesionQueRevienta(), dormir=lambda _: None)
    r = TransporteTelegram(api=api).enviar((5, "hola", None))
    assert r.ok is False
    assert TOKEN_INVENTADO not in (r.error or "")


def test_una_descripcion_de_telegram_que_repita_el_token_va_censurada():
    """No pasa hoy. Se censura igual, porque la descripción la escribe el otro
    lado y la repetimos tal cual."""
    api = _api_que_falla(401, f"Unauthorized: {TOKEN_INVENTADO}")
    api.token = TOKEN_INVENTADO
    with pytest.raises(mod_api.TelegramError) as e:
        api.verificar()
    assert TOKEN_INVENTADO not in str(e.value)
    assert "<TOKEN>" in str(e.value)


def test_el_patron_del_escaneo_agarra_un_token_de_verdad():
    """R5: el patrón del escaneo previo al commit tiene que matchear la forma
    real del token, y no la del ejemplo que documentamos."""
    import re

    patron = re.compile(r"[0-9]{6,12}:[A-Za-z0-9_-]{35}")
    assert patron.search(TOKEN_INVENTADO)
    assert not patron.search("123456:<token>")


# --- la confirmación de la baja inferida ------------------------------------

class BotRepoConPendiente(BotRepoFalso):
    def __init__(self, confirmacion=None, confirmacion_id=None):
        super().__init__()
        self._sello = recien()
        self._estado = {"iue_pendiente": None, "confirmacion": confirmacion,
                        "confirmacion_id": confirmacion_id,
                        "confirmacion_at": None}

    def estado(self, conn, uid):
        import politicas
        from datetime import datetime
        e = dict(self._estado)
        e.setdefault("actualizado_at", self._sello)
        if e["confirmacion"]:
            e["confirmacion_at"] = datetime.now(politicas.TZ)
        return e

    def guardar_estado(self, conn, uid, iue_pendiente=None, confirmacion=None,
                       confirmacion_id=None, eligiendo=None,
                       eligiendo_id=None, eligiendo_arg=None):
        self._estado = {"iue_pendiente": iue_pendiente,
                        "confirmacion": confirmacion,
                        "confirmacion_id": confirmacion_id,
                        "confirmacion_at": None, "eligiendo": eligiendo,
                        "eligiendo_id": eligiendo_id,
                        "eligiendo_arg": eligiendo_arg,
                        "actualizado_at": recien()}
        self.hecho.append(("estado", confirmacion))

    def sumar_intento(self, conn, usuario_id):
        self._estado["intentos"] = self._estado.get("intentos", 0) + 1
        return self._estado["intentos"]


def test_la_baja_inferida_llega_con_botones(monkeypatch):
    """El botón "Sí" manda BAJA con la suscripción explícita, que es el camino
    que no vuelve a preguntar: convierte la inferencia en elección."""
    repo = RepoTelegramFalso({5: 77})
    bot_repo = BotRepoConPendiente()
    monkeypatch.setattr(adaptador, "repo", repo)
    monkeypatch.setattr(adaptador, "bot_repo", bot_repo)
    api = APIFalsa()

    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("BAJA"), ws())

    texto, botones = api.enviados[0][1], api.enviados[0][2]
    assert '¿Dejamos de seguir «divorcio»?' in texto
    assert ("baja", 1) not in bot_repo.hecho
    # El "No" lleva la marca de la pregunta (14/09/2026); el "Sí" lleva la
    # suscripción, que ya dice a qué contesta.
    # B624 M16: un botón por fila (con el texto agrandado Telegram corta el rótulo si van de a dos).
    assert botones[0][0] == {"text": textos.BOTON_BAJA_SI, "callback_data": "BAJA:1"}
    assert botones[1][0]["text"] == textos.BOTON_BAJA_NO
    assert re.fullmatch(r"NO@\d+", botones[1][0]["callback_data"])


def test_un_mensaje_normal_no_lleva_botones(monkeypatch):
    repo = RepoTelegramFalso({5: 77})
    monkeypatch.setattr(adaptador, "repo", repo)
    monkeypatch.setattr(adaptador, "bot_repo", BotRepoConPendiente())
    api = APIFalsa()
    # Era «/ayuda», que desde B909 (n.º 17) lleva sus cuatro botones: el mensaje normal es otro.
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("/privacidad"), ws())
    assert api.enviados[0][2] is None


@pytest.mark.parametrize("edictos", [True, False])
def test_B909_la_ayuda_lleva_los_botones_del_documento_y_cada_uno_es_un_comando_que_existe(monkeypatch, edictos):
    """N.º 17 (bandeja 25/11/2026 08:40): «¿Qué querés hacer?» con «Seguir un expediente», «Mis expedientes»,
    «Edictos con mi nombre» (solo con el seguimiento prendido), uno por fila. Cada botón manda un comando que el parser
    reconoce, el mismo que escribirlo. «Borrar todo» salió de los botones en B932 (auditoría de Telegram, bandeja
    26/11/2026 14:00): queda en /borrar_todo, y la ayuda abre con una línea de qué es expe."""
    monkeypatch.setattr(adaptador.politicas, "EDICTOS_ACTIVO", edictos)
    repo = RepoTelegramFalso({5: 77})
    monkeypatch.setattr(adaptador, "repo", repo)
    monkeypatch.setattr(adaptador, "bot_repo", BotRepoConPendiente())
    api = APIFalsa()
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("/ayuda"), ws())
    import marcado
    _, texto, botones = api.enviados[0]
    assert marcado.sin_marcas(texto).startswith(f"{textos.BOT_AYUDA_QUE_ES}\n\n{textos.BOT_AYUDA}")
    rotulos = [f[0]["text"] for f in botones]
    esperados = ["Seguir un expediente", "Mis expedientes"] + (["Edictos con mi nombre"] if edictos else [])
    assert rotulos == esperados and all(len(f) == 1 for f in botones)
    nombres = [comandos.parsear(f[0]["callback_data"]).nombre for f in botones]
    assert nombres == [comandos.ALTA, comandos.LISTA] + ([comandos.EDICTOS] if edictos else [])
    assert comandos.BORRAR not in nombres
    assert not any("@" in f[0]["callback_data"] for f in botones), "no contestan una pregunta"


# --- el gancho de consulta devuelve lo que el núcleo lee --------------------
#
# El adaptador devolvía la respuesta CRUDA del WS, que no trae `sede` ni
# `ultimo_mov_at`: hay que derivarlas de la lista de movimientos. El núcleo
# leía las dos claves, no las encontraba, y caía a los dos fallbacks a la vez:
# "Encontré el expediente en el Poder Judicial" y "Último movimiento: sin
# registrar". Ninguna de las dos frases es un error, así que nada falló.
#
# Ningún test lo agarraba porque todos los dobles del bot devuelven ya la
# forma normalizada: el doble era más correcto que el código de producción.

RESPUESTA_CRUDA = {
    "estado": "DATOS DEL EXPEDIENTE",
    "iue_consultada": "999-99999/2099",
    "caratula": "PEREZ, JUAN C/ RODRIGUEZ",
    "movimientos": [
        {"fecha": "01/09/2026", "tipo": "Mesa De Giro", "decreto": "",
         "sede": "Jdo.Ldo. Ejemplo 1ºT"},
        {"fecha": "08/09/2026", "tipo": "Decreto", "decreto": "5/2026",
         "sede": "Jdo.Ldo. Ejemplo 2ºT"},
    ],
}


def test_el_gancho_del_adaptador_normaliza_la_respuesta():
    from datetime import date

    class SesionFalsa:
        def post(self, *a, **k):
            raise AssertionError("no debería llegar acá")

    consultar = adaptador._consultar_pj(SesionFalsa())
    # Se pisa la llamada al WS, no el gancho: lo que se prueba es la
    # traducción, no el transporte.
    adaptador.pj.consultar_iue = lambda s, u, i, timeout=None: RESPUESTA_CRUDA
    try:
        datos = consultar("999-99999/2099")
    finally:
        import importlib
        importlib.reload(adaptador.pj)

    assert datos["estado"] == "DATOS DEL EXPEDIENTE"
    assert datos["sede"] == "Jdo.Ldo. Ejemplo 2ºT"     # la del más reciente
    assert datos["ultimo_mov_at"] == date(2026, 9, 8)
    assert datos["iue"] == "999-99999/2099"


def test_el_gancho_no_deja_pasar_la_caratula():
    """La forma normalizada es también un filtro. Lo que el núcleo recibe trae la carátula en UNA clave, la de
    «¿Es tu expediente?» (B901), y en ninguna otra los nombres de las partes."""
    from bot import sesion as mod_sesion

    datos = mod_sesion.datos_del_expediente(lambda i: RESPUESTA_CRUDA, "x")

    # `pedidos` es un número: cuántos POST hizo la consulta, para contarlos.
    # `movimientos_ws` también (14/09/2026): cuántos movimientos devolvió el WS
    # antes de descartar los de fecha ilegible. Distingue un listado vacío de
    # uno que no pudimos leer, y no trae nada de la carátula.
    #
    # AMPLIAR ESTA LISTA ES LO QUE ESTE TEST EXISTE PARA HACER DIFÍCIL (sección
    # 14.3). Una clave nueva entra solo con su motivo acá, y con su tipo
    # exigido abajo: un número no tiene dónde traer un nombre.
    assert set(datos) == {"estado", "sede", "ultimo_mov_at", "iue",
                          "movimientos", "caratula", "pedidos", "movimientos_ws"}
    assert type(datos["movimientos_ws"]) is int
    assert type(datos["pedidos"]) is int
    # LA CARÁTULA ENTERA, para «¿Es tu expediente?» (B901, bandeja 24/11/2026 23:00, A; B582 recortaba a 15).
    # Los movimientos van ya traducidos a filas, no como los devuelve el WS:
    # el núcleo tampoco ve los campos crudos.
    #
    # LA CLAVE `caratula` ES LA ÚNICA PUERTA: los nombres de las partes no viajan en ninguna otra clave.
    assert datos["caratula"] == "PEREZ, JUAN C/ RODRIGUEZ"
    sin_caratula = {k: v for k, v in datos.items() if k != "caratula"}
    for nombre in ("JUAN", "PEREZ", "RODRIGUEZ"):
        assert nombre not in repr(sin_caratula), nombre


def test_los_dos_adaptadores_normalizan_igual():
    """Un núcleo con adaptadores: la traducción vive en el núcleo, no una copia
    por canal. Cuando vivía en `web/alta.py`, Telegram no la tenía."""
    from bot import sesion as mod_sesion
    from web import alta as mod_alta

    class PJFalso:
        pass

    mod_alta.pj.consultar_iue = lambda s, u, i, timeout=None: RESPUESTA_CRUDA
    try:
        por_web = mod_alta._datos_del_expediente(PJFalso(), "999-99999/2099")
    finally:
        import importlib
        importlib.reload(mod_alta.pj)

    directo = mod_sesion.datos_del_expediente(lambda i: RESPUESTA_CRUDA,
                                              "999-99999/2099")
    assert por_web == directo


# --- el reflow, en el borde del canal ---------------------------------------
#
# Los textos están escritos para el mail, que es de ancho fijo. Telegram usa
# tipografía proporcional y envuelve solo, así que los cortes duros quedan a
# mitad de frase: "puede estar / en un sistema / del Poder Judicial...".

def test_une_lo_que_venia_envuelto_por_el_ancho():
    from telegram.api import reflow

    # EL TEXTO SE ACORTÓ EL 07/10/2026 (B317) Y ESTE TEST AVISÓ, que es la
    # segunda vez que pasa con él: usa una constante como vehículo, así que
    # cambiarla puede dejarlo sin la línea llena que su regla necesita.
    # **Por eso se verifica que el caso siga siendo el caso**: la primera línea
    # tiene que venir llena, o el reflow no tendría nada que unir.
    from telegram.api import LARGO_ENVUELTA
    primera = textos.BOT_NO_ENCONTRADO_SIN_LINK.split("\n")[2]
    assert len(primera) >= LARGO_ENVUELTA, (
        f"la línea ya no viene llena ({len(primera)}), así que este test dejó "
        f"de probar su regla")
    r = reflow(textos.BOT_NO_ENCONTRADO_SIN_LINK)
    assert "Poder Judicial, en https://" in r, "la línea envuelta se unió"
    # El párrafo aparte sigue aparte.
    assert r.splitlines()[0] == "No encontramos ese expediente."
    assert r.splitlines()[1] == ""


def test_no_une_lo_que_se_corto_a_proposito():
    """Una línea corta es un título, un ítem de lista o un final de párrafo:
    ahí el corte es lo que la persona tiene que ver."""
    from telegram.api import reflow

    lista = "\n".join(["Estos son los expedientes que seguís:", "",
                       "1. cautelar, último movimiento 09/09/2026",
                       "2. pensión, último movimiento 03/09/2026"])
    assert reflow(lista).splitlines()[2:] == [
        "1. cautelar, último movimiento 09/09/2026",
        "2. pensión, último movimiento 03/09/2026"]


def test_la_ayuda_conserva_su_estructura():
    """Si uniera los comandos con sus descripciones, la ayuda se vuelve un
    bloque ilegible justo donde la persona busca qué escribir."""
    from telegram.api import reflow

    lineas = reflow(textos.BOT_COMANDOS).splitlines()
    # Con barra y en su propia línea: es lo que Telegram convierte en enlace.
    # Pegado a la descripción dejaría de ser tocable y de leerse.
    # FORMATO COMPACTO (14/09/2026): un comando por renglón, y dos renglones
    # largos seguidos no se juntan.
    assert any(l.startswith("/expedientes - ") for l in lineas)
    assert any(l.startswith("/mas - ") for l in lineas)
    assert any(l.startswith("/menos - ") for l in lineas)


def test_une_la_continuacion_dentro_de_un_bloque_sangrado():
    """La sangría es estructura, pero adentro de un mismo bloque el envuelto
    es envuelto igual."""
    from telegram.api import reflow

    r = reflow("  Lo busco y, si lo encuentro, te ofrezco seguirlo para "
               "avisarte de sus\n  movimientos")
    assert r == ("  Lo busco y, si lo encuentro, te ofrezco seguirlo para "
                 "avisarte de sus movimientos")


def test_sangrias_distintas_no_se_juntan():
    """Es lo que separa la línea del día de su detalle en la vista por día."""
    from telegram.api import reflow

    texto = ("  09/09/2026 · Un título que es largo para llegar al umbral de "
             "envuelto\n               el detalle")
    assert len(reflow(texto).splitlines()) == 2


def test_todo_mensaje_pasa_por_el_reflow():
    """En el borde del canal y no en cada llamada: no hay forma de mandar algo
    sin adaptarlo."""
    enviado = {}

    class SesionFalsa:
        def post(self, url, json=None, timeout=None):
            enviado.update(json)

            class R:
                content = b"{}"
                status_code = 200

                def json(self):
                    return {"ok": True, "result": {"message_id": 1}}
            return R()

    api = mod_api.API(token="x", sesion=SesionFalsa(), dormir=lambda _: None)
    api.enviar(5, textos.BOT_NO_ENCONTRADO_SIN_LINK)
    assert "Poder Judicial, en https://" in enviado["text"]


def test_los_botones_desaparecen_cuando_ya_eligio(montar):
    """NOMBRE pide dos cosas. Si se mirara solo `eligiendo`, después de elegir
    el expediente la lista volvería a aparecer debajo de "decime qué nombre le
    pongo", como si la elección no hubiera pasado."""
    conn = dobles.ConexionFalsa()

    class Estado(BotRepoFalso):
        def __init__(self, **e):
            super().__init__()
            self._e = {"iue_pendiente": None, "confirmacion": None,
                       "confirmacion_id": None, "confirmacion_at": None,
                       "eligiendo": None, "eligiendo_id": None,
                       "eligiendo_arg": None, "actualizado_at": recien(), **e}

        def estado(self, conn, uid):
            return dict(self._e)

    import telegram.adaptador as ad

    eligiendo = Estado(eligiendo="ALIAS")
    ad.bot_repo = eligiendo
    assert ad.botones_pendientes(conn, 1), "falta la lista para elegir"

    ya_eligio = Estado(eligiendo="ALIAS", eligiendo_id=1)
    ad.bot_repo = ya_eligio
    # B624 M2: ya elegido el expediente, el único botón es «Dejarlo como…» (cierra la
    # pregunta del nombre); la LISTA de expedientes no tiene que volver a salir.
    botones = ad.botones_pendientes(conn, 1)
    assert [[b["text"] for b in f] for f in botones or []] == [[textos.BOTON_ALIAS_DEJAR.format(alias="divorcio")]], \
        "la lista volvió a salir"


# --- el menú nativo sale de la ayuda ---------------------------------------

def test_el_menu_sale_de_la_ayuda_y_no_de_una_segunda_lista():
    """Dos listas de comandos divergen: alguien agrega uno a la ayuda, se
    olvida del menú, y el menú enseña un vocabulario viejo sin que falle nada.
    """
    from telegram.adaptador import comandos_del_menu

    menu = comandos_del_menu()
    nombres = [c["command"] for c in menu]
    # `/preguntas` desde el 24/09/2026 (B265): el menú de la ayuda lo nombra
    # así. `/preguntas_frecuentes` y `/que_es` siguen en el parser, para quien
    # los aprendió.
    assert "expedientes" in nombres and "preguntas" in nombres
    assert len(menu) >= 10


def test_todos_los_comandos_del_menu_los_reconoce_el_parser():
    """El menú es lo que Telegram le ofrece a la persona al escribir "/". Si
    ofreciera uno que el parser no conoce, tocarlo contestaría "no entendí",
    que es la peor forma de un menú."""
    from telegram.adaptador import comandos_del_menu, normalizar_comando

    for c in comandos_del_menu():
        crudo = normalizar_comando("/" + c["command"])
        assert comandos.parsear(crudo).nombre != comandos.DESCONOCIDO, c


def test_el_menu_respeta_los_limites_de_telegram():
    """Comando de hasta 32 caracteres en minúscula, descripción de hasta 256.
    Telegram rechaza el `setMyCommands` entero si uno solo no cumple, así que
    el menú quedaría sin publicar y el síntoma sería que no aparece."""
    from telegram.adaptador import comandos_del_menu

    for c in comandos_del_menu():
        assert 1 <= len(c["command"]) <= 32
        assert c["command"] == c["command"].lower()
        assert all(x.isalnum() or x == "_" for x in c["command"]), c
        assert 1 <= len(c["description"]) <= 256


def test_el_guion_bajo_es_un_espacio_solo_en_el_comando():
    """Telegram no admite espacios en un comando, así que `BORRAR TODO` se
    escribe `/borrar_todo`. El argumento NO se toca: un alias con guion bajo
    tiene que quedar como lo escribió la persona."""
    from telegram.adaptador import normalizar_comando

    assert comandos.parsear(normalizar_comando("/borrar_todo")).nombre == \
        comandos.BORRAR
    assert comandos.parsear(normalizar_comando("/que_es")).nombre == \
        comandos.QUE_ES
    assert comandos.parsear(
        normalizar_comando("/alias mi_caso")).argumento == "mi_caso"


def test_ultimos_lleva_a_la_pagina_con_todo(montar):
    """El chat corta en DIAS_ULTIMOS y la página tiene el expediente entero.

    Sin el link, lo que la persona ve es lo único que cree que hay: el corte
    se convierte en el límite del producto sin decirlo, que es exactamente lo
    que hace la app oficial del PJ (sección 6).
    """
    from bot import sesion as bot_sesion

    def enlace(suscripcion_id, seccion="decretos"):
        cola = f"/{seccion}" if seccion else ""
        return f"https://ej.uy/v/tok{cola}"

    class Repo:
        def dias_con_actividad(self, conn, expediente_id, n):
            return [{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro",
                     "decreto": None}]

        def visto_at(self, conn, expediente_id):
            return datetime.now(politicas.TZ)

        def desaparecido(self, conn, expediente_id):
            return (False, None)

        def expediente_para_refrescar(self, conn, expediente_id, desde):
            return None

        def edictos_del_expediente(self, conn, suscripcion_id):
            return []

    r = bot_sesion.listar_ultimos_dias(
        dobles.ConexionFalsa(), Repo(),
        {"id": 1, "alias": "divorcio", "expediente_id": 7},
        enlace=enlace(1, ""))
    assert "https://ej.uy/v/tok" in r
    # A la página entera, NO a la lista de resoluciones: son dos cosas.
    assert "/decretos" not in r
    assert textos.BOT_ULTIMOS_CTA in r
    # B624 M6: el enlace del cierre dice a dónde va (no «aquí»).
    import marcado
    assert f'<a href="https://ej.uy/v/tok">{textos.BOT_ULTIMOS_CTA}</a>' in marcado.a_html(r)


def test_el_paso_de_reconocimiento_ofrece_si_y_no_seguro():
    """No la lista de expedientes.

    El paso viaja en el mismo campo que las elecciones de expediente, así que
    salía con la lista abajo: botones que no contestan la pregunta y que
    invitan a tocar cualquier cosa.
    """
    from bot import sesion as mod_sesion

    class Repo:
        def estado(self, conn, usuario_id):
            return {"eligiendo": mod_sesion.RECONOCE, "eligiendo_id": None,
                    "confirmacion": None, "confirmacion_id": None,
                    "confirmacion_at": None, "iue_pendiente": "999-99999/2099",
                    "actualizado_at": recien()}

    import telegram.adaptador as ad
    original = ad.bot_repo
    ad.bot_repo = Repo()
    try:
        botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    finally:
        ad.bot_repo = original

    etiquetas = [b["text"] for fila in botones for b in fila]
    assert etiquetas == [textos.BOTON_RECONOZCO, textos.BOTON_NO_SEGURO]
    datos = [b["callback_data"] for fila in botones for b in fila]
    # Con la marca de la pregunta que contestan (14/09/2026, sección 14.6).
    assert [d.partition("@")[0] for d in datos] == ["SI", "NO"]
    assert all(re.fullmatch(r"(SI|NO)@\d+", d) for d in datos)


def test_una_pregunta_vencida_no_deja_botones_colgados():
    """EL TEXTO DECÍA UNA COSA Y LOS BOTONES OTRA.

    Visto en uso real: "No entendí. Tocá /ayuda" con los tres expedientes
    como botones abajo, casi dos horas después de la pregunta. Los botones
    salían del estado, el estado no vencía nunca, y el adaptador no tiene
    forma de saber qué contestó el núcleo.

    El vencimiento vive en el núcleo y el adaptador lo consulta: si acá se
    volviera a mirar `eligiendo` a secas, los botones y el texto se separan
    otra vez sin que falle nada.
    """
    from datetime import timedelta

    from bot import sesion as mod_sesion

    class Repo:
        def __init__(self, hace_minutos):
            self.hace = hace_minutos

        def estado(self, conn, usuario_id):
            return {"eligiendo": "ULTIMOS", "eligiendo_id": None,
                    "confirmacion": None, "confirmacion_id": None,
                    "confirmacion_at": None, "iue_pendiente": None,
                    "actualizado_at": (datetime.now(politicas.TZ)
                                       - timedelta(minutes=self.hace))}

        def suscripciones(self, conn, usuario_id):
            return [{"id": 1, "alias": "cautelar"}]

    import telegram.adaptador as ad
    original = ad.bot_repo
    try:
        ad.bot_repo = Repo(1)
        assert ad.botones_pendientes(dobles.ConexionFalsa(), 1), \
            "la pregunta está abierta y tiene que traer sus botones"

        ad.bot_repo = Repo(politicas.MINUTOS_CONFIRMACION + 1)
        assert ad.botones_pendientes(dobles.ConexionFalsa(), 1) is None, \
            "botones de una pregunta que ya venció"
    finally:
        ad.bot_repo = original


def test_un_estado_viejo_con_solo_el_numero_pendiente_lleva_los_botones_del_reconocimiento():
    """LOS TRES PASOS DE LA CONFIRMACIÓN SE CONTESTAN IGUAL.

    El alta son tres pantallas: reconocés / mirá la carátula / lo sigo. Las
    dos primeras salían con botones y la tercera pedía escribir SI, en la
    misma conversación y dos mensajes después de haber tocado un botón.

    No falla nada: el parser acepta SI tipeado y la persona se las arregla.
    Lo que hace es enseñar que el bot es inconsistente justo en el paso donde
    decide suscribirse, que es el que más importa que se entienda.

    El test va en las dos direcciones, porque lo que hay que sostener es que
    `iue_pendiente` NO tape al reconocimiento: cuando se arma el paso uno se
    escriben los dos campos a la vez, así que mirar `iue_pendiente` primero
    haría salir los botones del paso tres sobre la pregunta del paso uno.
    """
    from bot import sesion as mod_sesion

    def repo_con(eligiendo):
        class Repo:
            def estado(self, conn, usuario_id):
                return {"eligiendo": eligiendo, "eligiendo_id": None,
                        "confirmacion": None, "confirmacion_id": None,
                        "confirmacion_at": None,
                        "iue_pendiente": "999-99999/2099",
                        "actualizado_at": recien()}
        return Repo()

    import telegram.adaptador as ad
    original = ad.bot_repo
    try:
        # B527: el tercer paso se fue. Un estado viejo con solo iue_pendiente lleva los botones del
        # reconocimiento, que es como el núcleo lo atiende.
        ad.bot_repo = repo_con(None)
        botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
        assert botones, "el estado viejo salió sin botones"
        assert [b["text"] for f in botones for b in f] == [
            textos.BOTON_RECONOZCO, textos.BOTON_NO_SEGURO]
        # Con la marca de la pregunta (14/09/2026, sección 14.6).
        assert [b["callback_data"].partition("@")[0] for f in botones for b in f] == ["SI", "NO"]
        assert all(re.fullmatch(r"(SI|NO)@\d+", b["callback_data"]) for f in botones for b in f)

        # paso 1: los dos campos puestos, y manda el reconocimiento
        ad.bot_repo = repo_con(mod_sesion.RECONOCE)
        botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
        assert [b["text"] for f in botones for b in f] == [
            textos.BOTON_RECONOZCO, textos.BOTON_NO_SEGURO], (
            "los botones del paso 3 taparon la pregunta del paso 1")
    finally:
        ad.bot_repo = original


def test_la_pregunta_de_si_lo_sigue_no_manda_a_escribir():
    """El texto no puede pedir que tipeen lo que el canal resuelve tocando.

    Es la otra mitad del test de arriba: si los botones están y el texto sigue
    diciendo "Escribí SI", el mensaje se contradice solo, que es la misma
    familia del "No entendí" con la lista de expedientes abajo.

    El parser SIGUE aceptando SI y NO escritos: los botones son un atajo, no
    un reemplazo (sección 7). Lo que se saca es la instrucción, no el camino.
    """
    from bot import comandos

    for t in (textos.BOT_RECONOCES,):
        assert "Escribí SI" not in t, (
            "el texto manda a escribir en un paso que ya tiene botones")

    assert comandos.parsear("SI").nombre == comandos.SI
    assert comandos.parsear("NO").nombre == comandos.NO



def test_el_enlace_de_preguntas_es_la_pagina_completa():
    assert adaptador.enlace_preguntas("https://ejemplo.uy/") == "https://ejemplo.uy/faqs"
    assert adaptador.enlace_preguntas("") is None


def test_un_mensaje_largo_se_parte_y_no_se_pierde():
    """UN MENSAJE LARGO NO FALLABA: DESAPARECÍA.

    Telegram rechaza con 400 lo que pasa de 4096 caracteres, `_pedir` lo toma
    como permanente, y la persona ve un comando que no contesta. Ahora sale en
    varios mensajes, cada uno bajo el límite, sin perder texto, y con los
    botones solo en el último.
    """
    enviados = []

    class SesionFalsa:
        def post(self, url, json=None, timeout=None):
            enviados.append(dict(json))

            class R:
                content = b"{}"
                status_code = 200

                def json(self):
                    return {"ok": True, "result": {"message_id": len(enviados)}}
            return R()

    api = mod_api.API(token="x", sesion=SesionFalsa(), dormir=lambda _: None)
    parrafos = [f"Párrafo {i}. " + "palabra " * 60 for i in range(40)]
    botones = [[{"text": "Sí", "callback_data": "SI"}]]
    resultado = api.enviar(5, "\n\n".join(parrafos), botones)

    assert len(enviados) > 1, "un texto de 20 mil caracteres salió de una vez"
    assert all(len(e["text"]) <= 4096 for e in enviados)
    assert all("reply_markup" not in e for e in enviados[:-1])
    assert enviados[-1]["reply_markup"]["inline_keyboard"] == botones
    assert resultado["message_id"] == len(enviados), "devolvió otro trozo"
    junto = " ".join(" ".join(e["text"].split()) for e in enviados)
    for p in parrafos:
        assert " ".join(p.split()) in junto, "se perdió texto al partir"


def test_partir_corta_hasta_un_renglon_imposible():
    """Un renglón sin espacios más largo que el límite igual sale, cortado:
    preferimos un corte feo a un mensaje que no llega."""
    trozos = mod_api.partir("x" * 9000, maximo=4000)
    assert [len(t) for t in trozos] == [4000, 4000, 1000]


def test_partir_no_deja_una_pregunta_colgada_al_final_de_un_trozo():
    """La pregunta pasa al trozo siguiente, junto a su respuesta.

    SE ARMA EL CASO A PROPÓSITO: el límite cae justo después de la pregunta.
    Con la FAQ real el corte puede no caer nunca ahí, y entonces el test del
    bot pasaría igual sin esta regla.
    """
    relleno = ("palabra " * 40).strip()
    texto = "\n\n".join([relleno] * 3 + ["¿Una pregunta?", relleno])
    limite = len("\n\n".join([relleno] * 3 + ["¿Una pregunta?"]))
    trozos = mod_api.partir(texto, maximo=limite)
    assert not any(t.rstrip().endswith("?") for t in trozos[:-1])
    assert f"¿Una pregunta?\n\n{relleno}" in trozos


def test_el_mensaje_mas_lento_del_dia_se_registra_como_maximo(montar):
    """El bot atiende de a uno: el mensaje más lento dice cuánto esperaron los
    que venían detrás (sección 13, "Capacidad"). Se guarda el mayor, no la
    suma."""
    import metricas
    api, repo, _ = montar(usuarios={5: 77})

    class APIConUpdates(APIFalsa):
        def actualizaciones(self, desde=None):
            return [mensaje("/ayuda", update_id=11)] if desde is None else []

    conexiones = []

    def conectar():
        c = dobles.ConexionFalsa()
        conexiones.append(c)
        return c

    adaptador.correr(conectar, APIConUpdates(), ws(), vueltas=2)
    assert any(p and p[1] == metricas.BOT_MENSAJE_MS_MAXIMO and "greatest" in sql
               for c in conexiones for sql, p in c.ejecutado)


# --- espera interactiva y corte automático (sección 8) -----------------------

def test_la_consulta_por_numero_espera_lo_de_una_interactiva(monkeypatch):
    vistos = []

    def consultar_iue(s, u, i, timeout=None):
        vistos.append(timeout)
        return RESPUESTA_CRUDA
    monkeypatch.setattr(adaptador.pj, "consultar_iue", consultar_iue)
    adaptador._consultar_pj(object())("999-99999/2099")
    assert vistos == [politicas.SEGUNDOS_ESPERA_LECTURA]


def test_con_el_pj_caido_el_corte_se_abre_y_deja_de_consultar(monkeypatch):
    import disyuntor
    llamadas = []

    def consultar_iue(s, u, i, timeout=None):
        llamadas.append(i)
        raise requests.Timeout()
    monkeypatch.setattr(adaptador.pj, "consultar_iue", consultar_iue)
    corte = disyuntor.Disyuntor(fallas=2, ventana=120, segundos=60)
    consultar = adaptador._consultar_pj(object(), corte)
    assert consultar("999-99999/2099")["sin_respuesta"]
    assert not consultar.cortado()
    consultar("999-99999/2099")
    assert consultar.cortado()
    # el núcleo pregunta antes de llamar: con el corte abierto no hay consulta
    r = sesion.responder(dobles.ConexionFalsa(), BotRepoFalso(), 77,
                         "999-99999/2099", consultar)
    assert r == textos.BOT_PJ_SIN_RESPUESTA
    assert len(llamadas) == 2


def test_la_lectura_avisa_al_corte_lo_que_devolvio_el_chequeo(monkeypatch):
    import disyuntor
    corte = disyuntor.Disyuntor(fallas=2, ventana=120, segundos=60)
    monkeypatch.setattr(adaptador.chequeo, "procesar",
                        lambda *a, **k: {"fallos": 1})
    refrescar = adaptador._refrescar_pj(object(), corte)
    refrescar(None, {})
    refrescar(None, {})
    assert refrescar.cortado()


def test_el_bucle_registra_la_espera_y_los_cortes(montar):
    import disyuntor
    import metricas
    import time as _time
    api, repo, _ = montar(usuarios={5: 77})
    upd = mensaje("/ayuda", update_id=12)
    upd["message"]["date"] = int(_time.time()) - 3

    class APIConUpdates(APIFalsa):
        def actualizaciones(self, desde=None):
            return [upd] if desde is None else []

    corte = disyuntor.Disyuntor(fallas=1, ventana=120, segundos=60)
    corte.falla()
    conexiones = []

    def conectar():
        c = dobles.ConexionFalsa()
        conexiones.append(c)
        return c

    adaptador.correr(conectar, APIConUpdates(), ws(), vueltas=2, corte=corte)
    escritas = [p for c in conexiones for sql, p in c.ejecutado
                if "metricas_diarias" in sql]
    espera = next(p for p in escritas if p[1] == metricas.BOT_ESPERA_MS_MAXIMO)
    assert espera[2] >= 3000
    assert any(p[1] == metricas.BOT_CORTES_PJ and p[2] == 1 for p in escritas)


# --- qué es un comando sin dudas (14/09/2026) --------------------------------

@pytest.mark.parametrize("entrada, explicito", [
    (lambda: mensaje("/ayuda"), True),
    (lambda: mensaje("ayuda"), False),
    (lambda: toque("MENOS:1"), True),
])
def test_el_adaptador_le_dice_al_nucleo_si_el_comando_es_explicito(montar, monkeypatch, entrada, explicito):
    """Con NOMBRE esperando la palabra, "ayuda" escrito a secas es un nombre;
    "/ayuda" y cualquier botón son comandos (sección 8)."""
    api, _, _ = montar(usuarios={5: 77})
    llamadas = []

    def falso(*a, **k):
        llamadas.append(k)
        return textos.BOT_AYUDA

    monkeypatch.setattr(adaptador.sesion, "responder", falso)
    adaptador.procesar(dobles.ConexionFalsa(), api, entrada(), ws())
    assert llamadas and llamadas[0].get("explicito") is explicito


# --- un botón es un mensaje congelado en el tiempo (14/09/2026) -------------

def _con_baja_por_confirmar(monkeypatch):
    repo = RepoTelegramFalso({5: 77})
    bot_repo = BotRepoConPendiente(confirmacion="baja", confirmacion_id=1)
    monkeypatch.setattr(adaptador, "repo", repo)
    monkeypatch.setattr(adaptador, "bot_repo", bot_repo)
    return APIFalsa(), bot_repo


@pytest.mark.parametrize("dato", ["SI", "SI@1", "NO@1"])
def test_un_si_o_no_viejo_no_contesta_la_pregunta_abierta(monkeypatch, dato):
    """El caso: un "Sí, seguilo" de hace días, tocado con una baja por
    confirmar, daba de baja el expediente."""
    api, bot_repo = _con_baja_por_confirmar(monkeypatch)
    adaptador.procesar(dobles.ConexionFalsa(), api, toque(dato), ws())
    assert api.enviados[-1][1] == textos.BOT_BOTON_VIEJO
    assert ("baja", 1) not in bot_repo.hecho


def test_el_si_con_la_marca_de_la_pregunta_abierta_si_contesta(monkeypatch):
    api, bot_repo = _con_baja_por_confirmar(monkeypatch)
    marca = sesion.marca_pregunta(bot_repo.estado(None, 77))
    adaptador.procesar(dobles.ConexionFalsa(), api, toque(f"SI@{marca}"), ws())
    assert ("baja", 1) in bot_repo.hecho


def test_reflow_no_junta_dos_comandos_largos_seguidos():
    from telegram.api import reflow
    a = "/mas - avisarte de todos los movimientos, incluidos los internos del juzgado"
    b = "/menos - avisarte solo de las resoluciones del juez y los cambios importantes"
    assert reflow(f"{a}\n{b}").splitlines() == [a, b]


# --- un corte de red no tira el bot, y un 409 sí ----------------------------
#
# 18/09/2026: el bot de prueba murió por UN ReadTimeout de getUpdates, y en
# producción pasó una vez en tres días (ahí systemd lo levanta, pero mientras
# no atiende). Lo que NO se afloja es el 409: cuando otro proceso usa el mismo
# token, morir es lo que evitó perder mensajes con la copia restaurada (B104).

def test_un_corte_de_red_no_tira_el_bucle(montar):
    montar(usuarios={5: 77})
    dormido = []

    class APICortada(APIFalsa):
        def __init__(self):
            super().__init__()
            self.vueltas = 0

        def actualizaciones(self, desde=None):
            self.vueltas += 1
            if self.vueltas == 1:
                raise mod_api.TelegramError("getUpdates: ReadTimeout", de_red=True)
            return [mensaje("/ayuda", update_id=11)] if self.vueltas == 2 else []

    api = APICortada()
    adaptador.correr(lambda: dobles.ConexionFalsa(), api, ws(), vueltas=3,
                     dormir=dormido.append)
    assert api.vueltas == 3
    assert len(api.enviados) == 1, "después del corte tiene que atender igual"
    assert dormido == [politicas.SEGUNDOS_TRAS_CORTE_DE_RED]


def test_un_502_no_tira_el_bucle(montar):
    """Es el hermano del corte de red, del otro lado del cable (B289). En
    producción mató el bot once veces en 30 días, y la última —el 28/09 a las
    22:11— dejó al bot 29 segundos sin atender a nadie."""
    montar(usuarios={5: 77})
    dormido = []

    class APIConCincoCero(APIFalsa):
        def __init__(self):
            super().__init__()
            self.vueltas = 0

        def actualizaciones(self, desde=None):
            self.vueltas += 1
            if self.vueltas == 1:
                raise mod_api.TelegramError("getUpdates: 502 Bad Gateway",
                                            transitorio=True, codigo=502)
            return [mensaje("/ayuda", update_id=11)] if self.vueltas == 2 else []

    api = APIConCincoCero()
    adaptador.correr(lambda: dobles.ConexionFalsa(), api, ws(), vueltas=3,
                     dormir=dormido.append)
    assert api.vueltas == 3
    assert len(api.enviados) == 1, "después del 502 tiene que atender igual"


def test_un_409_sigue_tirando_el_bucle(montar):
    montar(usuarios={5: 77})

    class APIEnConflicto(APIFalsa):
        def actualizaciones(self, desde=None):
            raise mod_api.TelegramError("getUpdates: 409 Conflict")

    with pytest.raises(mod_api.TelegramError):
        adaptador.correr(lambda: dobles.ConexionFalsa(), APIEnConflicto(), ws(),
                         vueltas=3, dormir=lambda s: None)


def test_el_error_de_red_se_marca_y_el_de_telegram_no():
    class SesionSinRed:
        def post(self, url, json=None, timeout=None):
            raise requests.ReadTimeout("con la url " + url)

    class Respuesta:
        status_code, content = 409, b"x"
        def json(self):
            return {"ok": False, "description": "Conflict"}

    class SesionConflicto:
        def post(self, url, json=None, timeout=None):
            return Respuesta()

    for sesion, de_red in ((SesionSinRed(), True), (SesionConflicto(), False)):
        with pytest.raises(mod_api.TelegramError) as e:
            mod_api.API("123456:tok", sesion=sesion, dormir=lambda _: None).actualizaciones()
        assert e.value.de_red is de_red



def test_el_400_no_bloquea_y_el_403_si():
    """B126: el 403 es la persona que bloqueó el bot; el 400 es un mensaje
    nuestro mal armado. Los dos se dejan de reintentar; bloquea solo uno."""
    def con(codigo):
        class Respuesta:
            status_code, content = codigo, b"x"
            def json(self):
                return {"ok": False, "description": "x"}

        class Sesion:
            def post(self, url, json=None, timeout=None):
                return Respuesta()
        return mod_api.API("123456:tok", sesion=Sesion(), dormir=lambda _: None)

    for codigo, bloquea in ((400, False), (403, True)):
        t = transporte.TransporteTelegram(api=con(codigo))
        r = t.enviar(("5", "hola", None))
        assert r.permanente, codigo
        assert r.bloquea is bloquea, codigo


def test_borrar_todo_llega_con_sus_dos_botones(monkeypatch):
    """B176 (20/09/2026): la confirmación de borrado se toca, no se escribe.

    EL TEXTO DEL BOTÓN ES LA CONFIRMACIÓN. Hasta ese día había que retipear
    BORRAR TODO, y el tipeo no protegía: cualquier otro texto repetía la
    pantalla entera. «Sí, borrar todo» dice lo que hace, y por eso es difícil
    de apretar por error; «Sí» solo, no.

    LOS DOS LLEVAN LA MARCA DE LA PREGUNTA, y eso es lo que hace que el botón
    de otra sesión de borrado no borre: el adaptador lo rechaza antes de
    ejecutar nada (14.6).
    """
    repo = RepoTelegramFalso({5: 77})
    bot_repo = BotRepoConPendiente(confirmacion="borrar")
    monkeypatch.setattr(adaptador, "repo", repo)
    monkeypatch.setattr(adaptador, "bot_repo", bot_repo)

    botones = adaptador.botones_pendientes(dobles.ConexionFalsa(), 1)

    assert botones[0][0]["text"] == textos.BOTON_BORRAR_SI
    assert botones[0][1]["text"] == textos.BOTON_BORRAR_NO
    for boton in botones[0]:
        assert re.fullmatch(r"(SI|NO)@\d+", boton["callback_data"]), (
            "sin la marca, un botón viejo borraría")


def test_una_vineta_no_se_pega_al_item_anterior():
    """B185 (20/09/2026). `reflow` junta una línea con la siguiente cuando la
    primera viene llena, porque parece cortada por el ancho. Un ítem de lista
    de más de 60 caracteres —el nombre de edictos de alguien, que es dato de la
    persona— se tragaba los ítems siguientes y la lista de `/borrar_todo` salía
    como un párrafo.

    El docstring de `reflow` ya decía que una línea corta es «un ítem de
    lista»: lo que fallaba era detectarlo por el largo. La marca lo dice mejor.
    """
    lista = ("Vamos a borrar:\n\n"
             "- El nombre que buscamos en los edictos: María Fernanda Rodríguez Silva\n"
             "- Tu correo y tu contacto de Telegram\n")
    from telegram import api
    assert api.reflow(lista).splitlines()[-2:] == [
        "- El nombre que buscamos en los edictos: María Fernanda Rodríguez Silva",
        "- Tu correo y tu contacto de Telegram"]


def test_un_renglon_de_la_lista_de_ultimos_no_se_pega_al_anterior():
    """B333 (08/10/2026). La lista perdió sus viñetas por pedido del responsable, y
    `reflow` junta una línea con la siguiente cuando la primera viene LLENA (60
    caracteres): con tres oficinas de nombre largo el renglón pasa de eso y se
    tragaba al de abajo. Es la cuarta vez que pasa lo mismo (B185, B311 y la ayuda):
    la marca dice que empieza un ítem mejor que el largo.

    **LO QUE NO CAMBIA**, y se prueba en la otra dirección: una fecha suelta al
    principio de un envuelto del correo sigue pegándose, porque la marca es la
    fecha SEGUIDA de los dos puntos.
    """
    from telegram import api
    largo = ("11/09: Casillero Solicitudes ETEC → Casillero De Audiencias"
             " → Casillero Para Archivar")
    assert len(largo) > api.LARGO_ENVUELTA
    lista = f"{largo}\n10/09: Resolución\n04/09 al 05/09: Alguacil"
    assert api.reflow(lista) == lista
    # el rango también es un ítem, aunque el de arriba venga lleno
    rango = f"{largo}\n04/09 al 05/09: Alguacil"
    assert api.reflow(rango) == rango
    # y un envuelto que cae antes de una fecha sin los dos puntos se sigue pegando
    parrafo = ("x" * api.LARGO_ENVUELTA) + "\n11/09/2026 y sigue el párrafo"
    assert api.reflow(parrafo) == ("x" * api.LARGO_ENVUELTA) + " 11/09/2026 y sigue el párrafo"


# --- B263: un parpadeo de red no se come un mensaje que sale ---------------
#
# El bucle de `getUpdates` reintenta desde el 18/09/2026 y el lado que ESCRIBE
# no reintentaba nada. Del lado de la persona, un aviso que no sale es
# indistinguible de que no haya novedades (14.1), así que el silencio de la
# red se convertía en el silencio del producto.


class _SesionQueFalla:
    """Falla las primeras `fallas` veces con un error de red, y después anda."""

    def __init__(self, fallas, respuesta=None):
        self.fallas, self.intentos = fallas, 0
        self.respuesta = respuesta or {"ok": True, "result": {"message_id": 7}}

    def post(self, url, json=None, timeout=None):
        self.intentos += 1
        if self.intentos <= self.fallas:
            raise requests.ConnectionError("Max retries exceeded")
        return _Respuesta(200, self.respuesta)


class _Respuesta:
    def __init__(self, status_code, cuerpo):
        self.status_code, self._cuerpo = status_code, cuerpo
        self.content = b"x"

    def json(self):
        return self._cuerpo


def test_un_corte_de_red_al_enviar_se_reintenta_y_el_mensaje_sale():
    dormido, contados = [], []
    s = _SesionQueFalla(fallas=2)
    api = mod_api.API(token="x", sesion=s, dormir=dormido.append,
                      al_reintentar=lambda: contados.append(1))
    api.enviar(5, "hola")
    assert s.intentos == 3, "tiene que reintentar hasta que salga"
    assert len(contados) == 2, "cada reintento se cuenta, no solo el último"
    assert dormido == [politicas.SEGUNDOS_TRAS_CORTE_DE_RED] * 2


def test_agotados_los_reintentos_el_error_sube_y_no_se_traga():
    """La otra dirección: un corte largo NO se puede tragar. El envío tiene su
    propia cola con reintentos espaciados, y para eso el error tiene que subir."""
    s = _SesionQueFalla(fallas=99)
    api = mod_api.API(token="x", sesion=s, dormir=lambda _: None)
    with pytest.raises(mod_api.TelegramError):
        api.enviar(5, "hola")
    assert s.intentos == politicas.REINTENTOS_RED_TELEGRAM + 1


def test_lo_que_telegram_contesta_no_se_reintenta_nunca():
    """Un 400 o un 403 no son un corte: la respuesta llegó. Repetir el pedido
    lo repite, y el 403 además tiene que bloquear el destino de una."""
    for codigo in (400, 403):
        intentos = []

        class _Sesion:
            def post(self, url, json=None, timeout=None):
                intentos.append(1)
                return _Respuesta(codigo, {"ok": False, "description": "no"})

        api = mod_api.API(token="x", sesion=_Sesion(), dormir=lambda _: None)
        with pytest.raises(mod_api.TelegramError):
            api._pedir("sendMessage", {})
        assert len(intentos) == 1, f"el {codigo} no se reintenta"


def test_getUpdates_no_reintenta_en_el_cliente_porque_lo_hace_el_bucle():
    """Dos reintentos sobre lo mismo son dos esperas, y el del bucle además
    vuelve a entrar para seguir atendiendo."""
    s = _SesionQueFalla(fallas=99)
    api = mod_api.API(token="x", sesion=s, dormir=lambda _: None)
    with pytest.raises(mod_api.TelegramError):
        api.actualizaciones()
    assert s.intentos == 1


# --- B289: LO QUE TELEGRAM CONTESTA Y SE ARREGLA ESPERANDO --------------------
#
# Medido en el journal de producción, 30 días al 29/09/2026: 55 muertes, y 17
# eran transitorias —11 × 502, 1 × 429 en el que Telegram decía «retry after 5»,
# 2 × un botón viejo—. La regla vieja, «lo que Telegram contesta se tira», se
# había escrito con el 409 en mente y arrastró con ella cosas que no se parecen.


class _SesionConCodigo:
    """Contesta `codigo` las primeras `fallas` veces, y después anda."""

    def __init__(self, codigo, fallas, cuerpo=None):
        self.codigo, self.fallas, self.intentos = codigo, fallas, 0
        self.cuerpo = cuerpo or {"ok": False, "description": "algo"}

    def post(self, url, json=None, timeout=None):
        self.intentos += 1
        if self.intentos <= self.fallas:
            return _Respuesta(self.codigo, self.cuerpo)
        return _Respuesta(200, {"ok": True, "result": {"message_id": 7}})


def test_un_5xx_de_telegram_se_reintenta_como_un_corte_de_red():
    """EL CASO QUE MATÓ PRODUCCIÓN ONCE VECES EN UN MES. Un 502 es Telegram con
    un mal momento: del lado de la persona es lo mismo que un corte, y se
    arregla con lo mismo."""
    for codigo in politicas.CODIGOS_TRANSITORIOS_TELEGRAM:
        if codigo == 429:
            continue          # el 429 tiene su propio test: trae la espera
        s = _SesionConCodigo(codigo, fallas=2)
        porcodigo = []
        api = mod_api.API(token="x", sesion=s, dormir=lambda _: None,
                          al_reintentar_transitorio=porcodigo.append)
        api.enviar(5, "hola")
        assert s.intentos == 3, f"{codigo} tenía que reintentarse"
        assert porcodigo == [codigo, codigo], "se cuenta POR CÓDIGO"


def test_el_409_sigue_matando_y_no_es_transitorio():
    """LA LÍNEA QUE NO SE MUEVE. Es la única respuesta que significa que hay
    otro proceso con el mismo token comiéndose los mensajes: reintentar ahí
    sería turnarse los updates con él sin que nadie lo note. El episodio del
    17/09 en producción —38 muertes en trece minutos— es la prueba de que morir
    era lo correcto."""
    s = _SesionConCodigo(409, fallas=99,
                         cuerpo={"ok": False, "description": "Conflict"})
    api = mod_api.API(token="x", sesion=s, dormir=lambda _: None)
    with pytest.raises(mod_api.TelegramError) as e:
        api.enviar(5, "hola")
    assert not e.value.transitorio
    assert s.intentos == 1, "ni un reintento"
    assert 409 not in politicas.CODIGOS_TRANSITORIOS_TELEGRAM


def test_el_429_espera_lo_que_telegram_pide_y_no_lo_que_queremos():
    """Telegram dice cuánto en `parameters.retry_after`. Esperar menos es
    pedirle otro 429, y esperar lo nuestro sería inventar un número teniendo el
    de la fuente."""
    s = _SesionConCodigo(429, fallas=1, cuerpo={
        "ok": False, "description": "Too Many Requests: retry after 11",
        "parameters": {"retry_after": 11}})
    dormido = []
    api = mod_api.API(token="x", sesion=s, dormir=dormido.append)
    api.enviar(5, "hola")
    assert dormido == [11.0], "manda el número de Telegram"


def test_la_espera_que_pide_telegram_esta_acotada():
    """Es un número que viene de afuera: un valor absurdo dejaría al bot
    dormido sin atender a nadie."""
    s = _SesionConCodigo(429, fallas=1, cuerpo={
        "ok": False, "description": "x", "parameters": {"retry_after": 99999}})
    dormido = []
    api = mod_api.API(token="x", sesion=s, dormir=dormido.append)
    api.enviar(5, "hola")
    assert dormido == [float(politicas.SEGUNDOS_MAX_ESPERA_TELEGRAM)]


def test_sin_retry_after_se_espera_lo_de_siempre():
    s = _SesionConCodigo(502, fallas=1)
    dormido = []
    api = mod_api.API(token="x", sesion=s, dormir=dormido.append)
    api.enviar(5, "hola")
    assert dormido == [politicas.SEGUNDOS_TRAS_CORTE_DE_RED]


def test_un_boton_viejo_no_tira_el_bot():
    """EL CASO DEL 14/09 EN PRODUCCIÓN. `answerCallbackQuery` es un acuse de
    cortesía —apaga el reloj del botón— y la persona ya recibió su respuesta por
    el mensaje. Un botón viejo es un mensaje congelado en el tiempo (14.6), o
    sea algo que el producto ya sabe que pasa: que eso mate el proceso es un
    usuario haciendo algo previsible pagando por un detalle nuestro."""
    s = _SesionConCodigo(400, fallas=99, cuerpo={
        "ok": False,
        "description": "Bad Request: query is too old and response timeout "
                       "expired or query ID is invalid"})
    api = mod_api.API(token="x", sesion=s, dormir=lambda _: None)
    assert api.responder_callback("viejo") is None, "no lanza"


def test_el_acuse_no_se_traga_los_errores_de_los_demas_metodos():
    """LA OTRA DIRECCIÓN, para que tragarse el acuse no se vuelva tragarse
    todo: el mismo 400 en un envío sí tiene que subir."""
    s = _SesionConCodigo(400, fallas=99,
                         cuerpo={"ok": False, "description": "Bad Request"})
    api = mod_api.API(token="x", sesion=s, dormir=lambda _: None)
    with pytest.raises(mod_api.TelegramError):
        api.enviar(5, "hola")


# `test_el_menu_de_los_edictos_de_un_expediente_ofrece_SOLO_el_boton_que_falta`
# SE BORRÓ EL 05/10/2026 (B313 (1)), y no porque fallara: **la regla que medía
# dejó de existir**. Verificaba que la ficha ofreciera el botón que falta
# —apagar si está prendido, prender si está apagado— y **el interruptor de
# edictos por expediente ya no existe**: seguir un expediente es todo.
#
# Es el tercer caso de 14.3, el que no tiene chequeo posible, así que se escribe
# qué se fue en vez de que desaparezca sin rastro. Lo que la ficha SÍ ofrece lo
# verifica `test_la_ficha_de_un_expediente_trae_SUS_acciones_y_SIN_el_alias`.


def test_un_renglon_con_comando_no_se_pega_al_renglon_largo_de_arriba():
    """B334 (4), 10/10/2026, POR QUINTA VEZ el mismo caso de `reflow`: «Con
    /ultimos…» empieza un ítem y no se pega al anterior aunque venga lleno. Es el
    mensaje del alta con una oficina de nombre largo. Una frase envuelta del
    correo que sigue por otra línea SÍ se junta: el control es que `reflow` siga
    deshaciendo el envuelto."""
    largo = "Está en Casillero Esperando Publicaciones desde el 08/09/2026. Consultado hoy 07:33."
    texto = f"{largo}\nCon /ultimos ves los últimos movimientos."
    assert mod_api.reflow(texto) == texto
    # el control: lo que sí es un envuelto se sigue juntando
    envuelto = ("Una frase larga del correo que viene cortada por el ancho del mail y\n"
                "sigue en el renglón de abajo.")
    assert mod_api.reflow(envuelto).count("\n") == 0


# --- B345: un botón de una pregunta vencida dice cómo repetirla -------------

def test_el_si_de_una_pregunta_de_alta_vencida_dice_el_comando_y_no_manda_a_ayuda(monkeypatch):
    """EL BOTÓN NO ESTABA ROTO: LA PREGUNTA HABÍA VENCIDO (13/10/2026). Y el texto
    mandaba a `/ayuda`, que no sirve a quien acaba de contestar la pregunta que
    recibió. Ahora dice qué mandar de nuevo, y la marca del botón NO lleva el
    comando ni el nombre (R1 y R8): sale del estado del servidor."""
    from datetime import timedelta
    repo = RepoTelegramFalso({5: 77})
    bot_repo = BotRepoConPendiente()
    sello = datetime.now(politicas.TZ) - timedelta(
        minutes=politicas.MINUTOS_CONFIRMACION_ALTA + 5)
    bot_repo._estado.update(
        eligiendo=sesion.EDICTOS_CONFIRMAR, actualizado_at=sello,
        eligiendo_arg='{"modo": "activar", "apellidos": "Inventado", "nombres": "Ejemplo"}')
    monkeypatch.setattr(adaptador, "repo", repo)
    monkeypatch.setattr(adaptador, "bot_repo", bot_repo)
    api = APIFalsa()

    adaptador.procesar(dobles.ConexionFalsa(), api, toque(f"SI@{int(sello.timestamp())}"), ws())

    respuesta = api.enviados[-1][1]
    assert respuesta == "Esta pregunta venció. Mandá /vigilar de nuevo.", respuesta
    assert "/ayuda" not in respuesta
    assert not [h for h in bot_repo.hecho if h and h[0] == "activar"]


def test_un_boton_de_una_pregunta_anterior_sigue_diciendo_que_es_de_otra(monkeypatch):
    """La otra dirección: si el estado cambió después, el botón es de OTRA
    pregunta y no se dice «venció», que sería falso."""
    from datetime import timedelta
    repo = RepoTelegramFalso({5: 77})
    bot_repo = BotRepoConPendiente()
    sello = datetime.now(politicas.TZ) - timedelta(
        minutes=politicas.MINUTOS_CONFIRMACION_ALTA + 5)
    bot_repo._estado.update(eligiendo=sesion.EDICTOS_CONFIRMAR, actualizado_at=sello)
    monkeypatch.setattr(adaptador, "repo", repo)
    monkeypatch.setattr(adaptador, "bot_repo", bot_repo)
    api = APIFalsa()
    adaptador.procesar(dobles.ConexionFalsa(), api,
                       toque(f"SI@{int(sello.timestamp()) - 7200}"), ws())
    assert api.enviados[-1][1] == textos.BOT_BOTON_VIEJO


# --- un fallo en un paso de la conversación nunca es silencioso (13/10/2026) -

def _api_con_un_mensaje(texto):
    class APIConUpdates(APIFalsa):
        def __init__(self):
            super().__init__()
            self.vueltas = 0

        def actualizaciones(self, desde=None):
            self.vueltas += 1
            return [mensaje(texto, chat_id=4242, update_id=11)] if self.vueltas == 1 else []
    return APIConUpdates()


def _explota_sin_permiso(iue):
    import psycopg
    raise psycopg.errors.InsufficientPrivilege(
        "permission denied for table edictos_busquedas")


def test_un_mensaje_que_revienta_le_dice_a_la_persona_y_le_avisa_a_quien_opera(
        montar, monkeypatch):
    """EL CASO REAL: `permission denied` en el paso que arma la confirmación de
    /vigilar. La persona no recibió nada y la conversación se perdió. Se usa el
    error de verdad y no una excepción inventada."""
    api, _, _ = montar(usuarios={5: 77})
    api = _api_con_un_mensaje("999-99999/2099")
    avisos = []
    monkeypatch.setattr(adaptador.alertas, "avisar",
                        lambda mensaje, **k: avisos.append(mensaje) or True)
    adaptador._FALLOS_AVISADOS.clear()
    adaptador.correr(lambda: dobles.ConexionFalsa(), api, _explota_sin_permiso,
                     vueltas=3)
    # a la persona: algo falló, y puede volver a intentar
    assert (4242, textos.BOT_ALGO_FALLO, None) in api.enviados
    # a quien opera: la clase y dónde, SIN lo que escribió ni quién es
    assert len(avisos) == 1
    assert "InsufficientPrivilege" in avisos[0]
    assert ".py:" in avisos[0]
    assert "4242" not in avisos[0] and "999-99999" not in avisos[0]
    assert "edictos_busquedas" not in avisos[0], "el mensaje del error no viaja"


def test_el_mismo_fallo_no_se_avisa_cada_vez_y_el_tope_deja_rastro(
        montar, monkeypatch, caplog):
    """Un mensaje que falla en cada intento no manda un aviso por intento. Y el
    tope NO es silencioso: sin la línea, «ya avisé» y «no hubo nada» se ven
    igual (14.1)."""
    api, _, _ = montar(usuarios={5: 77})
    avisos = []
    monkeypatch.setattr(adaptador.alertas, "avisar",
                        lambda mensaje, **k: avisos.append(mensaje) or True)
    adaptador._FALLOS_AVISADOS.clear()
    exc = None
    try:
        _explota_sin_permiso("x")
    except Exception as e:
        exc = e
    api = APIFalsa()
    with caplog.at_level("INFO"):
        adaptador._avisar_del_fallo(api, mensaje("hola"), exc)
        adaptador._avisar_del_fallo(api, mensaje("hola"), exc)
    assert len(avisos) == 1
    assert "no se repite" in caplog.text
    # a la persona sí le llega las dos veces: ella no sabe del tope
    assert len([e for e in api.enviados if e[1] == textos.BOT_ALGO_FALLO]) == 2


def test_si_no_se_puede_avisar_a_la_persona_el_bucle_sigue(montar, monkeypatch):
    api, _, _ = montar(usuarios={5: 77})
    monkeypatch.setattr(adaptador.alertas, "avisar", lambda *a, **k: False)
    adaptador._FALLOS_AVISADOS.clear()

    class ApiQueNoEnvia(APIFalsa):
        def enviar(self, *a, **k):
            raise RuntimeError("sin red")
    exc = RuntimeError("x")
    adaptador._avisar_del_fallo(ApiQueNoEnvia(), mensaje("hola"), exc)  # no lanza


# --- B481: el `start` según la puerta (bandeja `2e48f15`) ----------------------------------------------------------

def test_start_expediente_deja_al_bot_pidiendo_el_numero_y_cuenta_la_puerta(montar):
    """`start=expediente` hace lo que `/start`: pide el número del expediente. El origen se sigue registrando."""
    api, repo, _ = montar()
    conn = dobles.ConexionFalsa()
    adaptador.procesar(conn, api, mensaje("/start expediente"), ws())
    assert _escritas_de_origen(conn) == ["entrada_origen:expediente"]
    assert textos.pedir_iue(adaptador.BASE_URL) in api.enviados[0][1]


def test_start_edictos_hace_lo_de_edictos_y_cuenta_la_puerta(montar, monkeypatch):
    """`start=edictos` hace lo de `/edictos` y NO pide el número de un expediente. El parámetro es el nombre de una
    puerta, nunca un dato de nadie (R8)."""
    api, repo, _ = montar()
    recibidos = []
    monkeypatch.setattr(adaptador.sesion, "responder",
                        lambda conn, bot_repo, usuario_id, comando, *a, **k: recibidos.append(comando) or "respuesta de edictos")
    conn = dobles.ConexionFalsa()
    adaptador.procesar(conn, api, mensaje("/start edictos"), ws())
    assert _escritas_de_origen(conn) == ["entrada_origen:edictos"]
    assert recibidos and recibidos[0].lower().lstrip("/") == "edictos", recibidos
    assert textos.pedir_iue(adaptador.BASE_URL) not in api.enviados[0][1]
    assert "respuesta de edictos" in api.enviados[0][1]


def test_B624_M12_las_dos_puertas_que_no_leian_no_somos_el_poder_judicial_ahora_lo_leen(montar):
    """`/start edictos` va directo a la pregunta de edictos y el número pegado como primer mensaje va directo a «Encontramos un expediente»: en las dos,
    quien llega nunca leía que no somos el Poder Judicial (el malentendido caro). Va antes de la primera respuesta, sea cual sea; y UNA vez: el segundo
    mensaje de la misma persona no la lleva, y la bienvenida (que ya la trae) no la repite."""
    for primero in ("/start edictos", "999-77777/2099"):
        api, repo, _ = montar()
        adaptador.procesar(dobles.ConexionFalsa(), api, mensaje(primero), ws())
        assert api.enviados[0][1].lstrip().startswith(textos.BOT_NO_SOMOS_PJ), (primero, api.enviados[0][1][:120])
    # la bienvenida la trae sola, una vez
    api, repo, _ = montar()
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("/start"), ws())
    assert str(api.enviados[0][1]).count(textos.BOT_NO_SOMOS_PJ) == 1
    # el segundo mensaje de quien ya existe no la repite
    api, repo, _ = montar(usuarios={5: 77})
    adaptador.procesar(dobles.ConexionFalsa(), api, mensaje("999-77777/2099"), ws())
    assert textos.BOT_NO_SOMOS_PJ not in str(api.enviados[0][1])


def test_reflow_no_junta_dos_renglones_largos_de_ultimos():
    """La marca del renglón de `/ultimos` sale de `textos.BOT_ULTIMOS_LINEA`: si el
    texto cambia de forma y la expresión de `reflow` no, dos renglones largos se
    pegan en un párrafo. EL CONTROL ES QUE EL PRIMERO PASE DEL LARGO DE ENVUELTA."""
    from telegram.api import LARGO_ENVUELTA, reflow
    hecho = "pasó de Oficina Actuaria a Casillero Esperando Publicaciones y por último a Despacho"
    a = textos.BOT_ULTIMOS_LINEA.format(fecha="23/09", hecho=hecho)
    b = textos.BOT_ULTIMOS_LINEA.format(fecha="04/09 al 09/09", hecho=hecho)
    assert len(a) >= LARGO_ENVUELTA, "el control: el renglón largo es el caso que se pega"
    assert reflow(f"{a}\n{b}").splitlines() == [a, b]


def test_toda_api_de_telegram_en_tests_pasa_dormir():
    """B1047: sin `dormir`, `_pedir` duerme de verdad en los reintentos (15 s por test)."""
    import ast
    from pathlib import Path
    sin = []
    for p in sorted(Path(__file__).parent.glob("*.py")):
        arbol = ast.parse(p.read_text(encoding="utf-8"))
        propia = any(isinstance(n, ast.ClassDef) and n.name == "API" for n in ast.walk(arbol))
        importa = any(isinstance(n, ast.ImportFrom) and n.module == "telegram.api"
                      and any(a.name == "API" for a in n.names) for n in ast.walk(arbol))
        for n in ast.walk(arbol):
            if not isinstance(n, ast.Call):
                continue
            f = n.func
            es_api = (isinstance(f, ast.Attribute) and f.attr == "API"
                      and isinstance(f.value, ast.Name) and f.value.id == "mod_api") \
                or (isinstance(f, ast.Name) and f.id == "API" and importa and not propia)
            if es_api and "dormir" not in {k.arg for k in n.keywords}:
                sin.append(f"{p.name}:{n.lineno}")
    assert not sin, f"API(...) sin dormir=: {sin}"

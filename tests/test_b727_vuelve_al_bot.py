"""Las dos secuencias de la prueba del responsable en producción del 21/11/2026, con una cuenta que ya sigue dos
expedientes: `/start` y tocar un botón; `/alta` y tocar un botón. Contra Postgres, por el adaptador entero.
Los números son de ejemplo (R5)."""
import textos
from bot import repositorio as bot_repo
from bot import sesion
from telegram import adaptador
from tests.test_integracion import base  # noqa: F401

CHAT = 4343
IUES = ("999-99999/2099", "999-99999/2088")


class API:
    def __init__(self):
        self.enviados = []

    def enviar(self, chat_id, texto, botones=None):
        self.enviados.append((texto, botones))
        return {"message_id": len(self.enviados)}

    def responder_callback(self, callback_id, texto=None):
        pass


def _mensaje(texto, n):
    return {"update_id": n, "message": {"text": texto, "chat": {"id": CHAT}}}


def _toque(dato, n):
    return {"update_id": n, "callback_query": {"id": f"cb{n}", "data": dato,
                                               "message": {"chat": {"id": CHAT}}}}


def _sin_pj(iue):
    return {"estado": "NO ESTA", "movimientos": []}


def _botones(api):
    return [b for fila in (api.enviados[-1][1] or []) for b in fila]


def _con_dos_expedientes(conn):
    api = API()
    adaptador.procesar(conn, api, _mensaje("/start", 1), _sin_pj)
    uid = conn.execute("select usuario_id from destinos where tipo = 'telegram'").fetchone()[0]
    for iue in IUES:
        bot_repo.alta(conn, uid, iue, iue, None, "si")
    bot_repo.poner_alias(conn, bot_repo.suscripciones(conn, uid)[1]["id"], "Cautelar")
    return api, uid


def test_start_con_expedientes_saluda_de_nuevo_y_cada_boton_abre_su_expediente(base):
    api, uid = _con_dos_expedientes(base)
    adaptador.procesar(base, api, _mensaje("/start", 2), _sin_pj)
    texto = api.enviados[-1][0]
    assert textos.BOT_HOLA_DE_NUEVO in texto and "Pasanos el número de expediente (IUE)" not in texto
    botones = _botones(api)
    alias = [s["alias"] for s in bot_repo.suscripciones(base, uid)]
    assert [b["text"] for b in botones] == alias + [textos.BOTON_EXPEDIENTES_SEGUIR_OTRO]
    cautelar = next(b for b in botones if b["text"] == "Cautelar")
    adaptador.procesar(base, api, _toque(cautelar["callback_data"], 3), _sin_pj)
    assert "dejamos de preguntar" not in api.enviados[-1][0]
    assert sesion.eleccion_vigente(bot_repo.estado(base, uid)) == sesion.EXPEDIENTE_FICHA


def test_alta_con_expedientes_pide_el_numero_con_un_solo_boton_y_no_corta_la_pregunta(base):
    api, uid = _con_dos_expedientes(base)
    adaptador.procesar(base, api, _mensaje("/alta", 2), _sin_pj)
    assert api.enviados[-1][0] == textos.BOT_ALTA_SIN_NUMERO
    assert [b["text"] for b in _botones(api)] == [textos.BOTON_PASO_CANCELAR], "ningún botón con un expediente"
    cancelar = _botones(api)[0]["callback_data"]
    # Lo que mandaba el botón viejo, y el nombre escrito: ninguno corta la pregunta.
    for n, texto in enumerate(("Cautelar", "hola", "pidiendo_iue:7"), 3):
        adaptador.procesar(base, api, _mensaje(texto, n), _sin_pj)
        assert api.enviados[-1][0] == textos.BOT_ESPERAMOS_EL_NUMERO, texto
        assert sesion.eleccion_vigente(bot_repo.estado(base, uid)) == sesion.PIDIENDO_IUE
    adaptador.procesar(base, api, _toque(cancelar, 9), _sin_pj)
    assert api.enviados[-1][0] == textos.BOT_ALTA_CANCELADA
    assert sesion.eleccion_vigente(bot_repo.estado(base, uid)) is None


def test_a_alguien_nuevo_se_le_pide_el_numero_sin_botones(base):
    api = API()
    adaptador.procesar(base, api, _mensaje("/start", 1), _sin_pj)
    assert textos.pedir_iue(adaptador.BASE_URL) in api.enviados[-1][0]
    assert not api.enviados[-1][1]



def test_las_otras_preguntas_siguen_cortandose_a_la_primera(base):
    """Lo decidido el 22/09/2026 para las demás preguntas no cambia: el arreglo es de la pregunta del número, que
    tiene su «Cancelar»."""
    api, uid = _con_dos_expedientes(base)
    adaptador.procesar(base, api, _mensaje("/ultimos", 2), _sin_pj)
    assert sesion.eleccion_vigente(bot_repo.estado(base, uid)) is not None
    adaptador.procesar(base, api, _mensaje("cualquier cosa", 3), _sin_pj)
    assert "dejamos de preguntar" in api.enviados[-1][0]

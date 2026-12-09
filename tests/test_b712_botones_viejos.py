"""La secuencia de la prueba en producción del 18/11: `/start edictos`, «Buscar en
las anteriores», «Cancelar», y después un toque sobre el botón de la elección, que
ya es de una pregunta cerrada. Contra Postgres, por el adaptador entero."""
import politicas
import textos
from bot import sesion
from bot import repositorio as bot_repo
from telegram import adaptador
from tests.test_integracion import base  # noqa: F401

CHAT = 4242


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


def _boton(api, texto_boton):
    for _, botones in reversed(api.enviados):
        for fila in botones or []:
            for b in fila:
                if b["text"] == texto_boton:
                    return b["callback_data"]
    raise AssertionError(f"no apareció el botón {texto_boton!r}")


def _sin_pj(iue):
    return {"estado": "NO ESTA", "movimientos": []}


def _arrancar(conn, monkeypatch):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    api = API()
    adaptador.procesar(conn, api, _mensaje("/start edictos", 1), _sin_pj)
    assert textos.EDICTOS_CUAL.split("\n")[0] in api.enviados[-1][0]
    return api


def test_cancelar_los_apellidos_y_tocar_la_eleccion_vieja_no_vuelve_a_preguntar(base, monkeypatch):
    api = _arrancar(base, monkeypatch)
    buscar = _boton(api, textos.BOTON_EDICTOS_CUAL_BUSCAR)
    adaptador.procesar(base, api, _toque(buscar, 2), _sin_pj)
    assert textos.EDICTOS_PREGUNTA_APELLIDOS in api.enviados[-1][0]
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_PASO_CANCELAR), 3), _sin_pj)
    assert api.enviados[-1][0] == textos.BUSCAR_EDICTOS_NO_PEDIDA
    adaptador.procesar(base, api, _toque(buscar, 4), _sin_pj)
    assert textos.EDICTOS_PREGUNTA_APELLIDOS not in api.enviados[-1][0]
    assert api.enviados[-1][0] == textos.BOT_BOTON_VIEJO
    uid = base.execute("select usuario_id from destinos where tipo = 'telegram'").fetchone()[0]
    assert sesion.eleccion_vigente(bot_repo.estado(base, uid)) is None
    assert not bot_repo.nombres_vigilados(base, uid)


def test_lo_mismo_por_vigilar_las_nuevas(base, monkeypatch):
    api = _arrancar(base, monkeypatch)
    vigilar = _boton(api, textos.BOTON_EDICTOS_CUAL_SEGUIR)
    adaptador.procesar(base, api, _toque(vigilar, 2), _sin_pj)
    assert textos.EDICTOS_PREGUNTA_APELLIDOS in api.enviados[-1][0]
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_PASO_CANCELAR), 3), _sin_pj)
    assert api.enviados[-1][0] == textos.EDICTOS_NO_ACTIVADO
    adaptador.procesar(base, api, _toque(vigilar, 4), _sin_pj)
    assert api.enviados[-1][0] == textos.BOT_BOTON_VIEJO


def test_con_la_eleccion_abierta_el_boton_sigue_andando(base, monkeypatch):
    api = _arrancar(base, monkeypatch)
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_EDICTOS_CUAL_BUSCAR), 2), _sin_pj)
    assert textos.EDICTOS_PREGUNTA_APELLIDOS in api.enviados[-1][0]


def test_start_solo_cierra_la_pregunta_de_edictos_y_da_la_bienvenida(base, monkeypatch):
    api = _arrancar(base, monkeypatch)
    adaptador.procesar(base, api, _toque(_boton(api, textos.BOTON_EDICTOS_CUAL_BUSCAR), 2), _sin_pj)
    adaptador.procesar(base, api, _mensaje("/start", 3), _sin_pj)
    assert textos.pedir_iue(adaptador.BASE_URL) in api.enviados[-1][0]
    uid = base.execute("select usuario_id from destinos where tipo = 'telegram'").fetchone()[0]
    assert sesion.eleccion_vigente(bot_repo.estado(base, uid)) not in sesion._EDICTOS

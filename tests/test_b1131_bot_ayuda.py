"""B1131: el bot, entero y contra Postgres, contesta la ayuda y los comandos de siempre.

El responsable escribió «/ayuda» y «?» después del despliegue 32 y no vio respuesta. Acá corre el bucle de long polling de verdad (`adaptador.correr`, el núcleo y los dos
repositorios); lo único de mentira es la API de Telegram. La ayuda lista además cada comando (decisión del chat del 04/12/2026)."""
import marcado
import politicas
import textos
from bot import repositorio as bot_repo
from bot import sesion
from sender import envio
from sender.transporte import Resultado
from telegram import adaptador
from telegram.api import reflow

from test_integracion import HISTORIAL, IUE, NUEVO, _alta, _corrida, base  # noqa: F401  (la base de prueba y su guarda)

CHAT = 5001


class _API:
    def __init__(self, mensajes):
        self.pendientes = [{"update_id": n, "message": {"text": t, "chat": {"id": CHAT}}} for n, t in enumerate(mensajes, 1)]
        self.enviados = []

    def actualizaciones(self, desde=None):
        salida, self.pendientes = self.pendientes, []
        return salida

    def enviar(self, chat_id, texto, botones=None):
        self.enviados.append((texto, botones))


class _Conexion:
    """`correr` abre y cierra una conexión por update: la de la prueba se presta y no se cierra."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *a):
        return False


class _Transporte:
    def __init__(self):
        self.mensajes = []

    def enviar(self, mensaje):
        self.mensajes.append(mensaje)
        return Resultado(ok=True, proveedor_id="1")


def _conversar(conn, *mensajes):
    api = _API(mensajes)
    adaptador.correr(lambda: _Conexion(conn), api, lambda iue: None, vueltas=1)
    return api.enviados


def test_ayuda_y_signo_de_pregunta_contestan_con_sus_botones(base):  # noqa: F811
    _alta(base)
    usuario = base.execute("select usuario_id from suscripciones").fetchone()[0]
    base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'telegram', %s, now())", (usuario, str(CHAT)))

    enviados = _conversar(base, "/ayuda", "?", "/alias", "/expedientes")

    assert len(enviados) == 4
    for texto, botones in enviados[:2]:
        assert textos.BOT_AYUDA in marcado.sin_marcas(texto)
        assert [fila[0]["text"] for fila in botones][:2] == [textos.BOTON_AYUDA_SEGUIR, textos.BOTON_AYUDA_EXPEDIENTES]
    assert all(marcado.sin_marcas(t) not in (textos.BOT_ALGO_FALLO, textos.BOT_NO_ENTENDI) for t, _ in enviados)
    assert sesion.ayuda() == enviados[0][0]


def test_la_ayuda_lista_cada_comando_tambien_despues_de_un_aviso(base, monkeypatch):  # noqa: F811
    """Un `/ayuda` después de un aviso del sender: la lista entera, un comando por renglón, y los mismos botones."""
    usuario = base.execute("insert into usuarios default values returning id").fetchone()[0]
    base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'telegram', %s, now())", (usuario, str(CHAT)))
    bot_repo.alta(base, usuario, IUE, IUE, None, "si")
    _corrida(base, monkeypatch, HISTORIAL)
    base.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    assert _corrida(base, monkeypatch, HISTORIAL + [NUEVO])["encolados"] == 1
    transporte = _Transporte()
    envio.correr(base, {"telegram": transporte}, "https://ej.uy", "avisos@ej.uy", 50)
    assert len(transporte.mensajes) == 1

    [(texto, botones)] = _conversar(base, "/ayuda")

    renglones = marcado.sin_marcas(reflow(texto)).splitlines()
    # La ayuda muestra unos pocos; el resto queda en el menú de Telegram.
    for nombre in ("preguntas", "privacidad", "borrar_todo"):
        assert sum(r.startswith(f"/{nombre} ") for r in renglones) == 1, nombre
    assert not any(r.startswith("/alias ") for r in renglones)
    assert {"alias", "preguntas", "privacidad", "borrar_todo"} <= {c["command"] for c in adaptador.comandos_del_menu()}
    esperados = [textos.BOTON_AYUDA_SEGUIR, textos.BOTON_AYUDA_EXPEDIENTES] + ([textos.BOTON_AYUDA_EDICTOS] if politicas.EDICTOS_ACTIVO else [])
    assert [fila[0]["text"] for fila in botones] == esperados

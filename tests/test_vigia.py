"""El vigía (B109): avisar en minutos, y no en 23 horas, que algo se cayó."""
import json
from datetime import datetime, timedelta

import requests

import politicas
import vigia

AHORA = datetime(2099, 1, 5, 10, 0, tzinfo=politicas.TZ)


class Api:
    def __init__(self, falla=False):
        self.mandados, self.falla = [], falla

    def enviar(self, chat_id, texto, botones=None):
        if self.falla:
            raise RuntimeError("sin red")
        self.mandados.append((chat_id, texto))
        # LO QUE DEVUELVE EL REAL (B340): la respuesta de Telegram, con su
        # `message_id`. Sin esto el vigía guardaría un id vacío y el test no
        # podría distinguirlo de uno que no se guardó.
        return {"message_id": 9001}


class Respuesta:
    def __init__(self, codigo):
        self.status_code = codigo


class Sesion:
    def __init__(self, codigo=None, error=None):
        self.codigo, self.error = codigo, error

    def get(self, url, timeout):
        if self.error:
            raise self.error
        return Respuesta(self.codigo)


def test_un_solo_fallo_no_avisa_y_el_segundo_si():
    """Uno solo puede ser un reinicio; el segundo seguido ya no."""
    estado, msj = vigia.paso_salud({}, False, "contesta 503", AHORA)
    assert msj is None and estado["salud_fallos"] == 1
    estado, msj = vigia.paso_salud(estado, False, "contesta 503", AHORA)
    assert msj and "503" in msj


def test_avisa_una_vez_por_episodio_y_avisa_cuando_vuelve():
    estado = {}
    mensajes = []
    for sana in (False, False, False, False, True, True):
        estado, msj = vigia.paso_salud(estado, sana, "contesta 503", AHORA)
        mensajes.append(msj)
    assert [m is not None for m in mensajes] == [False, True, False, False, True, False]
    assert "volvió" in mensajes[4]


def test_un_exito_en_el_medio_reinicia_la_cuenta():
    estado, _ = vigia.paso_salud({}, False, "x", AHORA)
    estado, _ = vigia.paso_salud(estado, True, "200", AHORA)
    estado, msj = vigia.paso_salud(estado, False, "x", AHORA)
    assert msj is None


def test_una_web_que_no_contesta_no_lanza():
    sana, detalle = vigia.consultar("http://x", Sesion(error=requests.ConnectionError("url")))
    assert not sana and detalle == "no contesta: ConnectionError"
    assert vigia.consultar("http://x", Sesion(codigo=503)) == (False, "contesta 503")
    assert vigia.consultar("http://x", Sesion(codigo=200)) == (True, "200")


def test_una_unit_caida_avisa_y_no_repite_dentro_de_la_ventana():
    """El worker cayó en cada corrida tres días seguidos (B209): un mensaje por
    corrida sería ruido, y el ruido se deja de leer (14.3)."""
    estado, msj = vigia.paso_caido({}, "expe-worker.service", AHORA)
    assert msj and "expe-worker.service" in msj
    luego = AHORA + timedelta(hours=politicas.HORAS_ENTRE_AVISOS_CAIDA) - timedelta(minutes=1)
    _, msj = vigia.paso_caido(estado, "expe-worker.service", luego)
    assert msj is None
    _, otra = vigia.paso_caido(estado, "expe-sender.service", luego)
    assert otra, "cada unit cuenta por separado"
    _, msj = vigia.paso_caido(estado, "expe-worker.service",
                              AHORA + timedelta(hours=politicas.HORAS_ENTRE_AVISOS_CAIDA))
    assert msj


def test_el_silencio_del_tope_deja_rastro_en_el_log(caplog):
    """B290, 03/10/2026, y sale de medir el servidor.

    De los 7 disparos del `OnFailure` de producción, 5 no dejaron NINGUNA línea
    propia, y contestar «¿el aviso salió?» se volvió imposible desde el journal:
    una corrida silenciada por el tope y una que mandó bien **salían iguales**,
    las dos sin loggear nada y con código 0. Es la 14.1 adentro del monitor.

    LO QUE ESTE TEST NO CUBRE: que el envío deje rastro cuando SÍ hay mensaje.
    Eso lo hace `alertas.avisar`, con su «avisado» y su error, desde B273.
    """
    estado, _ = vigia.paso_caido({}, "expe-worker.service", AHORA)
    luego = AHORA + timedelta(minutes=1)
    with caplog.at_level("INFO", logger="vigia"):
        _, msj = vigia.paso_caido(estado, "expe-worker.service", luego)
    assert msj is None
    assert "expe-worker.service" in caplog.text and "no se repite" in caplog.text


def test_sin_configuracion_muere_al_arrancar(monkeypatch, tmp_path):
    """Un vigía que no puede avisar se ve igual que uno sin nada que decir."""
    monkeypatch.delenv("ALERTAS_TELEGRAM_TOKEN", raising=False)
    monkeypatch.setenv("ALERTAS_CHAT_ID", "1")
    assert vigia.main([], api=Api()) == 2


def _entorno(monkeypatch, tmp_path):
    monkeypatch.setenv("ALERTAS_TELEGRAM_TOKEN", "123456:<token>")
    monkeypatch.setenv("ALERTAS_CHAT_ID", "42")
    ruta = tmp_path / "vigia.json"
    monkeypatch.setenv("VIGIA_ESTADO", str(ruta))
    return ruta


def test_el_aviso_que_no_salio_se_reintenta(monkeypatch, tmp_path):
    """Si el envío falla, el estado no se guarda como avisado: la corrida
    siguiente vuelve a intentar, en vez de dar por dado un aviso que no llegó."""
    ruta = _entorno(monkeypatch, tmp_path)
    ruta.write_text(json.dumps({"salud_fallos": 1}))
    assert vigia.main([], api=Api(falla=True), sesion=Sesion(codigo=503), ahora=AHORA) == 1
    api = Api()
    assert vigia.main([], api=api, sesion=Sesion(codigo=503), ahora=AHORA) == 0
    assert len(api.mandados) == 1 and api.mandados[0][0] == "42"


def test_el_estado_sobrevive_entre_corridas(monkeypatch, tmp_path):
    _entorno(monkeypatch, tmp_path)
    api = Api()
    for _ in range(2):
        vigia.main([], api=api, sesion=Sesion(codigo=503), ahora=AHORA)
    assert len(api.mandados) == 1


def test_el_id_del_aviso_queda_al_lado_de_la_marca(monkeypatch, tmp_path):
    """B340: lo único que decía que un aviso salió era la AUSENCIA del error, y
    con eso no se puede cotejar contra el chat —para contestar la lista de B290
    hubo que reconstruirla corriendo `paso_caido` sobre las marcas—. El id es la
    afirmación positiva, y Telegram ya la devolvía."""
    ruta = _entorno(monkeypatch, tmp_path)
    assert vigia.main(["--caido", "expe-worker"], api=Api(), ahora=AHORA) == 0
    estado = json.loads(ruta.read_text())
    assert estado["avisados"]["expe-worker"]["message_id"] == "9001"
    assert estado["avisados"]["expe-worker"]["hora"] == AHORA.isoformat()
    # Y LA MARCA SIGUE DONDE ESTABA: el id va AL LADO, no en su lugar, porque
    # `paso_caido` lee `caidas[unit]` con `fromisoformat` para el tope.
    assert estado["caidas"]["expe-worker"] == AHORA.isoformat()


def test_el_aviso_de_salud_tambien_deja_su_id(monkeypatch, tmp_path):
    """Una entrada por MOTIVO, así no crece: la unit, o "salud"."""
    ruta = _entorno(monkeypatch, tmp_path)
    ruta.write_text(json.dumps({"salud_fallos": 1}))
    assert vigia.main([], api=Api(), sesion=Sesion(codigo=503), ahora=AHORA) == 0
    assert json.loads(ruta.read_text())["avisados"]["salud"]["message_id"] == "9001"


def test_el_aviso_que_no_salio_no_deja_ningun_id(monkeypatch, tmp_path):
    """Es la otra mitad: un id guardado de un aviso que no salió sería la misma
    afirmación falsa que esto vino a arreglar."""
    ruta = _entorno(monkeypatch, tmp_path)
    ruta.write_text(json.dumps({"salud_fallos": 1}))
    assert vigia.main([], api=Api(falla=True), sesion=Sesion(codigo=503),
                      ahora=AHORA) == 1
    assert "avisados" not in json.loads(ruta.read_text())

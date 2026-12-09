"""B1131: el bot activo que dejó de recibir de Telegram se le avisa al operador. Systemd no lo ve: el proceso está vivo."""
from datetime import timedelta

import metricas
import politicas
import vigia
from telegram import adaptador
from telegram import api as mod_api

from test_integracion import base  # noqa: F401  (la base de prueba y su guarda)
from test_vigia import AHORA, Api

LAPSO = timedelta(minutes=politicas.MINUTOS_SIN_GETUPDATES)


def _marca(momento):
    return int(momento.timestamp())


def test_avisa_una_vez_al_cumplirse_el_lapso_y_avisa_cuando_vuelve():
    ultimo = _marca(AHORA)
    estado, msj = vigia.paso_bot({}, ultimo, AHORA + LAPSO - timedelta(seconds=1))
    assert msj is None
    estado, msj = vigia.paso_bot(estado, ultimo, AHORA + LAPSO)
    assert msj and "no recibe" in msj and f"{AHORA:%H:%M}" in msj
    estado, msj = vigia.paso_bot(estado, ultimo, AHORA + 2 * LAPSO)
    assert msj is None
    vuelto = _marca(AHORA + 3 * LAPSO)
    estado, msj = vigia.paso_bot(estado, vuelto, AHORA + 3 * LAPSO)
    assert msj and "volvió" in msj
    assert vigia.paso_bot(estado, vuelto, AHORA + 3 * LAPSO)[1] is None


def test_un_bot_que_nunca_anoto_nada_tambien_avisa():
    estado, msj = vigia.paso_bot({}, 0, AHORA)
    assert msj is None
    assert vigia.paso_bot(estado, 0, AHORA + LAPSO)[1]


class _UnaVuelta:
    def __init__(self, falla):
        self.falla = falla

    def actualizaciones(self, desde=None):
        if self.falla:
            raise mod_api.TelegramError("getUpdates: Timeout", de_red=True)
        return []


def test_el_bot_anota_solo_cuando_telegram_contesta():
    anotados = []
    for falla in (True, False):
        adaptador.correr(None, _UnaVuelta(falla), None, vueltas=1, dormir=lambda s: None,
                         latido=lambda: anotados.append(falla))
    assert anotados == [False]


class _Prestada:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *a):
        return False


def test_de_punta_a_punta_contra_la_base(base, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ALERTAS_TELEGRAM_TOKEN", "token-de-prueba")
    monkeypatch.setenv("ALERTAS_CHAT_ID", "1")
    reloj = [AHORA.timestamp()]
    marcar = adaptador._latido(lambda: _Prestada(base), reloj=lambda: reloj[0])
    marcar()
    reloj[0] += politicas.SEGUNDOS_ENTRE_LATIDOS_BOT - 1
    marcar()
    assert metricas.ultimo(base, metricas.BOT_ULTIMO_GETUPDATES) == _marca(AHORA)

    ruta, api = tmp_path / "vigia.json", Api()
    assert vigia.pasada_bot(base, api, AHORA, ruta) == 0 and not api.mandados
    # el aviso que no salió se reintenta: no queda dado por dado
    assert vigia.pasada_bot(base, Api(falla=True), AHORA + LAPSO, ruta) == 1
    assert vigia.pasada_bot(base, api, AHORA + LAPSO, ruta) == 0
    assert vigia.pasada_bot(base, api, AHORA + 2 * LAPSO, ruta) == 0
    assert len(api.mandados) == 1

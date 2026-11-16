"""
El canal de avisos a quien opera (B273, 25/09/2026).

El envío vivía dentro de `vigia.py` y ahora lo usa también la tanda de edictos.
Lo que se verifica acá es lo que hace cuando NO puede avisar, que es la parte
que se ve igual que no tener nada que decir (14.1, y el caso de `avisar.py` en
B264: ocho días sin mandar nada y nada podía notarlo).
"""

import pytest

import alertas


class ApiFalsa:
    """Imita `telegram.api.API.enviar`: anota a quién y qué.

    Y DEVUELVE LO QUE DEVUELVE EL REAL (B340): la respuesta de Telegram del
    último trozo, con su `message_id`. Antes devolvía None, así que el test no
    podía ver un id que el código descartaba (14.3: mirar la firma en vez de
    suponerla).
    """

    def __init__(self, revienta=False, mid=4321, sin_id=False):
        self.enviados, self.revienta = [], revienta
        self.mid, self.sin_id = mid, sin_id

    def enviar(self, chat, mensaje, botones=None):
        if self.revienta:
            raise RuntimeError("el canal no contestó")
        self.enviados.append((chat, mensaje))
        return {} if self.sin_id else {"message_id": self.mid, "chat": {"id": chat}}


ENTORNO = {"ALERTAS_TELEGRAM_TOKEN": "123456:<token>", "ALERTAS_CHAT_ID": "77"}


def test_avisa_al_chat_de_alertas_Y_DEVUELVE_EL_ID(caplog):
    """EL ID ES LA ÚNICA AFIRMACIÓN POSITIVA de que el aviso salió (B340): lo
    demás es la ausencia del error, que no se puede cotejar contra el chat."""
    api = ApiFalsa(mid=4321)
    with caplog.at_level("INFO"):
        aviso = alertas.avisar("hola", api=api, entorno=ENTORNO)
    assert aviso and aviso.salio
    assert aviso.message_id == "4321", "el id se descartaba (B290)"
    assert api.enviados == [("77", "hola")]
    assert "4321" in caplog.text, "y queda en el log, que es donde se lo busca"


def test_un_aviso_que_salio_SIN_id_no_se_lee_como_que_no_salio():
    """Son dos hechos distintos y un solo valor no los separa (14.5). Si
    `avisar` devolviera el id a secas, Telegram contestando sin `message_id`
    haría que el vigía no guarde el estado y repita el aviso."""
    aviso = alertas.avisar("hola", api=ApiFalsa(sin_id=True), entorno=ENTORNO)
    assert aviso, "salió: el canal contestó bien"
    assert aviso.message_id == ""


def test_el_bool_del_aviso_deja_intactos_a_los_llamadores():
    """El vigía pregunta `if not alertas.avisar(...)` y la tanda ignora el
    valor: ninguno cambió con B340, y esto es lo que lo sostiene."""
    assert bool(alertas.Aviso(True, "1")) is True
    assert bool(alertas.Aviso(True, "")) is True, "salió sin id sigue siendo salió"
    assert bool(alertas.Aviso(False)) is False


@pytest.mark.parametrize("falta", ["ALERTAS_TELEGRAM_TOKEN", "ALERTAS_CHAT_ID"])
def test_sin_credenciales_NO_revienta_pero_lo_dice(falta, caplog):
    """No revienta porque lo llama la tanda, y un aviso que no sale no puede
    tumbar una corrida que hizo su trabajo. Y no se calla: sin la línea del log,
    «no se pudo avisar» y «no había nada que avisar» son la misma pantalla."""
    entorno = {k: v for k, v in ENTORNO.items() if k != falta}
    api = ApiFalsa()
    with caplog.at_level("WARNING"):
        assert not alertas.avisar("hola", api=api, entorno=entorno)
    assert api.enviados == []
    assert "no se avisó" in caplog.text


def test_un_error_del_canal_tampoco_revienta_y_queda_en_el_log(caplog):
    with caplog.at_level("ERROR"):
        assert not alertas.avisar("hola", api=ApiFalsa(revienta=True),
                                  entorno=ENTORNO)
    assert "no se pudo avisar" in caplog.text

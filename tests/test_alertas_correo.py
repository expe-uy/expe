"""B560: los avisos críticos salen por Telegram Y por correo, y cada camino sobrevive al otro. Ningún test manda nada real (B549)."""
import logging

import alertas
from sender.transporte import Resultado, TransporteFalso

ENTORNO_TG = {"ALERTAS_TELEGRAM_TOKEN": "123456:<token>", "ALERTAS_CHAT_ID": "77"}
ENTORNO_CORREO = {"REMITENTE": "Expe <no-responder@ejemplo.invalid>", "ADMIN_EMAIL": "admin@ejemplo.invalid"}
TODO = {**ENTORNO_TG, **ENTORNO_CORREO}


class ApiFalsa:
    def __init__(self, revienta=False):
        self.enviados, self.revienta = [], revienta

    def enviar(self, chat, mensaje, botones=None):
        if self.revienta:
            raise RuntimeError("el canal no contestó")
        self.enviados.append((chat, mensaje))
        return {"message_id": 9}


def test_sale_por_los_dos_canales():
    api, t = ApiFalsa(), TransporteFalso()
    aviso = alertas.avisar("el vigía: 3 unidades sin latido", api=api, entorno=TODO, transporte=t)
    assert aviso and aviso.message_id == "9"
    assert len(api.enviados) == 1 and len(t.enviados) == 1
    m = t.enviados[0]
    assert m["Subject"] == alertas.ASUNTO_CORREO and "admin@ejemplo.invalid" in m["To"]
    assert "3 unidades sin latido" in m.get_body(("plain",)).get_content()


def test_con_telegram_caido_el_correo_sale_igual_y_el_aviso_cuenta_como_salido():
    t = TransporteFalso()
    aviso = alertas.avisar("hola", api=ApiFalsa(revienta=True), entorno=TODO, transporte=t)
    assert aviso.salio is True and aviso.message_id == ""
    assert len(t.enviados) == 1, "el vigía no repite el aviso cada pasada porque Telegram esté caído"


def test_con_el_correo_caido_telegram_sale_igual():
    api, t = ApiFalsa(), TransporteFalso(falla_con=Resultado(ok=False, error="MessageRejected: x@y.z"))
    aviso = alertas.avisar("hola", api=api, entorno=TODO, transporte=t)
    assert aviso and len(api.enviados) == 1


def test_con_los_dos_caidos_devuelve_falso_y_loguea_sin_datos(caplog):
    t = TransporteFalso(falla_con=Resultado(ok=False, error="MessageRejected: admin@ejemplo.invalid"))
    with caplog.at_level(logging.INFO):
        aviso = alertas.avisar("hola", api=ApiFalsa(revienta=True), entorno=TODO, transporte=t)
    assert not aviso
    assert "admin@ejemplo.invalid" not in caplog.text and "ejemplo.invalid" not in caplog.text, "ni la dirección ni el error del proveedor"
    assert "no se pudo avisar" in caplog.text and "correo" in caplog.text


def test_sin_configuracion_de_correo_solo_sale_por_telegram():
    api, t = ApiFalsa(), TransporteFalso()
    assert alertas.avisar("hola", api=api, entorno=ENTORNO_TG, transporte=t)
    assert t.enviados == [] and len(api.enviados) == 1
    assert not alertas.correo_configurado(ENTORNO_TG)


def test_sin_telegram_configurado_el_correo_sale():
    t = TransporteFalso()
    assert alertas.avisar("hola", entorno=ENTORNO_CORREO, transporte=t)
    assert len(t.enviados) == 1


def test_sin_nada_configurado_devuelve_falso():
    assert not alertas.avisar("hola", entorno={})


def test_un_transporte_que_revienta_no_tumba_a_quien_llama():
    class Roto:
        def enviar(self, m):
            raise RuntimeError("boom")
    aviso = alertas.avisar("hola", api=ApiFalsa(), entorno=TODO, transporte=Roto())
    assert aviso, "Telegram salió"


def test_ninguna_prueba_hereda_las_variables_del_correo(monkeypatch):
    import os
    assert "REMITENTE" not in os.environ and "ADMIN_EMAIL" not in os.environ

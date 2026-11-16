"""B580 (tramo 2): el envío de los recordatorios de audiencia (`sender/recordatorios.py`). Contra Postgres real, con transportes falsos y datos inventados (R5).

La audiencia es el 03/11/2099 a las 10:00: «una semana antes» es el 27/10 a las 10:00, «un día antes» el 02/11 a las 10:00 y «una hora antes» el 03/11 a las 09:00."""
from datetime import date, datetime, time, timedelta

import pytest

import audiencia_decreto as ad
import audiencias_db as adb
import metricas
import politicas
import textos
from bot import repositorio as bot_repo
from sender import recordatorios as rec
from sender import transporte
from tests.test_integracion import IUE, base  # noqa: F401

TZ = politicas.TZ
CREADO = datetime(2099, 10, 15, 12, 0, tzinfo=TZ)
BASE_URL = "https://ej.uy"


@pytest.fixture(autouse=True)
def _sin_esperas(monkeypatch):
    """`esperar_turno` duerme entre mensajes a un mismo chat: en un test eso es tiempo perdido."""
    from sender import envio
    monkeypatch.setattr(envio, "esperar_turno", lambda *a, **k: None)


def _mundo(base, tipo="telegram", verificado=True, bloqueado=False, activa=True, fecha=date(2099, 11, 3), pedidos=("semana", "dia", "hora"), chat="12345"):
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    sus = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    base.execute("update suscripciones set alias = 'mi juicio', activa = %s where id = %s", (activa, sus["id"]))
    exp = base.execute("select expediente_id from suscripciones where id = %s", (sus["id"],)).fetchone()[0]
    valor = chat if tipo == "telegram" else "ana@ejemplo.invalid"
    d = base.execute(
        "insert into destinos (usuario_id, tipo, valor, verificado_at, bloqueado_at) values (%s, %s, %s, %s, %s) returning id",
        (uid, tipo, valor, CREADO if verificado else None, CREADO if bloqueado else None)).fetchone()[0]
    a = adb.guardar(base, exp, ad.Audiencia(fecha, time(10, 0), False), "12", date(2099, 10, 1), date(2099, 10, 15))
    adb.recordar(base, a["id"], sus["id"], list(pedidos), CREADO)
    return {"usuario": uid, "sus": sus["id"], "destino": d, "audiencia": a["id"]}


def _correr(base, transportes, ahora, remitente="avisos@ej.uy"):
    return rec.correr(base, transportes, BASE_URL, remitente, ahora=ahora)


def _estado(base):
    return {r[0]: r[1] is not None for r in base.execute("select antes, enviado_at from recordatorios_audiencia")}


def _metrica(base, clave):
    r = base.execute("select coalesce(sum(valor), 0) from metricas_diarias where clave = %s", (clave,)).fetchone()
    return int(r[0])


def test_manda_lo_que_vencio_por_telegram_con_la_fecha_la_hora_y_el_enlace(base):
    _mundo(base)
    tg = transporte.TransporteFalso()
    t = _correr(base, {"telegram": tg}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ))
    assert t["enviados"] == 1 and len(tg.enviados) == 1
    chat, texto, botones = tg.enviados[0]
    # B624 M8 y M9: el enlace va en un BOTÓN DE URL (no escrito: el lector deletrea el token) y lleva a la RESOLUCIÓN, no al expediente.
    assert chat == "12345" and len(botones) == 1 and len(botones[0]) == 1
    assert botones[0][0]["text"] == textos.BOTON_VER_RESOLUCION_RECORDATORIO
    assert botones[0][0]["url"].startswith(f"{BASE_URL}/v/") and botones[0][0]["url"].endswith("/decretos")
    assert "http" not in texto and BASE_URL not in texto
    assert "Mañana hay una audiencia en un expediente que seguís." in texto and "Es el 3 de noviembre a las 10:00" in texto and "Lo seguís como «mi juicio»." in texto
    assert "según la resolución del 01/10/2099" in texto and "no reemplaza la citación del juzgado" in texto
    assert IUE not in texto and "decreto" not in texto.lower()


def test_la_semana_ya_vencida_se_borra_y_se_cuenta_y_la_hora_queda_pendiente(base):
    _mundo(base)
    _correr(base, {"telegram": transporte.TransporteFalso()}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ))
    assert _estado(base) == {"dia": True, "hora": False}, "la semana (enviar el 27/10) se descartó: llegaba seis días tarde"
    assert _metrica(base, metricas.RECORDATORIOS_AUDIENCIA_VENCIDOS) == 1
    assert _metrica(base, metricas.RECORDATORIOS_AUDIENCIA_ENVIADOS) == 1


def test_no_se_repite_en_la_pasada_siguiente(base):
    _mundo(base)
    tg = transporte.TransporteFalso()
    ahora = datetime(2099, 11, 2, 10, 5, tzinfo=TZ)
    _correr(base, {"telegram": tg}, ahora)
    t = _correr(base, {"telegram": tg}, ahora + timedelta(minutes=15))
    assert t["enviados"] == 0 and len(tg.enviados) == 1


def test_la_hora_antes_sale_en_su_pasada_y_no_antes(base):
    _mundo(base, pedidos=("hora",))
    tg = transporte.TransporteFalso()
    assert _correr(base, {"telegram": tg}, datetime(2099, 11, 3, 8, 50, tzinfo=TZ))["enviados"] == 0
    assert _correr(base, {"telegram": tg}, datetime(2099, 11, 3, 9, 10, tzinfo=TZ))["enviados"] == 1
    assert "Dentro de una hora hay una audiencia en un expediente que seguís." in tg.enviados[0][1]


def test_un_recordatorio_que_llega_tarde_no_se_manda_y_se_cuenta(base):
    _mundo(base, pedidos=("hora",))
    tg = transporte.TransporteFalso()
    t = _correr(base, {"telegram": tg}, datetime(2099, 11, 3, 9, 40, tzinfo=TZ))
    assert t["enviados"] == 0 and t["vencidos"] == 1 and tg.enviados == []
    assert _estado(base) == {} and _metrica(base, metricas.RECORDATORIOS_AUDIENCIA_VENCIDOS) == 1


@pytest.mark.parametrize("cambios", [dict(verificado=False), dict(bloqueado=True)])
def test_a_un_destino_sin_verificar_o_bloqueado_no_se_le_manda(base, cambios):
    _mundo(base, **cambios)
    tg = transporte.TransporteFalso()
    t = _correr(base, {"telegram": tg}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ))
    assert t["enviados"] == 0 and t["sin_salir"] == 1 and tg.enviados == []
    assert _estado(base)["dia"] is False, "queda pendiente hasta que se le pase la vida: no se da por enviado"


def test_una_suscripcion_dada_de_baja_no_recibe_recordatorios(base):
    _mundo(base, activa=False)
    tg = transporte.TransporteFalso()
    assert _correr(base, {"telegram": tg}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ))["enviados"] == 0 and tg.enviados == []


def test_una_audiencia_que_ya_paso_no_manda_nada(base):
    _mundo(base, pedidos=("hora",))
    tg = transporte.TransporteFalso()
    base.execute("update audiencias set fecha = '2099-11-01'")
    assert _correr(base, {"telegram": tg}, datetime(2099, 11, 3, 9, 10, tzinfo=TZ))["enviados"] == 0


def test_una_falla_transitoria_deja_pendiente_y_la_pasada_siguiente_reintenta(base):
    _mundo(base)
    tg = transporte.TransporteFalso(falla_con=transporte.Resultado(ok=False, error="timeout"))
    ahora = datetime(2099, 11, 2, 10, 5, tzinfo=TZ)
    t = _correr(base, {"telegram": tg}, ahora)
    assert t["enviados"] == 0 and t["sin_salir"] == 1 and _estado(base)["dia"] is False
    tg.falla_con = None
    assert _correr(base, {"telegram": tg}, ahora + timedelta(minutes=15))["enviados"] == 1 and _estado(base)["dia"] is True


def test_una_falla_permanente_de_la_persona_bloquea_el_destino(base):
    m = _mundo(base)
    tg = transporte.TransporteFalso(falla_con=transporte.Resultado(ok=False, error="bot bloqueado", permanente=True, bloquea=True))
    _correr(base, {"telegram": tg}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ))
    assert base.execute("select bloqueado_at from destinos where id = %s", (m["destino"],)).fetchone()[0] is not None


def test_por_correo_lleva_el_pie_la_baja_y_un_asunto_sin_alias_ni_iue(base):
    _mundo(base, tipo="email")
    mail = transporte.TransporteFalso()
    _correr(base, {"email": mail}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ))
    msg = mail.enviados[0]
    assert msg["To"] == "ana@ejemplo.invalid" and msg["Subject"] == "Recordatorio de una audiencia"
    assert "mi juicio" not in msg["Subject"] and IUE not in msg["Subject"]
    assert "List-Unsubscribe" in msg
    cuerpo = msg.get_body(preferencelist=("plain",)).get_content()
    assert "Mañana hay una audiencia en el expediente «mi juicio»." in cuerpo and "no reemplaza las notificaciones del juzgado" in cuerpo and IUE not in cuerpo
    # B617 (7) y (8): el alias va en OTRO párrafo y el enlace de baja se VE en el cuerpo, además de la cabecera.
    assert "Para dejar de seguir este expediente:\n" in cuerpo and "/b/" in cuerpo.split("Para dejar de seguir este expediente:")[1]
    # B651: en el CORREO el apodo va en la primera línea (el asunto no lo lleva); en Telegram sigue sin ir (la primera línea es la vista previa de la pantalla bloqueada).
    assert cuerpo.split("\n\n")[0].startswith("Mañana hay una audiencia en el expediente «")


def test_sin_remitente_el_correo_no_sale_y_no_se_da_por_enviado(base):
    _mundo(base, tipo="email")
    mail = transporte.TransporteFalso()
    t = _correr(base, {"email": mail}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ), remitente=None)
    assert t["enviados"] == 0 and mail.enviados == [] and _estado(base)["dia"] is False


def test_un_destino_que_revienta_no_frena_a_los_demas(base):
    _mundo(base)
    _mundo(base, chat="67890")

    class Roto(transporte.TransporteFalso):
        def enviar(self, mensaje):
            if not self.enviados and not getattr(self, "reventó", False):
                self.reventó = True
                raise RuntimeError("se cayó el transporte")
            return super().enviar(mensaje)

    tg = Roto()
    t = _correr(base, {"telegram": tg}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ))
    assert t["error"] == 1 and t["enviados"] == 1 and len(tg.enviados) == 1


def test_sin_nada_que_mandar_no_hace_nada(base):
    assert _correr(base, {"telegram": transporte.TransporteFalso()}, datetime(2099, 11, 2, 10, 5, tzinfo=TZ)) == \
        {"enviados": 0, "vencidos": 0, "sin_salir": 0, "error": 0}


def test_B624_A5_el_alias_no_va_en_la_primera_linea_del_recordatorio():
    """La primera línea es la que se ve con el teléfono bloqueado (y el asunto del
    correo): el alias lo puso la persona y puede ser cualquier cosa (R1, B294).
    Va en un párrafo aparte, como en CUERPO_MOVIMIENTO."""
    import textos
    for hora in (None, time(10, 0)):
        t = textos.audiencia_recordatorio("dia", "ALIASRARO", {"fecha": date(2099, 11, 3), "hora": hora, "decreto_fecha": date(2099, 10, 1)})
        assert t.splitlines()[0] == "Mañana hay una audiencia en un expediente que seguís."
        assert "ALIASRARO" not in t.split("\n\n")[0]
        assert "Lo seguís como «ALIASRARO»." in t.split("\n\n")


def test_el_texto_sin_hora_lo_dice_y_la_vida_de_cada_tipo_es_la_documentada():
    import textos
    t = textos.audiencia_recordatorio("semana", "mi juicio", {"fecha": date(2099, 11, 3), "hora": None, "decreto_fecha": date(2099, 10, 1)})
    assert "Dentro de una semana hay una audiencia en un expediente que seguís." in t and "Es el 3 de noviembre, según" in t and "No pudimos leer la hora" in t
    assert politicas.VIDA_RECORDATORIO_AUDIENCIA == {"semana": timedelta(hours=12), "dia": timedelta(hours=6), "hora": timedelta(minutes=25)}


def test_B597_una_baja_con_un_recordatorio_pedido_no_deja_una_alerta_falsa(base):
    """H10 del ensayo del 30/10: alta, «Recordármela» y /baja. Pasada su vida el recordatorio se borra pero NO se cuenta como vencido:
    el resumen diario lo convertía en «ALERTA: recordatorios que no salieron a tiempo» y mandaba a revisar un sender sano."""
    m = _mundo(base, pedidos=("hora",), activa=False)
    tg = transporte.TransporteFalso()
    t = _correr(base, {"telegram": tg}, datetime(2099, 11, 3, 9, 40, tzinfo=TZ))
    assert t["enviados"] == 0 and t["vencidos"] == 0 and tg.enviados == []
    assert _estado(base) == {}, "se borra igual"
    assert _metrica(base, metricas.RECORDATORIOS_AUDIENCIA_VENCIDOS) == 0
    assert m["sus"]


def test_B624_M18_audiencias_con_varias_no_se_pegan_en_un_solo_parrafo():
    """`reflow` solo reconoce como viñeta «- »; con «• » cada renglón de audiencia (unos 80 caracteres) se pegaba al siguiente."""
    from telegram import api as tg_api
    filas = [{"alias": f"juicio {n}", "fecha": date(2099, 11, 3 + n), "hora": time(10, 0), "decreto_fecha": date(2099, 10, 1),
              "anio_inferido": False} for n in range(3)]
    texto = textos.audiencias_lista(filas)
    renglones = [l for l in tg_api.reflow(texto).splitlines() if l.startswith(textos.VINETA)]
    assert len(renglones) == 3, tg_api.reflow(texto)
    assert "•" not in texto

"""B747, el camino (A) del chat de decisiones (24/11/2026 20:40): el nombre, la dirección, el mapa y el teléfono del juzgado
van en el cuerpo del recordatorio de la audiencia y del aviso de reserva, porque en los dos la persona tiene que ir o llamar
y puede no abrir el enlace (el de una hora antes se lee en la pantalla bloqueada; la reserva no lleva enlace). La regla de la
sección 8 («no va en los avisos») se levanta solo para esos dos.

Contra Postgres real, con transportes falsos y una sede inventada entera en la tabla de sedes (R5). Lo esperado va letra por
letra, no armado con la constante (14.3). Y lo que no puede faltar: sin datos de la sede, o si leerla revienta, el aviso sale
igual que antes."""
from datetime import date, datetime

import pytest

import juzgados
import marcado
import textos
from bot import repositorio as bot_repo
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from tests.test_integracion import IUE, base  # noqa: F401
from tests.test_recordatorios_audiencia import TZ, _correr, _mundo, _sin_esperas  # noqa: F401  (fixtures)

SEDE = {"nombre": "Jdo.Ldo. Ejemplo 2ºT", "direccion": "Calle Inventada 123", "localidad": "Villa Inventada",
        "telefono": "1907 Int. 9901", "mail": "jinventado@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado Letrado de Familia", "suprimida": False}
MAPA = "https://www.google.com/maps/search/?api=1&query=Calle+Inventada+123%2C+Villa+Inventada%2C+Uruguay"
DONDE = "Para confirmar dónde es y si es en la sede o por videoconferencia, consultá en el juzgado donde está el expediente:"
FICHA_CORREO = ("Juzgado Letrado de Ejemplo de 2º Turno\nCalle Inventada 123, Villa Inventada\n"
                f"Ver en el mapa: {MAPA}\nTel: 1907 Interno 9901")
FICHA_TELEGRAM = ("<b>Juzgado Letrado de Ejemplo de 2º Turno</b>\nCalle Inventada 123, Villa Inventada\n"
                  f'<a href="{MAPA.replace("&", "&amp;")}">Ver en el mapa</a>\nTel: 1907 Interno 9901')
LLEVAR = ("Si es en la sede, llevá tu cédula de identidad y el número del expediente anotado, "
          "y llegá unos 15 minutos antes para encontrar la sala.")
# B901: el número va en el cuerpo, nunca en la primera línea; con la ficha del juzgado, el número solo.
NUMERO = f"Número de expediente: {IUE}"
AHORA = datetime(2099, 11, 2, 10, 5, tzinfo=TZ)
BASE_URL = "http://127.0.0.1:5003"


@pytest.fixture
def con_sede(monkeypatch):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: dict(SEDE))


@pytest.fixture
def sin_sede(monkeypatch):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: None)


def _con_sede_en_el_expediente(base, sus):
    base.execute("update expedientes set sede = %s where id = (select expediente_id from suscripciones where id = %s)",
                 (SEDE["nombre"], sus))


def _recordatorio(base, tipo="telegram"):
    m = _mundo(base, tipo=tipo, pedidos=("dia",))
    _con_sede_en_el_expediente(base, m["sus"])
    tr = transporte.TransporteFalso()
    t = _correr(base, {tipo: tr}, AHORA)
    assert t["enviados"] == 1 and len(tr.enviados) == 1
    if tipo == "telegram":
        return tr.enviados[0][1]
    return tr.enviados[0].get_body(preferencelist=("plain",)).get_content()


# ---------------------------------------------------------------- el recordatorio


JUZGADO_AVISO = "Juzgado Letrado de Ejemplo de 2º Turno · Calle Inventada 123, Villa Inventada\nTel. 1907, int. 9901"
PRIMERAS = f"Mañana tenés una audiencia por «mi juicio»\nExpediente Nº {IUE}\nMartes 3 de noviembre, 10:00 hs"


def test_el_recordatorio_por_telegram_trae_el_juzgado_en_el_cuerpo_y_el_mapa_en_un_boton(base, con_sede):
    # B1068: el juzgado va en dos líneas (nombre · dirección, y el teléfono) y el mapa es un botón, no un enlace en el texto.
    texto = _recordatorio(base)
    assert not isinstance(texto, marcado.Marcado)
    assert texto == f"{PRIMERAS}\n{JUZGADO_AVISO}"


def test_el_recordatorio_por_correo_trae_el_juzgado_y_los_tres_enlaces(base, con_sede):
    cuerpo = _recordatorio(base, "email")
    assert cuerpo.startswith(f"{PRIMERAS}\n{JUZGADO_AVISO}\n\nVer en el mapa: {MAPA}\n\nAgendar: https://ej.uy/v/")
    assert "\n\nMás información: https://ej.uy/v/" in cuerpo
    assert "<b>" not in cuerpo and "&amp;" not in cuerpo, "el correo es texto: sin marcas ni escapes de HTML"


def test_el_recordatorio_sin_datos_de_la_sede_lleva_el_nombre_de_la_sede(base, sin_sede):
    texto = _recordatorio(base)
    assert not isinstance(texto, marcado.Marcado)
    assert "Calle Inventada" not in texto and "Tel." not in texto
    assert texto == f"{PRIMERAS}\nJuzgado Letrado de Ejemplo de 2º Turno"


def test_el_recordatorio_sale_aunque_leer_la_sede_reviente(base, monkeypatch):
    def revienta(conn, fecha, sede=None):
        raise RuntimeError("sin tabla")
    monkeypatch.setattr(juzgados, "ficha", revienta)
    texto = _recordatorio(base)
    assert texto.startswith("Mañana tenés una audiencia") and "Calle Inventada" not in texto


def test_la_primera_linea_lleva_el_alias_y_el_numero_va_en_la_segunda(base, con_sede):
    texto = _recordatorio(base)
    primera, resto = texto.split("\n", 1)
    assert primera == "Mañana tenés una audiencia por «mi juicio»"
    assert IUE not in primera and resto.startswith(f"Expediente Nº {IUE}")


# ---------------------------------------------------------------- la reserva


def _reserva(base, canal):
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    tipo = "telegram" if canal == "telegram" else "email"
    destino = base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, %s, %s, now()) returning id",
                           (uid, tipo, "12345" if tipo == "telegram" else "ana@ejemplo.invalid")).fetchone()[0]
    sus = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    base.execute("update suscripciones set alias = 'mi juicio' where id = %s", (sus["id"],))
    _con_sede_en_el_expediente(base, sus["id"])
    envio = base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo) values (%s, %s, %s, 'reserva') returning id",
                         (sus["id"], destino, date(2099, 11, 2))).fetchone()[0]
    return sender_envio.armar(base, sender_repo.datos(base, envio), BASE_URL, canal=canal).cuerpo


def test_la_reserva_por_telegram_trae_el_juzgado_al_final_del_cuerpo(base, con_sede):
    cuerpo = _reserva(base, "telegram")
    # B752: lo último antes del juzgado es a quién preguntar, que es para lo que está el juzgado.
    assert ("Para saber cómo sigue, preguntale a tu abogado o consultá en el juzgado, con el número del expediente y tu "
            "cédula. Si no tenés abogado, la Defensoría Pública y los consultorios jurídicos gratuitos atienden sin costo.\n\n"
            f"{FICHA_TELEGRAM}") in cuerpo
    # B901: el número, sin el nombre del juzgado, que ya está en la ficha; nunca en la primera línea.
    assert f"{NUMERO}\n" in cuerpo and "Juzgado: " not in cuerpo and IUE not in cuerpo.split("\n", 1)[0]


def test_la_reserva_por_correo_trae_el_juzgado_antes_de_la_firma(base, con_sede):
    cuerpo = _reserva(base, "email")
    assert cuerpo.startswith(
        "El expediente «mi juicio» pasó a ser reservado: ya no se puede consultar en la web del Poder Judicial, así que no "
        "podemos avisarte de sus movimientos.\n\n"
        f"{NUMERO}\n\n"
        # B752: qué es la reserva, cuándo preguntar y a quién (sin audiencias registradas, sin su párrafo).
        "Que tenga reserva quiere decir que la consulta pública no lo muestra, para proteger la intimidad de las "
        "personas. Pasa seguido en los casos de familia, niñez o violencia doméstica. No quiere decir que el juicio "
        "haya terminado.\n\n"
        "No lo damos de baja: si vuelve a estar disponible, retomamos los avisos.\n\n"
        "Mientras no lo podamos ver, no podemos avisarte de una audiencia ni de una resolución.\n\n"
        "Para saber cómo sigue, preguntale a tu abogado o consultá en el juzgado, con el número del expediente y tu "
        "cédula. Si no tenés abogado, la Defensoría Pública y los consultorios jurídicos gratuitos atienden sin costo.\n"
        # B940: el enlace a /ayuda-gratuita, debajo de la Defensoría
        "Dónde atienden y cómo contactarlos: https://expe.com.uy/ayuda-gratuita\n\n"
        f"{FICHA_CORREO}\n\n{textos.FIRMA_CORREO}")


def test_la_reserva_sin_datos_de_la_sede_sale_como_siempre(base, sin_sede):
    cuerpo = _reserva(base, "email")
    assert cuerpo.startswith(
        "El expediente «mi juicio» pasó a ser reservado: ya no se puede consultar en la web del Poder Judicial, así que no "
        "podemos avisarte de sus movimientos.\n\n"
        f"{NUMERO}\nJuzgado: Juzgado Letrado de Ejemplo de 2º Turno\n\n"
        # B752: qué es la reserva, cuándo preguntar y a quién (sin audiencias registradas, sin su párrafo).
        "Que tenga reserva quiere decir que la consulta pública no lo muestra, para proteger la intimidad de las "
        "personas. Pasa seguido en los casos de familia, niñez o violencia doméstica. No quiere decir que el juicio "
        "haya terminado.\n\n"
        "No lo damos de baja: si vuelve a estar disponible, retomamos los avisos.\n\n"
        "Mientras no lo podamos ver, no podemos avisarte de una audiencia ni de una resolución.\n\n"
        "Para saber cómo sigue, preguntale a tu abogado o consultá en el juzgado, con el número del expediente y tu "
        "cédula. Si no tenés abogado, la Defensoría Pública y los consultorios jurídicos gratuitos atienden sin costo.\n"
        "Dónde atienden y cómo contactarlos: https://expe.com.uy/ayuda-gratuita\n\n"
        f"{textos.FIRMA_CORREO}")


# ---------------------------------------------------------------- el bloque


def test_el_bloque_no_lleva_correo_ni_horario():
    j = {"nombre": SEDE["nombre"], "tiene_datos": True, "direccion": "Calle Inventada 123, Villa Inventada",
         "telefonos": [], "mail": "jinventado@poderjudicial.gub.uy", "horario": "De lunes a viernes de 13 a 19 h",
         "suprimida": False, "atendido_en": None}
    bloque = juzgados.bloque_aviso(j, textos, "email")
    assert "jinventado" not in bloque and "lunes" not in bloque


def test_el_bloque_sin_direccion_ni_telefono_es_vacio():
    j = {"nombre": SEDE["nombre"], "tiene_datos": True, "direccion": None, "telefonos": [], "mail": "x@ejemplo.invalid",
         "horario": None, "suprimida": False, "atendido_en": None}
    assert juzgados.bloque_aviso(j, textos, "email") == "" and juzgados.bloque_aviso(None, textos, "telegram") == ""

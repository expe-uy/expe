"""B750 (B902, situación 2): el recordatorio dice si después de la resolución que citó hubo otra en el expediente.

La lista sin mirar (`informes/b902/01-lista.md`) pide que, si la audiencia se suspendió o cambió después de la citación,
el recordatorio lo diga primero. No leemos qué dice la resolución nueva (R2), así que dice que la hubo y que puede haber
cambiado la fecha. Contra Postgres real, con transportes falsos y datos inventados (R5). Lo esperado va letra por letra,
no armado con la constante (14.3).

La audiencia es el 03/11/2099 a las 10:00, citada por la resolución del 01/10/2099; «un día antes» sale el 02/11."""
from datetime import date, datetime

import textos
from sender import transporte
from tests.test_integracion import IUE, base  # noqa: F401
from tests.test_recordatorios_audiencia import TZ, _correr, _mundo, _sin_esperas  # noqa: F401  (fixtures)

AHORA = datetime(2099, 11, 2, 10, 5, tzinfo=TZ)
UNA = ("Atención: después de la resolución que citó a esta audiencia hubo otra, del 20/10/2099. "
       "Puede haber cambiado la fecha o suspendido la audiencia: leela antes de ir.")
DOS = ("Atención: después de la resolución que citó a esta audiencia hubo 2 más; la última es del 25/10/2099. "
       "Pueden haber cambiado la fecha o suspendido la audiencia: leelas antes de ir.")


def _mov(base, sus, fecha, decreto, n):
    exp = base.execute("select expediente_id from suscripciones where id = %s", (sus,)).fetchone()[0]
    base.execute("insert into movimientos (expediente_id, fecha, tipo, decreto, hash, historico) values (%s, %s, 'Decreto', %s, %s, false)",
                 (exp, fecha, decreto, f"h-b750-{n}"))


def _uno(base, tipo="telegram"):
    tr = transporte.TransporteFalso()
    t = _correr(base, {tipo: tr}, AHORA)
    assert t["enviados"] == 1 and len(tr.enviados) == 1
    return tr.enviados[0]


def test_sin_otra_resolucion_no_lo_dice_y_abre_la_que_cito(base):
    m = _mundo(base, pedidos=("dia",))
    _mov(base, m["sus"], date(2099, 10, 1), "12", 1)
    _, texto, botones = _uno(base)
    assert "Atención" not in texto and "hubo otra" not in texto
    assert botones[-1][0]["url"].endswith("/decreto/12")


def test_con_otra_resolucion_lo_dice_despues_de_la_primera_linea_y_abre_la_lista(base):
    m = _mundo(base, pedidos=("dia",))
    _mov(base, m["sus"], date(2099, 10, 1), "12", 1)
    _mov(base, m["sus"], date(2099, 10, 20), "15", 2)
    _, texto, botones = _uno(base)
    # B1068: el aviso de otra resolución va justo después del bloque de la audiencia.
    assert texto == f"<b>Audiencia mañana a las 10:00</b>\n\nMañana tenés una audiencia por «mi juicio»\nNúmero de expediente: {IUE}\nMartes 3 de noviembre, 10:00 hs\n\n{UNA}"
    assert botones[-1][0]["url"].endswith("/decretos"), "la lista tiene la que citó y la nueva"


def test_con_dos_dice_cuantas_y_la_fecha_de_la_ultima(base):
    m = _mundo(base, pedidos=("dia",))
    _mov(base, m["sus"], date(2099, 10, 20), "15", 2)
    _mov(base, m["sus"], date(2099, 10, 25), "17", 3)
    _, texto, _b = _uno(base)
    assert texto.endswith(f"\n\n{DOS}")


def test_las_del_mismo_dia_y_los_movimientos_sin_resolucion_no_cuentan(base):
    """Del mismo día no se sabe si es de antes o de después; un pase de oficina no es una resolución."""
    m = _mundo(base, pedidos=("dia",))
    _mov(base, m["sus"], date(2099, 10, 1), "12", 1)
    _mov(base, m["sus"], date(2099, 10, 1), "13", 2)
    _mov(base, m["sus"], date(2099, 10, 20), None, 3)
    _mov(base, m["sus"], date(2099, 10, 21), "", 4)
    _, texto, _b = _uno(base)
    assert "Atención" not in texto


def test_por_correo_tambien_y_antes_del_enlace(base):
    m = _mundo(base, tipo="email", pedidos=("dia",))
    _mov(base, m["sus"], date(2099, 10, 20), "15", 2)
    cuerpo = _uno(base, "email").get_body(preferencelist=("plain",)).get_content()
    assert cuerpo.startswith(f"Mañana tenés una audiencia por «mi juicio»\nNúmero de expediente: {IUE}\nMartes 3 de noviembre, 10:00 hs\n\n{UNA}\n\nAgendar: ")
    assert cuerpo.index("Atención") < cuerpo.index("Más información:")
    assert cuerpo.split("Más información: ", 1)[1].split()[0].endswith("/decretos")


def test_el_texto_no_lleva_el_numero_de_la_resolucion_y_la_iue_solo_en_su_renglon(base):
    """B901: el número de expediente va en el cuerpo, en su renglón; el de la resolución no va."""
    m = _mundo(base, pedidos=("dia",))
    _mov(base, m["sus"], date(2099, 10, 20), "15", 2)
    _, texto, _b = _uno(base)
    assert texto.count(IUE) == 1 and f"Número de expediente: {IUE}" in texto
    assert "15" not in texto.replace("15 minutos", "")


def test_sin_despues_el_texto_es_el_de_siempre():
    aud = {"fecha": date(2099, 11, 3), "hora": None, "decreto_fecha": date(2099, 10, 1)}
    assert textos.audiencia_recordatorio("dia", "mi juicio", aud) == textos.audiencia_recordatorio("dia", "mi juicio", {**aud, "despues": (0, None)})

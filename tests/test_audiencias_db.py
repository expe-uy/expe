"""B580: guardar, recordar, listar, borrar y exportar audiencias. Contra Postgres real."""
from datetime import date, datetime, time, timedelta

import audiencia_decreto as ad
import audiencias_db as adb
import politicas
from bot import repositorio as bot_repo
from tests.test_integracion import IUE, base  # noqa: F401


def _sus(conn):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    sus = bot_repo.alta(conn, uid, IUE, IUE, None, "si")
    conn.execute("update suscripciones set alias = 'mi juicio' where id = %s", (sus["id"],))
    exp = conn.execute("select expediente_id from suscripciones where id = %s", (sus["id"],)).fetchone()[0]
    return uid, sus["id"], exp


HOY = date(2099, 10, 15)


def test_guardar_es_idempotente_y_no_guarda_texto(base):
    _, _, exp = _sus(base)
    a = ad.Audiencia(date(2099, 11, 3), time(10, 0), False)
    x = adb.guardar(base, exp, a, "12", HOY, HOY)
    y = adb.guardar(base, exp, a, "12", HOY, HOY)
    assert x["uid"] == y["uid"]
    assert x["nueva"] is True and y["nueva"] is False, "la primera la crea, la segunda la encuentra"
    assert base.execute("select count(*) from audiencias").fetchone()[0] == 1
    cols = {r[0] for r in base.execute("select column_name from information_schema.columns where table_name='audiencias'")}
    assert not ({"texto", "parrafo", "iue", "caratula"} & cols)


def test_el_uid_es_aleatorio_y_no_lleva_la_iue(base):
    _, _, exp = _sus(base)
    x = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), time(10, 0), False), "12", HOY, HOY)
    assert IUE not in x["uid"] and len(x["uid"]) >= 20


def test_una_audiencia_pasada_no_se_guarda_y_se_borra_con_sus_recordatorios(base):
    _, sid, exp = _sus(base)
    assert adb.guardar(base, exp, ad.Audiencia(date(2099, 10, 1), None, False), "12", HOY, HOY) is None
    x = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), time(10, 0), False), "12", HOY, HOY)
    adb.recordar(base, x["id"], sid, ["semana", "dia", "hora"], datetime(2099, 10, 15, tzinfo=politicas.TZ))
    assert base.execute("select count(*) from recordatorios_audiencia").fetchone()[0] == 3
    assert adb.borrar_pasadas(base, date(2099, 11, 3)) == 0
    assert adb.borrar_pasadas(base, date(2099, 11, 4)) == 1
    assert base.execute("select count(*) from recordatorios_audiencia").fetchone()[0] == 0


def test_los_recordatorios_ya_vencidos_no_se_crean_y_son_a_la_hora_de_montevideo(base):
    _, sid, exp = _sus(base)
    x = adb.guardar(base, exp, ad.Audiencia(date(2099, 10, 16), time(10, 0), False), "12", HOY, HOY)
    ahora = datetime(2099, 10, 15, 12, 0, tzinfo=politicas.TZ)
    assert adb.recordar(base, x["id"], sid, ["semana", "dia", "hora"], ahora) == 1  # la semana y el día antes ya pasaron
    cuando = base.execute("select enviar_at from recordatorios_audiencia where antes = 'hora'").fetchone()[0]
    assert cuando == datetime(2099, 10, 16, 9, 0, tzinfo=politicas.TZ)


def test_lo_que_lista_el_usuario_trae_el_numero_y_no_la_caratula(base):
    """B901: el número va en `/audiencias` y en la página de la cuenta; la carátula no está en la base."""
    uid, _, exp = _sus(base)
    adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), None, True), "12", HOY, HOY)
    f = adb.del_usuario(base, uid, HOY)
    assert f[0]["alias"] == "mi juicio" and f[0]["hora"] is None and f[0]["anio_inferido"]
    assert set(f[0]) == {"alias", "iue", "fecha", "hora", "anio_inferido", "decreto_fecha"} and f[0]["iue"] == IUE


def test_el_ics_no_lleva_iue_ni_nombres_y_usa_el_uid():
    a = {"uid": "AbC123", "fecha": date(2099, 11, 3), "hora": time(10, 30), "decreto_fecha": HOY}
    t = adb.ics(a, "mi juicio")
    assert "UID:AbC123@expe" in t and "SUMMARY:Audiencia · mi juicio" in t
    assert "DTSTART:20991103T133000Z" in t and IUE not in t
    sin_hora = adb.ics({**a, "hora": None}, "mi juicio")
    assert "DTSTART;VALUE=DATE:20991103" in sin_hora


def test_la_corrida_de_mantenimiento_borra_las_audiencias_pasadas(base):
    import mantenimiento
    _, _, exp = _sus(base)
    adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), time(10, 0), False), "12", HOY, HOY)
    mantenimiento.barrer(base, datetime(2099, 11, 3, 23, 0, tzinfo=politicas.TZ))
    assert base.execute("select count(*) from audiencias").fetchone()[0] == 1
    mantenimiento.barrer(base, datetime(2099, 11, 4, 0, 1, tzinfo=politicas.TZ))
    assert base.execute("select count(*) from audiencias").fetchone()[0] == 0


# --- B316 puntos 8 y 9: PRÓRROGA Y REEMPLAZO ---------------------------------------------------------------

D1, D2 = date(2099, 10, 1), date(2099, 10, 10)     # el decreto que convoca y el que prorroga


def _convocada(base, hora=time(10, 0)):
    uid_u, sid, exp = _sus(base)
    x = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), hora, False), "12", D1, HOY)
    return sid, exp, x


def test_una_prorroga_reemplaza_la_audiencia_con_el_mismo_uid_y_dice_de_cuando_a_cuando(base):
    sid, exp, x = _convocada(base)
    y = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 20), time(15, 30), False, reemplaza=True), "40", D2, HOY)
    assert y["id"] == x["id"] and y["uid"] == x["uid"], "el calendario de la persona la actualiza en vez de duplicarla"
    assert y["fecha"] == date(2099, 11, 20) and y["hora"] == time(15, 30) and y["decreto_fecha"] == D2
    assert y["fecha_anterior"] == date(2099, 11, 3) and y["hora_anterior"] == time(10, 0)
    assert base.execute("select count(*) from audiencias").fetchone()[0] == 1


def test_la_prorroga_cancela_los_recordatorios_pendientes_pero_no_los_ya_enviados(base):
    sid, exp, x = _convocada(base)
    adb.recordar(base, x["id"], sid, ["semana", "dia", "hora"], datetime(2099, 10, 15, tzinfo=politicas.TZ))
    base.execute("update recordatorios_audiencia set enviado_at = now() where antes = 'semana'")
    adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 20), None, False, reemplaza=True), "40", D2, HOY)
    quedan = [r[0] for r in base.execute("select antes from recordatorios_audiencia")]
    assert quedan == ["semana"], "solo queda el que ya salió; los pendientes de la fecha vieja se cancelan"


def test_el_decreto_que_prorroga_leido_dos_veces_no_vuelve_a_reemplazar(base):
    sid, exp, x = _convocada(base)
    nueva = ad.Audiencia(date(2099, 11, 20), time(15, 30), False, reemplaza=True)
    a = adb.guardar(base, exp, nueva, "40", D2, HOY)
    b = adb.guardar(base, exp, nueva, "40", D2, HOY)
    assert {**a, "nueva": None} == {**b, "nueva": None} and b["nueva"] is False and base.execute("select count(*) from audiencias").fetchone()[0] == 1


def test_abrir_otra_vez_el_decreto_viejo_no_resucita_la_fecha_prorrogada(base):
    sid, exp, x = _convocada(base)
    adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 20), time(15, 30), False, reemplaza=True), "40", D2, HOY)
    otra_vez = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), time(10, 0), False), "12", D1, HOY)
    assert otra_vez is None
    assert [r[0] for r in base.execute("select fecha from audiencias")] == [date(2099, 11, 20)]


def test_con_dos_audiencias_vigentes_una_prorroga_no_cancela_ninguna(base):
    sid, exp, x = _convocada(base)
    adb.guardar(base, exp, ad.Audiencia(date(2099, 12, 1), time(9, 0), False), "13", D1, HOY)
    z = adb.guardar(base, exp, ad.Audiencia(date(2099, 12, 20), time(9, 0), False, reemplaza=True), "40", D2, HOY)
    assert z["fecha_anterior"] is None, "no se sabe cuál se prorrogó: nunca se cancela lo que un decreto no dice"
    assert base.execute("select count(*) from audiencias").fetchone()[0] == 3


def test_una_convocatoria_comun_de_otro_decreto_se_suma_y_no_reemplaza(base):
    sid, exp, x = _convocada(base)
    z = adb.guardar(base, exp, ad.Audiencia(date(2099, 12, 20), time(9, 0), False), "40", D2, HOY)
    assert z["fecha_anterior"] is None and z["id"] != x["id"]
    assert base.execute("select count(*) from audiencias").fetchone()[0] == 2


def test_la_prorroga_sin_nada_que_reemplazar_se_guarda_como_una_audiencia_nueva(base):
    uid_u, sid, exp = _sus(base)
    z = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 20), time(15, 30), False, reemplaza=True), "40", D2, HOY)
    assert z["fecha"] == date(2099, 11, 20) and z["fecha_anterior"] is None


def test_la_frase_de_la_prorroga_dice_de_cuando_a_cuando_y_segun_que_resolucion(base):
    import textos
    sid, exp, x = _convocada(base)
    y = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 20), time(15, 30), False, reemplaza=True), "40", D2, HOY)
    frase = textos.audiencia_frase(y)
    assert "La audiencia del 3 de noviembre se pasó al viernes 20 de noviembre de 2099 a las 15:30" in frase
    assert "según la resolución del 10/10/2099" in frase and textos.AUDIENCIA_MAS_INFO in frase
    sin_hora = textos.audiencia_frase({**y, "hora": None})
    assert "No pudimos leer la hora" in sin_hora and "se pasó al viernes 20 de noviembre de 2099" in sin_hora

"""B767 (el responsable, bandeja 25/11/2026 13:17): no se deja de seguir al primer aviso de inactividad.

«si dejamos de seguir, luego de un 2do intento de inactividad que le mandemos». Si la persona no contesta el primero,
`DIAS_HASTA_BAJA` después sale un segundo que dice que es el segundo; la baja llega `DIAS_HASTA_BAJA` después del
segundo, y los dos avisos dicen esa fecha en el primer párrafo. El criterio son las tres situaciones (contesta el
primero, contesta el segundo, no contesta ninguno) y el control fuerte: nunca se deja de seguir sin dos avisos mandados.

Contra Postgres real, con el job y el sender de verdad: la vuelta (`inactividad.repositorio.CICLO`) es SQL y la cuentan
los dos, que es justo lo que un doble no puede sostener. Datos inventados (R5). Las fechas van letra por letra (14.3).
"""
from datetime import date, datetime, time, timedelta

import politicas
from inactividad import job
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from tests.test_integracion import _alta, base  # noqa: F401  (la fixture)

D0 = date(2026, 12, 1)          # el primer aviso
QUIETO_DESDE = date(2026, 3, 2)  # nueve meses antes


def _quieto(conn):
    sus = _alta(conn)
    conn.execute("update expedientes set ultimo_mov_at = %s", (QUIETO_DESDE,))
    return sus["id"]


def _dia(conn, dia):
    """Una corrida del job ese día y lo que el sender manda después. Devuelve los cuerpos mandados."""
    job.correr(conn, hoy=dia)
    transp = transporte.TransporteFalso()
    for envio in sender_repo.reclamar(conn):
        assert sender_envio.procesar(conn, {"email": transp}, envio, "https://ej.uy", "avisos@ej.uy") == "enviado"
    return [m.get_content() for m in transp.enviados]


def _contestar(conn, dia):
    """La persona toca «Seguir recibiendo avisos» en el último aviso que le llegó."""
    conn.execute("update tokens set usado_at = %s where token = (select token from tokens where tipo = 'seguir'"
                 " order by creado_at desc limit 1)",
                 (datetime.combine(dia, time(10), tzinfo=politicas.TZ),))


def _activa(conn, sus_id):
    return conn.execute("select activa from suscripciones where id = %s", (sus_id,)).fetchone()[0]


def _avisos(conn):
    return conn.execute("select count(*) from envios where motivo = 'inactividad'").fetchone()[0]


def test_los_plazos_son_los_que_dicen_los_avisos():
    """30 días entre los dos avisos y 30 más hasta la baja: si cambian, cambian las fechas de este archivo."""
    assert politicas.DIAS_HASTA_BAJA == 30
    assert politicas.AVISOS_ANTES_DE_LA_BAJA == 2


def test_no_contesta_ninguno_recibe_dos_avisos_con_la_misma_fecha_y_despues_la_baja(base):
    conn = base
    sus = _quieto(conn)

    primero = _dia(conn, D0)
    assert len(primero) == 1
    assert primero[0].startswith("Hace 9 meses que no hay movimientos en el expediente «")
    assert primero[0].split("\n\n", 1)[0].endswith("Si no hacés nada, el 30/01/2027 dejamos de seguirlo.")

    for dia in (D0 + timedelta(days=1), D0 + timedelta(days=29)):
        assert _dia(conn, dia) == [], f"el {dia} no debía salir nada"
    assert _activa(conn, sus)

    segundo = _dia(conn, D0 + timedelta(days=30))
    assert len(segundo) == 1
    assert segundo[0].startswith("Es el segundo aviso que te mandamos. Hace 9 meses que no hay movimientos")
    assert segundo[0].split("\n\n", 1)[0].endswith("Si no hacés nada, el 30/01/2027 dejamos de seguirlo.")
    assert _activa(conn, sus)

    assert _dia(conn, D0 + timedelta(days=59)) == []
    assert _activa(conn, sus), "la baja llegó antes de la fecha que dijeron los dos avisos"

    assert _dia(conn, D0 + timedelta(days=60)) == []
    assert not _activa(conn, sus), "sin contestar ninguno de los dos, el 30/01/2027 se deja de seguir"
    assert _avisos(conn) == 2, "no hay tercer aviso"


def test_contesta_el_primero_no_hay_segundo_ni_baja(base):
    conn = base
    sus = _quieto(conn)
    assert len(_dia(conn, D0)) == 1
    _contestar(conn, D0 + timedelta(days=5))
    for n in (30, 60, 90, 120):
        assert _dia(conn, D0 + timedelta(days=n)) == []
        assert _activa(conn, sus)
    assert _avisos(conn) == 1


def test_contesta_el_segundo_sigue_y_no_hay_tercero(base):
    conn = base
    sus = _quieto(conn)
    assert len(_dia(conn, D0)) == 1
    assert len(_dia(conn, D0 + timedelta(days=30))) == 1
    _contestar(conn, D0 + timedelta(days=35))
    for n in (60, 61, 90, 120):
        assert _dia(conn, D0 + timedelta(days=n)) == []
        assert _activa(conn, sus), "contestó el segundo y se lo dejó de seguir igual"
    assert _avisos(conn) == 2


def test_un_segundo_aviso_que_no_se_mando_no_cuenta_para_la_baja(base):
    """El control fuerte: el segundo quedó en la cola (o falló) y nunca llegó. No hay baja, por más días que pasen."""
    conn = base
    sus = _quieto(conn)
    assert len(_dia(conn, D0)) == 1
    job.correr(conn, hoy=D0 + timedelta(days=30))
    conn.execute("update envios set estado = 'fallido' where estado = 'pendiente'")
    for n in (60, 90, 365):
        job.correr(conn, hoy=D0 + timedelta(days=n))
        conn.execute("update envios set estado = 'fallido' where estado = 'pendiente'")
        assert _activa(conn, sus), f"a los {n} días se dejó de seguir con un solo aviso mandado"


def test_un_primer_aviso_que_no_se_mando_no_hace_que_el_siguiente_sea_el_segundo(base):
    conn = base
    sus = _quieto(conn)
    job.correr(conn, hoy=D0)
    conn.execute("update envios set estado = 'fallido'")
    otra_vez = _dia(conn, D0 + timedelta(days=30))
    assert len(otra_vez) == 1
    assert otra_vez[0].startswith("Hace 9 meses"), "el primero no llegó: este no es el segundo"
    assert _dia(conn, D0 + timedelta(days=60)) and _activa(conn, sus)


def test_un_segundo_aviso_que_sale_tarde_corre_la_baja_para_despues(base):
    """El job no corrió del día 30 al 39: el segundo sale el 40 y dice el 70, y la baja es el 70, no el 60."""
    conn = base
    sus = _quieto(conn)
    assert len(_dia(conn, D0)) == 1
    segundo = _dia(conn, D0 + timedelta(days=40))
    assert segundo[0].split("\n\n", 1)[0].endswith("Si no hacés nada, el 09/02/2027 dejamos de seguirlo.")
    assert _dia(conn, D0 + timedelta(days=69)) == [] and _activa(conn, sus)
    _dia(conn, D0 + timedelta(days=70))
    assert not _activa(conn, sus)

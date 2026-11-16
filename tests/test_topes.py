"""
Topes por hora contra la automatización (sección 8).

Los números son para enterarse, no para proteger. Lo que estos tests sostienen
es la forma: que cuenten por hora, que el tope de una cuenta no gaste el de
todas, que se cuente lo que queda afuera, y que nada de lo que se guarda diga
qué se buscó.
"""

import inspect
import pathlib
from datetime import datetime, timedelta

import dobles
import politicas
import topes

HORA = datetime(2026, 9, 14, 10, 15, tzinfo=politicas.TZ)


def test_cuenta_por_hora_y_corta_pasado_el_maximo():
    conn = dobles.ConexionFalsa()
    assert all(topes.consumir(conn, "x", 3, HORA) for _ in range(3))
    assert not topes.consumir(conn, "x", 3, HORA + timedelta(minutes=30))
    # la hora siguiente arranca de cero
    assert topes.consumir(conn, "x", 3, HORA + timedelta(hours=1))


def test_el_tope_de_una_cuenta_no_gasta_el_de_todas(monkeypatch):
    """Una cuenta insistiendo no puede dejar sin consultas a las demás."""
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_IUE_USUARIO_HORA", 1)
    conn = dobles.ConexionFalsa()
    assert topes.permitir_consulta(conn, 7, HORA) is None
    assert topes.permitir_consulta(conn, 7, HORA) == topes.BLOQUEO_USUARIO
    globales = [p for sql, p in conn.ejecutado
                if "topes_por_hora" in sql and p[0] == topes.GLOBAL]
    assert len(globales) == 1
    assert "tope_consultas_usuario" in dobles.contadas(conn)


def test_el_tope_global_alcanza_a_todas_las_cuentas(monkeypatch):
    """Es lo único que hace visible un programa repartido en muchas cuentas."""
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_PJ_HORA", 2)
    conn = dobles.ConexionFalsa()
    assert topes.permitir_consulta(conn, 1, HORA) is None
    assert topes.permitir_consulta(conn, 2, HORA) is None
    assert topes.permitir_consulta(conn, 3, HORA) == topes.BLOQUEO_GLOBAL
    assert topes.permitir_consulta(conn, None, HORA) == topes.BLOQUEO_GLOBAL
    assert "tope_consultas_global" in dobles.contadas(conn)


def test_cada_consulta_permitida_se_cuenta():
    conn = dobles.ConexionFalsa()
    topes.permitir_consulta(conn, None, HORA)
    assert dobles.contadas(conn) == ["consultas_de_personas"]


def test_lo_que_se_guarda_no_dice_que_se_busco():
    """CUENTA CUÁNTAS VECES, NUNCA QUÉ NÚMERO (sección 14.6).

    Un registro de qué expedientes pidió cada cuenta sería la lista que estos
    topes existen para no dejar armar a otros. Por eso ni siquiera reciben la
    IUE.
    """
    conn = dobles.ConexionFalsa()
    topes.permitir_consulta(conn, 7, HORA)
    claves = [p[0] for sql, p in conn.ejecutado if "topes_por_hora" in sql]
    assert claves == [topes._POR_USUARIO + "7", topes.GLOBAL]
    for f in (topes.consumir, topes.permitir_consulta):
        assert "iue" not in inspect.signature(f).parameters


def test_la_migracion_lee_el_ddl_del_esquema_y_es_idempotente():
    """Una sola definición de la tabla (sección 14.4), y que se pueda correr
    dos veces sin romper, que es lo que permite no tener registro de
    migraciones."""
    from db.migraciones import _cargar_migracion
    ddl = _cargar_migracion("002_topes_por_hora").ddl()
    assert "create table if not exists topes_por_hora" in ddl
    esquema = (pathlib.Path(topes.__file__).parent / "db/schema.sql").read_text()
    assert ddl in esquema


def test_un_mail_de_mas_no_sale_y_se_cuenta():
    conn = dobles.ConexionFalsa()
    assert topes.permitir_mail(conn, topes.MAILS_VERIFICACION, 1, "tope_x", HORA)
    assert not topes.permitir_mail(conn, topes.MAILS_VERIFICACION, 1, "tope_x", HORA)
    assert dobles.contadas(conn) == ["tope_x"]

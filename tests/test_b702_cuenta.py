"""B702 (bandeja 17/11/2026 11:25): la página de la cuenta tiene lo que Telegram tiene con /menos, /mas, /alias y
/audiencias, y el correo de aviso lleva «Menos avisos» a esa página.

Contra Postgres real, porque lo que decide es que la acción toque solo un expediente de ESA cuenta. Datos inventados (R5)."""
from datetime import date, time, timedelta

import textos
from bot import repositorio as bot_repo
from tests.test_cuenta import _cuenta, _vence, cliente  # noqa: F401  (la fixture)
from tests.test_integracion import IUE, base  # noqa: F401
from worker import reglas

OTRA = "999-99998/2099"


def _nivel(conn, sid):
    return conn.execute("select nivel from suscripciones where id = %s", (sid,)).fetchone()[0]


def test_menos_y_mas_avisos_cambian_el_nivel_con_el_recibo_del_bot(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{token}").get_data(as_text=True)
    assert textos.CUENTA_BOTON_MENOS in html
    r = http.post(f"/m/{token}/nivel", data={"expediente": sid, "nivel": reglas.MENOS})
    assert r.status_code == 200 and _nivel(conn, sid) == reglas.MENOS
    html = r.get_data(as_text=True)
    recibo = textos.CUENTA_NIVEL_MENOS.format(alias="mamá", avisa=reglas.lo_que_avisa(reglas.MENOS))
    assert recibo.replace("«", "&laquo;") in html or recibo in html.replace("&#34;", '"')
    assert "/mas" not in html, "el recibo de la web no nombra un comando del bot"
    assert textos.CUENTA_BOTON_MAS in html
    http.post(f"/m/{token}/nivel", data={"expediente": sid, "nivel": reglas.MAS})
    assert _nivel(conn, sid) == reglas.MAS


def test_una_cuenta_no_cambia_el_nivel_ni_el_nombre_de_un_expediente_ajeno(cliente):
    http, conn = cliente
    a, _ = _cuenta(conn, IUE, "el de A", "a@ejemplo.uy")
    _, sid_b = _cuenta(conn, OTRA, "el de B", "b@ejemplo.uy")
    token_a = bot_repo.token_de_cuenta(conn, a, _vence())
    http.post(f"/m/{token_a}/nivel", data={"expediente": sid_b, "nivel": reglas.MENOS})
    http.post(f"/m/{token_a}/alias", data={"expediente": sid_b, "alias": "robado"})
    assert _nivel(conn, sid_b) == reglas.MAS
    assert conn.execute("select alias from suscripciones where id = %s", (sid_b,)).fetchone()[0] == "el de B"


def test_un_nivel_inventado_no_toca_nada(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    assert http.post(f"/m/{token}/nivel", data={"expediente": sid, "nivel": "NADA"}).status_code == 200
    assert _nivel(conn, sid) == reglas.MAS


def test_el_nombre_se_cambia_con_las_reglas_del_bot(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    sid2 = bot_repo.alta(conn, uid, OTRA, OTRA, None, "si")["id"]
    conn.execute("update suscripciones set alias = 'la casa' where id = %s", (sid2,))
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    r = http.post(f"/m/{token}/alias", data={"expediente": sid, "alias": "El juicio"})
    assert r.status_code == 200
    assert conn.execute("select alias from suscripciones where id = %s", (sid,)).fetchone()[0] == "El juicio"
    for malo, error in (("2", textos.BOT_ALIAS_PARECE_NUMERO), ("1-12345/2025", textos.BOT_ALIAS_PARECE_IUE),
                        ("La Casa", textos.EDICTOS_ALIAS_REPETIDO)):
        r = http.post(f"/m/{token}/alias", data={"expediente": sid, "alias": malo})
        assert r.status_code == 409, malo
        assert 'role="alert"' in r.get_data(as_text=True)
        assert conn.execute("select alias from suscripciones where id = %s", (sid,)).fetchone()[0] == "El juicio"
    assert http.post(f"/m/{token}/alias", data={"expediente": sid, "alias": "El juicio"}).status_code == 200, \
        "dejarle el mismo nombre no es repetir otro"


def test_la_pagina_muestra_las_audiencias_de_todos_los_expedientes(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    # sin audiencias no hay sección que lo diga.
    sin = http.get(f"/m/{token}").get_data(as_text=True)
    assert textos.AUDIENCIAS_VACIO not in sin and textos.CUENTA_AUDIENCIAS_TITULO not in sin
    exp = conn.execute("select expediente_id from suscripciones where id = %s", (sid,)).fetchone()[0]
    dia = date.today() + timedelta(days=20)
    conn.execute("insert into audiencias (expediente_id, fecha, hora, decreto_fecha, uid) values (%s, %s, %s, %s, %s)",
                 (exp, dia, time(10, 30), date.today(), "b702-prueba"))
    html = http.get(f"/m/{token}").get_data(as_text=True)
    assert textos.CUENTA_AUDIENCIAS_TITULO in html and "a las 10:30" in html and "mamá" in html
    assert f"mamá ({IUE}): " in html, "B901: cada audiencia con su número"

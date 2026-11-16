"""B27 (23/10/2026): la página de la CUENTA, el índice de quien entra por correo.

Contra Postgres real: lo que decide es el aislamiento entre cuentas y la caducidad, y un doble afirma lo que se le
programó. La página no muestra IUE ni carátula (R1): solo el alias y el enlace propio de cada expediente."""

import re
from datetime import datetime, timedelta

import pytest

import politicas
from bot import repositorio as bot_repo
from sender import transporte
from tests.test_integracion import DSN, IUE, base  # noqa: F401  (la fixture)
from web import app as mod_app


@pytest.fixture
def cliente(base):
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=transporte.TransporteFalso(),
                            remitente="avisos@ej.uy", base_url="https://ej.uy")
    app.config["TESTING"] = True
    return app.test_client(), base


def _cuenta(conn, iue, alias, correo):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'email', %s, now())",
                 (uid, correo))
    sus = bot_repo.alta(conn, uid, iue, iue, None, "si")
    conn.execute("update suscripciones set alias = %s where id = %s", (alias, sus["id"]))
    return uid, sus["id"]


def _vence(dias=30):
    return datetime.now(politicas.TZ) + timedelta(days=dias)


def test_el_token_de_cuenta_se_reusa_mientras_vive_y_vence_siempre(base):
    uid, _ = _cuenta(base, IUE, "mamá", "a@ejemplo.uy")
    t1 = bot_repo.token_de_cuenta(base, uid, _vence())
    assert t1 == bot_repo.token_de_cuenta(base, uid, _vence()), "uno vigente por cuenta"
    assert len(t1) >= 43, "256 bits"
    base.execute("update tokens_cuenta set vence_at = now() - interval '1 day'")
    t2 = bot_repo.token_de_cuenta(base, uid, _vence())
    assert t2 != t1, "uno vencido no se reusa"
    assert base.execute("select count(*) from tokens_cuenta where vence_at is null").fetchone()[0] == 0


def test_la_pagina_lista_los_alias_con_el_enlace_propio_de_cada_expediente(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    r = http.get(f"/m/{token}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Tus expedientes" in html and "mamá" in html
    enlace = re.search(r'<a href="(/v/[A-Za-z0-9_\-]+)">mamá</a>', html)
    assert enlace, html[:600]
    assert http.get(enlace.group(1)).status_code == 200, "el enlace de cada expediente abre"
    # R1: ni la IUE ni la carátula
    assert IUE not in html and "PEREZ" not in html
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert "no-store" in r.headers["Cache-Control"]


def test_una_cuenta_solo_ve_lo_suyo(cliente):
    http, conn = cliente
    a, _ = _cuenta(conn, IUE, "el de A", "a@ejemplo.uy")
    b, sid_b = _cuenta(conn, "999-99998/2099", "el de B", "b@ejemplo.uy")
    token_a = bot_repo.token_de_cuenta(conn, a, _vence())
    token_b = bot_repo.token_de_cuenta(conn, b, _vence())
    vista_b = bot_repo.token_de_vista(conn, sid_b, _vence())
    html_a = http.get(f"/m/{token_a}").get_data(as_text=True)
    assert "el de A" in html_a and "el de B" not in html_a
    assert vista_b not in html_a and token_b not in html_a
    html_b = http.get(f"/m/{token_b}").get_data(as_text=True)
    assert "el de B" in html_b and "el de A" not in html_b


def test_solo_las_suscripciones_activas(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "viva", "a@ejemplo.uy")
    otra = bot_repo.alta(conn, uid, "999-99997/2099", "999-99997/2099", None, "si")
    conn.execute("update suscripciones set alias = 'dada de baja', activa = false where id = %s", (otra["id"],))
    html = http.get(f"/m/{bot_repo.token_de_cuenta(conn, uid, _vence())}").get_data(as_text=True)
    assert "viva" in html and "dada de baja" not in html


def test_vencido_desconocido_y_tokens_de_otro_tipo(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    vista = bot_repo.token_de_vista(conn, sid, _vence())
    assert http.get("/m/token-que-no-existe").status_code == 404
    assert http.get(f"/m/{vista}").status_code == 404, "un token de vista no abre la cuenta"
    assert http.get(f"/v/{token}").status_code == 404, "un token de cuenta no abre un expediente"
    conn.execute("update tokens_cuenta set vence_at = now() - interval '1 minute' where token = %s", (token,))
    r = http.get(f"/m/{token}")
    assert r.status_code == 410 and "mamá" not in r.get_data(as_text=True)


def test_una_cuenta_sin_expedientes_dice_que_no_hay(cliente):
    http, conn = cliente
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    html = http.get(f"/m/{bot_repo.token_de_cuenta(conn, uid, _vence())}").get_data(as_text=True)
    assert "Todavía no seguís ningún expediente" in html


def test_borrar_todo_se_lleva_el_token_de_cuenta(cliente):
    http, conn = cliente
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    bot_repo.borrar_todo(conn, uid)
    assert conn.execute("select count(*) from tokens_cuenta").fetchone()[0] == 0
    assert http.get(f"/m/{token}").status_code == 404


def test_robots_no_invita_a_la_cuenta_y_nginx_la_enmascara(cliente):
    http, _ = cliente
    assert "Disallow: /m/" in http.get("/robots.txt").get_data(as_text=True)
    conf = (mod_app.__file__.rsplit("/web/", 1)[0] + "/despliegue/nginx/expe-log.conf")
    assert "(v|b|s|e|m)" in open(conf, encoding="utf-8").read()


# --- el enlace «Ver todos tus expedientes» en el pie de cada correo de aviso (23/10/2026, 21:58) ---------------------

def test_el_token_de_un_correo_dura_por_lo_menos_siete_dias(base):
    """Con el vigente a 8 días se reusa; con 7 o menos se emite uno nuevo: el enlace de un correo recién llegado dura
    una semana por lo menos."""
    uid, _ = _cuenta(base, IUE, "mamá", "a@ejemplo.uy")
    viejo = bot_repo.token_de_cuenta(base, uid, _vence(30))
    base.execute("update tokens_cuenta set vence_at = now() + interval '8 days' where token = %s", (viejo,))
    assert bot_repo.token_de_cuenta(base, uid, _vence(30), minimo_dias=7) == viejo
    base.execute("update tokens_cuenta set vence_at = now() + interval '6 days' where token = %s", (viejo,))
    nuevo = bot_repo.token_de_cuenta(base, uid, _vence(30), minimo_dias=7)
    assert nuevo != viejo, "a 6 días no se reusa"
    assert base.execute("select vence_at > now() + interval '29 days' from tokens_cuenta where token = %s",
                        (nuevo,)).fetchone()[0], "el nuevo vence a los 30 días"


def _correo_de_aviso(cliente_conn, monkeypatch):
    """Alta + un movimiento nuevo + una pasada del sender: devuelve el mensaje del transporte falso y el usuario."""
    from sender import envio as sender_envio
    from worker import chequeo, repositorio as worker_repo
    from tests.test_integracion import HOY
    http, conn = cliente_conn
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    historial = [{"fecha": "01/02/2026", "tipo": "Mesa De Giro", "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"}]
    nuevo = {"fecha": f"{HOY:%d/%m/%Y}", "tipo": "Decreto", "decreto": "88/2026", "sede": "Jdo.Ldo. Ejemplo 2ºT"}

    def respuesta(movs):
        return {"estado": chequeo.ESTADO_OK, "iue_consultada": IUE, "caratula": "", "movimientos": movs}
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, i, timeout=None: respuesta(historial))
    exp = next(e for e in worker_repo.expedientes_a_chequear(conn) if e["iue"] == IUE)
    chequeo.procesar(conn, None, exp, HOY)                      # la primera corrida no avisa
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, i, timeout=None: respuesta(historial + [nuevo]))
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    exp = next(e for e in worker_repo.expedientes_a_chequear(conn) if e["iue"] == IUE)
    assert chequeo.procesar(conn, None, exp, HOY)["encolados"] == 1
    falso = transporte.TransporteFalso()
    sender_envio.correr(conn, {"email": falso}, "https://ej.uy", "avisos@ej.uy", 50)
    assert len(falso.enviados) == 1
    return falso.enviados[0], uid


def test_ningun_correo_de_aviso_lleva_el_enlace_a_la_cuenta(cliente, monkeypatch):
    """B651 (chat de decisiones, 11/11/2026 21:10): «Ver todos tus expedientes» SALE de todos los avisos (B27 lo ponía en el pie)."""
    http, conn = cliente
    correo, uid = _correo_de_aviso((http, conn), monkeypatch)
    cuerpo = correo.get_content()
    assert "Ver todos tus expedientes" not in cuerpo and "/m/" not in cuerpo
    assert IUE not in cuerpo, "el correo sigue sin llevar la IUE"
    assert conn.execute("select count(*) from tokens_cuenta where usuario_id = %s", (uid,)).fetchone()[0] == 0, "y el aviso ya no emite un token de cuenta"


def test_en_telegram_el_aviso_no_lleva_la_linea_de_la_cuenta():
    import textos
    _, cuerpo = textos.armar(textos.MOVIMIENTO, None, canal="telegram", alias="x", lista="", limite="",
                             ubicacion="", cta="", link="", enlace_cuenta="https://ej.uy/m/abc")
    assert "Ver todos tus expedientes" not in str(cuerpo)


def test_la_pagina_de_la_cuenta_no_enlaza_a_una_vista_que_esta_por_vencer(cliente):
    """Verificador, 24/10/2026: el índice reusaba una vista a punto de vencer y el vencimiento se descubría al tocarla."""
    http, base = cliente
    uid, sid = _cuenta(base, IUE, "mamá", "a@ejemplo.uy")
    viejo = bot_repo.token_de_vista(base, sid, _vence(30))
    base.execute("update tokens set vence_at = now() + interval '30 seconds' where token = %s", (viejo,))
    tok = bot_repo.token_de_cuenta(base, uid, _vence(30))
    html = http.get(f"/m/{tok}").get_data(as_text=True)
    assert viejo not in html, "no se enlaza a una vista que vence en segundos"
    assert "/v/" in html


def test_B517_la_cuenta_muestra_la_sede_y_el_ultimo_movimiento_de_cada_expediente_sin_iue(cliente):
    """B517, hallazgo 15: «Expediente 1 · Juzgado … · Último movimiento: …» para distinguir un expediente de otro (la persona que sigue el propio y el de su madre).
    Sin IUE ni carátula (R1)."""
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    conn.execute("update expedientes set sede = 'Jdo.Ldo. Ejemplo 2ºT', ultimo_mov_at = '2026-09-03' where iue = %s", (IUE,))
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = " ".join(http.get(f"/m/{token}").get_data(as_text=True).split())
    assert re.search(r'<a href="/v/[^"]+">mamá</a> · Juzgado Letrado de Ejemplo de 2º Turno · Último movimiento: 03/09/2026</li>', html), html[-900:]
    assert IUE not in html and "PEREZ" not in html


def test_B517_un_expediente_sin_sede_ni_fecha_sale_solo_con_su_alias(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "el de la casa", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = " ".join(http.get(f"/m/{token}").get_data(as_text=True).split())
    assert re.search(r'<a href="/v/[^"]+">el de la casa</a></li>', html), html[-600:]

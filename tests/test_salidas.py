"""Pantallas sin salida: la cuenta vacía ofrece seguir un expediente (con la puerta abierta); «Revisá tu correo» habla de spam y de
otra dirección; el enlace vencido ofrece uno nuevo, solo a la dirección verificada y con sus topes. Textos escritos acá (R5).
"""
import re

import pytest

import politicas
import textos
from bot import repositorio as bot_repo
from sender import transporte
from tests.test_alta import IUE, montar  # noqa: F401 (fixture)
from tests.test_alta_edictos_resultado_primero import _buscar, puerta  # noqa: F401 (fixture)
from tests.test_cuenta import _cuenta, _vence, cliente  # noqa: F401 (fixture)
from tests.test_integracion import DSN, base  # noqa: F401 (fixture)
from web import app as mod_app



def _plano(t):
    return " ".join(t.split())


@pytest.fixture
def llave(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)


def _es_la_pantalla_de_enviado(html):
    assert _plano(textos.ALTA_PEDIDA_TITULO) in html and all(_plano(p) in html for p in textos.ALTA_PEDIDA.split("\n\n"))
    assert 'action="/alta/reenviar"' not in html and "Volver a enviar" not in html
    assert "Volver al inicio" in html and "horas" not in html.lower()


def test_revisa_tu_correo_del_expediente_dice_que_hacer_si_no_llega(montar, llave):
    cliente_web, *_ = montar()
    r = cliente_web.post("/alta", data={"iue": IUE, "email": "a@ej.uy", "desde": "0"})
    assert r.status_code == 200
    _es_la_pantalla_de_enviado(_plano(r.get_data(as_text=True)))


def test_revisa_tu_correo_de_edictos_es_la_misma_pantalla(montar, puerta):  # noqa: F811
    cliente_web, *_ = montar()
    r = cliente_web.post("/edictos/alta", data={**_buscar(), "email": "a@ej.uy"})
    assert r.status_code == 200
    _es_la_pantalla_de_enviado(_plano(r.get_data(as_text=True)))


def _cuenta_vacia(conn):
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    return bot_repo.token_de_cuenta(conn, uid, _vence())


def test_la_cuenta_vacia_ofrece_seguir_un_expediente(cliente, monkeypatch):  # noqa: F811
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    http, conn = cliente
    cuenta = _cuenta_vacia(conn)
    html = _plano(http.get(f"/m/{cuenta}").get_data(as_text=True))
    assert "Todavía no seguís ningún expediente con esta cuenta." in html
    assert "Para seguir uno necesitás su número, por ejemplo 1-12345/2025." in html
    assert f'<a class="boton boton-accion" href="/m/{cuenta}/agregar">Seguir un expediente</a>' in html


def test_con_la_puerta_cerrada_la_cuenta_vacia_no_ofrece_una_ruta_que_redirige(cliente, monkeypatch):  # noqa: F811
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", False)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    http, conn = cliente
    html = _plano(http.get(f"/m/{_cuenta_vacia(conn)}").get_data(as_text=True))
    assert "Todavía no seguís ningún expediente con esta cuenta." in html
    assert 'href="/alta"' not in html


# --- El enlace de cuenta vencido ---------------------------------------------

BOTON = "Enviame un enlace nuevo"
TELEGRAM = "Si usás Telegram, escribile /expedientes al bot."


@pytest.fixture
def web(base):  # noqa: F811
    transp = transporte.TransporteFalso()
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=transp, remitente="avisos@ej.uy",
                            base_url="https://ej.uy")
    app.config["TESTING"] = True
    return app.test_client(), base, transp


def _vencida(conn, uid):
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    conn.execute("update tokens_cuenta set vence_at = now() - interval '1 day' where token = %s", (token,))
    return token


def _renovaciones(conn):
    return conn.execute("select count(*) from envios where motivo = 'renovacion'").fetchone()[0]


def test_la_cuenta_vencida_ofrece_un_enlace_nuevo_sin_mostrar_nada_de_la_cuenta(web):
    http, conn, _ = web
    uid, _ = _cuenta(conn, "1-12345/2025", "mamá", "a@ejemplo.uy")
    token = _vencida(conn, uid)
    r = http.get(f"/m/{token}")
    html = _plano(r.get_data(as_text=True))
    assert r.status_code == 410
    assert f'<form method="post" action="/m/{token}/nuevo"' in html and BOTON in html
    assert TELEGRAM in html
    assert "mamá" not in html and "1-12345/2025" not in html and "a@ejemplo.uy" not in html
    assert _renovaciones(conn) == 0, "el GET no manda nada"


def test_el_boton_manda_el_enlace_solo_a_la_direccion_de_esa_cuenta_y_abre(web):
    http, conn, transp = web
    a, _ = _cuenta(conn, "1-12345/2025", "el de A", "a@ejemplo.uy")
    _cuenta(conn, "999-99998/2099", "el de B", "b@ejemplo.uy")
    token = _vencida(conn, a)
    r = http.post(f"/m/{token}/nuevo", data={"email": "b@ejemplo.uy"})
    assert r.status_code == 200 and "Listo, te lo enviamos" in r.get_data(as_text=True)
    assert [m["To"] for m in transp.enviados] == ["a@ejemplo.uy"], "solo la dirección verificada de la cuenta del token"
    cuerpo = transp.enviados[0].get_body(preferencelist=("plain",)).get_content()
    nuevo = re.search(r"https://ej\.uy/m/([\w-]+)", cuerpo).group(1)
    assert nuevo != token
    pagina = http.get(f"/m/{nuevo}").get_data(as_text=True)
    assert "el de A" in pagina and "el de B" not in pagina


def test_un_token_que_no_existe_no_manda_nada_y_responde_como_el_get(web):
    http, conn, transp = web
    _cuenta(conn, "1-12345/2025", "mamá", "a@ejemplo.uy")
    r = http.post("/m/no-existe-este-token-inventado/nuevo")
    g = http.get("/m/no-existe-este-token-inventado")
    assert r.status_code == g.status_code == 404
    assert r.get_data(as_text=True) == g.get_data(as_text=True)
    assert transp.enviados == [] and _renovaciones(conn) == 0


def test_repetido_no_pasa_de_tres_por_dia(web):
    http, conn, transp = web
    uid, _ = _cuenta(conn, "1-12345/2025", "mamá", "a@ejemplo.uy")
    token = _vencida(conn, uid)
    respuestas = [http.post(f"/m/{token}/nuevo") for _ in range(4)]
    assert [r.status_code for r in respuestas] == [200, 200, 200, 429]
    assert "Ya te enviamos varios enlaces hoy" in respuestas[-1].get_data(as_text=True)
    assert len(transp.enviados) == 3 and _renovaciones(conn) == 3


def test_un_token_vigente_vuelve_a_la_cuenta_sin_mandar_nada(web):
    http, conn, transp = web
    uid, _ = _cuenta(conn, "1-12345/2025", "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    r = http.post(f"/m/{token}/nuevo")
    assert r.status_code == 303 and r.headers["Location"].endswith(f"/m/{token}")
    assert transp.enviados == [] and _renovaciones(conn) == 0


def test_sin_expedientes_activos_la_pantalla_queda_como_antes(web):
    http, conn, transp = web
    uid, sid = _cuenta(conn, "1-12345/2025", "mamá", "a@ejemplo.uy")
    conn.execute("update suscripciones set activa = false where id = %s", (sid,))
    token = _vencida(conn, uid)
    html = _plano(http.get(f"/m/{token}").get_data(as_text=True))
    assert "Usá el enlace del último correo" in html and TELEGRAM in html
    assert BOTON not in html and "/nuevo" not in html
    assert http.post(f"/m/{token}/nuevo").status_code == 410
    assert transp.enviados == [] and _renovaciones(conn) == 0

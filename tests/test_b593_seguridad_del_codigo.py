"""B593 (31/10/2026): lo que encontró la revisión de seguridad del código (un informe interno, no publicado): M1, B1, B2 y B5. Datos inventados (R5)."""
import logging
import re

import pytest

import politicas
import textos
import topes
import dobles
from sender import transporte
from tests.test_alta import montar, IUE  # noqa: F401  (fixture)

AJENO = "[Seguí acá](https://sitio-falso.example/x)"


def _parrafos(cliente):
    return cliente.application.jinja_env.filters["parrafos"]


# --- M1: el filtro de párrafos solo enlaza a sitios propios -----------------------------------------------------------------

def test_lo_que_escribio_un_tercero_no_se_vuelve_un_enlace_a_su_sitio(montar):
    cliente, *_ = montar()
    html = str(_parrafos(cliente)(textos.EDICTOS_WEB_LISTO.format(nombre=f"{AJENO} Pérez", email="p@e.test")))
    assert "sitio-falso.example" in html and 'href="https://sitio-falso' not in html
    assert "[Seguí acá](https://sitio-falso.example/x)" in html, "queda como texto, a la vista"


def test_un_usuario_con_credenciales_en_la_direccion_tampoco_engana_al_filtro(montar):
    cliente, *_ = montar()
    html = str(_parrafos(cliente)("Mirá [expe](https://expe.com.uy@sitio-falso.example/x)"))
    assert "<a " not in html


def test_los_enlaces_propios_de_los_textos_siguen_siendo_enlaces(montar):
    cliente, *_ = montar()
    f = _parrafos(cliente)
    assert '<a href="https://t.me/' in str(f(f"Probalo {textos.enlace('acá', textos.BOT_TELEGRAM_URL)}."))
    assert '<a href="https://expedientes.poderjudicial.gub.uy" rel="noreferrer">' in str(f(textos.WEB_NO_ENCONTRADO))
    assert '<a href="https://ej.uy/x" rel="noreferrer">' in str(f("[x](https://ej.uy/x)")), "el sitio de BASE_URL también es propio"


@pytest.mark.parametrize("direccion", ["[Entrá](https://sitio-falso.example/y)@ejemplo.test", "a(b)@ej.uy", "a<b>@ej.uy", 'a"b@ej.uy', "a,b@ej.uy", "a;b@ej.uy"])
def test_una_direccion_con_corchetes_parentesis_o_comillas_no_pasa(direccion):
    from web import alta
    assert alta.RE_EMAIL.match(direccion) is None


def test_las_direcciones_normales_siguen_pasando():
    from web import alta
    assert all(alta.RE_EMAIL.match(d) for d in ("ana@ej.uy", "ana.perez+juicio@ej.com.uy", "a_b-c@sub.ej.uy"))


# --- B2: un POST de otro sitio no gasta nuestros topes ----------------------------------------------------------------------

RUTAS = ["/alta/buscar", "/alta", "/edictos/alta/buscar", "/edictos/alta"]


@pytest.fixture
def abierta(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)


@pytest.mark.parametrize("ruta", RUTAS)
def test_un_post_de_otro_origen_da_403_sin_tocar_la_base(montar, abierta, ruta):
    cliente, repo, *_ = montar()
    for cabeceras in ({"Origin": "https://otro.example"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Origin": "null"}):
        r = cliente.post(ruta, data={"iue": IUE, "desde": "0"}, headers=cabeceras)
        assert r.status_code == 403, (ruta, cabeceras)
    gastaron = [sql for c in repo.conexiones for sql, _ in c.ejecutado if "topes_por_hora" in sql]
    assert gastaron == [], "no gastó ningún tope (sí queda en el registro corto, que es lo que sirve para rastrear quién lo intenta)"


@pytest.mark.parametrize("ruta", RUTAS)
def test_origin_null_da_403_siempre_y_el_origin_real_del_sitio_pasa(montar, abierta, ruta):
    """B597 (ensayo del 10/11/2026, sobre 609a1c3; chat de decisiones 02:35): con `Referrer-Policy: no-referrer` el navegador manda `Origin: null` en CADA POST,
    también al propio sitio, y la regla rechazaba todos los formularios. NO se arregla aceptando `null` (un iPhone con iOS anterior a 16.4 no manda `Sec-Fetch-Site`
    y quedaba con 403): se arregla con `same-origin`, con la que el navegador pone el origen real en los POST al propio sitio. Por eso `null` vuelve a ser 403
    SIEMPRE, con o sin `Sec-Fetch-Site`, y el `Origin` real del sitio es lo que pasa."""
    cliente, *_ = montar()
    for cabeceras in ({"Origin": "null"}, {"Origin": "null", "Sec-Fetch-Site": "same-origin"}, {"Origin": "null", "Sec-Fetch-Site": "none"},
                      {"Origin": "https://otro.example"}):
        assert cliente.post(ruta, data={"iue": IUE, "desde": "0"}, headers=cabeceras).status_code == 403, (ruta, cabeceras)
    for cabeceras in ({"Origin": "http://localhost"}, {"Origin": "https://ej.uy"}, {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}):
        assert cliente.post(ruta, data={"iue": IUE, "desde": "0"}, headers=cabeceras).status_code != 403, (ruta, cabeceras)


def test_la_web_manda_referrer_policy_same_origin_en_las_rutas_con_formulario(montar, abierta):
    """B597: es lo que hace que el navegador mande el `Origin` real en los POST. Con `no-referrer` vuelve el `Origin: null` y las cuatro rutas dan 403."""
    cliente, *_ = montar()
    for ruta in ("/alta", "/edictos/alta", "/"):
        assert cliente.get(ruta).headers["Referrer-Policy"] == "same-origin", ruta


@pytest.mark.parametrize("ruta", RUTAS)
def test_un_post_del_propio_sitio_o_de_un_cliente_viejo_pasa_igual_que_antes(montar, abierta, ruta):
    cliente, *_ = montar()
    for cabeceras in ({}, {"Origin": "https://ej.uy"}, {"Origin": "http://localhost"}, {"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}):
        assert cliente.post(ruta, data={"iue": IUE, "desde": "0"}, headers=cabeceras).status_code != 403, (ruta, cabeceras)


def test_ninguna_ruta_post_acepta_un_origen_ajeno(montar, abierta):
    """B1017: recorre las reglas de la app; cada una que acepta POST (de cualquier blueprint) da 403 con `Sec-Fetch-Site` ajeno, con `Origin` ajeno y con `Origin: null`,
    y con el origen propio no da 403. Una ruta POST nueva queda cubierta sola."""
    cliente, *_ = montar()
    cliente.application.config["PROPAGATE_EXCEPTIONS"] = False  # el repo falso no tiene todo: un 500 con el origen propio sirve, solo no puede ser 403
    rutas = [re.sub(r"<[^>]+>", "x", r.rule) for r in cliente.application.url_map.iter_rules() if "POST" in r.methods]
    assert len(rutas) >= 10 and "/contacto" in rutas and "/alta" in rutas, rutas
    for ruta in rutas:
        for cabeceras in ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Origin": "https://otro.example"}, {"Origin": "null"}):
            assert cliente.post(ruta, data={}, headers=cabeceras).status_code == 403, (ruta, cabeceras)
        for cabeceras in ({}, {"Sec-Fetch-Site": "same-origin"}, {"Origin": "http://localhost"}):
            assert cliente.post(ruta, data={}, headers=cabeceras).status_code != 403, (ruta, cabeceras)


def test_un_get_nunca_se_rechaza_por_el_origen(montar, abierta):
    cliente, *_ = montar()
    assert cliente.get("/alta", headers={"Origin": "https://otro.example", "Sec-Fetch-Site": "cross-site"}).status_code == 200


# --- B1: las continuaciones de un aviso tienen techo -----------------------------------------------------------------------------

def test_la_continuacion_61_de_una_hora_no_pasa_y_otro_aviso_o_la_hora_siguiente_si():
    from datetime import datetime, timedelta
    ahora = datetime(2099, 11, 3, 12, 5, tzinfo=politicas.TZ)
    conn = dobles.ConexionFalsa()
    paso = [topes.permitir_continuacion_edicto(conn, 7, ahora) for _ in range(politicas.MAX_CONSULTAS_PJ_HORA + 1)]
    assert paso == [True] * politicas.MAX_CONSULTAS_PJ_HORA + [False]
    assert topes.permitir_continuacion_edicto(conn, 8, ahora) is True, "otro aviso tiene su propio techo"
    assert topes.permitir_continuacion_edicto(conn, 7, ahora + timedelta(hours=1)) is True


def test_la_pagina_del_edicto_mira_el_techo_de_las_continuaciones_antes_de_dejar_pasar_sigue_1():
    import inspect
    from web import app as mod_app
    fuente = inspect.getsource(mod_app)
    i = fuente.index('gastar = request.args.get("sigue") != "1"')
    assert "topes.permitir_continuacion_edicto(conn" in fuente[i:i + 900]


# --- B5: ninguna dirección de correo en el journal --------------------------------------------------------------------------------

def test_cuando_el_correo_de_verificacion_no_sale_la_direccion_no_va_al_log(montar, caplog):
    cliente, repo, _, transp = montar()
    transp.falla_con = transporte.Resultado(ok=False, error="MessageRejected: Email address is not verified: persona.inventada@ej.uy")
    with caplog.at_level(logging.DEBUG):
        r = cliente.post("/alta", data={"email": "persona.inventada@ej.uy", "iue": IUE, "desde": "0"})
    assert r.status_code == 502
    assert "persona.inventada" not in caplog.text and "ej.uy" in caplog.text, "queda el dominio, nunca la dirección"
    assert "MessageRejected" in caplog.text, "y la clase del error de SES, que es lo que sirve para diagnosticar"


def test_la_clase_del_error_de_ses_no_repite_la_direccion():
    from web import alta
    assert alta._clase_del_error("MessageRejected: Email address is not verified: a@ej.uy") == "MessageRejected"
    assert alta._clase_del_error("HTTP 400 para a@ej.uy") == "400"
    assert alta._clase_del_error(None) == "sin código"

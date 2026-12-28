"""B27: la página de la CUENTA, el índice de quien entra por correo.

Contra Postgres real: lo que decide es el aislamiento entre cuentas y la caducidad, y un doble afirma lo que se le
programó. La página no muestra IUE ni carátula (R1): solo el alias y el enlace propio de cada expediente."""

from worker import reglas
import pathlib
import re
from datetime import datetime, timedelta

import pytest

import politicas
import textos
from bot import repositorio as bot_repo
from sender import transporte
from tests.test_integracion import DSN, IUE, base  # noqa: F401 (la fixture)
from web import alta as mod_alta
from web import app as mod_app

# Se toma al importar, antes de que `conftest` la apague para toda la suite.
LA_DE_VERDAD = mod_alta.motivo_de_la_prueba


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
    # R1 acotada: el número sí, detrás del token; la carátula no, porque no se guarda
    assert f">{IUE}<" in html and "PEREZ" not in html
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
    activas = html.split("Dejaste de seguir")[0]   # La baja aparece solo en su lista, para volver a seguirla
    assert "viva" in activas and "dada de baja" not in activas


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


# --- El enlace «Ver todos tus expedientes» en el pie de cada correo de aviso (23/10/2026, 21:58)
# ---------------------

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
        return {"estado": reglas.ESTADO_OK, "iue_consultada": IUE, "caratula": "", "movimientos": movs}
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, i, timeout=None: respuesta(historial))
    exp = next(e for e in worker_repo.expedientes_a_chequear(conn) if e["iue"] == IUE)
    chequeo.procesar(conn, None, exp, HOY)                      # La primera corrida no avisa
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, i, timeout=None: respuesta(historial + [nuevo]))
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    exp = next(e for e in worker_repo.expedientes_a_chequear(conn) if e["iue"] == IUE)
    assert chequeo.procesar(conn, None, exp, HOY)["encolados"] == 1
    falso = transporte.TransporteFalso()
    sender_envio.correr(conn, {"email": falso}, "https://ej.uy", "avisos@ej.uy", 50)
    assert len(falso.enviados) == 1
    return falso.enviados[0], uid


def test_el_correo_de_aviso_lleva_tus_expedientes_con_un_token_de_esa_cuenta_que_abre_la_pagina(cliente, monkeypatch):
    """Todo correo de expe lleva al pie «Tus expedientes», la entrada a la página de la cuenta, que es el índice de
    quien entra por correo. Deja sin efecto lo de B651 (11/11), que lo había sacado de los avisos. El token es de
    ESA cuenta, vence, y abre la página. el número va en el cuerpo, nunca en el asunto."""
    http, conn = cliente
    correo, uid = _correo_de_aviso((http, conn), monkeypatch)
    cuerpo = correo.get_body(preferencelist=("plain",)).get_content()
    assert "Ingresar a expe" in cuerpo and "/m/" in cuerpo
    assert IUE not in correo["Subject"] and IUE not in cuerpo.split("\n", 1)[0], "B901: ni en el asunto ni en la primera línea"
    tokens = conn.execute("select token, vence_at from tokens_cuenta where usuario_id = %s", (uid,)).fetchall()
    assert len(tokens) == 1 and tokens[0][1] is not None, "un token de esta cuenta, que vence"
    assert f"/m/{tokens[0][0]}" in cuerpo
    assert http.get(f"/m/{tokens[0][0]}").status_code == 200


def test_cada_correo_trae_un_enlace_nuevo_y_anula_el_anterior(cliente, monkeypatch):
    """El enlace que la persona ya tenía deja de servir cuando el correo sale, no antes, y quien lo
    abre ve que use el del último correo."""
    from bot import repositorio as bot_repo
    http, conn = cliente
    correo, uid = _correo_de_aviso((http, conn), monkeypatch)
    enviado = re.search(r"/m/([A-Za-z0-9_-]+)", correo.get_body(preferencelist=("plain",)).get_content()).group(1)
    nuevo = bot_repo.token_de_cuenta_nuevo(conn, uid)
    assert nuevo != enviado and http.get(f"/m/{enviado}").status_code == 200, "si no sale, el anterior sigue sirviendo"
    bot_repo.anular_otros_enlaces(conn, nuevo)
    viejo = http.get(f"/m/{enviado}")
    assert viejo.status_code == 410 and "último correo" in viejo.get_data(as_text=True)
    assert http.get(f"/m/{nuevo}").status_code == 200
    assert bot_repo.token_de_cuenta(conn, uid, None) == nuevo, "la web y Telegram usan el vigente"


def test_el_aviso_que_sale_anula_el_enlace_que_habia(cliente, monkeypatch):
    from bot import repositorio as bot_repo
    original = bot_repo.token_de_cuenta_nuevo
    antes = []

    def con_uno_previo(conn, usuario_id):
        antes.append(original(conn, usuario_id))
        return original(conn, usuario_id)

    monkeypatch.setattr(bot_repo, "token_de_cuenta_nuevo", con_uno_previo)
    http, conn = cliente
    _correo_de_aviso((http, conn), monkeypatch)
    assert antes and http.get(f"/m/{antes[0]}").status_code == 410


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


def test_B763_la_cuenta_muestra_el_numero_la_sede_y_el_ultimo_movimiento_de_cada_expediente(cliente):
    """Hallazgo 15, y B763: «mamá · Número de expediente: … · Juzgado … · Último movimiento: …» para distinguir un
    expediente de otro (la persona que sigue el propio y el de su madre) y no cambiar o dar de baja el equivocado.
    El número va detrás del token de la cuenta; la carátula no, porque no se guarda."""
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    conn.execute("update expedientes set sede = 'Jdo.Ldo. Ejemplo 2ºT', ultimo_mov_at = '2026-09-03' where iue = %s", (IUE,))
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = " ".join(http.get(f"/m/{token}").get_data(as_text=True).split())
    assert re.search(r'<a href="/v/[^"]+">mamá</a></h2> <span class="iue">(?:<span class="solo-lector">Número de expediente: </span>)?' + re.escape(IUE)
                     + r'</span> </div> <p class="ficha__juzgado">Juzgado Letrado de Ejemplo de 2º Turno</p> <section class="ficha__nuevo"[^>]*> <h3>[^<]+</h3> <ul class="lista-sola"> <li><strong>Último movimiento:</strong> 03/09/2026</li>', html), html[-900:]
    assert "PEREZ" not in html


def test_B763_con_dos_expedientes_cada_numero_va_con_su_alias(cliente):
    """El control fuerte de B763: con dos, cada número está pegado a SU alias y no al del otro."""
    http, conn = cliente
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    otro = "2-345/2099"
    sus = bot_repo.alta(conn, uid, otro, otro, None, "si")
    conn.execute("update suscripciones set alias = 'el mío' where id = %s", (sus["id"],))
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = " ".join(http.get(f"/m/{token}").get_data(as_text=True).split())
    assert re.search(r'>mamá</a></h2> <span class="iue">(?:<span class="solo-lector">Número de expediente: </span>)?' + re.escape(IUE) + '</span>', html), html[-1500:]
    assert re.search(r'>el mío</a></h2> <span class="iue">(?:<span class="solo-lector">Número de expediente: </span>)?' + re.escape(otro) + '</span>', html), html[-1500:]


def test_B517_un_expediente_sin_sede_ni_fecha_sale_con_su_alias_y_su_numero_sin_huecos(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "el de la casa", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = " ".join(http.get(f"/m/{token}").get_data(as_text=True).split())
    assert re.search(r'<a href="/v/[^"]+">el de la casa</a></h2> <span class="iue">(?:<span class="solo-lector">Número de expediente: </span>)?' + re.escape(IUE)
                     + r'</span> </div> (?:<section class="ficha__nuevo"|<p class="cuenta-ver cuenta-ver--dos">)', html), html[-600:]


def test_el_enlace_de_la_cuenta_es_personal_y_no_vence_en_la_practica(base):
    """Se guarda en favoritos. Diez años, y se anula a mano."""
    uid, _ = _cuenta(base, IUE, "mamá", "a@ejemplo.uy")
    tok = bot_repo.token_de_cuenta(base, uid, _vence(1))
    dias = base.execute("select extract(epoch from vence_at - now()) / 86400 from tokens_cuenta where token = %s", (tok,)).fetchone()[0]
    assert dias > 3000


def test_dejar_de_seguir_desde_la_cuenta_da_de_baja_solo_ese_expediente(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    r = http.post(f"/m/{token}/baja", data={"expediente": sid})
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "dejaste de seguir «mamá»" in html
    assert conn.execute("select activa from suscripciones where id = %s", (sid,)).fetchone()[0] is False


def test_dejar_de_seguir_no_toca_un_expediente_de_otra_cuenta(cliente):
    http, conn = cliente
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    otro_uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    ajena = bot_repo.alta(conn, otro_uid, "2-345/2099", "2-345/2099", None, "si")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    http.post(f"/m/{token}/baja", data={"expediente": ajena["id"]})
    assert conn.execute("select activa from suscripciones where id = %s", (ajena["id"],)).fetchone()[0] is True


def test_mis_expedientes_responde_igual_exista_o_no_el_correo(cliente):
    http, conn = cliente
    _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    con = http.post("/mis-expedientes", data={"email": "a@ejemplo.uy"})
    sin = http.post("/mis-expedientes", data={"email": "nadie@ejemplo.uy"})
    assert con.status_code == sin.status_code == 200
    assert "Revisá tu correo" in con.get_data(as_text=True) and "Revisá tu correo" in sin.get_data(as_text=True)


def test_mis_expedientes_pide_un_correo_completo(cliente):
    http, _ = cliente
    r = http.post("/mis-expedientes", data={"email": "no-es-un-correo"})
    assert r.status_code == 400 and "correo completa" in r.get_data(as_text=True)
    assert http.get("/mis-expedientes").status_code == 200


def test_la_cuenta_ofrece_seguir_otro_hasta_el_tope(cliente, monkeypatch):
    http, conn = cliente
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    assert "Seguir otro expediente" in http.get(f"/m/{token}").get_data(as_text=True)
    for n in range(politicas.TOPE_EXPEDIENTES - 1):
        iue = f"2-{345 + n}/2099"
        bot_repo.alta(conn, uid, iue, iue, None, "si")
    html = http.get(f"/m/{token}").get_data(as_text=True)
    assert "Seguir otro expediente" not in html and "el máximo" in html


def test_lo_que_se_abre_de_un_aviso_siempre_ofrece_volver_a_la_cuenta(cliente):
    """Desde el correo o Telegram no hay otra vuelta; si se llegó desde la cuenta, es la misma dirección."""
    http, conn = cliente
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{token}").get_data(as_text=True)
    enlace = re.search(r'<a href="(/v/[A-Za-z0-9_\-]+)">mamá</a>', html).group(1)
    for ruta in (enlace, enlace + "/actual", enlace + "/decretos"):
        for cabeceras in ({}, {"Referer": f"http://localhost/m/{token}"}, {"Referer": "https://otro.sitio/m/ajeno"}):
            pagina = http.get(ruta, headers=cabeceras).get_data(as_text=True)
            assert pagina.count('class="barra-abajo"') == 1, (ruta, cabeceras)   # Una sola vuelta, abajo
            barra = pagina[pagina.index('class="barra-abajo"'):]
            barra = barra[:barra.index("</nav>")]
            assert re.findall(r'href="(/m/[\w-]+)">Inicio</a>', barra) == [f"/m/{token}"], (ruta, cabeceras)


def test_la_solapa_de_edictos_muestra_el_nombre_si_no_hay_alias_y_las_dos_cosas_si_lo_hay(cliente, monkeypatch):
    http, conn = cliente
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{token}/edictos").get_data(as_text=True)
    assert "Todavía no buscás ningún nombre" in html and f'href="/m/{token}/edictos/agregar"' in html
    # La solapa está en el menú de la cuenta y la actual va marcada
    assert f'href="/m/{token}/edictos" aria-current="page"' in html
    bot_repo.activar_edictos(conn, uid, "Apellidoinventado", "Nombreinventado", False)
    html = http.get(f"/m/{token}/edictos").get_data(as_text=True)
    assert "<h2>Nombreinventado Apellidoinventado</h2>" in html and "nombre 1" not in html
    bot_repo.cambiar_alias_vigilado(conn, uid, bot_repo.nombres_vigilados(conn, uid)[0]["id"], "la tía")
    html = http.get(f"/m/{token}/edictos").get_data(as_text=True)
    assert "<h2>la tía</h2>" in html and "Nombreinventado Apellidoinventado" in html
    # En la solapa de expedientes el nombre no sale: es la de los expedientes
    assert "Apellidoinventado" not in http.get(f"/m/{token}").get_data(as_text=True)


def test_la_configuracion_tiene_borrar_todo(cliente):
    http, conn = cliente
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{token}/configuracion").get_data(as_text=True)
    assert "Generar enlace nuevo" not in html and "Borrar todo" in html and f'action="/m/{token}/borrar"' in html


def test_dejar_de_vigilar_y_cambiar_el_nombre_desde_la_cuenta(cliente, monkeypatch):
    http, conn = cliente
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    otro, _ = _cuenta(conn, "2-345/2099", "otra", "b@ejemplo.uy")
    seg = bot_repo.activar_edictos(conn, uid, "Apellidoinventado", "Nombreinventado", False, alias="la tía")
    ajeno = bot_repo.activar_edictos(conn, otro, "Otroinventado", "Nombreinventado", False, alias="ajeno")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.post(f"/m/{token}/edicto/alias", data={"edicto": seg, "alias": "tía Ana"}).get_data(as_text=True)
    assert "ahora se llama" in html and "<h2>tía Ana</h2>" in html
    # Un id de otra cuenta no se toca
    http.post(f"/m/{token}/edicto/baja", data={"edicto": ajeno})
    assert [v["alias"] for v in bot_repo.nombres_vigilados(conn, otro)] == ["ajeno"]
    html = http.post(f"/m/{token}/edicto/baja", data={"edicto": seg}).get_data(as_text=True)
    assert "dejaste de buscar" in html and bot_repo.nombres_vigilados(conn, uid) == []


def test_la_cuenta_no_muestra_audiencias_si_no_hay_ni_la_frase_de_tocar(cliente):
    http, conn = cliente
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{token}").get_data(as_text=True)
    assert "Audiencias" not in html and "Tocá uno" not in html


def test_la_cuenta_no_habla_de_edictos_con_la_puerta_cerrada(cliente, monkeypatch):
    http, conn = cliente
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{token}").get_data(as_text=True)
    assert "Tus edictos" not in html and "/edictos" not in html


def test_el_estado_del_nombre_vigilado_enlaza_la_ultima_aparicion_y_no_la_marcada_erronea(base):
    uid, _ = _cuenta(base, IUE, "mamá", "a@ejemplo.uy")
    seg = bot_repo.activar_edictos(base, uid, "Apellidoinventado", "Nombreinventado", True, alias="la tía")
    assert bot_repo.estado_vigilado(base, uid, seg)["token"] is None
    assert bot_repo.estado_vigilado(base, uid + 1, seg) is None, "el nombre es solo de su cuenta"
    aviso = base.execute(
        "insert into edictos_avisos (usuario_id, destino_id, motivo, publicaciones, fechas, publicacion_desde,"
        " publicacion_hasta, seguimiento_id) select usuario_id, id, 'nuevo', '{1}', '{2099-01-15}', 1, 1, %s"
        " from destinos where usuario_id = %s returning id", (seg, uid)).fetchone()[0]
    base.execute("insert into edictos_tokens (token, usuario_id, aviso_id, vence_at)"
                 " values ('edictoinventado', %s, %s, now() + interval '30 days')", (uid, aviso))
    assert bot_repo.estado_vigilado(base, uid, seg)["token"] == "edictoinventado"
    base.execute("insert into edictos_avisos_huellas (aviso_id, huella) values (%s, 'h')", (aviso,))
    base.execute("insert into edictos_descartados (seguimiento_id, huella) values (%s, 'h')", (seg,))
    assert bot_repo.estado_vigilado(base, uid, seg)["token"] is None


def test_quien_solo_vigila_nombres_recibe_el_enlace_para_entrar_y_puede_borrar_todo(base):
    falso = transporte.TransporteFalso()
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=falso, remitente="avisos@ej.uy",
                            base_url="https://ej.uy")
    c = app.test_client()
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'email', %s, now())",
                 (uid, "solo@ejemplo.uy"))
    bot_repo.activar_edictos(base, uid, "Apellidoinventado", "Nombreinventado", True, alias="la tía")

    conocido = c.post("/mis-expedientes", data={"email": "solo@ejemplo.uy"})
    ajeno = c.post("/mis-expedientes", data={"email": "nadie@ejemplo.uy"})
    assert conocido.get_data() == ajeno.get_data(), "la pantalla no dice si el correo tiene cuenta"
    assert len(falso.enviados) == 1 and falso.enviados[0]["To"] == "solo@ejemplo.uy"

    token = bot_repo.token_de_cuenta(base, uid, None)
    assert "Borrar todo" in c.get(f"/m/{token}/configuracion").get_data(as_text=True)
    c.post(f"/m/{token}/borrar")
    assert base.execute("select count(*) from usuarios where id = %s", (uid,)).fetchone()[0] == 1, "sin confirmar no borra"
    c.post(f"/m/{token}/borrar", data={"confirmar": "si"})
    assert base.execute("select count(*) from usuarios where id = %s", (uid,)).fetchone()[0] == 0


def test_dejaste_de_seguir_lista_las_bajas_y_se_puede_volver_a_seguir(cliente):
    http, conn = cliente
    uid, sid = _cuenta(conn, IUE, "viva", "a@ejemplo.uy")
    otra = bot_repo.alta(conn, uid, "999-99997/2099", "999-99997/2099", None, "si")
    conn.execute("update suscripciones set alias = 'la de antes', activa = false where id = %s", (otra["id"],))
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{token}").get_data(as_text=True)
    assert "Dejaste de seguir" in html and "la de antes" in html and "Volver a seguir" in html
    antes = conn.execute("select optin_at from suscripciones where id = %s", (otra["id"],)).fetchone()[0]
    r = http.post(f"/m/{token}/volver", data={"expediente": otra["id"]})
    assert r.status_code == 200 and "volviste a seguir «la de antes»" in r.get_data(as_text=True)
    activa, despues = conn.execute("select activa, optin_at from suscripciones where id = %s", (otra["id"],)).fetchone()
    assert activa and despues > antes, "vuelve activa y con consentimiento nuevo: los avisos cuentan desde ahora"
    assert "Dejaste de seguir" not in http.get(f"/m/{token}").get_data(as_text=True)


def test_volver_a_seguir_solo_toca_lo_propio_y_respeta_el_maximo(cliente):
    http, conn = cliente
    a, _ = _cuenta(conn, IUE, "de A", "a@ejemplo.uy")
    b, sid_b = _cuenta(conn, "999-99998/2099", "de B", "b@ejemplo.uy")
    conn.execute("update suscripciones set activa = false where id = %s", (sid_b,))
    token_a = bot_repo.token_de_cuenta(conn, a, _vence())
    http.post(f"/m/{token_a}/volver", data={"expediente": sid_b})
    assert not conn.execute("select activa from suscripciones where id = %s", (sid_b,)).fetchone()[0], "ajena: no se toca"
    # Con tres activas, no vuelve otra
    for n in (1, 2):
        bot_repo.alta(conn, a, f"999-9999{n}/2099", f"999-9999{n}/2099", None, "si")
    uno = conn.execute("select id from suscripciones where usuario_id = %s and activa order by id limit 1", (a,)).fetchone()[0]
    conn.execute("update suscripciones set activa = false where id = %s", (uno,))
    nueva = bot_repo.alta(conn, a, "999-99990/2099", "999-99990/2099", None, "si")
    r = http.post(f"/m/{token_a}/volver", data={"expediente": uno})
    assert "el máximo" in r.get_data(as_text=True)
    assert not conn.execute("select activa from suscripciones where id = %s", (uno,)).fetchone()[0]


def test_entrar_pide_la_prueba_de_trabajo_y_sin_ella_no_manda_nada(cliente, monkeypatch):
    import prueba_de_trabajo
    monkeypatch.setattr(mod_alta, "motivo_de_la_prueba", LA_DE_VERDAD)   # La suite la apaga; acá vale la
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    http, conn = cliente
    _cuenta(conn, IUE, "viva", "a@ejemplo.uy")
    r = http.post("/mis-expedientes", data={"email": "a@ejemplo.uy"})
    assert r.status_code == 400 and "volvé a enviar" in r.get_data(as_text=True).lower()
    desafio = prueba_de_trabajo.nuevo_desafio()
    ok = http.post("/mis-expedientes", data={"email": "a@ejemplo.uy", "desafio": desafio,
                                             "solucion": str(prueba_de_trabajo.resolver(desafio))})
    assert ok.status_code == 200
    html = http.get("/mis-expedientes").get_data(as_text=True)
    assert 'name="desafio"' in html and "prueba_de_trabajo.js" in html


def test_entrar_con_el_correo_manda_el_enlace_del_tablero_no_el_de_un_expediente(base):
    """Quien sigue un expediente y pedía entrar recibía el enlace de ESE expediente (/v/), no su cuenta."""
    correo = transporte.TransporteFalso()
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=correo,
                            remitente="avisos@ej.uy", base_url="https://ej.uy")
    app.config["TESTING"] = True
    _cuenta(base, IUE, "mamá", "a@ejemplo.uy")
    r = app.test_client().post("/mis-expedientes", data={"email": "a@ejemplo.uy"})
    assert r.status_code == 200
    cuerpo = "".join(str(m) for m in correo.enviados)
    assert len(correo.enviados) == 1 and "https://ej.uy/m/" in cuerpo and "/v/" not in cuerpo


def test_dentro_de_la_cuenta_el_menu_dice_mi_cuenta_y_vuelve_al_tablero(cliente, monkeypatch):
    """Ya adentro, «Entrar» pedía el correo de nuevo."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    http, conn = cliente
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    t = bot_repo.token_de_cuenta(conn, uid, _vence())
    html = http.get(f"/m/{t}").get_data(as_text=True)
    assert f'href="/m/{t}">{textos.BARRA_MI_CUENTA}</a>' in html and f">{textos.BARRA_ENTRAR}</a>" not in html
    fuera = http.get("/faqs").get_data(as_text=True)
    assert f'href="/mis-expedientes">{textos.BARRA_ENTRAR}</a>' in fuera and textos.BARRA_MI_CUENTA not in fuera


def test_entrar_enviado_no_ofrece_reenviar_y_vuelve_a_pedir_el_acceso(cliente, monkeypatch):
    """«Volver a enviar correo» repetía un correo mal escrito; mejor volver a la pantalla del correo."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    http, conn = cliente
    _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    for correo in ("a@ejemplo.uy", "nadie@ejemplo.uy"):
        html = http.post("/mis-expedientes", data={"email": correo}).get_data(as_text=True)
        assert textos.ENTRAR_ENVIADO_TITULO in html and "carpeta de spam" in html and "no está registrado" in html
        assert 'name="reenvio"' not in html
        assert "Volver a pedir" not in html and "Volver a enviar" not in html
        assert textos.ENTRAR_PRIMERA_VEZ in html and 'href="/alta">' in html


def test_entrar_orienta_a_quien_nunca_siguio_nada(cliente, monkeypatch):
    """Quien entra por primera vez nunca recibe el correo; la pantalla le dice por dónde empezar (igual para todos)."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    http, _ = cliente
    html = http.get("/mis-expedientes").get_data(as_text=True)
    assert textos.ENTRAR_PRIMERA_VEZ in html
    assert 'href="/alta">Seguir un expediente</a>' in html and 'href="/edictos/alta">Buscar un edicto</a>' in html


def test_el_menu_de_un_aviso_dice_mi_cuenta_y_lleva_al_tablero(cliente, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    http, conn = cliente
    _, sid = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    v = bot_repo.token_de_vista(conn, sid, _vence())
    html = http.get(f"/v/{v}").get_data(as_text=True)
    assert f'href="/v/{v}/cuenta">{textos.BARRA_MI_CUENTA}</a>' in html and f">{textos.BARRA_ENTRAR}</a>" not in html
    r = http.get(f"/v/{v}/cuenta")
    assert r.status_code == 303 and r.headers["Location"].startswith("/m/")
    assert http.get(r.headers["Location"]).status_code == 200
    assert http.get("/v/inventado/cuenta").status_code == 404


def test_la_cuenta_dice_cuando_se_abrio_la_vez_anterior(cliente):
    """La primera vez no hay nada que decir; pasar de una solapa a otra es la misma visita; y al volver, sale la anterior."""
    web, conn = cliente
    uid, _ = _cuenta(conn, "999-99999/2099", "el mío", "vez@ejemplo.uy")
    tok = bot_repo.token_de_cuenta(conn, uid, _vence())
    ver = lambda ruta="": web.get(f"/m/{tok}{ruta}").get_data(as_text=True)
    assert "La última vez que se abrió" not in ver() and "La última vez que se abrió" not in ver("/configuracion")
    conn.execute("update tokens_cuenta set usado_at = '2026-01-05 15:30:00-03' where token = %s", (tok,))
    for ruta in ("", "/configuracion"):
        html = ver(ruta)
        assert "La última vez que se abrió fue el 05/01/2026 15:30" in html, ruta
        assert html.index("Abriste esta página el") < html.index("La última vez que se abrió")


def test_en_las_dos_tarjetas_el_alias_va_segundo():
    """Expedientes: Menos avisos, Cambiar alias, Dejar de seguir. Edictos: Avisame si sale otro, el alias, Borrar el nombre."""
    carpeta = pathlib.Path(__file__).resolve().parent.parent / "web/plantillas"
    plantilla = "".join((carpeta / n).read_text(encoding="utf-8") for n in ("_comandos_nombre.html", "_tarjeta_expediente.html"))
    for clases in (("CUENTA_EDICTO_AVISAR", "CUENTA_EDICTO_ALIAS_PONER", "CORREO_ENLACE_BORRAR_NOMBRE"), ("CUENTA_BOTON_MENOS", "/alias", "CUENTA_BAJA_BOTON")):
        desde = plantilla.index(clases[0])
        assert desde < plantilla.index(clases[1], desde) < plantilla.index(clases[2], desde)


def test_salir_de_expe_esta_en_las_tres_solapas(cliente, monkeypatch):
    http, conn = cliente
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    uid, _ = _cuenta(conn, IUE, "mamá", "a@ejemplo.uy")
    token = bot_repo.token_de_cuenta(conn, uid, _vence())
    for ruta in ("", "/edictos", "/configuracion"):
        assert textos.CUENTA_SALIR in http.get(f"/m/{token}{ruta}").get_data(as_text=True), ruta

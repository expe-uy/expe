"""«RESULTADO PRIMERO» EN EL ALTA DE EXPEDIENTES (B494/B496, 25/10/2026, bandeja `5e46605`).

La persona escribe el número, ve el estado del expediente SIN HABER DEJADO UN CORREO, y recién después se le pide. Todo detrás de
`ALTA_RESULTADO_PRIMERO`, apagado en producción. Qué se afirma:
  - sin la llave la ruta no existe y el formulario es el de hoy;
  - con la llave el formulario pide solo el número y manda por POST;
  - el resultado no lleva carátula ni fragmento (R1) y sale con `noindex` y sin el número en la dirección;
  - NADA de lo buscado se escribe: ni en el repositorio, ni en un parámetro de la base, ni en un log;
  - el cupo es PROPIO y el tope por IP está EN LA BASE: no se gasta el tope de las cuentas;
  - el PJ caído, el expediente que no existe y el campo trampa tienen su respuesta y no escriben nada.
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""

import logging

import pytest

import politicas
import textos
import topes
from tests.test_alta import montar, pendiente, RepoFalso, IUE  # noqa: F401  (fixture)

CARATULA = "INVENTADA, ANA C/ EJEMPLO, LUIS - DAÑOS Y PERJUICIOS"
BUSCAR = {"iue": IUE, "desde": "0"}


@pytest.fixture
def llave(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)


def _plano(t):
    return " ".join(t.split()).lower()


def _con_base_compartida(repo, monkeypatch):
    """Los contadores por hora viven en la base: las conexiones de los dos pedidos tienen que ver los mismos."""
    import dobles
    from web import app as mod_app
    topes_compartidos = {}

    def connect(*a, **k):
        c = dobles.ConexionFalsa()
        c.topes = topes_compartidos
        repo.conexiones.append(c)
        return c
    monkeypatch.setattr(mod_app.psycopg, "connect", connect)


def _parametros(repo):
    """Todo lo que se mandó a la base en cualquier conexión, aplanado a texto."""
    return " ".join(str(x) for c in repo.conexiones for sql, p in c.ejecutado for x in (sql, p))


def test_sin_la_llave_la_ruta_no_existe_y_el_formulario_es_el_de_hoy(montar, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    cliente, repo, *_ = montar()
    assert cliente.post("/alta/buscar", data=BUSCAR).status_code == 404
    assert repo.consultas == []
    cuerpo = cliente.get("/alta").get_data(as_text=True)
    assert 'name="email"' in cuerpo and 'action="/alta"' in cuerpo and "/alta/buscar" not in cuerpo


def test_con_la_llave_el_formulario_pide_solo_el_numero_y_va_por_post(montar, llave):
    cliente, *_ = montar()
    cuerpo = cliente.get("/alta").get_data(as_text=True)
    assert 'action="/alta/buscar"' in cuerpo and 'method="post"' in cuerpo
    assert 'name="iue"' in cuerpo and 'name="email"' not in cuerpo
    # B653: sin el título «¿Qué expediente seguimos?»: la etiqueta del campo alcanza
    assert "¿Qué expediente seguimos?" not in cuerpo and ">Número de expediente<" in cuerpo and ">Buscar expediente<" in cuerpo
    # y el campo trampa y la hora siguen: la defensa contra programas ingenuos no se pierde
    assert 'name="sitio"' in cuerpo and 'name="desde"' in cuerpo


def test_el_resultado_muestra_juzgado_y_ultimo_movimiento_sin_caratula_ni_fragmento(montar, llave):
    """Lo puede pedir cualquiera con un número: la carátula sale con los nombres tapados, nunca entera, y sin el texto de decretos (R2)."""
    cliente, repo, _, transp = montar(caratula=CARATULA)
    r = cliente.post("/alta/buscar", data=BUSCAR)
    assert r.status_code == 200
    cuerpo = r.get_data(as_text=True)
    assert repo.consultas == [IUE], "una sola consulta al PJ"
    assert "<h1>Encontramos el expediente</h1>" in cuerpo   # B653
    assert "<dt>Último movimiento</dt><dd>" in cuerpo and "<dt>Juzgado</dt>" in cuerpo and f"<dt>Número de expediente</dt><dd>{IUE}</dd>" in cuerpo
    # para reconocerlo, los nombres tapados (dos letras) y el tipo de juicio si la carátula lo trae; nunca los nombres enteros.
    partes, tipo = textos.caratula_tapada(CARATULA)
    assert f"<dt>Carátula</dt><dd>{partes}</dd>" in cuerpo
    for prohibido in ("INVENTADA", "EJEMPLO, LUIS", "Inventada", CARATULA[:10]):
        assert prohibido not in cuerpo
    # el paso siguiente: el correo, hacia el mismo POST /alta de siempre, con el número oculto
    assert textos.ALTA_LINEA_RP in cuerpo and ">Enviar<" in cuerpo
    assert 'action="/alta"' in cuerpo and f'name="iue" value="{IUE}"' in cuerpo and 'name="email"' in cuerpo
    assert transp.enviados == []


def test_el_resultado_sale_con_noindex_y_sin_el_numero_en_la_direccion(montar, llave):
    cliente, *_ = montar()
    r = cliente.post("/alta/buscar", data=BUSCAR)
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert "no-store" in r.headers["Cache-Control"]
    # y lo sostiene la lista blanca: la ruta no puede estar entre las indexables
    from web import app as mod_app
    assert "alta.buscar_primero" not in mod_app.INDEXABLES
    # no hay una dirección con el número: el GET no atiende y la ruta no lleva parámetros
    assert cliente.get("/alta/buscar").status_code == 405
    assert cliente.get("/alta/buscar?iue=" + IUE).status_code == 405
    assert IUE not in r.request.full_path


def test_si_no_deja_el_correo_NO_SE_GUARDA_NADA_de_lo_buscado(montar, llave, caplog):
    """FRENO 1 de R8: ni el número, ni el resultado, ni un registro, ni una métrica que los lleve."""
    caplog.set_level(logging.DEBUG)
    cliente, repo, bot_repo, transp = montar(caratula=CARATULA)
    cliente.post("/alta/buscar", data=BUSCAR)
    assert repo.escrito == [] and bot_repo.altas == [] and transp.enviados == []
    base = _parametros(repo)
    assert IUE not in base and "999-99999" not in base and "Ejemplo" not in base and "INVENTADA" not in base
    assert IUE not in caplog.text and "INVENTADA" not in caplog.text
    # lo único que se ESCRIBIÓ son contadores (topes y métricas); lo demás son lecturas, como la dirección del juzgado
    for c in repo.conexiones:
        for sql, _ in c.ejecutado:
            assert (sql.lstrip().lower().startswith("select")
                    or "topes_por_hora" in sql or "metricas_diarias" in sql), sql


def test_el_tope_por_ip_corta_sin_consultar_y_sin_gastar_el_cupo_de_todos(montar, llave, monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 2)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert [cliente.post("/alta/buscar", data=BUSCAR).status_code for _ in range(3)] == [200, 200, 429]
    assert len(repo.consultas) == 2, "la tercera no llegó al PJ"
    claves = {p[0] for c in repo.conexiones for sql, p in c.ejecutado if "topes_por_hora" in sql}
    assert topes.GLOBAL not in claves, "el cupo de las cuentas y del bot no se toca"
    # y la IP no queda en claro en la base
    assert not any("127.0.0.1" in k for k in claves)


def test_el_cupo_propio_corta_a_todos_los_anonimos_y_el_texto_no_dice_cual_tope(montar, llave, monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA", 1)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert cliente.post("/alta/buscar", data=BUSCAR).status_code == 200
    r = cliente.post("/alta/buscar", data=BUSCAR)
    assert r.status_code == 429 and len(repo.consultas) == 1
    plano = _plano(r.get_data(as_text=True))
    assert "hay muchas búsquedas en este momento" in plano and "guardamos tu dirección ip" in plano and "no se guardó nada" not in plano
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow"


def test_los_topes_sin_cuenta_son_propios_y_la_huella_cambia_con_el_dia():
    import dobles
    from datetime import datetime, timedelta
    ahora = datetime(2026, 10, 25, 12, 0, tzinfo=politicas.TZ)
    conn = dobles.ConexionFalsa()
    huella = topes.huella_ip("203.0.113.9", ahora)
    assert "203.0.113.9" not in huella
    assert huella != topes.huella_ip("203.0.113.9", ahora + timedelta(days=1))
    assert topes.permitir_consulta_sin_cuenta(conn, huella, topes.EXPEDIENTE, ahora) is None
    claves = [p[0] for sql, p in conn.ejecutado if "topes_por_hora" in sql]
    assert topes.GLOBAL not in claves and topes.SIN_CUENTA_EXPEDIENTE in claves
    contadas = dobles.contadas(conn)
    assert "consultas_sin_cuenta" in contadas and "consultas_de_personas" not in contadas


def test_con_el_pj_caido_se_dice_y_no_se_guarda_nada(montar, llave, monkeypatch):
    from web import alta as mod_alta
    cliente, repo, _, transp = montar()

    def roto(*a, **k):
        raise TimeoutError("el PJ no contestó")
    monkeypatch.setattr(mod_alta.pj, "consultar_iue", roto)
    r = cliente.post("/alta/buscar", data=BUSCAR)
    assert r.status_code == 503
    plano = _plano(r.get_data(as_text=True))
    assert "no logramos comunicarnos con el sistema del poder judicial" in plano and "no se guardó nada" in plano
    assert repo.escrito == [] and transp.enviados == [] and IUE not in _parametros(repo)


def test_un_expediente_que_no_existe_vuelve_al_formulario_sin_guardar_nada(montar, llave):
    cliente, repo, *_ = montar(estado="NO EXISTE")
    r = cliente.post("/alta/buscar", data=BUSCAR)
    assert r.status_code == 404
    cuerpo = r.get_data(as_text=True)
    assert 'action="/alta/buscar"' in cuerpo and 'name="email"' not in cuerpo
    assert repo.escrito == [] and IUE not in _parametros(repo)


def test_el_campo_trampa_y_el_formato_frenan_antes_de_consultar(montar, llave):
    cliente, repo, *_ = montar()
    assert cliente.post("/alta/buscar", data={**BUSCAR, "sitio": "x"}).status_code == 400
    assert cliente.post("/alta/buscar", data={"iue": "no es un número", "desde": "0"}).status_code == 400
    assert cliente.post("/alta/buscar", data={"iue": IUE}).status_code == 400  # sin hora
    assert repo.consultas == []


def test_el_segundo_paso_sigue_siendo_el_alta_de_siempre(montar, llave):
    """Dejar el correo manda el mismo mail de verificación de hoy, con el pendiente de hoy."""
    cliente, repo, _, transp = montar()
    r = cliente.post("/alta", data={"iue": IUE, "email": "a@ej.uy", "desde": "0"})
    assert r.status_code == 200 and len(transp.enviados) == 1
    assert repo.consultas == [], "el correo se pide antes de la verificación y no consulta"


def test_la_llave_vale_true_en_produccion_y_la_puerta_de_prueba_sigue_exigiendo_una_base_de_prueba():
    """B576 (29/10/2026, decisión del responsable): en PRODUCCIÓN (sin ninguna variable) la llave vale True. El atributo del módulo lo apaga el fixture de la suite
    (`tests/conftest.py`), así que el valor de producción se prueba llamando a la función, no leyéndolo."""
    assert politicas.ALTA_RESULTADO_PRIMERO_EN_PRODUCCION is True
    assert politicas._alta_resultado_primero({}) is True, "en producción, prendida"
    with pytest.raises(RuntimeError):
        politicas._alta_resultado_primero({"ALTA_RESULTADO_PRIMERO_PRUEBA": "1",
                                           "DATABASE_URL": "postgresql://x/expe"})
    with pytest.raises(RuntimeError):
        politicas._alta_resultado_primero({"ALTA_RESULTADO_PRIMERO_PRUEBA": "si"})
    assert politicas._alta_resultado_primero({"ALTA_RESULTADO_PRIMERO_PRUEBA": "1",
                                              "DATABASE_URL": "postgresql://x/expe_prueba"}) is True


def test_B500_el_paso_1_no_dice_elegi_como_solo_con_la_llave_prendida(montar, monkeypatch):
    """Con la llave prendida no hay nada que elegir; apagada, quedan los textos del responsable (B490), sin cambio.

    `BOT_PUBLICO` se apaga A PROPÓSITO (B537, 27/10/2026): con las dos llaves la página pregunta por el medio y la
    línea vuelve a decir «Elegí cómo:» (B508, su propio test). Este test es del caso sin pregunta, y dejaba la llave
    como viniera del módulo: en `main` apagada, y en la rama `lanzamiento` prendida, donde daba rojo (B505, clase A)."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    cliente, *_ = montar()
    for ruta, con, sin in (("/alta", "Te avisamos cada vez que se mueva el expediente en el Juzgado.", "Te avisamos cada vez que se mueva el expediente en el Juzgado. ¿Por dónde querés que te avisemos?"),
                           # B906 (24/11/2026): la línea de edictos dice buscar y avisar, con la ventana en palabras.
                           ("/edictos/alta", "Buscamos en los edictos del último año y te avisamos si tu nombre aparece en uno nuevo.",
                            "Buscamos en los edictos del último año y te avisamos si tu nombre aparece en uno nuevo. ¿Por dónde querés que te avisemos?")):
        apagada = _plano(cliente.get(ruta).get_data(as_text=True))
        assert _plano(sin) in apagada
        monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)
        prendida = _plano(cliente.get(ruta).get_data(as_text=True))
        assert _plano(con) in prendida and "por dónde querés que te avisemos" not in prendida
        monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)


def test_B500_la_ayuda_del_iue_dice_pedirlo_y_ningun_texto_dice_pedilo_en_el_juzgado():
    assert "pedíselo a tu abogado o en el juzgado" in textos.ALTA_AYUDA_IUE   # B653: el texto del responsable
    import pathlib
    assert "pedilo en el juzgado" not in pathlib.Path(textos.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize("correo, bot, con_invitacion", [(True, False, False), (False, True, False), (True, True, True)])
def test_B508_la_linea_dice_elegi_como_solo_cuando_la_pagina_pregunta_por_el_medio(
        montar, monkeypatch, correo, bot, con_invitacion):
    """Con «resultado primero» la línea corta («Te avisamos cuando se mueva.») solo vale cuando NO hay nada que elegir: con un solo
    medio. Con los dos (`modo == "ambos"`) la página pregunta, y la pregunta lleva su invitación (textos del responsable, B490)."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", correo)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)
    cliente, *_ = montar()
    for ruta in ("/alta", "/edictos/alta"):
        plano = _plano(cliente.get(ruta).get_data(as_text=True))
        # /alta va directo al número: la pregunta del canal solo queda en edictos.
        assert ("por dónde querés que te avisemos" in plano) is (con_invitacion and ruta == "/edictos/alta"), (ruta, correo, bot)


def test_B509_la_busqueda_no_cuenta_en_el_tope_de_diez_por_hora_del_alta(montar, llave, monkeypatch):
    """Decisión del chat (26/10/2026, a favor de la persona): once búsquedas desde una IP no dan 429 por `por_ip_alta`; el tope de la
    búsqueda es el de la base (que acá se sube para aislar el caso). Y once PEDIDOS DE CORREO desde la misma IP sí lo dan."""
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA", 1000)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert [cliente.post("/alta/buscar", data=BUSCAR).status_code for _ in range(12)] == [200] * 12
    codigos = [cliente.post("/alta", data={"iue": IUE, "email": f"p{n}@ej.uy", "desde": "0"}).status_code for n in range(12)]
    assert 429 in codigos, "los pedidos de correo siguen acotados por IP"


def test_B509_cuando_se_agota_el_tope_de_la_base_la_busqueda_si_corta(montar, llave, monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 3)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    codigos = [cliente.post("/alta/buscar", data=BUSCAR).status_code for _ in range(5)]
    assert codigos == [200, 200, 200, 429, 429]


# --- B563: UN PJ CAÍDO NO LE GASTA EL CUPO A LA PERSONA -----------------------------------------------------------------------------------------

def _claves_de_topes(repo):
    return {p[0] for c in repo.conexiones for sql, p in c.ejecutado if "insert into topes_por_hora" in sql}


def _metricas(repo):
    import dobles
    return [m for c in repo.conexiones for m in dobles.contadas(c)]


def test_B563_con_el_pj_caido_no_se_gasta_ni_el_tope_por_ip_ni_el_cupo_ni_la_metrica(montar, llave, monkeypatch):
    from web import alta as mod_alta
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)

    def roto(*a, **k):
        raise TimeoutError("el PJ no contestó")
    monkeypatch.setattr(mod_alta.pj, "consultar_iue", roto)
    assert cliente.post("/alta/buscar", data=BUSCAR).status_code == 503
    assert _claves_de_topes(repo) == set(), "ni el tope por IP ni el cupo sin cuenta"
    assert "consultas_sin_cuenta" not in _metricas(repo)
    assert repo.escrito == []


def test_B563_con_el_pj_bueno_se_gastan_los_dos_topes_y_sube_la_metrica(montar, llave, monkeypatch):
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert cliente.post("/alta/buscar", data=BUSCAR).status_code == 200
    claves = _claves_de_topes(repo)
    assert topes.SIN_CUENTA_EXPEDIENTE in claves and any(k.startswith("consultas_pj:ip:") for k in claves)
    assert _metricas(repo).count("consultas_sin_cuenta") == 1


def test_B563_mirar_no_escribe_nada_y_gastar_si():
    import dobles
    from datetime import datetime
    ahora = datetime(2026, 10, 28, 12, 0, tzinfo=politicas.TZ)
    conn = dobles.ConexionFalsa()
    assert topes.mirar_consulta_sin_cuenta(conn, "h", topes.EXPEDIENTE, ahora) is None
    assert not [1 for sql, _ in conn.ejecutado if "insert" in sql]
    topes.gastar_consulta_sin_cuenta(conn, "h", topes.EXPEDIENTE, ahora)
    assert len([1 for sql, _ in conn.ejecutado if "insert into topes_por_hora" in sql]) == 2


def test_la_caratula_tapada_deja_dos_letras_de_cada_nombre_y_el_tipo_de_juicio():
    """para reconocer el expediente antes de dar el correo, sin mostrar quiénes son."""
    partes, tipo = textos.caratula_tapada("PÉREZ, ANA C/ HORNERO S.A. - DIVORCIO POR SOLA VOLUNTAD")
    assert partes == "PÉ···, AN··· contra HO··· S.A." and tipo == "DIVORCIO POR SOLA VOLUNTAD"
    assert "ÉREZ" not in partes and "NA" not in partes.split()[1]
    partes, tipo = textos.caratula_tapada("PÉREZ, ANA C/ HORNERO S.A. Daños y perjuicios.")
    assert tipo == "" and partes.startswith("PÉ···, AN··· contra HO··· S.A."), "sin « - » no se inventa el tipo"
    assert textos.caratula_tapada("") == ("", "")
    # «C/» y «c/» salen como «contra»
    assert textos.caratula_tapada("PÉREZ, ANA C/ SOSA, LUIS")[0] == "PÉ···, AN··· contra SO···, LU···"
    assert textos.caratula_tapada("PÉREZ, ANA c/ SOSA, LUIS")[0] == "PÉ···, AN··· contra SO···, LU···"

"""La carátula completa en la ficha de las páginas con token (bandeja 21/11/2026 16:32), y lo que R1 sigue
cuidando: que no salga en el título ni en las metas de la vista previa, ni en una página sin token, ni en un log, y
que no se guarde. La carátula es inventada (R5)."""
import logging
import re

import pytest

import dobles
import metricas
from tests.test_web import DECRETOS, fila, mov, montar  # noqa: F401
from web import app as mod_app
from worker import chequeo

CARATULA = ("INVENTADO EJEMPLO, ANA MARÍA Y OTROS C/ FICTICIO GÓMEZ, BETO ALBERTO - DAÑOS Y PERJUICIOS "
            "POR RESPONSABILIDAD EXTRACONTRACTUAL - PROCESO ORDINARIO")
# Desde B1319 «C/» sale subrayado como término del glosario; el resto de la carátula, igual.
CARATULA_HTML = CARATULA.replace(" C/ ", ' <a class="termino" href="#def-c">C/</a> ')


@pytest.fixture
def pj(monkeypatch):
    """El Poder Judicial de juguete: cuenta las consultas y contesta con la carátula, o falla."""
    estado = {"consultas": 0, "falla": False}

    def consultar(session, url, iue, timeout=None):
        estado["consultas"] += 1
        if estado["falla"]:
            raise TimeoutError("el PJ no contestó")
        return {"estado": "OK", "caratula": f"<b>{CARATULA}</b>", "movimientos": [], "pedidos": 1}

    monkeypatch.setattr(chequeo.pj, "consultar_iue", consultar)
    monkeypatch.setattr(mod_app.topes, "permitir_consulta", lambda conn: None)
    return estado


def _armar(montar):
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026"), mov("Alguacil")], decretos=DECRETOS)
    return cliente


def _texto(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.mark.parametrize("ruta", ["/v/tok", "/v/tok/decreto/3031/2026"])
def test_la_caratula_va_debajo_del_nombre_y_del_numero_y_antes_del_juzgado(montar, pj, ruta):
    html = _armar(montar).get(ruta).get_data(as_text=True)
    ficha = html[html.index('class="ficha'):]
    assert f'<p class="ficha__caratula">{CARATULA_HTML}</p>' in ficha, "entera, sin las marcas del Poder Judicial"
    assert ficha.index('class="iue"') < ficha.index("ficha__caratula") < ficha.index("ficha__juzgado")


def test_la_caratula_no_va_en_el_titulo_ni_en_las_metas_y_la_pagina_no_se_indexa(montar, pj):
    r = _armar(montar).get("/v/tok")
    html = r.get_data(as_text=True)
    assert CARATULA_HTML in html
    cabeza = html[:html.index("</head>")]
    assert "INVENTADO" not in cabeza, "el título, description, og:* y el JSON-LD arman la vista previa del enlace"
    for ld in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        assert "INVENTADO" not in ld
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow"


@pytest.mark.parametrize("ruta", ["/", "/faqs", "/privacidad", "/terminos", "/que-es", "/alta"])
def test_ninguna_pagina_sin_token_la_pide_ni_la_muestra(montar, pj, ruta):
    html = _armar(montar).get(ruta).get_data(as_text=True)
    assert "INVENTADO" not in html and pj["consultas"] == 0, ruta


def test_dentro_del_piso_entre_lecturas_se_pide_una_sola_vez(montar, pj):
    cliente = _armar(montar)
    for _ in range(3):
        assert CARATULA_HTML in cliente.get("/v/tok").get_data(as_text=True)
    assert pj["consultas"] == 1, "tres aperturas seguidas son una consulta, no tres"


def test_sin_respuesta_o_con_el_tope_global_la_ficha_no_muestra_nada_en_su_lugar(montar, pj, monkeypatch, caplog):
    pj["falla"] = True
    with caplog.at_level(logging.DEBUG):
        html = _armar(montar).get("/v/tok").get_data(as_text=True)
    assert 'class="ficha__caratula"' not in html and "ficha__juzgado" in html
    monkeypatch.setattr(mod_app.topes, "permitir_consulta", lambda conn: "tope")
    pj["falla"], pj["consultas"] = False, 0
    html = _armar(montar).get("/v/tok").get_data(as_text=True)
    assert 'class="ficha__caratula"' not in html and pj["consultas"] == 0, "con el tope alcanzado no se consulta"


def test_ni_la_pagina_ni_la_corrida_del_worker_la_escriben_en_un_log(montar, pj, monkeypatch, caplog):
    with caplog.at_level(logging.DEBUG):
        _armar(montar).get("/v/tok")
        conn = dobles.ConexionFalsa()
        monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear", lambda conn, limite, horas=None: [{"id": 1}])
        monkeypatch.setattr(chequeo, "procesar", lambda conn, session, exp, fecha: {
            "ok": 1, "abogados": ((), ()), "caratula": CARATULA})
        chequeo.correr(conn, None, 10, 0)
    assert metricas.WORKER_MS in dobles.contadas(conn)
    assert "INVENTADO" not in caplog.text


def test_la_lectura_en_vivo_la_trae_y_la_base_no_la_recibe(monkeypatch):
    """`procesar` la devuelve en memoria, como a los abogados; lo que se escribe no la lleva
    (`tests/test_chequeo.py::test_la_caratula_no_llega_al_repositorio` cuida lo segundo)."""
    from tests.test_chequeo import EXP, RepoFalso, respuesta
    repo = RepoFalso()
    monkeypatch.setattr(chequeo, "repo", repo)
    datos = {**respuesta([]), "caratula": CARATULA}
    monkeypatch.setattr(chequeo.pj, "consultar_iue", lambda s, u, i, timeout=None: datos)
    assert chequeo.procesar(dobles.ConexionFalsa(), None, EXP, EXP["ultimo_chequeo_at"].date(),
                            penalizar=False)["caratula"] == CARATULA
    assert "INVENTADO" not in repr(repo.recibido)

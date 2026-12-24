"""R8, medida 3: dejar de buscar un nombre y anotar otro cuenta como un cambio, y
el tope de cambios de la ventana frena las tres puertas (el bot, la página de
buscar y el alta por correo pasan por `activar_edictos`; «Corregir el nombre»,
por `cambiar_nombre_edictos`). Contra Postgres: la regla vive en la base."""
import pytest

import politicas
from bot import repositorio as repo
from bot import sesion
from tests.test_integracion import base  # noqa: F401

NOMBRES = [("Inventado", "Ana"), ("Ficticio", "Luis"), ("Imaginario", "Eva"), ("Supuesto", "Juan")]


@pytest.fixture
def con_limites(monkeypatch):
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    monkeypatch.setattr(politicas, "MAX_CAMBIOS_NOMBRE_EDICTOS", 2)


def _cuenta(conn):
    return conn.execute("insert into usuarios default values returning id").fetchone()[0]


def _cambios(conn, uid):
    return conn.execute("select count(*) from edictos_cambios_nombre where usuario_id = %s", (uid,)).fetchone()[0]


def _vigilados(conn, uid):
    return conn.execute("select count(*) from edictos_seguimientos where usuario_id = %s", (uid,)).fetchone()[0]


def test_borrar_y_anotar_cuenta_y_el_tercero_se_frena(base, con_limites):
    uid = _cuenta(base)
    seg = repo.activar_edictos(base, uid, *NOMBRES[0], True)
    assert _cambios(base, uid) == 0, "el primer nombre no es un cambio"
    for n, nombre in enumerate(NOMBRES[1:3], 1):
        repo.apagar_edictos(base, uid, seg)
        seg = repo.activar_edictos(base, uid, *nombre, False)
        assert _cambios(base, uid) == n
    repo.apagar_edictos(base, uid, seg)
    with pytest.raises(repo.TopeDeCambios):
        repo.activar_edictos(base, uid, *NOMBRES[3], False)
    assert _vigilados(base, uid) == 0 and _cambios(base, uid) == 2
    pendientes = base.execute("select count(*) from edictos_bajas_nombre where usuario_id = %s", (uid,)).fetchone()[0]
    assert pendientes == 1, "la baja que no se pudo cobrar sigue pendiente"


def test_la_puerta_compartida_del_bot_y_la_web_dice_el_tope(base, con_limites):
    uid = _cuenta(base)
    seg = repo.activar_edictos(base, uid, *NOMBRES[0], True)
    for nombre in NOMBRES[1:3]:
        repo.apagar_edictos(base, uid, seg)
        assert sesion.edictos_activar(base, repo, uid, *nombre) != sesion.ACTIVADO_TOPE_CAMBIOS
        seg = base.execute("select id from edictos_seguimientos where usuario_id = %s", (uid,)).fetchone()[0]
    repo.apagar_edictos(base, uid, seg)
    assert sesion.edictos_activar(base, repo, uid, *NOMBRES[3]) == sesion.ACTIVADO_TOPE_CAMBIOS
    texto = sesion.tope_de_cambios(base, repo, uid)
    assert texto.startswith("Ya cambiaste el nombre 2 veces")


def test_corregir_el_nombre_y_borrar_y_anotar_suman_al_mismo_tope(base, con_limites):
    uid = _cuenta(base)
    seg = repo.activar_edictos(base, uid, *NOMBRES[0], True)
    repo.cambiar_nombre_edictos(base, seg, *NOMBRES[1], True)
    repo.apagar_edictos(base, uid, seg)
    seg = repo.activar_edictos(base, uid, *NOMBRES[2], False)
    assert _cambios(base, uid) == 2
    repo.apagar_edictos(base, uid, seg)
    with pytest.raises(repo.TopeDeCambios):
        repo.activar_edictos(base, uid, *NOMBRES[3], False)


def test_borrar_sin_anotar_otro_no_gasta_un_cambio(base, con_limites):
    uid = _cuenta(base)
    a = repo.activar_edictos(base, uid, *NOMBRES[0], True)
    repo.activar_edictos(base, uid, *NOMBRES[1], False)
    repo.apagar_edictos(base, uid, a)
    assert _cambios(base, uid) == 0


def test_una_baja_de_otra_cuenta_no_cuenta(base, con_limites):
    una, otra = _cuenta(base), _cuenta(base)
    seg = repo.activar_edictos(base, una, *NOMBRES[0], True)
    repo.apagar_edictos(base, una, seg)
    repo.activar_edictos(base, otra, *NOMBRES[1], True)
    assert _cambios(base, otra) == 0


def test_la_baja_no_guarda_el_nombre(base):
    columnas = {f[0] for f in base.execute(
        "select column_name from information_schema.columns where table_name = 'edictos_bajas_nombre'")}
    assert columnas == {"usuario_id", "borrado_at"}


def test_la_pagina_de_vigilar_muestra_el_tope_y_no_dice_que_vigila(monkeypatch):
    """La puerta web: con el tope, la página lo dice con su fecha y con 409."""
    from tests import test_vigilar_nombre_web as tv
    import textos
    gen = tv.web.__wrapped__(monkeypatch)
    c, estado = gen
    estado["resultado"] = sesion.ACTIVADO_TOPE_CAMBIOS
    monkeypatch.setattr(sesion, "tope_de_cambios", lambda conn, r, uid: "Ya cambiaste el nombre 2 veces. TOPE")
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "mamá"})
    assert r.status_code == 409
    html = r.get_data(as_text=True)
    assert "TOPE" in html and textos.EDICTOS_WEB_TOPE_TITULO in html
    assert textos.EDICTOS_WEB_VIGILAR_PARA_DEJAR not in html.replace("&#39;", "'")


def test_el_bot_dice_el_tope_al_confirmar_otro_nombre(base, con_limites):
    """La puerta del bot: el «sí» de buscar otro nombre, con el tope gastado."""
    uid = _cuenta(base)
    seg = repo.activar_edictos(base, uid, *NOMBRES[0], True)
    for nombre in NOMBRES[1:3]:
        repo.apagar_edictos(base, uid, seg)
        seg = repo.activar_edictos(base, uid, *nombre, False)
    repo.apagar_edictos(base, uid, seg)
    repo.guardar_estado(base, uid, eligiendo=sesion.EDICTOS_CONFIRMAR,
                        eligiendo_arg='{"apellidos": "Supuesto", "nombres": "Juan", "alias": "tio"}')
    r = sesion.responder(base, repo, uid, "SI", lambda iue: None, explicito=True)
    assert "Ya cambiaste el nombre 2 veces" in r
    assert _vigilados(base, uid) == 0

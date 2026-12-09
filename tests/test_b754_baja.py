"""Borrar todo dice que el juicio sigue, a quién preguntar desde ahí, el número de cada expediente y las audiencias que
vienen, antes del botón (la lista sin mirar, situación 10).

Después de borrar no hay quien le avise ni dónde ver el número: lo que se pierde se muestra antes. En la página del
correo va la IUE, porque cuelga del token; en Telegram no, porque la IUE no viaja por ningún canal. Ninguno afirma qué
pasa con las notificaciones del juzgado ni con los plazos (efecto procesal, espera al responsable).
"""
import html
import re
from datetime import date, time

import audiencias_db
import textos
from bot import sesion
from tests.test_bot import RepoFalso, responder, sus
from tests.test_integracion import IUE, _borrar_hasta_el_correo, base  # noqa: F401  (fixture)

JUICIO = "No se puede deshacer. Tu juicio sigue igual: solo dejás de recibir avisos."  # B933
PIE = ("Anotalas: después de borrar no te las recordamos, y si alguna cambia no te avisamos. Confirmalas con tu "
       "abogado o en el juzgado.")
AUDIENCIA = {"alias": "divorcio", "iue": IUE, "fecha": date(2099, 12, 1), "hora": time(10, 30), "anio_inferido": False,
             "decreto_fecha": date(2099, 10, 1)}
# Desde B933, los derechos van en una línea con el enlace a /privacidad, después de las salidas.
DERECHOS = "Tus derechos sobre tus datos"
# Con el número desde B901: es con lo que la persona pregunta por la audiencia después de borrar.
LINEA = f"divorcio ({IUE}): martes 1 de diciembre de 2099 a las 10:30 (según la resolución del 01/10/2099)"


def _plano(texto):
    """Sin los cortes de línea del medio ni las etiquetas: la frase, tal como se lee."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", texto)).split())


# ------------------------------------------------- Telegram

def test_telegram_dice_que_el_juicio_sigue_y_a_quien_preguntar():
    r = _plano(responder(RepoFalso(activas=[sus(1, "divorcio")]), "borrar todo"))
    assert JUICIO in r


def test_telegram_lista_las_audiencias_que_vienen_con_el_numero_fuera_de_la_primera_linea(monkeypatch):
    monkeypatch.setattr(audiencias_db, "del_usuario", lambda conn, uid, hoy: [AUDIENCIA])
    r = _plano(responder(RepoFalso(activas=[sus(1, "divorcio")]), "borrar todo"))
    assert (JUICIO + " Las audiencias que tenemos registradas: " + _plano(textos.VINETA) + " " + LINEA + " " + PIE
            + " Si solo querés dejar de seguir un expediente") in r
    assert r.index(PIE) < r.index(DERECHOS)
    crudo = str(responder(RepoFalso(activas=[sus(1, "divorcio")]), "borrar todo"))
    assert IUE not in crudo.split("\n", 1)[0], "B901: el número va en el cuerpo, no en la primera línea"


def test_telegram_sin_audiencias_no_queda_el_titulo_ni_el_hueco(monkeypatch):
    monkeypatch.setattr(audiencias_db, "del_usuario", lambda conn, uid, hoy: [])
    crudo = responder(RepoFalso(activas=[sus(1, "divorcio")]), "borrar todo")
    assert textos.BORRAR_AUDIENCIAS_TITULO not in crudo and "Anotalas" not in crudo
    assert "\n\n\n" not in str(crudo)


def test_telegram_pide_las_audiencias_de_hoy_en_adelante(monkeypatch):
    pedidos = []
    monkeypatch.setattr(audiencias_db, "del_usuario", lambda conn, uid, hoy: pedidos.append((uid, hoy)) or [])
    responder(RepoFalso(activas=[sus(1, "divorcio")]), "borrar todo")
    assert pedidos == [(1, sesion._hoy())]


def test_no_afirma_las_notificaciones_ni_los_plazos():
    for texto in (textos.BORRAR_CUERPO, textos.BOT_BORRAR_CONFIRMAR, textos.BORRAR_AUDIENCIAS_PIE,
                  textos.BORRAR_EXPEDIENTES_POR_QUE):
        bajo = texto.lower()
        assert "notifica" not in bajo and "plazo" not in bajo


# ------------------------------------------------- la página del correo, contra Postgres real

def _pagina(base, monkeypatch, con_audiencia):
    cliente, usuario, _, enlace = _borrar_hasta_el_correo(base, monkeypatch)
    alias, exp = base.execute("select alias, expediente_id from suscripciones where usuario_id = %s",
                              (usuario,)).fetchone()
    if con_audiencia:
        base.execute("insert into audiencias (expediente_id, fecha, hora, decreto_fecha, uid) values "
                     "(%s, '2099-12-01', '10:30', '2099-10-01', 'uid-inventado-b754')", (exp,))
    r = cliente.get(enlace)
    assert r.status_code == 200
    return alias, r.get_data(as_text=True), usuario


def test_la_pagina_lista_cada_expediente_con_su_numero_antes_del_boton(base, monkeypatch):
    alias, pagina, usuario = _pagina(base, monkeypatch, con_audiencia=False)
    plano = _plano(pagina)
    assert (JUICIO + " Antes de borrar, anotá el número de tus expedientes Con ese número y tu "
            "cédula podés preguntar en el juzgado cómo sigue tu juicio. Después de borrar no te lo podemos mostrar. "
            f"«{alias}»: {IUE} {DERECHOS} Sí, borrá todo") in plano
    assert f"<li>«{html.escape(alias, quote=False)}»: {IUE}</li>" in pagina.replace("&#34;", '"')
    # Abrir no borra: la lista es lo que se muestra, no lo que se ejecuta.
    assert base.execute("select count(*) from usuarios where id = %s", (usuario,)).fetchone()[0] == 1


def test_la_pagina_lista_las_audiencias_que_vienen(base, monkeypatch):
    alias, pagina, _ = _pagina(base, monkeypatch, con_audiencia=True)
    plano = _plano(pagina)
    assert (f"«{alias}»: {IUE} Las audiencias que tenemos registradas {alias} ({IUE}): martes 1 de diciembre de 2099 a las "
            f"10:30 (según la resolución del 01/10/2099) {PIE} {DERECHOS} Sí, borrá todo") in plano


def test_la_pagina_sin_audiencias_no_lleva_su_titulo(base, monkeypatch):
    _, pagina, _ = _pagina(base, monkeypatch, con_audiencia=False)
    assert textos.BORRAR_AUDIENCIAS_TITULO not in pagina and "Anotalas" not in pagina

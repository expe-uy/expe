"""El recorrido de punta a punta de una cuenta SOLO-CORREO (B435, 21/10/2026).

Es el guion repetible que pidió el chat de decisiones antes de prender el correo en
el lanzamiento: una persona que no tiene Telegram se da de alta por la web, verifica
su dirección, recibe el aviso de un movimiento, y se da de baja o borra todo. Corre
contra Postgres real, con el cliente HTTP de la app y el transporte de correo
FALSO, que guarda cada mensaje que habría salido: así el guion lee los enlaces de
los correos tal como los leería la persona.

CON LAS PUERTAS PRENDIDAS A PROPÓSITO: `ALTA_WEB_ACTIVA` está apagada en producción
y acá se enciende solo para este recorrido (monkeypatch). Lo que el guion NO
verifica, dicho: que SES entregue el correo, y el recorrido de edictos por correo
(que depende del archivo de publicaciones y del rastreo); lo primero es de la
infraestructura y se prueba con el primer envío real, lo segundo va en su propio
guion.

Se salta si no hay Postgres, igual que `test_integracion.py`.
"""
from worker import reglas
import re
from datetime import datetime

import pytest

import politicas
from sender import envio as sender_envio
from sender import transporte
from tests.test_integracion import IUE, base  # noqa: F401  (la fixture y las constantes)
from tests.test_integracion import DSN
from web import alta as mod_alta
from web import app as mod_app
from worker import chequeo
from worker import repositorio as worker_repo

EMAIL = "persona@ejemplo.uy"
REMITENTE = "avisos@ej.uy"
BASE_URL = "https://ej.uy"

HISTORIAL = [
    {"fecha": "01/02/2026", "tipo": "Mesa De Giro", "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"},
    {"fecha": "05/02/2026", "tipo": "Decreto", "decreto": "11/2026", "sede": "Jdo.Ldo. Ejemplo 2ºT"},
]
def _hoy():
    """La fecha de cuando corre el paso, no de cuando se importó el módulo: una suite que cruza la medianoche dejaba el
    movimiento «de hoy» con fecha de ayer para el worker, y no salía el aviso."""
    from datetime import datetime
    return datetime.now(politicas.TZ).date()


def _nuevo(hoy):
    return {"fecha": f"{hoy:%d/%m/%Y}", "tipo": "Decreto", "decreto": "88/2026", "sede": "Jdo.Ldo. Ejemplo 2ºT"}


def _respuesta(movs):
    return {"estado": reglas.ESTADO_OK, "iue_consultada": IUE,
            "caratula": "PEREZ, XXXX C/ GOMEZ, YYYY - CAUTELAR", "movimientos": movs}


@pytest.fixture
def recorrido(base, monkeypatch):
    """(cliente HTTP, transporte falso, conexión) con las puertas prendidas."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(mod_alta.pj, "consultar_iue",
                        lambda s, u, iue, timeout=None: _respuesta(HISTORIAL))
    falso = transporte.TransporteFalso()
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=falso,
                            remitente=REMITENTE, base_url=BASE_URL)
    app.config["TESTING"] = True
    return app.test_client(), falso, base


def _cuerpo(mensaje):
    return mensaje.get_content()


def _enlace(mensaje, ruta):
    """El primer enlace del correo que apunta a `ruta` (`/b/`, `/alta/verificar/`...)."""
    m = re.search(re.escape(BASE_URL) + r"(" + re.escape(ruta) + r"[A-Za-z0-9_\-]+)", _cuerpo(mensaje))
    assert m, f"el correo no trae un enlace a {ruta}: {_cuerpo(mensaje)[:300]}"
    return m.group(1)


def _dar_de_alta(cliente, falso, conn):
    """Pasos 1 a 4: pedir, abrir el enlace, buscar y confirmar. Devuelve el usuario."""
    r = cliente.post("/alta", data={"email": EMAIL, "iue": IUE, "desde": "0"})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    assert len(falso.enviados) == 1, "sale un solo correo, el de verificación"
    verificacion = falso.enviados[0]
    assert verificacion["To"] == EMAIL
    # NADA se escribió en las tablas reales hasta verificar, y el correo no lleva
    # el número (la carátula nunca sale, R1)
    assert conn_cuenta(conn, "usuarios") == 0
    assert IUE not in _cuerpo(verificacion) and "PEREZ" not in _cuerpo(verificacion)
    ruta = _enlace(verificacion, "/alta/verificar/")

    # el GET solo muestra el botón: un escáner de correo no suscribe a nadie
    assert cliente.get(ruta).status_code == 200
    assert conn_cuenta(conn, "usuarios") == 0
    # la búsqueda es el POST, y recién ahí se pregunta si lo reconoce
    buscar = cliente.post(ruta + "/buscar")
    assert buscar.status_code == 200
    # confirmar
    confirmado = cliente.post(ruta)
    assert confirmado.status_code == 200, confirmado.get_data(as_text=True)[:300]


def conn_cuenta(conn, tabla):
    return conn.execute(f"select count(*) from {tabla}").fetchone()[0]


def _aviso_de_un_movimiento(conn, falso, monkeypatch):
    """Segunda corrida con un decreto nuevo y una pasada del sender."""
    hoy = _hoy()
    monkeypatch.setattr(chequeo.pj, "consultar_iue",
                        lambda s, u, iue, timeout=None: _respuesta(HISTORIAL + [_nuevo(hoy)]))
    # pasa el tiempo: el alta acaba de consultar y el worker espera su intervalo
    conn.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    exp = worker_repo.expedientes_a_chequear(conn)[0]
    r = chequeo.procesar(conn, None, exp, hoy)
    assert r["encolados"] == 1, r
    sender_envio.correr(conn, {"email": falso}, BASE_URL, REMITENTE, 50)


def test_alta_solo_por_correo_de_punta_a_punta(recorrido, monkeypatch):
    cliente, falso, conn = recorrido
    _dar_de_alta(cliente, falso, conn)

    # la cuenta quedó con un destino de CORREO verificado y ninguno de Telegram
    destinos = conn.execute("select tipo, verificado_at is not null from destinos").fetchall()
    assert destinos == [("email", True)]
    assert conn_cuenta(conn, "suscripciones") == 1
    assert conn.execute("select activa from suscripciones").fetchone()[0] is True

    antes = len(falso.enviados)
    _aviso_de_un_movimiento(conn, falso, monkeypatch)
    avisos = falso.enviados[antes:]
    # la bienvenida (si salió en el acto) no cuenta; el aviso del decreto sí
    aviso = [m for m in avisos if "/b/" in _cuerpo(m) and "88/2026" not in m["Subject"]]
    assert aviso, "salió un aviso de movimiento por correo"
    aviso = aviso[-1]
    # R1: ni el asunto ni el cuerpo llevan la carátula; el número va en el cuerpo y nunca en el asunto ni la primera línea (B901)
    for lugar in (aviso["Subject"], _cuerpo(aviso)):
        assert "PEREZ" not in lugar and "GOMEZ" not in lugar
    assert IUE not in aviso["Subject"] and IUE not in _cuerpo(aviso).split("\n", 1)[0]
    assert f"Número de expediente: {IUE}" in _cuerpo(aviso)
    # trae el enlace al expediente y las dos salidas, y la baja de un clic
    token = _enlace(aviso, "/v/").split("/")[-1]
    assert aviso["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    ruta_baja = _enlace(aviso, "/b/")

    # el enlace al expediente abre con el token del correo
    assert cliente.get(f"/v/{token}").status_code == 200

    # BAJA: el GET muestra (y debajo ofrece borrar todo), el POST ejecuta
    pagina_baja = cliente.get(ruta_baja)
    assert pagina_baja.status_code == 200
    assert f'action="{ruta_baja}/borrar"' in pagina_baja.get_data(as_text=True), \
        "la página de baja ofrece borrar todo, que no tiene otra puerta por correo"
    assert conn.execute("select activa from suscripciones").fetchone()[0] is True
    assert cliente.post(ruta_baja).status_code == 200
    assert conn.execute("select activa from suscripciones").fetchone()[0] is False


def test_borrar_todo_desde_el_correo_pide_confirmacion_y_borra_en_cascada(recorrido, monkeypatch):
    cliente, falso, conn = recorrido
    _dar_de_alta(cliente, falso, conn)
    _aviso_de_un_movimiento(conn, falso, monkeypatch)
    aviso = [m for m in falso.enviados if "/b/" in _cuerpo(m)][-1]
    ruta_baja = _enlace(aviso, "/b/")

    antes = len(falso.enviados)
    # PEDIR NO BORRA: encola un correo que confirma desde la casilla de hoy
    r = cliente.post(ruta_baja + "/borrar")
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    assert conn_cuenta(conn, "usuarios") == 1, "pedir borrar no borra"
    confirmacion = falso.enviados[antes:]
    assert confirmacion, "salió el correo de confirmación"
    ruta_borrar = _enlace(confirmacion[-1], "/borrar/")

    # el GET muestra y no ejecuta; el POST borra todo, con la cascada
    assert cliente.get(ruta_borrar).status_code == 200
    assert conn_cuenta(conn, "usuarios") == 1
    assert cliente.post(ruta_borrar).status_code == 200
    for tabla in ("usuarios", "destinos", "suscripciones", "tokens", "envios"):
        assert conn_cuenta(conn, tabla) == 0, f"quedaron filas en {tabla}"
    # el enlace usado ya no existe
    assert cliente.get(ruta_borrar).status_code == 404

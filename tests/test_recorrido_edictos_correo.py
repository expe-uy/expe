"""El recorrido de EDICTOS de una cuenta SOLO-CORREO, de punta a punta (B438, 23/10/2026).

Es la segunda mitad del guion que pidió el chat de decisiones antes de prender el correo (la primera es
`test_recorrido_correo.py`: alta, verificación, aviso de movimiento, baja). Una sola cuenta, sin Telegram, que
busca un nombre: la tanda lo encuentra en una publicación INVENTADA (`edictos_inventados`, R5) escrita en disco, el
aviso sale por el transporte de CORREO, la persona abre la página `/e/<token>` con el enlace del correo, sigue el
expediente desde el edicto, apaga y borra todo.

Corre contra Postgres real, con el cliente HTTP de la app y el transporte de correo FALSO. Se salta sin Postgres.

LO QUE NO VERIFICA, dicho: que SES entregue el correo (infraestructura, se prueba con el primer envío real), la lectura
en vivo de una publicación que ya rotó (`test_edictos_forzados.py`) ni la consulta `/pj` del juzgado (el Poder Judicial
es el único borde que se sustituye en las pruebas, y acá no se le pide nada)."""

import re
from datetime import date

import pytest

import edictos
import edictos_inventados as inventada
import politicas
import tanda_edictos
import textos
from bot import repositorio as bot_repo
from sender import edictos as sender_edictos
from sender import transporte
from tests.test_integracion import DSN, base  # noqa: F401  (la fixture)
from tests.test_integracion import _completar_ventana
from web import alta as mod_alta
from web import app as mod_app
from sender.transporte import con_marca

REMITENTE = "avisos@ej.uy"
BASE_URL = "https://ej.uy"
HOY = date(2099, 9, 5)


def _enlace(mensaje, ruta):
    m = re.search(re.escape(BASE_URL) + r"(" + re.escape(ruta) + r"[A-Za-z0-9_\-]+)", mensaje.get_content())
    assert m, f"el correo no trae un enlace a {ruta}: {mensaje.get_content()[:400]}"
    return m.group(1)


@pytest.fixture
def recorrido(base, tmp_path, monkeypatch):
    """(cliente HTTP, transporte falso, conexión, carpeta del archivo, usuario) con la publicación inventada en disco."""
    carpeta = tmp_path / "edictos"
    inventada.escribir(carpeta)
    monkeypatch.setenv("EDICTOS_ARCHIVO", str(carpeta))
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True, raising=False)
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    conn = base
    # UNA SOLA CUENTA, SOLO-CORREO: ningún destino de Telegram
    usuario_id = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'email', 'persona@ejemplo.uy', now())", (usuario_id,))
    # la publicación inventada, leída, dentro de la ventana
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes) values (%s, 'leida', %s, 1)",
                 (inventada.FECHA, inventada.PUBLICACION))
    _completar_ventana(conn, HOY, 10)
    falso = transporte.TransporteFalso()
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=falso,
                            remitente=REMITENTE, base_url=BASE_URL)
    app.config["TESTING"] = True
    return app.test_client(), falso, conn, carpeta, usuario_id


def _leer(fecha):
    return edictos.entradas_de_pdf(inventada.pdf()) if fecha == inventada.FECHA else []


def test_recorrido_de_edictos_por_correo_de_una_sola_cuenta(recorrido, monkeypatch):
    cliente, falso, conn, carpeta, usuario_id = recorrido
    apellidos, nombres = inventada.APELLIDOS, inventada.NOMBRES

    # 1. la persona vigila un nombre (con la búsqueda hacia atrás) y la tanda lo encuentra
    seguimiento = bot_repo.activar_edictos(conn, usuario_id, apellidos, nombres, True, alias="mamá")
    cuenta = tanda_edictos.correr(conn, HOY, _leer)
    assert cuenta["rastreos"] == 1, "\n".join(f"{k}={v}" for k, v in sorted(cuenta.items()))
    avisos = conn.execute("select seguimiento_id, publicaciones, motivo from edictos_avisos"
                          " where usuario_id = %s", (usuario_id,)).fetchall()
    assert avisos == [(seguimiento, [inventada.PUBLICACION], "rastreo")], avisos

    # 2. el aviso sale por el transporte de CORREO, sin nombrar a nadie ni el expediente (R1, R8). «Edicto» sí puede
    # ir en el asunto: decidido: «Que diga edicto», sabiendo que se ve con la pantalla bloqueada.
    r = sender_edictos.correr(conn, None, BASE_URL, transporte_correo=falso, remitente=REMITENTE)
    assert r == {"enviado": 1}, r
    assert len(falso.enviados) == 1
    correo = falso.enviados[0]
    assert correo["To"] == "persona@ejemplo.uy"
    asunto, cuerpo = correo["Subject"], correo.get_content()
    assert asunto == con_marca(textos.EDICTOS_ASUNTO_NOMBRE), asunto
    for prohibido in ("juzgado", "Juzgado", "expediente", "«", inventada.IUE):
        assert prohibido not in asunto, asunto
    assert not any(c.isdigit() for c in asunto), asunto
    for secreto in (inventada.IUE, "RODRIGUEZ", "Rodríguez", "SILVA", "MARIA"):
        assert secreto not in cuerpo, f"el correo trae {secreto!r}: {cuerpo[:300]}"
    # B27: y el pie lleva el enlace a la página de la cuenta, con un token que dura por lo menos una semana
    assert "/m/" not in cuerpo and "Ver todos tus expedientes" not in cuerpo   # B651: sale de todos los avisos
    pagina = _enlace(correo, "/e/")

    # 3. la persona abre la página con el enlace del correo: primero «buscando», después el resultado
    abierta = cliente.get(pagina)
    assert abierta.status_code == 200, abierta.get_data(as_text=True)[:300]
    assert "RODRIGUEZ" not in abierta.get_data(as_text=True), "la primera pantalla no trae el nombre"
    token = pagina.rsplit("/", 1)[1]
    resultado = None
    for _ in range(60):
        sondeo = cliente.get(f"/e/{token}/buscar")
        assert sondeo.status_code == 200, sondeo.get_data(as_text=True)[:300]
        datos = sondeo.get_json()
        if datos["listo"]:
            resultado = datos["html"]
            break
    assert resultado is not None, "la búsqueda no terminó"
    # LA PÁGINA SÍ MUESTRA el texto del edicto (con su número de expediente): es lo que permite distinguir un homónimo
    # (R8, extensión). Lo que no puede llevarlo es el correo ni la dirección de las acciones.
    assert "RODRIGUEZ" in resultado, "la página muestra el edicto encontrado"
    formularios = re.findall(r'action="(/e/' + re.escape(token) + r'/seguir/[^"]+)"', resultado)
    assert formularios, f"la página no ofrece seguir el expediente: {resultado[:600]}"
    assert inventada.IUE not in "".join(formularios), "la IUE no va en la dirección"

    # 4. sigue el expediente DESDE EL EDICTO
    monkeypatch.setattr(mod_alta.pj, "consultar_iue",
                        lambda s, u, iue, timeout=None: {"estado": "DATOS DEL EXPEDIENTE", "iue_consultada": iue,
                                                         "caratula": "", "movimientos": []})
    seguido = cliente.post(formularios[0])
    assert seguido.status_code in (200, 302), seguido.get_data(as_text=True)[:300]
    assert conn.execute("select count(*) from suscripciones where usuario_id = %s and activa",
                        (usuario_id,)).fetchone()[0] == 1

    # 5. apaga: no queda ningún nombre vigilado y la tanda ya no mira
    apagado = cliente.post(f"/e/{token}/apagar")
    assert apagado.status_code in (200, 302), apagado.get_data(as_text=True)[:300]
    assert conn.execute("select count(*) from edictos_seguimientos where usuario_id = %s",
                        (usuario_id,)).fetchone()[0] == 0

    # 6. borra todo: la cuenta, sus avisos, sus tokens y sus suscripciones desaparecen
    bot_repo.borrar_todo(conn, usuario_id)
    for tabla in ("usuarios", "destinos", "suscripciones", "edictos_seguimientos", "edictos_avisos"):
        columna = "id" if tabla == "usuarios" else "usuario_id"
        assert conn.execute(f"select count(*) from {tabla} where {columna} = %s",
                            (usuario_id,)).fetchone()[0] == 0, tabla


def test_una_cuenta_solo_correo_que_sigue_un_expediente_recibe_el_aviso_de_edictos_por_correo(base, tmp_path):
    """B438: el OTRO camino a un edicto —por el expediente que la persona sigue (B269)— también llegaba solo a Telegram. Una
    cuenta solo-correo con un expediente seguido no recibía ningún aviso de la búsqueda hacia atrás."""
    from tests.test_integracion import _alta, _archivo_de_un_anio
    conn = base
    hoy = date(2099, 6, 1)
    sus = _alta(conn)
    _archivo_de_un_anio(conn, tmp_path, hoy)
    cuenta = tanda_edictos.correr_iues(conn, hoy, tmp_path)
    assert cuenta["rastreos"] == 1 and cuenta["avisos"] == 1 and cuenta["sin_destino"] == 0, cuenta
    tipo = conn.execute("select d.tipo from edictos_avisos a join destinos d on d.id = a.destino_id").fetchone()[0]
    assert tipo == "email"


def test_con_telegram_y_correo_el_aviso_va_por_telegram(base, tmp_path):
    """La preferencia no cambia para quien ya recibía por Telegram: si hay los dos destinos, sale por Telegram."""
    from tests.test_integracion import _alta, _archivo_de_un_anio
    conn = base
    hoy = date(2099, 6, 1)
    sus = _alta(conn)
    usuario = conn.execute("select id from usuarios").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'telegram', 'c1', now())",
                 (usuario,))
    _archivo_de_un_anio(conn, tmp_path, hoy)
    tanda_edictos.correr_iues(conn, hoy, tmp_path)
    assert conn.execute("select d.tipo from edictos_avisos a join destinos d on d.id = a.destino_id"
                        ).fetchone()[0] == "telegram"

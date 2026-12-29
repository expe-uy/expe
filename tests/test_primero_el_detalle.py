"""Quien encontró un edicto con su nombre en la web confirma la dirección, le
llega el edicto sin que se busque nada, y recién ahí decide si quiere avisos.

Contra Postgres real, con la publicación INVENTADA (R5) y el transporte de correo falso. La búsqueda que la web lanza en
otro proceso se corre acá en el mismo: es la misma función (`tanda_edictos.buscar_pedidas`) con su despacho. Se salta sin
Postgres."""

import re
from datetime import datetime

import pytest

import edictos_inventados as inventada
import politicas
import tanda_edictos
import textos
from sender import envio
from tests.test_integracion import DSN, base  # noqa: F401 (la fixture)
from tests.test_integracion import _completar_ventana
from tests.test_recorrido_edictos_correo import BASE_URL, HOY, REMITENTE, _leer
from sender import transporte
from web import app as mod_app
from sender.transporte import con_marca

EMAIL = "persona@ejemplo.uy"
NOMBRE = {"apellidos": inventada.APELLIDOS, "nombres": inventada.NOMBRES}


@pytest.fixture
def web(base, tmp_path, monkeypatch):
    """(cliente HTTP, transporte falso, conexión, cuántas veces se lanzó la búsqueda)."""
    carpeta = tmp_path / "edictos"
    inventada.escribir(carpeta)
    monkeypatch.setenv("EDICTOS_ARCHIVO", str(carpeta))
    monkeypatch.setenv("BASE_URL", BASE_URL)
    monkeypatch.setenv("REMITENTE", REMITENTE)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True, raising=False)
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    conn = base
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes) values (%s, 'leida', %s, 1)",
                 (inventada.FECHA, inventada.PUBLICACION))
    _completar_ventana(conn, HOY, 10)
    # La web mira la ventana contra el día de hoy y la publicación inventada es de otra fecha.
    from bot import repositorio as bot_repo
    monkeypatch.setattr(bot_repo, "ventana_edictos_cubierta", lambda c, hoy: True)
    falso = transporte.TransporteFalso()
    monkeypatch.setattr(envio, "_transportes_de_entorno", lambda: {"email": falso})
    # El precomputado del archivo no es lo que se prueba acá: se lee la publicación inventada directo.
    monkeypatch.setattr(tanda_edictos, "leer_del_archivo", lambda carpeta: _leer)
    lanzadas = []

    def lanzar():
        lanzadas.append(1)
        tanda_edictos.buscar_pedidas(DSN, ahora=datetime(HOY.year, HOY.month, HOY.day, 12, tzinfo=politicas.TZ))
        return True

    monkeypatch.setattr(tanda_edictos, "disparar_busqueda", lanzar)
    en_el_momento = tanda_edictos.buscar_en_el_momento
    monkeypatch.setattr(tanda_edictos, "buscar_en_el_momento", lambda conn, seg_id: en_el_momento(
        conn, seg_id, datetime(HOY.year, HOY.month, HOY.day, 12, tzinfo=politicas.TZ)))
    app = mod_app.crear_app(dsn=DSN, sesion_pj=object(), transporte=falso, remitente=REMITENTE, base_url=BASE_URL)
    app.config["TESTING"] = True
    return app.test_client(), falso, conn, lanzadas


def _enlace(texto, ruta):
    m = re.search(re.escape(BASE_URL) + "(" + ruta + ")", texto)
    assert m, texto
    return m.group(1)


def _pedir(cliente, falso, hay=True):
    """El formulario del resultado; devuelve (correo de verificación, su ruta)."""
    antes = len(falso.enviados)
    r = cliente.post("/edictos/alta", data={"email": EMAIL, **NOMBRE, "desde": "0", **({"hay": "1"} if hay else {})})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert len(falso.enviados) == antes + 1
    correo = falso.enviados[-1]
    return correo, _enlace(correo.get_body(("plain",)).get_content(), r"/edictos/alta/verificar/[\w-]+(?:/detalle)?")


def _plano(correo):
    return correo.get_body(("plain",)).get_content()


def _solo_busqueda(conn):
    return [f[0] for f in conn.execute("select solo_busqueda from edictos_seguimientos order by id").fetchall()]


def _sin_nombre_ni_marcador(correo):
    todo = correo["Subject"] + correo.as_string() + _plano(correo)
    for secreto in ("RODRIGUEZ", "Rodríguez", "SILVA", inventada.IUE, "nombre 1", "{", ):
        assert secreto not in correo["Subject"] + _plano(correo), secreto
    assert "nombre 1" not in todo


def test_una_direccion_mal_escrita_no_pierde_el_primero_el_detalle(web):
    cliente, falso, conn, _ = web
    r = cliente.post("/edictos/alta", data={"email": "mal", **NOMBRE, "desde": "0", "hay": "1"})
    assert r.status_code == 400 and 'name="hay" value="1"' in r.get_data(as_text=True)


def _entrar(cliente, ruta):
    """Entra por el enlace del correo y devuelve (la dirección de la cuenta, su página)."""
    assert "data-confirmar-solo" in cliente.get(ruta).get_data(as_text=True)
    r = cliente.post(ruta)
    assert r.status_code == 303, r.get_data(as_text=True)
    cuenta = r.headers["Location"]
    return cuenta.split("?")[0], cliente.get(cuenta).get_data(as_text=True)


def test_un_solo_correo_y_el_edicto_esta_en_la_cuenta(web):
    """El recorrido entero: el adelanto, el correo, y la cuenta con el edicto ya adentro. Ningún otro correo."""
    cliente, falso, conn, lanzadas = web
    correo, ruta = _pedir(cliente, falso)
    assert correo["Subject"] == con_marca(textos.ASUNTO_VERIFICACION_EDICTO) and ruta.endswith("/detalle")
    assert textos.VERIFICACION_EDICTO in " ".join(_plano(correo).split())
    _sin_nombre_ni_marcador(correo)
    assert f">{textos.ENTRAR_A_MI_CUENTA}</a>" in correo.get_body(("html",)).get_content()

    cliente.get(ruta)
    assert _solo_busqueda(conn) == [] and conn.execute("select count(*) from usuarios").fetchone()[0] == 0, "abrirlo no hace nada"

    cuenta, pagina = _entrar(cliente, ruta)
    assert cuenta.endswith("/edictos") and len(falso.enviados) == 1 and lanzadas == []
    assert _solo_busqueda(conn) == [True], "sin el «sí» no se sigue buscando"
    assert conn.execute("select count(*) from edictos_avisos where estado = 'pendiente'").fetchone()[0] == 0, "el sender no tiene qué mandar"
    ficha = re.search(r'href="(/e/[\w-]+)">\s*' + textos.CUENTA_EDICTO_VER, pagina).group(1)
    assert cliente.get(ficha).status_code == 200
    # Una sola tarjeta por nombre, con todo adentro.
    assert textos.CUENTA_EDICTO_AVISAR in pagina and textos.CORREO_ENLACE_BORRAR_NOMBRE in pagina
    assert pagina.count('class="cabezal"') == 1 and textos.CUENTA_EDICTO_BUSQUEDA in pagina

    seg = conn.execute("select id from edictos_seguimientos").fetchone()[0]
    despues = cliente.post(cuenta.replace("/edictos", "/edicto/avisar"), data={"edicto": seg}).get_data(as_text=True)
    assert _solo_busqueda(conn) == [False] and textos.CUENTA_LISTO["nombre"] in despues
    assert textos.CUENTA_EDICTO_AVISAR not in despues and despues.count('class="cabezal"') == 1


def test_pedir_el_mismo_nombre_otra_vez_no_lo_duplica(web):
    cliente, falso, conn, _ = web
    _entrar(cliente, _pedir(cliente, falso)[1])
    _, pagina = _entrar(cliente, _pedir(cliente, falso)[1])
    assert _solo_busqueda(conn) == [True] and textos.CUENTA_EDICTO_VER in pagina


def test_sin_edicto_encontrado_se_sigue_buscando(web):
    cliente, falso, conn, _ = web
    _, ruta = _pedir(cliente, falso, hay=False)
    assert not ruta.endswith("/detalle")
    _, pagina = _entrar(cliente, ruta)
    # Al entrar se busca de nuevo: si ya apareció, el recibo lo dice.
    assert _solo_busqueda(conn) == [False] and textos.CUENTA_LISTO["hallado"] in pagina


def test_si_no_se_puede_buscar_en_el_momento_la_cuenta_lo_dice_y_despues_se_avisa(web, monkeypatch):
    cliente, falso, conn, lanzadas = web
    monkeypatch.setattr(tanda_edictos, "buscar_en_el_momento", lambda conn, seg_id: False)
    monkeypatch.setattr(tanda_edictos, "disparar_busqueda", lambda: lanzadas.append(1) or True)
    _, pagina = _entrar(cliente, _pedir(cliente, falso)[1])
    assert textos.CUENTA_EDICTO_BUSCANDO in pagina and lanzadas == [1]
    tanda_edictos.buscar_pedidas(DSN, ahora=datetime(HOY.year, HOY.month, HOY.day, 12, tzinfo=politicas.TZ))
    assert len(falso.enviados) == 2 and "/e/" in _plano(falso.enviados[-1]) and "/m/" in _plano(falso.enviados[-1])


def test_sin_edicto_el_correo_dice_que_se_va_a_buscar_el_nombre(web):
    cliente, falso, *_ = web
    correo, ruta = _pedir(cliente, falso, hay=False)
    assert correo["Subject"] == con_marca(textos.ASUNTO_VERIFICACION_NOMBRE) and not ruta.endswith("/detalle")
    for parte in ("plain", "html"):
        contenido = " ".join(correo.get_body((parte,)).get_content().split())
        assert textos.VERIFICACION_NOMBRE in contenido and textos.VERIFICACION_EDICTO not in contenido
    _sin_nombre_ni_marcador(correo)

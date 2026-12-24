"""B1123 («primero el detalle», el responsable 04/12/2026): quien encontró un edicto con su nombre en la web confirma la dirección, le
llega el edicto sin que se vigile nada, y recién ahí decide si quiere avisos.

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
from tests.test_integracion import DSN, base  # noqa: F401  (la fixture)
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


def test_confirmar_manda_el_edicto_sin_vigilar_y_el_si_del_correo_empieza_a_vigilar(web):
    cliente, falso, conn, lanzadas = web

    verificacion, ruta = _pedir(cliente, falso)
    assert verificacion["Subject"] == con_marca(textos.EDICTOS_DETALLE_ASUNTO)
    assert "Confirmá tu dirección y te enviamos el edicto que encontramos" in _plano(verificacion)
    assert ruta.endswith("/detalle")
    _sin_nombre_ni_marcador(verificacion)

    pagina = cliente.get(ruta).get_data(as_text=True)
    assert textos.EDICTOS_DETALLE_CONFIRMAR_BOTON in pagina and textos.EDICTOS_WEB_CONFIRMAR_BOTON not in pagina
    assert f'action="{ruta}"' in pagina
    assert not lanzadas and _solo_busqueda(conn) == [], "el GET no hace nada"

    listo = cliente.post(ruta).get_data(as_text=True)
    assert "En unos minutos te llega un correo" in listo and textos.EDICTOS_WEB_LISTO_TITULO not in listo
    assert lanzadas == [1], "la búsqueda se lanza en el momento, sin esperar al timer"
    assert _solo_busqueda(conn) == [True], "sin el «sí» no se busca nada"
    assert len(falso.enviados) == 2, "el edicto salió en la misma búsqueda"

    detalle = falso.enviados[-1]
    cuerpo = _plano(detalle)
    assert detalle["Subject"] == con_marca(textos.EDICTOS_ASUNTO_NOMBRE)
    assert textos.EDICTOS_OTRO_PREGUNTA in cuerpo
    token = _enlace(cuerpo, r"/e/[\w-]+/buscar-nombre").split("/")[2]
    assert textos.EDICTOS_CORREO_BORRAR_NOMBRE in cuerpo and textos.EDICTOS_CORREO_APAGAR not in cuerpo
    assert "#nombre" not in detalle["List-Unsubscribe"]
    html = detalle.get_body(("html",)).get_content()
    assert f'href="{BASE_URL}/e/{token}/buscar-nombre"' in html and ">Sí, avisame</a>" in html
    assert textos.CORREO_ENLACE_BORRAR_NOMBRE in html and textos.CORREO_ENLACE_APAGAR not in html
    _sin_nombre_ni_marcador(detalle)

    ficha = cliente.get(f"/e/{token}").get_data(as_text=True)
    assert textos.EDICTOS_OTRO_PREGUNTA in ficha and f'action="/e/{token}/buscar-nombre"' in ficha
    assert _solo_busqueda(conn) == [True], "abrir el edicto no busca"

    assert textos.EDICTOS_OTRO_BOTON in cliente.get(f"/e/{token}/buscar-nombre").get_data(as_text=True)
    assert _solo_busqueda(conn) == [True], "el GET del enlace no busca (los escáneres de correo lo abren)"

    si = cliente.post(f"/e/{token}/buscar-nombre")
    assert si.status_code == 200 and textos.EDICTOS_WEB_VIGILAR_LISTO_TITULO in si.get_data(as_text=True)
    assert _solo_busqueda(conn) == [False]
    assert textos.EDICTOS_OTRO_PREGUNTA not in cliente.get(f"/e/{token}").get_data(as_text=True)


def test_pedir_el_mismo_nombre_otra_vez_no_revienta_y_borrar_dice_borrar(web):
    cliente, falso, conn, lanzadas = web
    cliente.post(_pedir(cliente, falso)[1])
    _, ruta = _pedir(cliente, falso)
    otra = cliente.post(ruta)
    assert otra.status_code == 200, otra.get_data(as_text=True)
    assert _solo_busqueda(conn) == [True] and len(lanzadas) == 2

    token = _enlace(_plano(falso.enviados[-1]), r"/e/[\w-]+/apagar").split("/")[2]
    assert textos.EDICTOS_BORRAR_BUSCADO_TITULO in cliente.get(f"/e/{token}/apagar").get_data(as_text=True)
    assert textos.EDICTOS_BORRADO_BUSCADO in cliente.post(f"/e/{token}/apagar").get_data(as_text=True)
    assert _solo_busqueda(conn) == []


def test_sin_edicto_encontrado_se_sigue_pidiendo_avisos(web):
    cliente, falso, conn, lanzadas = web
    verificacion, ruta = _pedir(cliente, falso, hay=False)
    assert verificacion["Subject"] == con_marca(textos.ASUNTO_VERIFICACION_EDICTOS) and not ruta.endswith("/detalle")
    cliente.post(ruta)
    assert _solo_busqueda(conn) == [False] and lanzadas == [1]


def test_una_direccion_mal_escrita_no_pierde_el_primero_el_detalle(web):
    cliente, falso, conn, _ = web
    r = cliente.post("/edictos/alta", data={"email": "mal", **NOMBRE, "desde": "0", "hay": "1"})
    assert r.status_code == 400 and 'name="hay" value="1"' in r.get_data(as_text=True)

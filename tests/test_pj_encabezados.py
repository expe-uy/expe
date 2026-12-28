"""Todo pedido al PJ manda `Accept-Encoding` y nuestro User-Agent (sin el primero, los edictos redirigen a error). No sale nada a
la red.
"""

import pytest
import requests
from requests.adapters import BaseAdapter

import archivo_edictos
import consulta_edictos
import ventanilla
from worker import chequeo

pj = chequeo.pj


class Captura(BaseAdapter):
    def __init__(self):
        super().__init__()
        self.pedidos = []

    def send(self, request, **kwargs):
        self.pedidos.append(request)
        r = requests.Response()
        r.status_code = 200
        r._content = b""
        r.url = request.url
        r.request = request
        return r

    def close(self):
        pass


@pytest.mark.parametrize("nombre, llamar", [
    ("consultar_iue", lambda s: pj.consultar_iue(s, pj.EP_IUE, "999-99999/2099", timeout=5)),
    ("consultar_decreto", lambda s: pj.consultar_decreto(s, pj.EP_DECRETO, "999-99999/2099", "1/2099")),
    ("ventanilla.consultar", lambda s: ventanilla.consultar(s, "999-99999/2099", timeout=5)),
    ("consulta_edictos.consultar", lambda s: consulta_edictos.consultar(
        s, "999-99999/2099", 13, timeout=5, dormir=lambda x: None)),
    ("archivo_edictos.Cliente", lambda s: archivo_edictos.Cliente(s, dormir=lambda x: None)
        .publicacion(__import__("datetime").date(2099, 1, 5))),
])
def test_todo_pedido_al_pj_manda_accept_encoding_y_nuestro_user_agent(nombre, llamar):
    chequeo.identificar_user_agent()
    sesion = requests.Session()
    captura = Captura()
    sesion.mount("https://", captura)
    sesion.mount("http://", captura)
    try:
        llamar(sesion)
    except Exception:
        pass    # La respuesta vacía no se puede leer; lo que importa es lo que salió
    assert captura.pedidos, f"{nombre} no hizo ningún pedido"
    for pedido in captura.pedidos:
        assert "gzip" in (pedido.headers.get("Accept-Encoding") or ""), (nombre, dict(pedido.headers))
        assert (pedido.headers.get("User-Agent") or "").startswith("ExpeUY/"), nombre

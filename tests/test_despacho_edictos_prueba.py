"""
El despacho de edictos de la prueba del flow (BACKLOG, B56): no corre contra una
base que no sea de prueba ni con el bot de producción, y despacha solo edictos.
Sin red ni base: la API y la conexión son dobles.
"""

import pytest

pytest.importorskip("psycopg")

from scripts import despacho_edictos_prueba as d  # noqa: E402

BASE_PRUEBA = "postgresql:///expe_prueba"


class ApiFalsa:
    def __init__(self, usuario):
        self.usuario, self.verificado = usuario, False

    def verificar(self):
        self.verificado = True
        return {"username": self.usuario}


class Conexion:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def no_conectar():
    raise AssertionError("no tenía que conectarse a ninguna base")


def entorno(dsn):
    return {"DATABASE_URL": dsn, "TELEGRAM_TOKEN": "x", "BASE_URL": "http://localhost:5000"}


@pytest.mark.parametrize("dsn", [
    "postgresql:///expe",
    "postgresql:///expe?host=/var/run/postgresql_test",
    "",
])
def test_el_despacho_de_prueba_se_niega_sin_base_de_prueba(dsn):
    """La base de desarrollo tiene destinos reales (R6): ahí los 403 del bot de
    prueba marcarían `bloqueado_at` en personas reales."""
    api = ApiFalsa("BotDePrueba")
    assert d.main([], entorno=entorno(dsn), api=api, conectar=no_conectar) == 2
    assert not api.verificado, "se niega antes de hablar con Telegram"


def test_el_despacho_de_prueba_se_niega_con_el_bot_de_produccion():
    api = ApiFalsa("ExpeUYbot")
    assert d.main([], entorno=entorno(BASE_PRUEBA), api=api, conectar=no_conectar) == 2


def test_con_base_y_bot_de_prueba_despacha_solo_los_avisos_de_edictos(monkeypatch):
    llamadas = []
    monkeypatch.setattr(d.sender_edictos, "correr",
                        lambda conn, canal, base, limite: llamadas.append((base, limite)) or {})
    assert d.main(["--limite", "3"], entorno=entorno(BASE_PRUEBA),
                  api=ApiFalsa("BotDePrueba"), conectar=Conexion) == 0
    assert llamadas == [("http://localhost:5000", 3)]

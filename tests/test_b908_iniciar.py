"""B908 (el responsable, 24/11/2026 18:50): el salto de la web a Telegram.

«nadie le explicó al usuario que tiene que poner Start BOT»: Telegram abre la página del bot con un botón «Iniciar»
(«Start» en inglés) y la web no lo decía; la ficha del bot decía «Somos expe.com.uy». Tres arreglos:
  1. debajo de cada botón de la web que abre Telegram, el paso que sigue;
  2. la descripción corta y la larga del bot dicen qué hace, salen de `textos.py` y las publica el arranque;
  3. cada botón lleva a su puerta (`start=expediente`, `start=edictos`). Que el bot va directo a ese camino lo
     prueban `test_telegram.py` (`/start expediente`, `/start edictos`); acá, que todos los enlaces la lleven.
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import ast
import pathlib
import re

import pytest

import politicas
import textos
from telegram.api import API, TelegramError
from tests.test_alta import montar, RepoFalso  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parent.parent
INICIAR = "tocá iniciar (abajo de todo, o start si tu telegram está en inglés)"
CORTA = "expe sigue expedientes y edictos judiciales para quien no es abogado y te explica qué pasó de manera simple."
LARGA = ("expe sigue expedientes judiciales para quien no es abogado: te avisa cuando se mueve el tuyo y te explica qué pasó "
         "en castellano llano. También te avisa si tu nombre aparece en un edicto del último año o en uno nuevo, y te "
         "recuerda tus audiencias. Está pensado para que cualquiera lo pueda usar, de forma gratuita, simple y accesible.")


def _plano(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).lower()


class _ApiFalsa(API):
    def __init__(self, falla=()):
        self.pedidos, self.falla = [], falla

    def _pedir(self, metodo, datos=None, timeout=None, reintentos=None):
        self.pedidos.append((metodo, datos))
        if metodo in self.falla:
            raise TelegramError(f"{metodo}: 400")
        return True


def test_publicar_descripciones_manda_la_corta_y_la_larga():
    api = _ApiFalsa()
    api.publicar_descripciones("corta", "larga")
    assert api.pedidos == [("setMyShortDescription", {"short_description": "corta"}),
                           ("setMyDescription", {"description": "larga"})]


def test_si_falla_la_corta_igual_se_publica_la_larga_y_no_tumba_el_bot(caplog):
    api = _ApiFalsa(falla=("setMyShortDescription",))
    with caplog.at_level("WARNING"):
        api.publicar_descripciones("corta", "larga")
    assert [m for m, _ in api.pedidos] == ["setMyShortDescription", "setMyDescription"]
    assert "setMyShortDescription" in caplog.text


def test_el_arranque_del_bot_publica_las_descripciones_de_textos():
    """Se mira la llamada en `main` del adaptador, no la grafía en el archivo: la definición vive en `api.py`, así
    que acá solo puede aparecer como llamada (14.4)."""
    arbol = ast.parse((RAIZ / "telegram" / "adaptador.py").read_text())
    main = next(n for n in arbol.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    llamadas = [ast.unparse(n) for n in ast.walk(main) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == "publicar_descripciones"]
    assert llamadas == ["api.publicar_descripciones(textos.BOT_DESCRIPCION_CORTA, textos.BOT_DESCRIPCION)"]


@pytest.mark.parametrize("nombre", ["ALTA_AYUDA_TELEGRAM",
                                    "EDICTOS_ALTA_AYUDA_MEDIOS", "EDICTOS_ALTA_AYUDA_TELEGRAM"])
def test_cada_linea_debajo_de_un_boton_de_telegram_dice_que_hay_que_tocar_iniciar(nombre):
    assert INICIAR in getattr(textos, nombre).lower()


def test_las_lineas_de_un_solo_medio_son_las_del_responsable():
    assert textos.ALTA_AYUDA_TELEGRAM == (
        "Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y seguimos ahí.")
    assert textos.EDICTOS_ALTA_AYUDA_TELEGRAM == (
        "Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y te pedimos tu "
        "nombre como figura en la cédula.")


MODOS = {"correo": (True, False), "telegram": (False, True), "ambos": (True, True)}


@pytest.mark.parametrize("modo", list(MODOS))
@pytest.mark.parametrize("ruta,puerta", [("/alta", "expediente"), ("/edictos/alta", "edictos")])
def test_cada_pagina_con_un_boton_a_telegram_dice_iniciar_y_lleva_su_puerta(montar, monkeypatch, modo, ruta, puerta):
    """En los tres modos que muestran un botón a Telegram: el del selector, el único y el de «¿Preferís Telegram?»."""
    cliente, *_ = montar()
    web, bot = MODOS[modo]
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", web)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", ruta != "/alta")  # con «resultado primero» /alta va directo al número
    r = cliente.get(ruta)
    assert r.status_code == 200
    cuerpo = r.get_data(as_text=True)
    enlaces = re.findall(r'href="(https://t\.me/[^"]*)"', cuerpo)
    assert enlaces, f"{ruta} en modo {modo} no tiene botón a Telegram"
    assert all(e.endswith(f"?start={puerta}") for e in enlaces), enlaces
    if modo != "ambos":      # con los dos medios, «Por Telegram» abre Telegram directo y no lleva texto debajo
        assert INICIAR in _plano(cuerpo)
    else:
        assert INICIAR not in _plano(cuerpo)

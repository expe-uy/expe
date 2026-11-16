"""B515 (26/10/2026, revisión de diseño, hallazgo 14; el responsable aprobó las diez mejoras): «Listo, ya está» con el expediente a un toque.

Qué se afirma: la pantalla del final del alta tiene el botón lleno «Ver cómo está tu expediente» a `/v/<token>`, con el token de vista emitido al confirmar y
DE ESA CUENTA; lo de los tres expedientes y la baja baja a texto tenue; «Volver al inicio» es un enlace; el token no se loguea (14.6, 6.3); si no se puede emitir,
la pantalla sale sin el botón y el alta no se rompe; y el correo de bienvenida lleva el mismo tipo de enlace con «Para ver cómo está hoy, entrá acá:».
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3).
"""
import logging
import re

import pytest

import politicas
import textos
from sender import envio
from tests import test_envio
from tests.test_alta import montar, pendiente, BotRepoFalso, RepoFalso, IUE  # noqa: F401  (fixture)


def _plano(t):
    return " ".join(t.split())


def test_la_pantalla_final_ofrece_ver_el_expediente_con_el_token_de_esa_cuenta(montar):
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    r = cliente.post("/alta/verificar/tok")
    html = r.get_data(as_text=True)
    assert "Listo, ya está" in html
    boton = re.search(r'<a class="boton boton-accion" href="(/v/[^"]+)">Ver cómo está tu expediente</a>', html)
    assert boton, "el botón lleno al expediente"
    # el token es el de la suscripción que el alta acaba de crear (la 1), no el de otra
    assert ("token_de_vista", 1) in bot_repo.altas
    assert boton.group(1) == "/v/vistaprueba1"
    # lo demás, tenue: los tres expedientes y la baja
    assert 'class="tenue"' in html and "hasta 3 expedientes con un mismo correo" in _plano(html)
    assert "Cada aviso lleva un enlace para dejar de recibirlos." in _plano(html)
    # B642 (7) (chat de decisiones, 03/11/2026): «Volver al inicio» con la MISMA forma en todas las pantallas, el botón SECUNDARIO de `_volver.html`; B515 lo había dejado como un enlace de texto
    assert re.search(r'<a class="boton secundario boton-accion" href="/">Volver al inicio</a>', html)
    # el botón lleno es el único de la pantalla
    assert len(re.findall(r'class="boton boton-accion"', html)) == 1


def test_el_token_no_se_loguea(montar, caplog):
    caplog.set_level(logging.DEBUG)
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    cliente.post("/alta/verificar/tok")
    assert "vistaprueba" not in caplog.text


def test_si_no_se_puede_emitir_el_token_la_pantalla_sale_sin_el_boton_y_el_alta_no_se_rompe(montar, caplog):
    caplog.set_level(logging.DEBUG)

    class SinToken(BotRepoFalso):
        def token_de_vista(self, *a, **k):
            raise RuntimeError("TOKEN-SECRETO-EN-EL-MENSAJE")
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()), bot_repo=SinToken())
    r = cliente.post("/alta/verificar/tok")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "Listo, ya está" in html and "Ver cómo está tu expediente" not in html
    assert ("alta_usada", "tok") in repo.escrito, "el alta se hizo igual"
    assert "TOKEN-SECRETO" not in caplog.text and "RuntimeError" in caplog.text


def test_si_la_suscripcion_ya_existia_el_token_sale_de_la_que_coincide_con_el_expediente(montar):
    class YaEstaba(BotRepoFalso):
        def alta(self, *a, **k):
            return None          # ya existía: el núcleo no crea otra
    ya = YaEstaba(activas=[{"id": 4, "iue": "otro-expediente"}, {"id": 9, "iue": IUE}])
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()), bot_repo=ya)
    html = cliente.post("/alta/verificar/tok").get_data(as_text=True)
    assert 'href="/v/vistaprueba9"' in html


# --- el correo de bienvenida ------------------------------------------------

def test_el_correo_de_bienvenida_lleva_el_enlace_al_expediente(monkeypatch):
    datos = dict(test_envio.DATOS_BASE, motivo=textos.BIENVENIDA)
    repo = test_envio.RepoFalso(datos)
    monkeypatch.setattr(envio, "repo", repo)
    armado = envio.armar(None, repo.datos(None, 1), test_envio.BASE)
    cuerpo = armado.cuerpo if hasattr(armado, "cuerpo") else armado[1]
    assert "Para ver cómo está hoy, entrá acá:" in cuerpo
    assert re.search(r"https://ej\.uy/v/tok-vista-\d+", cuerpo)
    # el token es de vista y SIN envío atado: abre el expediente, no un aviso
    assert repo.tokens and repo.tokens[0][0] == "vista" and repo.tokens[0][2] is None

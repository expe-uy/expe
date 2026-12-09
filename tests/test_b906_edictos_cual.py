"""B906 (bandeja 25/11/2026 03:50, opción C): el texto de `/edictos` en Telegram con las palabras del responsable, sin emojis y
sin cadencia, y los botones «Buscar ahora» y «Avisarme si aparece». Contra Postgres, por el adaptador entero."""
import re

import politicas
import textos
from bot import comandos
from telegram import adaptador
from tests.test_b712_botones_viejos import API, _boton, _mensaje, _sin_pj
from tests.test_integracion import base  # noqa: F401

LITERAL = """\
Un edicto es un aviso que publica el juzgado cuando no puede encontrar a una persona para notificarla. Si sale a tu \
nombre, te pueden dar por notificado aunque nunca lo hayas leído.

Te ayudamos de dos maneras, y podés usar las dos:

Buscar ahora: revisamos los edictos del último año y te contamos si aparece tu nombre. Miramos una vez; si querés que sigamos mirando, tocá «Avisarme si aparece».

Avisarte desde hoy: miramos cada edicto nuevo y te escribimos si aparece tu nombre."""


def test_el_texto_es_el_de_la_bandeja_con_la_ventana_de_produccion():
    assert politicas.MESES_NOMBRE_EDICTOS == 12
    assert textos.EDICTOS_CUAL == LITERAL
    assert textos.BOTON_EDICTOS_CUAL_BUSCAR == "Buscar ahora"
    assert textos.BOTON_EDICTOS_CUAL_SEGUIR == "Avisarme si aparece"


def test_la_ventana_sale_de_la_constante_de_la_busqueda():
    assert f"los edictos {textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} y" in textos.EDICTOS_CUAL


def test_sin_emojis_ni_cadencia_ni_palabras_nuestras():
    for t in (textos.EDICTOS_CUAL, textos.BOTON_EDICTOS_CUAL_BUSCAR, textos.BOTON_EDICTOS_CUAL_SEGUIR):
        assert not re.search(r"[\U0001F000-\U0001FFFF☀-➿]", t), t
        assert not re.search(r"todos los días|cada día|cada \w+ horas|queda andando|\bbot\b", t, re.I), t


def test_start_edictos_manda_el_texto_y_cada_boton_lleva_a_su_camino(base, monkeypatch):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    api = API()
    adaptador.procesar(base, api, _mensaje("/start edictos", 1), _sin_pj)
    assert textos.EDICTOS_CUAL in api.enviados[-1][0]
    buscar = _boton(api, textos.BOTON_EDICTOS_CUAL_BUSCAR)
    avisar = _boton(api, textos.BOTON_EDICTOS_CUAL_SEGUIR)
    assert buscar.startswith(comandos.BUSCAR_EDICTOS + "@")
    assert avisar.startswith(comandos.VIGILAR + "@")
    assert buscar != avisar

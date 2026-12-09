"""B950 (reabre B704): las preguntas frecuentes son una sola página web (`/faqs`; el bot no las repite, enlaza ahí), y
las lee quien usa expe por Telegram. Una respuesta que dice «en el chat escribís MENOS» no le dice a quien la lee en la
web de qué chat se habla. Cada comando y cada palabra que se escribe en el bot va en una oración que nombra Telegram, y
con el bot sin anunciar no se publica ninguna (no hay dónde escribirlas).

Se mira sobre el HTML que llega al navegador y sobre las dos versiones de la constante, con y sin edictos."""
import re
from html.parser import HTMLParser

import pytest

import textos
from tests.test_web import fila, montar  # noqa: F401  (fixture)

# Lo que se escribe en el bot: un comando (sin confundirlo con el pedazo de una dirección web) o las palabras sueltas.
_SE_ESCRIBE_EN_EL_BOT = re.compile(r"(?<![\w./])/[a-z_]+\b|\bMENOS\b|\bMAS\b")


def _oraciones(texto):
    return re.split(r"(?<=[.:;])\s+", " ".join(texto.split()))


def _sin_canal(pares):
    """Las oraciones que dicen algo que se escribe en el bot, o hablan del chat, sin nombrar Telegram."""
    return [(p, o) for p, r in pares for o in _oraciones(r)
            if (_SE_ESCRIBE_EN_EL_BOT.search(o) or "chat" in o) and "Telegram" not in o]


def test_cada_comando_dice_que_es_en_telegram():
    for nombre, pares in (("con edictos", textos.FAQ_CON_EDICTOS), ("sin edictos", textos.FAQ_SIN_EDICTOS),
                          ("publicada", textos.FAQ)):
        assert not _sin_canal(pares), f"{nombre}: {_sin_canal(pares)}"


def test_las_tres_que_decian_el_chat():
    """Las tres que la auditoría de B950 encontró diciendo «en el chat» o «el bot» sin Telegram, con la mitad de Telegram
    del texto que el responsable aprobó para B704 (bandeja 17/11/2026 20:45)."""
    faq = {p: " ".join(r.split()) for p, r in textos.FAQ_CON_EDICTOS}
    assert faq["¿Me van a avisar de cada movimiento que tenga el expediente?"].endswith(
        "como las resoluciones del juez. En Telegram escribís MENOS, y MAS para volver a recibir todo; por correo, lo elegís en "
        "«Tus expedientes», el enlace que viene al pie de cada correo.")
    assert faq[textos.PREGUNTA_AUDIENCIAS].endswith(
        "En Telegram, las que encontramos las ves con /audiencias; por correo, en «Tus expedientes», el enlace al pie de cada correo.")
    assert faq["¿Cómo sé si el seguimiento ya quedó activo?"].startswith(
        "En Telegram, el bot te lo confirma en el momento, en el mismo chat:")


@pytest.mark.usefixtures("textos_apagados")
def test_con_el_bot_sin_anunciar_no_queda_ningun_comando():
    """Sin bot público no hay chat donde escribir MENOS ni /audiencias: la oración no sale, y la respuesta no queda
    cortada."""
    import textos as t
    for nombre, pares in (("con edictos", t.FAQ_CON_EDICTOS), ("publicada", t.FAQ)):
        for p, r in pares:
            if p == "¿Cómo me doy de baja y borro todos mis datos?":
                continue  # un derecho no se tapa nunca (B214); su camino sin bot es de otra fila
            assert not _SE_ESCRIBE_EN_EL_BOT.search(r), f"{nombre}: {p!r}"
            assert "chat" not in r, f"{nombre}: {p!r}"
    faq = dict(t.FAQ_CON_EDICTOS)
    assert " ".join(faq["¿Me van a avisar de cada movimiento que tenga el expediente?"].split()).endswith(
        "muchos son simples pases internos entre oficinas del mismo juzgado.")
    assert " ".join(faq[t.PREGUNTA_AUDIENCIAS].split()).endswith(
        "no de la consulta de audiencias del Poder Judicial.")


class _Texto(HTMLParser):
    """El texto que se ve de los `<details class="faq">`, todo junto."""

    def __init__(self):
        super().__init__()
        self.texto, self._hondo = [], 0

    def handle_starttag(self, tag, attrs):
        if tag == "details" and (self._hondo or "faq" in (dict(attrs).get("class") or "").split()):
            self._hondo += 1

    def handle_endtag(self, tag):
        if self._hondo and tag == "details":
            self._hondo -= 1
            self.texto.append("\n")

    def handle_data(self, data):
        if self._hondo:
            self.texto.append(data)


def test_en_la_pagina_ninguna_respuesta_dice_el_chat_sin_telegram(montar):
    cliente, _ = montar(fila())
    for ruta in ("/faqs", "/v/tok/faqs"):
        r = cliente.get(ruta)
        assert r.status_code == 200, ruta
        p = _Texto()
        p.feed(r.get_data(as_text=True))
        visto = "".join(p.texto)
        assert "En Telegram escribís MENOS" in " ".join(visto.split()), ruta
        malas = [o for bloque in visto.split("\n") for o in _oraciones(bloque)
                 if (_SE_ESCRIBE_EN_EL_BOT.search(o) or "chat" in o) and "Telegram" not in o]
        assert not malas, f"{ruta}: {malas}"

"""El HTML que va a Telegram: todo lo que no es `Marcado` se escapa.

Los datos que llegan al texto de un mensaje los puede escribir cualquiera: el
alias lo elige la persona, y los nombres de sede y de oficina vienen del Poder
Judicial. Un `<` sin escapar hace que Telegram rechace el mensaje entero.
"""

import re

import pytest

from telegram import api as mod_api
import marcado


def test_un_texto_comun_se_escapa_entero():
    assert marcado.a_html('alias <b>&') == "alias &lt;b&gt;&amp;"
    assert isinstance(marcado.a_html("x"), marcado.Marcado)


def test_las_marcas_escapan_lo_que_envuelven():
    assert marcado.negrita("a<b") == "<b>a&lt;b</b>"
    assert marcado.cursiva(marcado.negrita("x")) == "<i><b>x</b></i>"
    assert marcado.subrayado("&") == "<u>&amp;</u>"


def test_el_bloque_monoespaciado_escapa_lo_que_envuelve():
    """`<pre>` es lo único que en Telegram da columnas, y lo que va adentro
    viene de la base: un `<` sin escapar rompe el mensaje entero."""
    assert marcado.monoespaciado("a<b & c") == "<pre>a&lt;b &amp; c</pre>"
    assert isinstance(marcado.monoespaciado("x"), marcado.Marcado)
    assert marcado.monoespaciado(" 581/2026\n3031/2026").startswith("<pre> 581")


def test_el_bloque_monoespaciado_NO_acepta_marcado_adentro():
    """TELEGRAM NO ANIDA ENTIDADES ADENTRO DE `pre`, medido el 19/09/2026
    mandando la lista de decretos al bot de prueba: con las fechas en negrita
    volvió con 18 entidades `bold`, y la misma lista dentro de `<pre>` volvió
    con una sola, la del título.

    Así que un `Marcado` adentro son marcas que no se van a ver. Falla al
    armarlo, que es donde se puede leer el motivo, y no al mirar la pantalla.
    """
    with pytest.raises(ValueError):
        marcado.monoespaciado(marcado.negrita("08/09/2026"))


def test_armar_escapa_la_plantilla_y_los_datos_pero_no_las_marcas():
    r = marcado.armar("{alias} · {sede}", alias=marcado.negrita("x&y"), sede="Jdo<1>")
    assert r == "<b>x&amp;y</b> · Jdo&lt;1&gt;"


def test_sin_marcas_devuelve_el_texto_que_se_lee():
    assert marcado.sin_marcas("<b>a&lt;b</b> &amp; c") == "a<b & c"


class SesionFalsa:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.enviados = []

    def post(self, url, json=None, timeout=None):
        self.enviados.append(dict(json))
        status, cuerpo = self.respuestas.pop(0)

        class R:
            content = b"{}"
            status_code = status

            def json(self):
                return cuerpo
        return R()


OK = (200, {"ok": True, "result": {"message_id": 1}})


def test_todo_mensaje_va_como_html_con_los_datos_escapados():
    s = SesionFalsa([OK])
    mod_api.API(token="x", sesion=s, dormir=lambda _: None).enviar(5, 'Tu alias "a<b&c"')
    assert s.enviados[0]["parse_mode"] == "HTML"
    assert s.enviados[0]["text"] == 'Tu alias "a&lt;b&amp;c"'


def test_si_telegram_rechaza_el_formato_sale_sin_marcas_y_se_cuenta():
    s = SesionFalsa([(400, {"ok": False, "description": "Bad Request: can't parse entities: unclosed tag"}), OK])
    contados = []
    api = mod_api.API(token="x", sesion=s, al_degradar=lambda: contados.append(1), dormir=lambda _: None)
    api.enviar(5, marcado.negrita("hola & chau"))
    assert len(s.enviados) == 2
    assert "parse_mode" not in s.enviados[1]
    assert s.enviados[1]["text"] == "hola & chau"
    assert contados == [1]


def test_otro_rechazo_no_se_disfraza_de_formato():
    s = SesionFalsa([(400, {"ok": False, "description": "Bad Request: chat not found"})])
    with pytest.raises(mod_api.TelegramError):
        mod_api.API(token="x", sesion=s, al_degradar=lambda: None, dormir=lambda _: None).enviar(5, "hola")
    assert len(s.enviados) == 1


def test_un_renglon_larguisimo_no_se_corta_dentro_de_una_marca_ni_de_una_entidad():
    maximo = mod_api.LARGO_MAXIMO
    con_marca = marcado.unir("", ["a" * (maximo - 5), marcado.negrita("x" * 20), "b" * 10])
    for trozo in mod_api.partir(con_marca):
        assert trozo.count("<b>") == trozo.count("</b>"), trozo[-40:]
    con_entidad = marcado.a_html("a" * (maximo - 2) + "&" + "c")
    for trozo in mod_api.partir(con_entidad):
        assert not re.search(r"&[a-z]*$", trozo), trozo[-10:]

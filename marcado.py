"""El texto que va a Telegram, como HTML (en Markdown un guion bajo suelto rompe el mensaje).
Todo lo que no es `Marcado` se escapa; es HTML solo lo armado con las funciones de este módulo. Sumarlo con un `str` o usarlo en
un f-string está prohibido por el tipo: para juntar, `unir` y `armar`. Si Telegram rechaza el formato, `api.enviar` manda sin
marcas y lo cuenta (`TELEGRAM_SIN_FORMATO`).
"""

import html
import re


class Marcado(str):
    """Texto que ya es HTML de Telegram. `+`, f-strings, `%` y `format` se niegan, porque darían un `str` que se escapa y la
    persona vería las etiquetas. No cubre `separador.join(...)` ni `%` dentro de una tupla: para juntar, `unir` y `armar`.
    """

    def _no(self, *_a, **_k):
        raise TypeError(
            "un Marcado no se junta con +, con una f-string ni con %: "
            "cualquier operación de str lo aplana a texto común y las "
            "etiquetas salen escapadas en la pantalla. Usá marcado.unir para "
            "pegar partes y marcado.armar para una plantilla con datos.")

    __add__ = _no
    __radd__ = _no
    __mod__ = _no
    __rmod__ = _no
    __format__ = _no


def _plano(texto):
    """El mismo texto como `str` común, para armar HTML dentro de este módulo, que es la única puerta."""
    return "".join([texto])


def _pegar(*partes):
    """Junta pedazos que este módulo ya controla, y devuelve `Marcado`."""
    return Marcado("".join(_plano(p) for p in partes))


def a_html(texto):
    """El texto listo para Telegram: un `Marcado` pasa tal cual, lo demás se escapa."""
    if isinstance(texto, Marcado):
        return texto
    return Marcado(html.escape("" if texto is None else str(texto), quote=False))


def _envolver(etiqueta, texto):
    return _pegar("<", etiqueta, ">", a_html(texto), "</", etiqueta, ">")


def negrita(texto):
    return _envolver("b", texto)


def cursiva(texto):
    return _envolver("i", texto)


def subrayado(texto):
    return _envolver("u", texto)


def monoespaciado(texto):
    """Un bloque monoespaciado, para lo único que necesita columnas: una lista
    donde los números tienen que quedar alineados (`/decretos`).

    Escapa siempre, y por eso no acepta `Marcado`. Telegram NO anida entidades
    adentro de `pre`: el marcado de adentro lo descarta Telegram. Pasar un `Marcado` acá sería escribir marcas que no
    se van a ver, así que se rechaza al armarlo y no al mirarlo.
    """
    if isinstance(texto, Marcado):
        raise ValueError("un <pre> no puede llevar marcado adentro: Telegram no "
                         "anida entidades ahí")
    return _envolver("pre", texto)


def enlace(texto, url):
    """Un enlace. La dirección se escapa entera, comillas incluidas."""
    return _pegar('<a href="', html.escape(url, quote=True), '">',
                  a_html(texto), "</a>")


def armar(plantilla, **datos):
    """Una plantilla de `textos.py` con los datos adentro, como HTML.

    Se escapa la plantilla y cada dato que no sea `Marcado`. Las llaves no se
    escapan, así que `format` sigue funcionando igual que con texto común.
    """
    return Marcado(_plano(a_html(plantilla)).format(
        **{clave: _plano(a_html(valor)) for clave, valor in datos.items()}))


def unir(separador, partes):
    return Marcado(_plano(a_html(separador)).join(
        _plano(a_html(p)) for p in partes))


_ETIQUETA = re.compile(r"<[^>]+>")


def sin_marcas(texto):
    """El texto tal como se lee: sin etiquetas y sin entidades."""
    return html.unescape(_ETIQUETA.sub("", str(texto)))

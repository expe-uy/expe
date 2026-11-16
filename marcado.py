"""
El texto que va a Telegram, como HTML de Telegram.

Por qué HTML y no markdown. En Markdown un guion bajo o un asterisco sueltos,
que pueden venir en un alias o en un nombre de oficina, rompen el mensaje
entero. En HTML hay tres caracteres que escapar, `<`, `>` y `&`, y escaparlos
es mecánico.

La regla, que es toda la seguridad de esto: todo lo que no es `Marcado` se
escapa. Un texto de `textos.py`, un alias que eligió la persona, el nombre de
una sede o de una oficina que viene del Poder Judicial, lo que alguien escribió
y el bot le repite: todo entra como texto común y sale escapado. Solo es HTML lo
que se armó con las funciones de este módulo, y esas escapan lo que envuelven.
Olvidarse de escapar no es posible, porque escapar es lo que pasa si no se hace
nada.

Sumar un `Marcado` con un `str`, o meterlo en un f-string, daría un `str` común
que se escapa entero: las etiquetas se verían escritas. Por eso el tipo se
niega (abajo, en la clase). Para juntar partes, `unir` y `armar`.

Y si igual Telegram rechaza el formato, `api.enviar` manda el mismo texto sin
marcas y lo cuenta en `metricas.TELEGRAM_SIN_FORMATO`: la persona recibe el
mensaje en vez de nada, y nos enteramos en el resumen.
"""

import html
import re


class Marcado(str):
    """Texto que ya es HTML de Telegram. Solo lo producen las funciones de acá.

    Y no se puede juntar con `+`, con una f-STRING NI CON `%`. Cualquier operación de `str` sobre un `Marcado`
    devuelve un `str` común, y ese se escapa entero al salir: la persona lee
    `<b>cautelar</b>` en la pantalla, y el código que lo hace se lee
    perfectamente bien.

    Por eso el tipo se niega, con un error que nombra la salida: una regla
    escrita no impide el error si nada la ejercita, y un tipo que se niega sí.

    `"%s" % m` y `"{}".format(m)` también se niegan (`__rmod__` y
    `__format__`). Lo que no cubre, y se dice: `"".join(...)` y
    `separador.join(...)`, donde el que manda es el `str` del separador y esto
    no participa, y `%` con el `Marcado` adentro de una tupla, que aplana. Para
    eso están `unir` y `armar`, que son las dos únicas formas de juntar partes.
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
    """El mismo texto como `str` común, para poder armarlo acá adentro.

    Es la única puerta, y está adentro de este módulo a propósito. Bloquear
    `+` y las f-strings bloquea también a las funciones de acá, que son las
    que arman el HTML: sin una salida explícita, el tipo no se podría
    construir. Que la salida sea privada de este archivo es lo que la vuelve
    una excepción y no un agujero: afuera no hay forma de aplanar un
    `Marcado` sin nombrarla.

    `join` sobre un separador común no pasa por el tipo, así que devuelve un
    `str` de verdad.
    """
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


def sin_punto_final(texto):
    """El mismo texto sin el punto del final, si lo tiene, sin aplanarlo.

    EXISTE PARA: la marca de cuándo consultamos va pegada a la línea que
    afirma, y esa línea termina en punto. Un punto y un guion de continuación
    juntos son un final y un «sigue» al mismo tiempo.

    Y vive acá porque recortar aplana: `m[:-1]` sobre un `Marcado` devuelve un
    `str` común, que es la misma trampa que `+` y la f-string. Acá el
    recorte pasa por `_plano` y vuelve a envolverse, así que el tipo sobrevive.

    No toca nada más: solo el punto, solo si está, solo al final.
    """
    plano = _plano(texto)
    recortado = plano[:-1] if plano.endswith(".") else plano
    return Marcado(recortado) if isinstance(texto, Marcado) else recortado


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

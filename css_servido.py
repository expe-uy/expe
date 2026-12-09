"""Lo que se SIRVE no lleva los comentarios del CSS.

Cada página trae el CSS en línea, y la mayor parte son comentarios: la documentación de las decisiones, que tiene que seguir en la fuente (`web/plantillas/base.html`) y no
tiene por qué viajar a un teléfono en una red 3G. Se quitan al CARGAR la plantilla (un cargador de Jinja), una vez, y la fuente no se toca. Sólo dentro de `<style>…</style>`.
"""
import hashlib
import re

from jinja2 import FileSystemLoader

_ESTILO = re.compile(r"(<style\b[^>]*>)(.*?)(</style>)", re.S | re.I)
_COMENTARIO = re.compile(r"/\*.*?\*/", re.S)


def quitar_comentarios_css(html):
    """El mismo HTML con los `/* … */` de adentro de cada `<style>` sacados, y las líneas que quedaron vacías también."""
    def limpiar(m):
        css = _COMENTARIO.sub("", m.group(2))
        css = re.sub(r"\n[ \t]*(?=\n)", "", css)
        return m.group(1) + css + m.group(3)
    return _ESTILO.sub(limpiar, html)


def quitar_comentarios_de_hoja(css):
    """Lo mismo para una hoja `.css` entera (el estilo va en archivos aparte)."""
    css = _COMENTARIO.sub("", css)
    return re.sub(r"\n[ \t]*(?=\n)", "", css)


def huella(css):
    """Diez caracteres del contenido de una hoja: la URL cambia cuando cambia el estilo."""
    return hashlib.sha256(css.encode()).hexdigest()[:10]


class CargadorSinComentariosCss(FileSystemLoader):
    def get_source(self, environment, template):
        fuente, nombre, actual = super().get_source(environment, template)
        return quitar_comentarios_css(fuente), nombre, actual

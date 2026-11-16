"""
Lo que comparten los clientes de los sistemas GeneXus del Poder Judicial.

Lo usan la Ventanilla Única (`ventanilla.py`) y el archivo de edictos
(`archivo_edictos.py`). Vive en un solo lugar porque la forma de sacar el estado
de la página es la misma, y una regex distinta en cada lado divergiría.
"""

import html
import json
import re

# `GXState` viene entre comillas SIMPLES y trae HTML adentro, con `>`: una regex
# del tipo `<input[^>]*>` lo corta y el servidor contesta cero filas sin quejarse.
# Y el orden de los atributos cambia entre sistemas: se busca por nombre.
_GXSTATE = (re.compile(r"<input[^>]*name=[\"']GXState[\"'][^>]*value='([^']*)'"),
            re.compile(r"value='([^']*)'[^>]*name=[\"']GXState[\"']"))


def formulario(texto):
    """Los campos del formulario, sin `GXState` y sin botones. El estado se saca
    antes con su propio patrón: una regex de `<input>` lo corta en el primer `>`."""
    sin_estado = re.sub(r"<input[^>]*GXState[^>]*>", "", texto or "")
    campos = {}
    for tag in re.findall(r"<input[^>]*>", sin_estado):
        nombre = re.search(r'name="([^"]+)"', tag)
        if not nombre or re.search(r'type="(button|image|submit)"', tag):
            continue
        valor = re.search(r'value="([^"]*)"', tag)
        campos[nombre.group(1)] = html.unescape(valor.group(1)) if valor else ""
    return campos


def estado_de(texto):
    """El `GXState` de una página, como dict, o None si no está."""
    for patron in _GXSTATE:
        m = patron.search(texto or "")
        if m:
            return json.loads(html.unescape(m.group(1)))
    return None

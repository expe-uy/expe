"""`base.html` ya no trae el CSS en línea (B1049): vive en `web/static/base.css`.
Los tests que miran una regla leen las dos cosas juntas con esto."""
import pathlib


def leer(ruta):
    ruta = pathlib.Path(ruta)
    css = ruta.parent.parent / "static" / "base.css"
    return ruta.read_text(encoding="utf-8") + "\n" + css.read_text(encoding="utf-8")


def con_hojas(cliente, html):
    """El HTML de una página más el CSS servido de las hojas que enlaza (lo que antes venía en línea)."""
    import re
    hojas = [cliente.get(u).get_data(as_text=True)
             for u in re.findall(r'<link rel="stylesheet" href="(/static/[a-z]+\.css\?v=[0-9a-f]+)"', html)]
    return html + "\n" + "\n".join(hojas)

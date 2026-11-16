"""B618 (1): el botón «Pedir un enlace nuevo» del detalle no puede llevar `consulta--boton`, que es la clase del FORM (deja el fondo y el borde en `none`: el botón quedaba invisible)."""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_consulta_boton_va_en_el_form_y_no_en_el_boton_del_edicto_vencido():
    html = (RAIZ / "web" / "plantillas" / "detalle.html").read_text(encoding="utf-8")
    formulario = re.search(r'<form method="post" action="/v/\{\{ sus\.token \}\}/edicto/[^>]*>\s*<button[^>]*>', html)
    assert formulario, "no se encontró el formulario del enlace nuevo"
    assert 'class="consulta--boton"' in formulario.group(0)
    boton = re.search(r"<button[^>]*>", formulario.group(0)).group(0)
    assert "consulta--boton" not in boton and "boton-accion" in boton

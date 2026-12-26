"""Borrar todo y la baja tienen al lado del «sí» una salida que no hace nada, y lo que borra no se ve como cualquier
otro paso (tablero de B903, n.º 3).

- La baja: «Sí, dejá de seguirlo» lleno y, al lado, «No, dejalo como está» con borde, que lleva a la portada.
- Borrar todo: al revés. «No, no borres nada» lleno y «Sí, borrá todo» solo con borde: es lo único que no tiene vuelta.
- El correo que pide confirmar dice qué se borra y que no se puede deshacer, antes del enlace.

Lo esperado va escrito acá a mano.
"""
import html
import re

from tests.test_integracion import _borrar_hasta_el_correo, base  # noqa: F401  (fixture)


def _formulario(pagina, accion):
    m = re.search(r'<form method="post" action="' + re.escape(accion) + r'"[^>]*>(.*?)</form>', pagina, re.S)
    assert m, f"no está el formulario de {accion}"
    return m.group(1)


def _boton(form):
    m = re.search(r'<button type="submit" class="([^"]*)">([^<]*)</button>', form)
    assert m
    return m.group(1).split(), html.unescape(m.group(2))


def _salida(form):
    m = re.search(r'<a class="([^"]*)" href="([^"]*)">([^<]*)</a>', form)
    assert m, "al lado del botón no hay salida"
    return m.group(1).split(), m.group(2), html.unescape(m.group(3))


def test_borrar_todo_tiene_al_lado_la_salida_llena_y_el_boton_con_borde(base, monkeypatch):
    cliente, _, _, enlace = _borrar_hasta_el_correo(base, monkeypatch)
    form = _formulario(cliente.get(enlace).get_data(as_text=True), enlace)
    clases, texto = _boton(form)
    assert texto == "Sí, borrá todo"
    assert "secundario" in clases, "el botón que borra todo no puede tener el relleno de cualquier paso"
    clases, destino, texto = _salida(form)
    assert (destino, texto) == (f"{enlace}/no", "No, no borres nada")   # B1232
    assert "secundario" not in clases and "boton" in clases, "la salida que no borra nada va llena"
    assert form.index("<button") < form.index("<a "), "la salida va después del botón, en el mismo renglón"
    # B1232: con la base de verdad, la salida dice que no se borró nada y el enlace de borrar sigue sirviendo.
    assert "Tu cuenta sigue como estaba." in cliente.get(destino).get_data(as_text=True)
    assert cliente.get(enlace).status_code == 200


def test_la_baja_tiene_al_lado_la_salida_con_borde(base, monkeypatch):
    cliente, _, baja, _ = _borrar_hasta_el_correo(base, monkeypatch)
    pagina = cliente.get(f"/b/{baja}").get_data(as_text=True)
    form = _formulario(pagina, f"/b/{baja}")
    clases, texto = _boton(form)
    assert texto == "Sí, dejá de seguirlo" and "secundario" not in clases
    clases, destino, texto = _salida(form)
    assert (destino, texto) == ("/", "No, dejalo como está")
    assert "secundario" in clases
    # El formulario de «Quiero borrar todo» sigue sin salida al lado: no borra, manda el correo.
    assert "<a " not in _formulario(pagina, f"/b/{baja}/borrar")


def test_el_correo_dice_que_se_pierde_y_que_no_se_puede_deshacer(base, monkeypatch):
    cliente, _, _, _ = _borrar_hasta_el_correo(base, monkeypatch)
    cuerpo = cliente.transporte.enviados[0].get_content()
    plano = " ".join(cuerpo.split())
    esperado = ("Recibimos un pedido para borrar todos tus datos. Se borran dentro de expe tus datos de expedientes y "
                "edictos, también tu correo con el que accedés. A partir de la baja dejarás de recibir nuestros avisos. "
                "Sí, borrar mis datos:")
    assert esperado in plano
    assert plano.index("dejarás de recibir") < plano.index("https://ej.uy/borrar/")
    assert "Nota: este enlace sirve una única vez y dura 24 horas. Si no fuiste vos, no hagas nada" in plano
"""B934 (auditoría de la web con una usuaria externa, bandeja 26/11/2026 14:50): un enlace que ya no anda dice qué pasó
y qué hacer.

- `/borrar/<token>` que no existe tiene su texto: si lo usó para borrar, ya está borrado; si no, por dónde pedirlo.
- `/v` y `/m` que no existen no dicen «abrilo de nuevo desde el mensaje» (lo acaba de abrir de ahí) ni «si diste de
  baja ese expediente», que era falso: la baja deja el token vivo. Dicen las causas reales y dónde está lo de hoy.
- `/e` que no existe, sin «vigilar».
- El alta usada o vencida dice cómo saber si quedó hecha: el asunto de la bienvenida.
- La 404 lleva debajo del título las dos formas de empezar, con las llaves de la portada.
Los valores se escriben acá y no se leen de `textos` (14.3), salvo los que vienen de otra constante a propósito.
"""
import pytest

import politicas
import textos
from tests.test_web import montar  # noqa: F401  (fixture)
from web import app as mod_app


def _plano(t):
    return " ".join(t.split())


def test_el_de_borrar_dice_que_si_lo_usaste_ya_esta_borrado_y_por_donde_pedirlo():
    t = _plano(textos.BORRAR_ENLACE_INVALIDO)
    assert t.startswith("Este enlace ya no sirve. Si lo usaste para borrar tus datos, ya están borrados.")
    assert "el enlace para dejar de recibir avisos" in t and "borrar todo" in t
    assert "Abrilo de nuevo" not in t


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_borrar_con_un_token_que_no_existe_usa_su_texto_y_no_el_generico(montar, metodo):
    cliente, _ = montar(None)
    r = getattr(cliente, metodo)("/borrar/no-existe")
    html = r.get_data(as_text=True)
    assert r.status_code == 404
    assert "ya están borrados" in html
    assert "/expedientes" not in html, "no es el genérico"


def test_el_generico_dice_las_causas_reales_y_donde_esta_lo_de_hoy():
    t = _plano(textos.LINK_INVALIDO)
    assert "Abrilo de nuevo desde el mensaje" not in t, "lo acaba de abrir de ahí"
    assert "baja" not in t, "dar de baja no invalida el enlace: decirlo es falso"
    assert "aviso viejo" not in t, "un aviso viejo da la página de vencido, no esta"
    assert "cortada" in t and "borrado tus datos" in t
    assert "el último aviso que te mandamos" in t and "/expedientes" in t


def test_el_comando_que_nombra_existe_en_el_menu_del_bot():
    assert "\n/expedientes - " in textos.BOT_COMANDOS


@pytest.mark.parametrize("ruta", ["/v/no-existe", "/m/no-existe"])
def test_vista_y_cuenta_con_un_token_que_no_existe_dicen_el_generico(montar, monkeypatch, ruta):
    cliente, repo = montar(None)
    # El doble de `test_web` no lee cuentas: la del token que no existe es None, como `repositorio.cuenta_token`.
    monkeypatch.setattr(repo, "cuenta_token", lambda conn, token: None, raising=False)
    r = cliente.get(ruta)
    html = _plano(r.get_data(as_text=True))
    assert r.status_code == 404
    assert "dejan de funcionar" in html and "Abrilo de nuevo desde el mensaje" not in html


def test_la_baja_no_invalida_el_token_y_por_eso_el_texto_no_la_nombra():
    """La premisa del texto, contra el código: `dar_de_baja` no borra la fila (el token cuelga de ella)."""
    import inspect
    from web import repositorio
    src = inspect.getsource(repositorio.dar_de_baja)
    assert "activa = false" in src and "delete" not in src


def test_el_de_edictos_sin_vigilar_y_sin_el_nombre_que_buscabamos():
    t = _plano(textos.EDICTOS_ENLACE_INVALIDO)
    assert "vigil" not in t.lower()
    assert "nombre que buscábamos" not in t, "por el camino del expediente no hay nombre"
    assert "borraste tus datos" in t and "de nuevo" in t


def test_el_alta_usada_o_vencida_dice_como_saber_si_quedo_hecha():
    asunto = textos.ASUNTOS[textos.BIENVENIDA]
    assert asunto == "Ya estás siguiendo un expediente"
    for t in (textos.VERIFICAR_VENCIDO_SIN_DATOS, textos.ALTA_LINK_INVALIDO):
        assert f"ya quedó hecho: en tu correo hay uno nuestro con el asunto «{asunto}»" in _plano(t)
        assert "anotada" not in t and "anotado" not in t, "sin género"


def _app():
    a = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(), transporte=None, remitente="avisos@ej.uy",
                          base_url="https://ej.uy")
    a.config["TESTING"] = True
    return a.test_client()


@pytest.mark.parametrize("bot,correo,edictos,esperadas", [
    (True, False, True, ["/alta", "/edictos/alta"]),
    (False, True, True, ["/alta", "/edictos/alta"]),
    (True, True, False, ["/alta"]),
    (False, False, True, []),
])
def test_la_404_ofrece_empezar_con_las_llaves_de_la_portada(monkeypatch, bot, correo, edictos, esperadas):
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", correo)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", edictos)
    html = _app().get("/esta-ruta-no-existe").get_data(as_text=True)
    hay = 'class="salidas-404"' in html
    assert hay == bool(esperadas)
    if hay:
        linea = html[html.index('class="salidas-404"'):]
        linea = linea[:linea.index("</p>")]
        assert "Si querías empezar, podés hacerlo desde acá:" in linea
        assert [h for h in ("/alta", "/edictos/alta") if f'href="{h}"' in linea] == esperadas
        assert ">Seguir un expediente</a>" in linea
        # Debajo del título, antes de la salida de siempre.
        assert html.index("<h1>") < html.index('class="salidas-404"') < html.index('class="volver"')

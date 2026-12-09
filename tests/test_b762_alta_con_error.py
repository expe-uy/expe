"""B762 (tablero de B903, n.º 5): el alta que vuelve con un error muestra relleno el canal que la persona está usando,
y el error del correo dice qué falta.

Los textos se escriben acá, literales, y no se leen de `textos` (14.3): si alguien cambia uno, este test lo nota.
"""
import re

import pytest

import textos
from web.alta import RE_EMAIL, error_del_correo
from tests.test_alta import montar, pendiente, pendiente_edictos, RepoFalso  # noqa: F401  (fixture)
from tests.test_puertas_lanzamiento import _cuerpo, _llaves

TELEGRAM_RELLENO = 'class="boton boton-accion medio-telegram"'
TELEGRAM_SECUNDARIO = 'class="boton secundario boton-accion medio-telegram"'
ELIGE_SECUNDARIO = 'class="boton secundario boton-accion medio-telegram medio-telegram-boton"'
CORREO_RELLENO = 'class="boton boton-accion medio-correo-boton"'
CORREO_SECUNDARIO = 'class="boton secundario boton-accion medio-correo-boton"'

ALTAS = {
    "/alta": {"email": "sin-arroba", "iue": "1-12345/2025"},
    "/edictos/alta": {"email": "sin-arroba", "apellidos": "Inventado", "nombres": "Persona"},
}


@pytest.mark.parametrize("ruta", list(ALTAS))
def test_sin_error_no_hay_ninguno_elegido(montar, monkeypatch, ruta):
    _llaves(monkeypatch, True, True)
    cliente, *_ = montar()
    cuerpo = _cuerpo(cliente.get(ruta).get_data(as_text=True))
    assert CORREO_SECUNDARIO in cuerpo and CORREO_RELLENO not in cuerpo
    assert ELIGE_SECUNDARIO in cuerpo and TELEGRAM_RELLENO not in cuerpo     # B1121 y B1125: nada elegido de entrada


@pytest.mark.parametrize("ruta", list(ALTAS))
def test_con_error_el_relleno_es_correo_y_telegram_queda_secundario(montar, monkeypatch, ruta):
    _llaves(monkeypatch, True, True)
    cliente, *_ = montar()
    r = cliente.post(ruta, data=ALTAS[ruta])
    assert r.status_code == 400
    cuerpo = _cuerpo(r.get_data(as_text=True))
    assert "le falta la @ (arroba)" in cuerpo, "volvió por el error del correo, no por otra cosa"
    assert CORREO_RELLENO in cuerpo and ELIGE_SECUNDARIO in cuerpo
    assert TELEGRAM_RELLENO not in cuerpo and CORREO_SECUNDARIO not in cuerpo
    assert 'aria-pressed="true"' in cuerpo


def test_el_script_cambia_el_relleno_al_abrir_y_cerrar():
    import pathlib
    js = (pathlib.Path(__file__).resolve().parent.parent / "web" / "static" / "medios.js").read_text()
    assert 'boton.classList.toggle("secundario", !abierto)' in js
    assert 'telegram.classList.toggle("secundario", abierto)' in js


CASOS = [
    ("", "Falta la dirección de correo. Escribila entera: tu nombre de usuario, una @ (arroba) y el servicio, "
         "como gmail.com."),
    ("ana perez@gmail.com", "La dirección de correo tiene un espacio. Sacalo: la dirección va toda junta."),
    ("anagmail.com", "A la dirección de correo le falta la @ (arroba). Va entre tu nombre de usuario y el servicio, "
                     "como en …@gmail.com."),
    ("ana@@gmail.com", "La dirección de correo tiene más de una @ (arroba). Tiene que tener una sola."),
    ("@gmail.com", "Falta lo que va antes de la @ (arroba): tu nombre de usuario."),
    ("ana@", "Falta lo que va después de la @ (arroba): el servicio de correo, como gmail.com o hotmail.com."),
    ("ana@gmail", "Lo que va después de la @ (arroba) está incompleto. Tiene que terminar como gmail.com o "
                  "adinet.com.uy, con el punto y lo que sigue."),
    ("ana@gmail.", "Lo que va después de la @ (arroba) está incompleto. Tiene que terminar como gmail.com o "
                   "adinet.com.uy, con el punto y lo que sigue."),
    ("ana@.com", "Lo que va después de la @ (arroba) está incompleto. Tiene que terminar como gmail.com o "
                 "adinet.com.uy, con el punto y lo que sigue."),
    ("ana@gmail,com", "La dirección de correo tiene un signo que una dirección no lleva, como una coma, un punto y "
                      "coma, dos puntos, un paréntesis o comillas. Sacalo y probá de nuevo."),
    ("[ana](x)@gmail.com", "La dirección de correo tiene un signo que una dirección no lleva, como una coma, un punto "
                           "y coma, dos puntos, un paréntesis o comillas. Sacalo y probá de nuevo."),
]


@pytest.mark.parametrize("email,esperado", CASOS)
def test_cada_error_del_correo_dice_que_falta(email, esperado):
    assert not RE_EMAIL.match(email)
    assert error_del_correo(email) == esperado


def test_ninguna_direccion_rechazada_se_queda_sin_mensaje():
    """Barrido de formas rotas: toda la que `RE_EMAIL` rechaza recibe uno de los textos, y el del servicio incompleto
    solo cuando de verdad tiene una @, algo de cada lado y nada raro."""
    todos = {textos.ALTA_EMAIL_VACIO, textos.ALTA_EMAIL_CON_ESPACIO, textos.ALTA_EMAIL_SIN_ARROBA,
             textos.ALTA_EMAIL_VARIAS_ARROBAS, textos.ALTA_EMAIL_SIN_USUARIO, textos.ALTA_EMAIL_SIN_SERVICIO,
             textos.ALTA_EMAIL_SERVICIO_INCOMPLETO, textos.ALTA_EMAIL_INVALIDO}
    piezas = ["a", "@", ".", " ", ",", "b"]
    vistos = 0
    for x in piezas:
        for y in piezas:
            for z in piezas:
                for w in piezas:
                    email = x + y + z + w
                    if RE_EMAIL.match(email):
                        continue
                    vistos += 1
                    msg = error_del_correo(email)
                    assert msg in todos, email
                    if msg == textos.ALTA_EMAIL_SERVICIO_INCOMPLETO:
                        usuario, _, servicio = email.partition("@")
                        assert email.count("@") == 1 and usuario and servicio and not re.search(r"[\s,]", email)
    assert vistos > 1000

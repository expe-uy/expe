"""
Las dos reglas de la sección 14 que hablan del proyecto y no de un flujo.

Las dos eran ciertas y ninguna tenía quien las ejerciera. La primera nació de
un bug real, y el bug puede volver con un `import` movido de lugar; la segunda
no puede vigilarse leyendo, porque el duplicado aparece en un archivo que nadie
está mirando cuando lo escribe.
"""

import builtins
import re

import pytest

import politicas
import textos
from sender import transporte


# --- toda falla de configuración muere al arrancar --------------------------

def test_ses_muere_al_construir_si_falta_boto3(monkeypatch):
    """El bug original: `boto3` se importaba al mandar. Sin la librería, cada
    envío fallaba clasificado como rebote blando y se comía los cuatro
    reintentos. Nada se rompía: los mails no salían."""
    real = builtins.__import__

    def sin_boto3(nombre, *a, **k):
        if nombre == "boto3":
            raise ImportError("No module named 'boto3'")
        return real(nombre, *a, **k)

    monkeypatch.setattr(builtins, "__import__", sin_boto3)
    with pytest.raises(ImportError):
        transporte.TransporteSES()


def test_ses_muere_al_construir_si_falla_el_cliente(monkeypatch):
    """Una región inválida, o cualquier error armando el cliente: el proceso
    muere antes de tocar la cola, no fila por fila.

    ESTE TEST ERA UN DOBLE INFIEL. Fingía un `boto3.client()` que revienta
    cuando faltan credenciales, y el boto3 real NO hace eso: construye
    contento y falla recién al mandar. O sea que el doble sostenía una
    garantía que la librería nunca dio, y por eso nadie fue a mirar.

    Las credenciales tienen su propio test en `test_envio.py`, contra lo que
    boto3 hace de verdad.
    """
    import types

    def client_roto(*a, **k):
        raise RuntimeError("Invalid region")

    falso = types.SimpleNamespace(
        Session=lambda: types.SimpleNamespace(
            get_credentials=lambda: object(),   # sí hay credenciales
            client=client_roto))
    monkeypatch.setitem(__import__("sys").modules, "boto3", falso)
    with pytest.raises(RuntimeError):
        transporte.TransporteSES()


def test_telegram_muere_al_construir_sin_token():
    """El mismo contrato del otro lado: `API` valida en `__post_init__`."""
    from telegram.api import API

    with pytest.raises(ValueError):
        API(token="", dormir=lambda _: None)


# --- todo valor compartido vive en politicas.py, nunca duplicado ------------

# Cada plazo, con el patrón que lo encontraría escrito a mano en un texto de
# usuario. El comentario del esquema que decía "4 horas" mientras el código
# aplicaba 48 vivió meses porque nadie los puso uno al lado del otro.
# Por UNIDAD, no por plazo: "30 días" y "5 días" son los dos ciertos, y el
# patrón no puede distinguirlos por contexto. Lo que sigue agarrando es lo que
# importa: un número escrito a mano que no corresponde a NINGÚN plazo real.
PLAZOS = [
    # `DIAS_NOMBRE_EDICTOS` entró el 27/09/2026: el responsable pasó dos textos
    # de «los últimos seis meses» a decir la ventana de nombre EN DÍAS. El plazo
    # ya existía en `politicas`; lo que faltaba era que esta lista lo aceptara.
    (r"(\d+) d[ií]as", {politicas.TOKEN_VISTA_DIAS, politicas.DIAS_HASTA_BAJA,
                        politicas.DIAS_ULTIMOS, politicas.DIAS_ARCHIVO_EDICTOS,
                        politicas.DIAS_NOMBRE_EDICTOS,
                        politicas.DIAS_VENTANA_CAMBIOS_NOMBRE, politicas.ATAQUES_DIAS_DE_VIDA,
                        politicas.DIAS_COPIAS_SEGURIDAD, politicas.DIAS_REGISTROS_SERVIDOR}),  # B636: la página de privacidad
    (r"(\d+) horas", {politicas.HORAS_VERIFICACION_ALTA,
                      politicas.HORAS_GRACIA_ALTA, politicas.HORAS_ALTA_PENDIENTE,
                      politicas.HORAS_RETENCION_TOPES, politicas.HORAS_REGISTRO_BUSQUEDAS}),  # B636: la página de privacidad
    # B473: «los últimos 12 meses» de la portada (T3) es la ventana del archivo y de la búsqueda por nombre de edictos.
    (r"(\d+) meses", {politicas.MESES_INACTIVIDAD, politicas.MESES_ARCHIVO_EDICTOS,
                      politicas.MESES_NOMBRE_EDICTOS}),
    (r"(\d+) minutos", {politicas.MINUTOS_CONFIRMACION, politicas.MINUTOS_ANTES_DE_LA_AUDIENCIA}),
]


def _textos_de_usuario():
    """LA MISMA DEFINICIÓN QUE `test_textos`, NO UNA COPIA (B203, 20/09/2026).

    Esto era una copia: `vars(textos)` con `isinstance(str)`, o sea 373 de los
    881 textos, sin las preguntas frecuentes. **Dos definiciones de "lo que lee
    la persona" son dos respuestas distintas** (14.4), y la de acá dejaba a este
    test verificando los plazos sobre la mitad del producto. Se importa la de
    `test_textos`, que es la que recorre las tuplas y las listas, y el texto
    pasa por `leido` para que un número partido por el ancho del correo se lea
    igual que como lo lee la persona.
    """
    from test_textos import textos_de_usuario, leido
    return {n: leido(v) for n, v in textos_de_usuario()}


@pytest.mark.parametrize("patron, validos", PLAZOS)
def test_ningun_texto_contradice_a_politicas(patron, validos):
    """Un mail que dice "48 horas" mientras el código aplica otra cosa es la
    falla silenciosa con la peor cara: la persona confía en el número.

    No exige que el número aparezca, solo que si aparece sea el de politicas.
    """
    rx = re.compile(patron)
    for nombre, texto in _textos_de_usuario().items():
        for encontrado in rx.findall(texto):
            # `{meses}` y compañía son placeholders y no se comparan: los
            # rellena el sender con el valor calculado.
            assert int(encontrado) in validos, (
                f"textos.{nombre} dice {encontrado}, que no es ningún plazo "
                f"de politicas ({sorted(validos)})")


def test_los_plazos_de_los_textos_salen_de_politicas():
    """Contraprueba del test de arriba, que solo mira lo que hay escrito.

    Si alguien cambia politicas y los textos siguen diciendo lo viejo, el otro
    test falla. Este verifica lo contrario: que hoy el número EFECTIVAMENTE
    viaja desde politicas, y no que coincidan por casualidad.
    """
    assert f"{politicas.TOKEN_VISTA_DIAS} días" in textos.CUERPO_RENOVACION
    assert f"{politicas.TOKEN_VISTA_DIAS} días" in textos.LINK_VENCIDO
    assert f"{politicas.HORAS_VERIFICACION_ALTA} horas" in textos.ALTA_PEDIDA
    assert f"{politicas.HORAS_VERIFICACION_ALTA} horas" in textos.VERIFICAR_VENCIDO

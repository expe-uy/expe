"""B1063 (propuesta C de B1059): con el correo prendido, ninguna respuesta de la FAQ nombra algo que se escribe en el bot
sin el par por correo de esa misma acción. La lista de acciones sale de `canales.FUNCIONES`: solo cuentan las que están
declaradas en los dos canales (ninguna de las dos mitades empieza con `A_PROPOSITO`).

Excepciones, todas explícitas: la 6 va solo con Telegram (el responsable, 02/12/2026 12:45), `/consulta` es solo del bot, y dos
respuestas (tres pares) que hoy nombran un comando sin su par (marcadas abajo, para que el test no las tape: salen de la lista el día
que el texto lo diga)."""
import importlib
import re

import pytest

import canales
import politicas
import textos

# Lo que se escribe en el bot -> la función de `canales.FUNCIONES` (por su comando de Telegram).
_ESCRITO = {
    "/audiencias": "AUDIENCIAS",
    "/buscar_edictos": "BUSCAR_EDICTOS",
    "/vigilar": "VIGILAR",
    "/borrar_nombre": "BORRAR_NOMBRE",
    "/borrar_todo": "BORRAR",
    "MENOS": "MENOS",
    "MAS": "MAS",
}
_SOLO_DEL_BOT = {"/consulta"}

# La mitad del correo de cada acción, tal como la dicen las respuestas.
_PAR = {
    "AUDIENCIAS": ("«Tus expedientes»",),
    "MENOS": ("«Tus expedientes»",),
    "MAS": ("«Tus expedientes»",),
    "BORRAR": ("por correo",),
    "BUSCAR_EDICTOS": ("página de edictos", "por correo"),
    "VIGILAR": ("página de edictos", "por correo"),
    "BORRAR_NOMBRE": ("página de edictos", "por correo"),
}

_P_IUE = "¿Dónde encuentro el número de expediente (IUE)?"  # la 6: solo con Telegram
_SIN_PAR_TODAVIA = set()  # (pregunta, acción): hoy el texto no trae el par por correo; B1078 los sacó

_ESCRIBE = re.compile(r"(?<![\w./])(?:/[a-z_]+\b|MENOS\b|MAS\b)")


def _en_los_dos_canales():
    return {c["telegram"] for c in canales.FUNCIONES.values()
            if not c["telegram"].startswith(canales.A_PROPOSITO) and not c["correo"].startswith(canales.A_PROPOSITO)}


def faltantes(pares):
    """(pregunta, acción) de cada respuesta que nombra una acción del bot declarada en los dos canales sin su par."""
    en_dos = _en_los_dos_canales()
    out = []
    for pregunta, respuesta in pares:
        if pregunta == _P_IUE:
            continue
        texto = " ".join(respuesta.split())
        acciones = {_ESCRITO[t] for t in _ESCRIBE.findall(texto) if t in _ESCRITO}
        for accion in sorted(acciones & en_dos):
            if not any(m in texto for m in _PAR[accion]):
                out.append((pregunta, accion))
    return out


@pytest.fixture
def con_correo(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    importlib.reload(textos)
    try:
        yield textos
    finally:
        monkeypatch.undo()
        importlib.reload(textos)


def test_cada_accion_de_telegram_trae_su_par_por_correo(con_correo):
    assert con_correo._CON_CORREO is True
    for nombre, pares in (("con edictos", con_correo._CON_EDICTOS_PLANA), ("sin edictos", con_correo.FAQ_SIN_EDICTOS)):
        assert set(faltantes(pares)) <= _SIN_PAR_TODAVIA, nombre


def test_las_excepciones_siguen_siendo_ciertas(con_correo):
    """Si un texto ya trae el par, la excepción sobra y se saca."""
    assert _SIN_PAR_TODAVIA <= set(faltantes(con_correo._CON_EDICTOS_PLANA))


def test_todo_lo_que_se_escribe_en_las_respuestas_esta_clasificado(con_correo):
    vistos = {t for _, r in con_correo._CON_EDICTOS_PLANA for t in _ESCRIBE.findall(" ".join(r.split()))}
    sin_clasificar = vistos - set(_ESCRITO) - _SOLO_DEL_BOT
    assert not sin_clasificar, f"comando nuevo sin clasificar: {sorted(sin_clasificar)}"
    en_dos = _en_los_dos_canales()
    for escrito, accion in _ESCRITO.items():
        assert accion in en_dos, f"{escrito} ya no está declarado en los dos canales"


def test_mutacion_sin_la_mitad_del_correo_en_los_avisos_de_cada_movimiento(con_correo):
    """Sacar «; por correo, lo elegís en «Tus expedientes»…» de la respuesta de MENOS y MAS tiene que fallar."""
    pregunta = "¿Me van a avisar de cada movimiento que tenga el expediente?"
    pares = dict(con_correo._CON_EDICTOS_PLANA)
    assert (pregunta, "MENOS") not in faltantes(pares.items())
    entera = " ".join(pares[pregunta].split())
    cortada = entera.split("; por correo")[0] + "."
    assert cortada != entera
    pares[pregunta] = cortada
    malos = set(faltantes(pares.items()))
    assert {(pregunta, "MENOS"), (pregunta, "MAS")} <= malos

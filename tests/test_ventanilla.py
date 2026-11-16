"""
La consulta de ubicación de la Ventanilla: cuatro campos, y nada más de la fila.

Todos los datos son inventados (R5). La fila de ejemplo trae los autos y otros
campos sensibles justamente para verificar que no salen.
"""

import html
import json
import logging

import pytest
import requests

import ventanilla

IUE = "999-99999/2099"
AUTOS = "INVENTADO EJEMPLO C/ OTRA PARTE INVENTADA"
DENUNCIA = "DENUNCIA-INVENTADA-777"

FILA = {
    "SedeActual": "Juzgado Letrado de Villa Inventada de 2º Turno",
    "OfiDirSede": "Calle Inventada 123",
    "OfiCiudadSede": "Villa Inventada",
    "TelSede": "1907 Int. 9999",
    "Autos": AUTOS,
    "NroDenuncia": DENUNCIA,
    "ExpLey19580": "S",
    "Reserva": "N",
    "IUE": IUE,
}


def _pagina(estado):
    valor = html.escape(json.dumps(estado), quote=False)
    return (f"<form><input type=\"text\" name=\"vIUE1\" value=\"\">"
            f"<input type=\"text\" name=\"vIUE2\" value=\"\">"
            f"<input type=\"text\" name=\"vIUE3\" value=\"\">"
            f"<input type=\"hidden\" name=\"GXState\" value='{valor}'>"
            f"<input type=\"button\" name=\"BUSCAR\" value=\"Buscar\"></form>")


class Respuesta:
    def __init__(self, text):
        self.text = text


class Sesion:
    def __init__(self, respuesta=None, falla=None):
        self.respuesta, self.falla = respuesta, falla
        self.enviado = None

    def get(self, url, **kw):
        if self.falla:
            raise self.falla
        return Respuesta(_pagina({"GX_AJAX_KEY": "0" * 32}))

    def post(self, url, data=None, **kw):
        self.enviado = data
        return Respuesta(_pagina({ventanilla.RESPUESTA: self.respuesta}))


def test_devuelve_los_cuatro_campos_de_la_sede_actual():
    u = ventanilla.consultar(Sesion(json.dumps([FILA])), IUE)
    assert u == ventanilla.Ubicacion(ventanilla.OK, FILA["SedeActual"], FILA["OfiDirSede"],
                                     FILA["OfiCiudadSede"], FILA["TelSede"])


def test_la_iue_va_partida_en_los_tres_campos_del_formulario():
    s = Sesion(json.dumps([FILA]))
    ventanilla.consultar(s, IUE)
    assert (s.enviado["vIUE1"], s.enviado["vIUE2"], s.enviado["vIUE3"]) == ("999", "99999", "2099")
    assert json.loads(s.enviado["GXState"])["_EventName"] == ventanilla.EVENTO


def test_nada_del_resto_de_la_fila_sale_ni_se_loggea(caplog):
    """R1 y R7: los autos y los demás campos no salen del cliente, y la IUE de un
    edicto encontrado por nombre no va al log (R8, extensión)."""
    caplog.set_level(logging.DEBUG)
    u = ventanilla.consultar(Sesion(json.dumps([FILA])), IUE)
    salida = repr(u) + caplog.text
    for dato in (AUTOS, DENUNCIA, IUE):
        assert dato not in salida


class Registro(dict):
    """Una fila que anota qué claves se leyeron."""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.leidas = []

    def get(self, clave, defecto=None):
        self.leidas.append(clave)
        return super().get(clave, defecto)

    def __getitem__(self, clave):
        self.leidas.append(clave)
        return super().__getitem__(clave)

    def __iter__(self):
        self.leidas.append("<recorrida entera>")
        return super().__iter__()


def test_de_la_fila_solo_se_leen_las_cuatro_claves():
    """No alcanza con no devolver los autos: no se leen. Leer la fila entera para
    después filtrar es la forma en que un campo sensible termina en un log."""
    fila = Registro(FILA)
    ventanilla.campos_de(fila)
    assert set(fila.leidas) <= set(ventanilla.CAMPOS), fila.leidas


def test_una_iue_inexistente_es_no_existe():
    """Medido: con una IUE que no existe, la respuesta es un texto de error."""
    u = ventanilla.consultar(Sesion("Error: El numero de SIPPAU o IUE no existe."), IUE)
    assert u.estado == ventanilla.NO_EXISTE


def test_una_respuesta_que_no_se_reconoce_no_se_loggea(caplog):
    caplog.set_level(logging.DEBUG)
    u = ventanilla.consultar(Sesion("Otra cosa con " + AUTOS), IUE)
    assert u.estado == ventanilla.NO_DISPONIBLE
    assert AUTOS not in caplog.text


def test_sin_sede_actual_no_hay_ubicacion():
    fila = dict(FILA, SedeActual="  ")
    assert ventanilla.consultar(Sesion(json.dumps([fila])), IUE).estado == ventanilla.NO_DISPONIBLE


@pytest.mark.parametrize("falla", [requests.ConnectionError(f"https://x/{IUE}"), requests.Timeout(IUE)])
def test_una_falla_de_red_no_lanza_ni_loggea_lo_pedido(caplog, falla):
    caplog.set_level(logging.DEBUG)
    u = ventanilla.consultar(Sesion(falla=falla), IUE)
    assert u.estado == ventanilla.NO_DISPONIBLE
    assert IUE not in caplog.text


def test_un_numero_con_otra_forma_no_se_consulta():
    s = Sesion(json.dumps([FILA]))
    assert ventanilla.consultar(s, "no es un número").estado == ventanilla.NO_DISPONIBLE
    assert s.enviado is None

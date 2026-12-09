"""B676, punto 5: el log del chequeo lleva el mensaje de la excepción de la consulta al PJ, y ese mensaje nunca trae
el contenido de la respuesta (la sección 3 no deja loguear carátula ni decreto). Fija la forma de cada mensaje."""
import xml.etree.ElementTree as ET

import pytest
import requests

from scripts import consulta_expedientes as pj

CARATULA = "INVENTADO EJEMPLO, ANA C/ FICTICIO, BETO - DIVORCIO"


class _Sesion:
    def __init__(self, cuerpo, estado=200):
        self.cuerpo, self.estado = cuerpo, estado

    def post(self, url, data=None, headers=None, timeout=None):
        r = requests.Response()
        r.status_code, r._content, r.url, r.reason = self.estado, self.cuerpo.encode(), url, "Error"
        return r


@pytest.mark.parametrize("cuerpo, estado", [
    (f"<a>{CARATULA} <b", 200),                                  # XML roto: ParseError con la posición
    (f"<html>{CARATULA}</html>", 500),                           # HTTPError: código y dirección
    (f"<html>{CARATULA} temporalmente no disponible</html>", 200),  # mantenimiento: texto fijo
    ("<Envelope><Body></Body></Envelope>", 200),                 # sin resultado: texto fijo
])
def test_el_mensaje_de_la_excepcion_no_trae_el_cuerpo_de_la_respuesta(monkeypatch, cuerpo, estado):
    monkeypatch.setattr(pj, "PAUSA", 0)
    with pytest.raises(Exception) as e:
        pj.consultar_iue(_Sesion(cuerpo, estado), "https://ws.ejemplo/iue", "1-12345/2025")
    assert "INVENTADO" not in str(e.value) and "1-12345" not in str(e.value), str(e.value)
    assert isinstance(e.value, (ET.ParseError, requests.HTTPError, pj.Mantenimiento, pj.RespuestaSinResultado))

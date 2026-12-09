"""B462 (23/10/2026), punto 1 medido: qué hace el cliente del PJ y el worker cuando el servicio
contesta mantenimiento, error o nada. Las respuestas son sintéticas (el texto de la página de
mantenimiento es el que se vio el 23/10 en la consulta pública; sin datos de nadie)."""

from worker import reglas
import sys
from datetime import date, datetime
from pathlib import Path

import pytest
import requests

import dobles
from worker import chequeo
from tests.test_chequeo import RepoFalso

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import consulta_expedientes as ce  # noqa: E402

MANTENIMIENTO = ("Estamos realizando tareas de actualización en nuestros sistemas. "
                 "Este servicio se encuentra temporalmente no disponible.")
HTML = f"<!DOCTYPE html><html><body><p>{MANTENIMIENTO}</p><br></body></html>"
XHTML = f"<html><body><p>{MANTENIMIENTO}</p></body></html>"
HOY = date(2026, 10, 23)
EXP = {"id": 7, "iue": "1-12345/2025", "iue_original": "1-12345/2025",
       "estado": reglas.ESTADO_OK, "fallos": 0, "estado_avisado_at": None,
       "ultimo_chequeo_at": datetime(2026, 10, 22, 8, 0),
       "historial_cargado_at": datetime(2026, 10, 22, 8, 0)}


class Resp:
    def __init__(self, codigo, cuerpo):
        self.status_code, self.content = codigo, cuerpo.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class Sesion:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc = resp, exc

    def post(self, *a, **k):
        if self.exc:
            raise self.exc
        return self.resp


CASOS = {
    "html con etiquetas sin cerrar": Sesion(Resp(200, HTML)),
    "xhtml bien formado": Sesion(Resp(200, XHTML)),
    "503 con la página": Sesion(Resp(503, HTML)),
    "cuerpo vacío": Sesion(Resp(200, "<a/>")),
    "tiempo agotado": Sesion(exc=requests.Timeout("t")),
    "conexión rechazada": Sesion(exc=requests.ConnectionError("c")),
}


@pytest.mark.parametrize("caso", CASOS)
def test_ninguna_respuesta_de_caida_se_toma_por_una_consulta_buena(caso, monkeypatch):
    repo = RepoFalso()
    monkeypatch.setattr(chequeo, "repo", repo)
    monkeypatch.setattr(ce, "PAUSA", 0)
    out = chequeo.procesar(dobles.ConexionFalsa(), CASOS[caso], EXP, HOY)
    assert out == {"fallos": 1}
    assert repo.fallos == [7]
    # lo que ve la persona («Última consulta») no se toca con un intento fallido
    assert repo.actualizados == []


def test_un_estado_que_el_servicio_si_trae_sigue_siendo_una_respuesta(monkeypatch):
    """«El expediente no existe» trae estado: no es una caída y no cuenta como fallo."""
    cuerpo = ("<r><resultado><estado>NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA</estado>"
              "</resultado></r>")
    repo = RepoFalso()
    monkeypatch.setattr(chequeo, "repo", repo)
    monkeypatch.setattr(ce, "PAUSA", 0)
    out = chequeo.procesar(dobles.ConexionFalsa(), Sesion(Resp(200, cuerpo)), EXP, HOY)
    assert repo.fallos == [] and "sin_datos" in out

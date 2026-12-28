"""El correo de bienvenida lleva el enlace al expediente. Los textos se escriben acá y no se leen de `textos`."""
import re

import textos
from sender import envio
from tests import test_envio


# --- El correo de bienvenida ------------------------------------------------

def test_el_correo_de_bienvenida_lleva_el_enlace_al_expediente(monkeypatch):
    datos = dict(test_envio.DATOS_BASE, motivo=textos.BIENVENIDA)
    repo = test_envio.RepoFalso(datos)
    monkeypatch.setattr(envio, "repo", repo)
    armado = envio.armar(None, repo.datos(None, 1), test_envio.BASE)
    cuerpo = armado.cuerpo if hasattr(armado, "cuerpo") else armado[1]
    assert "Para ver cómo está hoy, entrá acá:" in cuerpo
    assert re.search(r"https://ej\.uy/v/tok-vista-\d+", cuerpo)
    # El token es de vista y SIN envío atado: abre el expediente, no un aviso
    assert repo.tokens and repo.tokens[0][0] == "vista" and repo.tokens[0][2] is None

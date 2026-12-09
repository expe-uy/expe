"""B1013 (hallazgo 4 de B1005): R1 en cada canal. Lo que se ve sin abrir nada, el asunto del correo y la primera línea del aviso, no
dice qué expediente es: ni el número ni el juzgado. El número va en el cuerpo (B901). Un canal por parametrización: correo y
Telegram, para cada motivo de aviso que tiene asunto."""
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import textos  # noqa: E402
from tests import test_envio  # noqa: E402

IUE = "999-99999/2099"
SEDE = "Jdo.Ldo. Ejemplo 2ºT"
MOTIVOS = [m for m in textos.ASUNTOS if m != textos.INACTIVIDAD_ARCHIVO]


def _primera(mensaje):
    if isinstance(mensaje, tuple):
        texto = mensaje[1]
    elif isinstance(mensaje, str):
        texto = mensaje
    elif hasattr(mensaje, "get_body"):
        texto = mensaje.get_body(preferencelist=("plain",)).get_content()
    else:
        texto = getattr(mensaje, "cuerpo", None) or getattr(mensaje, "texto", None) or str(mensaje)
    return next(l for l in texto.splitlines() if l.strip())


def _sin_expediente(linea):
    assert IUE not in linea and not re.search(r"\d{1,3}-\d{1,6}/\d{4}", linea), linea
    assert "Juzgado" not in linea and "Jdo." not in linea and "Turno" not in linea and SEDE not in linea, linea


@pytest.mark.parametrize("canal", ["email", "telegram"])
@pytest.mark.parametrize("motivo", MOTIVOS)
def test_la_primera_linea_del_aviso_no_dice_que_expediente_es(monkeypatch, canal, motivo):
    movs = [test_envio.mov(test_envio.LOTE, "Decreto", "123/2026"), test_envio.mov(test_envio.LOTE, "Oficina Actuaria")]
    _, transp, resultado = test_envio.correr(
        monkeypatch, datos=dict(motivo=motivo, destino_tipo=canal, iue=IUE, sede=SEDE), movimientos=movs)
    assert resultado == "enviado", resultado
    assert len(transp.enviados) == 1
    _sin_expediente(_primera(transp.enviados[0]))

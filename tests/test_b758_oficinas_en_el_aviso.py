"""El aviso de movimiento nombra las oficinas y no las explica, en ningún canal: qué es cada una se lee al entrar al
expediente. Con una oficina que no está en el diccionario el aviso sale igual."""
import re
from datetime import date

import pytest

import scripts.movimientos as movimientos
from tests.test_envio import correr, mov

TELEGRAM = {"destino_tipo": "telegram", "destino_valor": "12345"}


def _plano(transp, canal="email"):
    if canal == "email":
        return " ".join(transp.enviados[0].get_content().split())
    _, cuerpo, _ = transp.enviados[0]
    assert "<b>" in str(cuerpo)  # el bot marca el nombre; se compara sin las etiquetas
    return " ".join(re.sub(r"</?b>", "", str(cuerpo)).split())


@pytest.mark.parametrize("canal", ["email", "telegram"])
def test_el_aviso_nombra_las_oficinas_sin_explicarlas(monkeypatch, canal):
    datos = {"nivel": "MAS"} if canal == "email" else dict(TELEGRAM, nivel="MAS")
    _, transp, res = correr(monkeypatch, datos, [
        mov(date(2026, 9, 2), "Mesa De Giro"), mov(date(2026, 9, 2), "Oficina Actuaria")])
    assert res == "enviado"
    plano = _plano(transp, canal)
    assert "El 02/09/2026 pasó de Mesa de giro a Oficina actuaria." in plano
    assert "Mesa de giro:" not in plano and "oficina administrativa" not in plano


@pytest.mark.parametrize("canal", ["email", "telegram"])
def test_una_oficina_fuera_del_diccionario_no_frena_el_aviso(monkeypatch, canal):
    datos = {"nivel": "MAS"} if canal == "email" else dict(TELEGRAM, nivel="MAS")
    _, transp, res = correr(monkeypatch, datos, [
        mov(date(2026, 9, 2), "Oficina Actuaria"), mov(date(2026, 9, 2), "Mesa Inventada Del Banco")])
    assert res == "enviado"
    assert "Mesa inventada del banco" in _plano(transp, canal)


def test_toda_oficina_cuyo_detalle_nombra_un_plazo_esta_marcada():
    """Una oficina nueva del diccionario que hable de un plazo y no entre en HABLAN_DE_UN_PLAZO no está en la lista que usan los textos de plazos."""
    nombran = {c for c, f in movimientos.MOVIMIENTOS.items()
               if re.search(r"\bplazos?\b|\bt[ée]rminos?\b|\bvenc|\bh[áa]bil", f.get("detalle") or "", re.I)}
    assert nombran == set(movimientos.HABLAN_DE_UN_PLAZO)
    assert movimientos.HABLAN_DE_UN_PLAZO <= set(movimientos.MOVIMIENTOS)

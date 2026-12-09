"""B758 (25/11/2026, bandeja 01:35, opción b): el aviso de movimiento explica cada oficina de su línea de ubicación,
una vez, salvo las que hablan de un plazo, que quedan en la página. Y el control fuerte que pidió la decisión: con una
oficina que no está en el diccionario el aviso sale igual."""
import re
from datetime import date

import dias
import scripts.movimientos as movimientos
from tests.test_envio import correr, mov

TELEGRAM = {"destino_tipo": "telegram", "destino_valor": "12345"}


def _plano(transp, canal="email"):
    if canal == "email":
        return " ".join(transp.enviados[0].get_content().split())
    _, cuerpo, _ = transp.enviados[0]
    assert "<b>" in str(cuerpo)  # el bot marca el nombre; se compara sin las etiquetas
    return " ".join(re.sub(r"</?b>", "", str(cuerpo)).split())


def test_el_correo_explica_mesa_de_giro_y_oficina_actuaria(monkeypatch):
    _, transp, res = correr(monkeypatch, {"nivel": "MAS"}, [
        mov(date(2026, 9, 2), "Mesa De Giro"), mov(date(2026, 9, 2), "Oficina Actuaria")])
    assert res == "enviado"
    plano = _plano(transp)
    assert "El 02/09/2026 pasó de Mesa de giro a Oficina actuaria." in plano
    assert "Mesa de giro: es por donde pasa el expediente" in plano
    assert "Oficina actuaria: es la oficina administrativa del juzgado" in plano


def test_telegram_tambien_explica_las_oficinas(monkeypatch):
    _, transp, res = correr(monkeypatch, dict(TELEGRAM, nivel="MAS"), [
        mov(date(2026, 9, 2), "Mesa De Giro"), mov(date(2026, 9, 2), "Oficina Actuaria")])
    assert res == "enviado"
    plano = _plano(transp, "telegram")
    assert "Oficina actuaria: es la oficina administrativa del juzgado" in plano
    assert "Mesa de giro: es por donde pasa el expediente" in plano


def test_una_oficina_que_habla_de_un_plazo_no_se_explica_en_ningun_canal(monkeypatch):
    for datos in ({"nivel": "MAS"}, dict(TELEGRAM, nivel="MAS")):
        _, transp, res = correr(monkeypatch, datos, [
            mov(date(2026, 9, 2), "Oficina Actuaria"), mov(date(2026, 9, 2), "En Confianza"),
            mov(date(2026, 9, 2), "Casillero Término")])
        assert res == "enviado"
        plano = _plano(transp, "email" if "destino_tipo" not in datos else "telegram")
        assert "Oficina actuaria: es la oficina administrativa" in plano, datos
        assert "plazo" not in plano and "días hábiles" not in plano, (datos, plano)
        assert "Casillero término:" not in plano and "En confianza:" not in plano, datos


def test_una_oficina_fuera_del_diccionario_no_frena_el_aviso(monkeypatch):
    """El control fuerte de la decisión: el aviso sale igual, con la oficina nombrada y sin inventarle explicación."""
    for datos in ({"nivel": "MAS"}, dict(TELEGRAM, nivel="MAS")):
        _, transp, res = correr(monkeypatch, datos, [
            mov(date(2026, 9, 2), "Oficina Actuaria"), mov(date(2026, 9, 2), "Mesa Inventada Del Banco")])
        assert res == "enviado", datos
        plano = _plano(transp, "email" if "destino_tipo" not in datos else "telegram")
        assert "Mesa inventada del banco" in plano, datos
        assert "Mesa inventada del banco:" not in plano, datos
        assert "Oficina actuaria: es la oficina administrativa" in plano, datos


def test_explicaciones_del_aviso_una_vez_por_oficina_y_sin_las_de_plazo():
    salida = dias.explicaciones_del_aviso(
        ["Mesa De Giro", "Oficina  Actuaria", "MESA DE GIRO", "Casillero Termino", "No Existe En La Tabla"])
    assert [n for n, _ in salida] == ["Mesa De Giro", "Oficina Actuaria"]


def test_toda_oficina_cuyo_detalle_nombra_un_plazo_esta_marcada():
    """Una oficina nueva del diccionario que hable de un plazo y no entre en HABLAN_DE_UN_PLAZO saldría en el correo."""
    nombran = {c for c, f in movimientos.MOVIMIENTOS.items()
               if re.search(r"\bplazos?\b|\bt[ée]rminos?\b|\bvenc|\bh[áa]bil", f.get("detalle") or "", re.I)}
    assert nombran == set(movimientos.HABLAN_DE_UN_PLAZO)
    assert movimientos.HABLAN_DE_UN_PLAZO <= set(movimientos.MOVIMIENTOS)

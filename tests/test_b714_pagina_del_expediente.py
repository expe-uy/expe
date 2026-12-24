"""La página del expediente dice el lugar sin repetirlo (B714), y desde B1134 hay un solo recorrido: «Está en» en
«Lo nuevo», un renglón por día con su fecha, y la tarjeta «Desde el aviso» solo con resoluciones y edictos."""
from datetime import date, timedelta

from tests.test_web import AHORA, ficha_estado, fila, montar, mov, recorridos  # noqa: F401
import textos


def _pagina(montar, lote, todos):
    cliente, _ = montar(fila(nivel="MAS", ultimo_chequeo_at=AHORA - timedelta(hours=1)), lote, ultimos=todos)
    return cliente.get("/v/tok").get_data(as_text=True)


def test_sin_cambios_el_lugar_y_la_consulta_salen_una_vez(montar):
    lote = [mov("Casillero Termino", fecha=date(2026, 11, 17))]
    html = _pagina(montar, lote, lote)
    assert ficha_estado(html) == ["Actualmente el expediente se encuentra en: Casillero termino"], ficha_estado(html)
    [renglon] = recorridos(html)
    assert renglon.startswith("17/11/2026:") and "Casillero termino" in renglon
    assert html.count("Información actualizada al ") == 1
    assert "Desde el aviso del" not in html


def test_con_dos_oficinas_nuevas_las_nombra_en_orden_y_sin_la_tarjeta_del_dia_del_aviso(montar):
    lote = [mov("Oficina Actuaria", fecha=date(2026, 11, 10))]
    todos = lote + [mov("Mesa De Giro", fecha=date(2026, 11, 13)), mov("Casillero Termino", fecha=date(2026, 11, 17))]
    html = _pagina(montar, lote, todos)
    assert [r.split(":")[0] for r in recorridos(html)] == ["17/11/2026", "13/11/2026", "10/11/2026"]
    assert ["Casillero termino" in recorridos(html)[0], "Mesa de giro" in recorridos(html)[1]] == [True, True]
    assert ficha_estado(html) == ["Actualmente el expediente se encuentra en: Casillero termino"]
    # Por dónde pasó va solo en el recorrido: no hay una segunda lista con otras fechas.
    assert "Desde el aviso del" not in html


def test_con_una_oficina_nueva_dice_paso_a(montar):
    lote = [mov("Oficina Actuaria", fecha=date(2026, 11, 10))]
    todos = lote + [mov("Casillero Termino", fecha=date(2026, 11, 17))]
    html = _pagina(montar, lote, todos)
    assert [r.split(":")[0] for r in recorridos(html)] == ["17/11/2026", "10/11/2026"]
    assert ficha_estado(html) == ["Actualmente el expediente se encuentra en: Casillero termino"]
    assert "Desde el aviso del" not in html

"""
El corte automático de las consultas interactivas al PJ (sección 8).

Lo que sostienen estos tests: que una falla aislada no corta, que el corte
se abre con fallas seguidas y cercanas, que se vuelve a probar al vencer, y
que cada apertura se cuenta una sola vez.
"""

import disyuntor
import politicas


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _nuevo():
    reloj = Reloj()
    return disyuntor.Disyuntor(fallas=2, ventana=120, segundos=60,
                               reloj=reloj), reloj


def test_una_falla_aislada_no_corta():
    """Una consulta lenta suelta no dice que el PJ esté caído, y cortar por
    ella dejaría sin servicio a quien llega justo después."""
    d, _ = _nuevo()
    assert d.falla() is False
    assert not d.cortado()


def test_dos_fallas_seguidas_cortan_y_se_cuentan_una_vez():
    d, reloj = _nuevo()
    d.falla()
    reloj.t += 10
    assert d.falla() is True
    assert d.cortado()
    assert d.tomar_aperturas() == 1
    assert d.tomar_aperturas() == 0


def test_un_exito_en_el_medio_reinicia_la_cuenta():
    d, _ = _nuevo()
    d.falla()
    d.exito()
    assert d.falla() is False
    assert not d.cortado()


def test_fallas_separadas_por_mas_que_la_ventana_no_se_suman():
    d, reloj = _nuevo()
    d.falla()
    reloj.t += 121
    assert d.falla() is False
    assert not d.cortado()


def test_pasado_el_corte_se_vuelve_a_probar():
    d, reloj = _nuevo()
    d.falla()
    d.falla()
    reloj.t += 59
    assert d.cortado()
    reloj.t += 2
    assert not d.cortado()
    # una sola falla al volver a probar no corta de nuevo
    assert d.falla() is False


def test_los_valores_por_defecto_salen_de_politicas():
    d = disyuntor.Disyuntor()
    assert (d.fallas, d.ventana, d.segundos) == (
        politicas.FALLAS_PJ_PARA_CORTAR, politicas.SEGUNDOS_VENTANA_FALLAS_PJ,
        politicas.SEGUNDOS_CORTE_PJ)
    assert politicas.FALLAS_PJ_PARA_CORTAR >= 2, \
        "con una sola falla, una consulta lenta aislada corta el servicio"

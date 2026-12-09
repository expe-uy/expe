"""B1024: las dos frases de privacidad de «Tus datos» no se leen contradictorias."""
import re

import politicas
import textos


def _respuesta():
    return dict(textos._CON_EDICTOS_PLANA)[textos.PREGUNTA_ATAQUES] if hasattr(
        textos, '_CON_EDICTOS_PLANA') else dict(textos.FAQ_CON_EDICTOS)[textos.PREGUNTA_ATAQUES]


def _junto(t):
    return re.sub(r'\s+', ' ', t)


def test_el_borrado_dice_que_se_borra():
    t = _junto(_respuesta())
    h = politicas.HORAS_REGISTRO_BUSQUEDAS
    assert (f'La dirección IP, la hora y el navegador los borramos a las {h} horas.'
            in t)
    assert 'Lo borramos' not in t


def test_los_dias_llevan_la_salvedad_de_la_denuncia():
    t = _junto(_respuesta())
    d = politicas.ATAQUES_DIAS_DE_VIDA
    assert (f'Lo conservamos {d} días. Si hace falta para una denuncia, '
            'se conserva hasta que esta termine.') in t
    assert 'días para poder hacer una denuncia' not in t

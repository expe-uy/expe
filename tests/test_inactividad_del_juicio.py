"""El aviso de inactividad habla del juicio: último movimiento, que a veces es normal, a quién preguntar y que quieto no es
terminado. No nombra la perención. Datos inventados (R5).
"""
from datetime import date

import pytest

import textos
from sender import transporte
from tests.test_envio import correr

QUIETO = "Que no se mueva puede ser normal."
QUE_HACER = "Si querés saber cómo está, preguntale a tu abogado o consultá en el juzgado."
ARCHIVO = ["Mesa De Giro", "ARCHIVO"]


def _correo(mp, tipos=()):
    _, transp, res = correr(mp, {"motivo": textos.INACTIVIDAD, "ultimo_mov_at": date(2026, 1, 8)},
                            tipos_ultimo_dia=tipos)
    assert res == "enviado"
    return transp.enviados[0].get_content()


def _telegram(mp, tipos=()):
    tr = transporte.TransporteFalso()
    _, _, res = correr(mp, {"motivo": textos.INACTIVIDAD, "ultimo_mov_at": date(2026, 1, 8),
                            "destino_tipo": "telegram", "destino_valor": "123"}, transp=tr, tipos_ultimo_dia=tipos)
    assert res == "enviado"
    return str(tr.enviados[0][1])


# La fecha de la baja pasa al primer párrafo y, con el segundo aviso antes de la
# baja, es el lote más 60 días, no más 30. Cambian solo esas dos cosas de estos cuatro tests.
def test_el_correo_dice_la_fecha_del_ultimo_movimiento_en_la_primera_linea(monkeypatch):
    assert _correo(monkeypatch).startswith('El expediente «divorcio» no tiene movimientos desde hace 8 meses. '
                                'El último que registramos fue el 08/01/2026. '
                                'Si querés que lo sigamos mirando, tocá «Seguir recibiendo avisos» antes del 07/11/2026: ese día vamos a dejar de seguirlo.\n\n')


def test_el_correo_dice_que_a_veces_es_normal_y_que_hacer_antes_de_la_baja(monkeypatch):
    cuerpo = _correo(monkeypatch)
    assert f"vamos a dejar de seguirlo.\n\n{QUIETO} {QUE_HACER}\n\nSeguir recibiendo avisos:" in cuerpo


def test_telegram_lleva_la_fecha_y_los_dos_parrafos(monkeypatch):
    texto = _telegram(monkeypatch)
    assert "El expediente «<b>divorcio</b>» no tiene movimientos" in texto and "El último que registramos fue el 08/01/2026." in texto
    assert f"vamos a dejar de seguirlo.\n\n" in texto and f"{QUIETO} {QUE_HACER}" in texto


def test_la_primera_linea_de_telegram_es_el_asunto_del_correo(monkeypatch):
    """La de la pantalla de bloqueo: no nombra el expediente. Debajo, el mismo texto que el correo."""
    assert _telegram(monkeypatch).startswith("<b>Vamos a dejar de seguir un expediente si no nos confirmás</b>\n\n"
                                             "El expediente «<b>divorcio</b>» no tiene movimientos desde hace 8 meses.")


def test_con_archivo_lleva_la_fecha_y_que_hacer_pero_no_el_parrafo_de_lo_normal(monkeypatch):
    cuerpo = _correo(monkeypatch, ARCHIVO)
    # «Decir solo qie pasó por la oficina de Archivo , ninguna otra explicacion».
    archivo = f"\n\nEl 08/01/2026, el último día que registramos, pasó por la oficina de Archivo.\n\n{QUE_HACER}\n\n"
    assert archivo in cuerpo
    assert "puede ser normal" not in cuerpo
    texto = _telegram(monkeypatch, ARCHIVO)
    assert archivo.rstrip() in texto  # En Telegram el enlace es un botón: después no queda renglón.
    for canal in (cuerpo, texto):
        assert "terminado" not in canal and "resuelve el juez" not in canal
    assert QUE_HACER in texto and "puede ser normal" not in texto


@pytest.mark.parametrize("canal", ["email", "telegram"])
def test_no_nombra_la_perencion_ni_lleva_la_iue(monkeypatch, canal):
    texto = _correo(monkeypatch) if canal == "email" else _telegram(monkeypatch)
    for prohibido in ("perenc", "extingu", "1-12345/2025", "IUE"):
        assert prohibido not in texto


def test_sin_ultimo_movimiento_no_sale_con_una_fecha_vacia(monkeypatch):
    with pytest.raises(ValueError):
        correr(monkeypatch, {"motivo": textos.INACTIVIDAD, "ultimo_mov_at": None})

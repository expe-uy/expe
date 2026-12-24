"""B751 (B902, situación 9): el aviso de inactividad habla del juicio, no solo de la suscripción.

La lista sin mirar (`informes/b902/01-lista.md`) pide: el último movimiento con su fecha, que a veces es normal y por qué,
preguntarle al abogado, a dónde ir sin abogado, una frase para preguntar y que quieto no es ganado, perdido ni terminado.
El riesgo de que se extinga (perención) es un efecto procesal y espera al responsable (B755): este aviso no lo nombra.

Con los dobles de `test_envio` y datos inventados (R5). Lo esperado va letra por letra, no armado con la constante (14.3).
El lote es del 08/09/2026 y el último movimiento del 08/01/2026."""
from datetime import date

import pytest

import textos
from sender import transporte
from tests.test_envio import correr

QUIETO = ("A veces es normal: el expediente puede estar esperando una pericia, un informe o que el juez dicte sentencia, "
          "o pudo haber una feria judicial en el medio. Que esté quieto no quiere decir que el juicio haya terminado, "
          "ni que se haya ganado o perdido.")
QUE_HACER = ("Si tenés abogado, preguntale si el caso está esperando algo. Podés decirle así: «¿Mi expediente está "
             "esperando algo, o hay que hacer algo para que avance?».\n\nSi no tenés abogado, podés preguntar lo mismo en "
             "el juzgado, con el número del expediente y tu cédula. También la Defensoría Pública y los consultorios "
             "jurídicos gratuitos atienden sin costo.")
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


# B767 (el responsable, bandeja 25/11/2026 13:17): la fecha de la baja pasa al primer párrafo y, con el segundo aviso antes de la
# baja, es el lote más 60 días (07/11/2026), no más 30. Cambian solo esas dos cosas de estos cuatro tests.
def test_el_correo_dice_la_fecha_del_ultimo_movimiento_en_la_primera_linea(monkeypatch):
    assert _correo(monkeypatch).startswith('Hace 8 meses que no hay movimientos en el expediente «divorcio». '
                                'El último que registramos es del 08/01/2026. '
                                'Si no hacés nada, el 07/11/2026 dejamos de seguirlo.\n\n')


def test_el_correo_dice_que_a_veces_es_normal_y_que_hacer_antes_de_la_baja(monkeypatch):
    cuerpo = _correo(monkeypatch)
    assert f"dejamos de seguirlo.\n\n{QUIETO}\n\n{QUE_HACER}\n\nSeguir recibiendo avisos:" in cuerpo


def test_telegram_lleva_la_fecha_y_los_dos_parrafos(monkeypatch):
    texto = _telegram(monkeypatch)
    assert "Lo seguís como «<b>divorcio</b>». El último movimiento que registramos es del 08/01/2026." in texto
    assert f"08/01/2026.\n\n{QUIETO}\n\n{QUE_HACER}\n\nSi querés que lo sigamos" in texto


def test_la_primera_linea_de_telegram_no_cambia(monkeypatch):
    """La de la pantalla de bloqueo: no nombra el expediente. El resto del primer párrafo es la fecha de la baja."""
    assert _telegram(monkeypatch).startswith("Hace 8 meses que no hay movimientos registrados en un expediente\nque seguís. "
                                             "Si no hacés nada, el 07/11/2026 dejaremos de seguirlo.\n\n")


def test_con_archivo_lleva_la_fecha_y_que_hacer_pero_no_el_parrafo_de_lo_normal(monkeypatch):
    cuerpo = _correo(monkeypatch, ARCHIVO)
    # B1237: «Decir solo qie pasó por la oficina de Archivo , ninguna otra explicacion».
    archivo = f"\n\nEl 08/01/2026, el último día que registramos, pasó por la oficina de Archivo.\n\n{QUE_HACER}\n\n"
    assert archivo in cuerpo
    assert "A veces es normal" not in cuerpo
    texto = _telegram(monkeypatch, ARCHIVO)
    assert archivo in texto
    for canal in (cuerpo, texto):
        assert "terminado" not in canal and "resuelve el juez" not in canal
    assert QUE_HACER in texto and "A veces es normal" not in texto


@pytest.mark.parametrize("canal", ["email", "telegram"])
def test_no_nombra_la_perencion_ni_lleva_la_iue(monkeypatch, canal):
    texto = _correo(monkeypatch) if canal == "email" else _telegram(monkeypatch)
    for prohibido in ("perenc", "extingu", "1-12345/2025", "IUE"):
        assert prohibido not in texto


def test_sin_ultimo_movimiento_no_sale_con_una_fecha_vacia(monkeypatch):
    with pytest.raises(ValueError):
        correr(monkeypatch, {"motivo": textos.INACTIVIDAD, "ultimo_mov_at": None})

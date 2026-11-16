"""B561: avisos de certificado, disco y memoria."""

import ssl
from datetime import datetime, timedelta, timezone

import vigilancia_recursos

AHORA = datetime(2026, 10, 28, 12, 0, tzinfo=timezone.utc)


def _not_after(dias):
    return (AHORA + timedelta(days=dias, hours=1)).strftime("%b %d %H:%M:%S %Y GMT")


def test_certificado_que_vence_en_10_dias_avisa_y_en_60_no():
    assert vigilancia_recursos.dias_de_certificado(_not_after(10), AHORA) == 10
    assert vigilancia_recursos.mensajes(10, 30, 50) and "10 días" in vigilancia_recursos.mensajes(10, 30, 50)[0]
    assert vigilancia_recursos.mensajes(60, 30, 50) == []


def test_disco_al_85_avisa_y_al_30_no():
    assert vigilancia_recursos.mensajes(60, 85, 50) == ["El disco del servidor está al 85 %."]
    assert vigilancia_recursos.mensajes(60, 30, 50) == []


def test_memoria_baja_avisa_y_sin_dato_no():
    assert len(vigilancia_recursos.mensajes(60, 30, 5)) == 1
    assert vigilancia_recursos.mensajes(60, 30, None) == []
    assert vigilancia_recursos.porcentaje_memoria_libre("/no/existe") is None


def test_los_mensajes_no_llevan_nada_de_nadie():
    texto = " ".join(vigilancia_recursos.mensajes(1, 99, 1))
    assert "@" not in texto and "http" not in texto


def test_main_avisa_cada_cosa_y_sale_distinto_de_cero_si_un_aviso_no_salio(monkeypatch):
    monkeypatch.setattr(vigilancia_recursos, "porcentaje_disco", lambda *a: 90)
    monkeypatch.setattr(vigilancia_recursos, "porcentaje_memoria_libre", lambda *a: 50)
    enviados = []
    medir = lambda: _not_after(5)
    assert vigilancia_recursos.main([], medir_cert=medir, avisar=lambda m: enviados.append(m) or True) == 0
    assert len(enviados) == 2
    assert vigilancia_recursos.main([], medir_cert=medir, avisar=lambda m: False) == 1


def test_si_no_se_puede_leer_el_certificado_avisa(monkeypatch):
    monkeypatch.setattr(vigilancia_recursos, "porcentaje_disco", lambda *a: 10)
    monkeypatch.setattr(vigilancia_recursos, "porcentaje_memoria_libre", lambda *a: 50)
    enviados = []
    def roto():
        raise OSError("sin red")
    vigilancia_recursos.main([], medir_cert=roto, avisar=lambda m: enviados.append(m) or True)
    assert len(enviados) == 1 and "certificado" in enviados[0]
    assert "-1" not in enviados[0] and "No se pudo leer" in enviados[0]

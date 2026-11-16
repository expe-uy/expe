"""
El proceso vivo que corre código viejo.

Pasó TRES VECES EN UN DÍA y las tres el síntoma fue distinto: 404 en unas
rutas, 500 en otras, y un número que el calendario vencido tendría que haber
apagado. Nunca se vio como "hay que reiniciar", porque las plantillas Jinja sí
se leen del disco: el proceso sirve plantillas nuevas con código viejo.

`desplegar.sh` reinicia los servicios. Esto es para cuando un proceso quedó atrás igual.
"""

import version


def test_recien_arrancado_esta_al_dia():
    assert not version.Version().viejo()


def test_un_cambio_en_el_disco_lo_deja_viejo():
    v = version.Version()
    # Se simula moviendo el sello hacia atrás, no tocando archivos: un test
    # que escribe en el repo para probar esto ensucia el árbol de trabajo.
    v.arranque -= version.TOLERANCIA_SEGUNDOS + 60
    assert v.viejo()
    assert v.atraso() > version.TOLERANCIA_SEGUNDOS


def test_la_tolerancia_evita_el_ruido_del_arranque():
    """Un archivo guardado mientras el proceso levanta no es código viejo."""
    v = version.Version()
    v.arranque -= version.TOLERANCIA_SEGUNDOS - 1
    assert not v.viejo()


def test_avisa_una_sola_vez(caplog):
    """Un WARNING repetido cada minuto se convierte en ruido y deja de
    leerse, que es lo contrario de lo que buscamos."""
    v = version.Version()
    v.arranque -= 600
    assert v.avisar("prueba") is True
    assert "CÓDIGO VIEJO" in caplog.text
    assert "systemctl restart" in caplog.text and "recargar.sh" not in caplog.text


def test_no_mira_lo_que_no_es_codigo():
    """`local/` tiene logs y volcados que cambian todo el tiempo; los tests
    cambian sin afectar lo que el proceso sirve."""
    rutas = [str(r) for r in version._archivos()]
    assert rutas, "no encontró ningún archivo de código"
    for ruta in rutas:
        assert "/local/" not in ruta and "/tests/" not in ruta, ruta
    assert any(r.endswith("textos.py") for r in rutas)
    assert any(r.endswith("base.html") for r in rutas), "faltan las plantillas"

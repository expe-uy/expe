"""
Las direcciones de contacto: cuál es cuál, cuándo se probaron, y que ninguna
se publique sin verificar.

Una dirección publicada que rebota es peor que no tener ninguna: la persona
escribe, no le llega nada, y cree que la ignoramos.
"""

import dataclasses
import inspect
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import direcciones
import politicas
import textos
from resumen import job

HOY = date(2026, 9, 14)
VALIDEZ = politicas.DIAS_VALIDEZ_VERIFICACION_DIRECCION
AVISO = politicas.DIAS_AVISO_VERIFICACION_DIRECCION


def _con_fecha(d, fecha):
    return dataclasses.replace(d, verificada_el=fecha)


def test_el_estado_sale_de_la_fecha_de_verificacion():
    # Sin fecha a mano, y no la de `direcciones.HOLA`: el test no puede
    # depender de si hoy está verificada o no.
    h = _con_fecha(direcciones.HOLA, None)
    assert direcciones.estado(h, HOY)[0] == direcciones.SIN_VERIFICAR
    assert direcciones.estado(_con_fecha(h, HOY), HOY)[0] == direcciones.VIGENTE
    por_vencer = _con_fecha(h, HOY - timedelta(days=VALIDEZ - AVISO))
    assert direcciones.estado(por_vencer, HOY)[0] == direcciones.POR_VENCER
    vencida = _con_fecha(h, HOY - timedelta(days=VALIDEZ + 1))
    assert direcciones.estado(vencida, HOY)[0] == direcciones.VENCIDA
    assert not direcciones.publicable(vencida, HOY)
    assert not direcciones.publicable(h, HOY)


def test_B1205_una_fecha_nueva_publica_hola_hasta_noventa_dias_despues_y_no_mas():
    """Las fechas de la tabla que lee quien prueba la dirección (B1205): hasta ese día sí, al siguiente no."""
    for probada, ultimo_dia in ((date(2026, 12, 8), date(2027, 3, 8)), (date(2026, 12, 9), date(2027, 3, 9)),
                                (date(2026, 12, 10), date(2027, 3, 10))):
        nueva = _con_fecha(direcciones.HOLA, probada)
        assert direcciones.publicable(nueva, ultimo_dia)
        assert not direcciones.publicable(nueva, ultimo_dia + timedelta(days=1))


def test_B1205_hola_y_contacto_quedan_verificadas_el_8_de_diciembre():
    """El responsable confirmó que llegaron los dos correos de prueba (bandeja, 08/12/2026 18:37)."""
    for d in (direcciones.HOLA, direcciones.CONTACTO):
        assert d.verificada_el == date(2026, 12, 8), d.direccion
        assert direcciones.publicable(d, date(2027, 3, 8)), d.direccion
        assert not direcciones.publicable(d, date(2027, 3, 9)), d.direccion


def test_la_casilla_personal_no_esta_en_el_repo():
    """A dónde reenvían se describe, no se escribe."""
    for d in direcciones.TODAS:
        assert "@" not in d.reenvia_a, d.direccion
    assert "gmail" not in inspect.getsource(direcciones).lower()


def test_hola_se_publica_en_que_es_solo_con_la_verificacion_al_dia():
    """NO SE PUBLICA HASTA QUE EL RESPONSABLE CONFIRME QUE EL ALIAS ANDA."""
    # DESDE B397 NO HAY UNA PREGUNTA DE CONTACTO APARTE: la dirección va dentro
    # de «¿Quiénes están detrás de expe y cómo me puedo comunicar?» y de «¿Puede
    # fallar el sistema…?», y solo mientras esté verificada.
    publicada = direcciones.HOLA.direccion in str(textos.FAQ_SIN_EDICTOS)
    assert publicada == direcciones.publicable(direcciones.HOLA)
    if direcciones.HOLA.verificada_el is None:
        assert direcciones.HOLA.direccion not in str(textos.FAQ)


def test_verificada_la_pregunta_de_contacto_va_al_final():
    """Se prueba en un proceso aparte, con la fecha puesta como la pondría
    alguien editando `direcciones.py`: la FAQ se arma al importar."""
    codigo = (
        "import dataclasses, datetime, direcciones;"
        "direcciones.HOLA = dataclasses.replace(direcciones.HOLA,"
        " verificada_el=datetime.date.today());"
        "import textos;"
        "print(textos.FAQ_SIN_EDICTOS[-1][1].count(direcciones.HOLA.direccion));"
        "print(textos.FAQ_CON_EDICTOS[-1][1].count(direcciones.HOLA.direccion))")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True,
                       text=True, cwd=Path(textos.__file__).parent)
    assert r.returncode == 0, r.stderr[-400:]
    # La última pregunta de las dos versiones es la de quiénes somos y cómo
    # escribirnos, y nombra la dirección una vez.
    assert r.stdout.split("\n")[:2] == ["1"] * 2


def test_la_respuesta_dice_que_no_ayudamos_con_casos_y_no_escribe_la_direccion_a_mano():
    """Una dirección en una página sobre expedientes judiciales va a recibir
    pedidos de ayuda con juicios concretos: se dice antes. Y la dirección sale
    de `direcciones.HOLA`, no escrita en el texto (sección 14.4)."""
    pregunta, respuesta = textos.FAQ_CON_EDICTOS[-1]
    plano = " ".join(respuesta.split()).lower()
    assert direcciones.HOLA.direccion in respuesta
    assert "no hacemos consultas jurídicas ni revisamos casos" in plano  # CSV B397
    assert "no somos abogados" in plano
    fuente = Path(textos.__file__).read_text()
    assert direcciones.HOLA.direccion not in fuente


def test_el_resumen_avisa_de_las_direcciones_sin_verificar_o_por_vencer(monkeypatch):
    monkeypatch.setattr(direcciones, "TODAS", (
        _con_fecha(direcciones.CONTACTO, None),
        _con_fecha(direcciones.HOLA, HOY - timedelta(days=VALIDEZ - 3))))
    texto = "\n".join(job.alerta_direcciones(HOY))
    assert "LA DIRECCIÓN «contacto» SIN VERIFICAR" in texto
    assert "«hola»" in texto and "vence en 3 días" in texto
    # El pie del resumen promete que no lleva direcciones.
    assert "@" not in texto


def test_con_todas_al_dia_el_resumen_no_dice_nada_de_direcciones(monkeypatch):
    monkeypatch.setattr(direcciones, "TODAS", tuple(
        _con_fecha(d, HOY) for d in direcciones.TODAS))
    assert job.alerta_direcciones(HOY) == []

"""B910 (chat de decisiones, 24/11/2026 19:40): la caja de la audiencia dice si hay que ir en persona y adónde.

1. Cuando la resolución les pide a las partes ir en persona, la caja dice «La resolución dice que tenés que ir en persona.»
   Si no se puede detectar con seguridad, no dice nada; nunca al revés. Por eso la mitad de los casos de acá son
   resoluciones que dicen «comparecer» o «personalmente» SIN pedírselo a la persona, y ahí la caja no cambia.
2. La caja lleva la dirección del juzgado (B747); en el banco no salía porque la sede inventada no estaba en la tabla de
   sedes, y `pj_inventado.sembrar_sede` la deja ahí.
"""
import re

import pytest

import audiencia_decreto
import escenarios_pj
import juzgados
import pj_inventado
import textos
from tests.test_audiencias_web import CON_HORA, falsas  # noqa: F401  (fixture)
from tests.test_integracion import base  # noqa: F401  (fixture: Postgres de prueba)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

ENCABEZADO = "Montevideo, 3 de setiembre de 2026. "
CONVOCA = "Señálase audiencia preliminar para el día 3 de noviembre de 2099 a la hora 10.30"
FIRMA = " Firmado: RODRIGUEZ VISTA, JUAN, JUEZ LETRADO."

PIDEN = [
    CONVOCA + ", a la que deberán comparecer las partes personalmente.",
    CONVOCA + ", debiendo las partes concurrir en forma personal.",
    CONVOCA + ". A la audiencia, ambas partes deberán asistir personalmente, bajo apercibimiento.",
]
NO_PIDEN = {
    "con sus abogados, sin «personalmente»": CONVOCA + ", a la que deberán comparecer las partes con sus abogados.",
    "optativo": CONVOCA + ", a la que las partes podrán comparecer personalmente o por apoderado.",
    "por apoderado": CONVOCA + ", a la que deberán comparecer las partes personalmente o representadas por apoderado.",
    "negado": CONVOCA + ". Las partes no deberán comparecer personalmente a la audiencia.",
    "videoconferencia": CONVOCA + ", a la que deberán comparecer las partes personalmente o por videoconferencia.",
    "con salvedad": CONVOCA + ", a la que deberán comparecer las partes personalmente, salvo causa justificada.",
    "un testigo": CONVOCA + ", a la que deberá comparecer personalmente el testigo ofrecido por las partes.",
    "una sola parte": CONVOCA + ", a la que deberá comparecer el actor personalmente.",
    "la notificación": CONVOCA + ". Notifíquese personalmente a las partes, que deberán comparecer a la audiencia.",
    "en otra oración": CONVOCA + ". Las partes deberán comparecer. Personalmente se recibirá la declaración.",
    "otro acto": CONVOCA + ". Las partes deberán presentarse personalmente en la Oficina Actuaria a retirar los oficios.",
}


def _plano(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _caja(html):
    i = html.index('class="limite audiencia"')
    return html[i:html.index("</div>", i)]


@pytest.mark.parametrize("texto", PIDEN)
def test_detecta_cuando_la_resolucion_les_pide_a_las_partes_ir_en_persona(texto):
    assert audiencia_decreto.pide_ir_en_persona(ENCABEZADO + texto + FIRMA) is True


@pytest.mark.parametrize("caso", sorted(NO_PIDEN))
def test_con_duda_no_dice_nada(caso):
    assert audiencia_decreto.pide_ir_en_persona(ENCABEZADO + NO_PIDEN[caso] + FIRMA) is False, caso


def test_sin_texto_o_sin_audiencia_no_dice_nada():
    assert audiencia_decreto.pide_ir_en_persona("") is False
    assert audiencia_decreto.pide_ir_en_persona(None) is False
    assert audiencia_decreto.pide_ir_en_persona("Las partes deberán comparecer personalmente a la Oficina.") is False


def test_la_hora_con_punto_no_parte_la_oracion():
    """«10.30» no es un fin de oración: si lo fuera, «a la que deberán comparecer…» quedaría sin «audiencia» y se perdería."""
    texto = "Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.30, a la que deberán comparecer las partes personalmente."
    assert audiencia_decreto.pide_ir_en_persona(texto) is True


def test_el_escenario_del_banco_es_uno_que_lo_pide():
    """El recorrido del responsable (1-10003/2099) tiene que mostrar la línea: si el escenario deja de pedirlo, el banco no la ve."""
    assert audiencia_decreto.pide_ir_en_persona(escenarios_pj.ESCENARIOS["audiencia"]["decretos"]["9003/2099"]) is True


def _resolucion(montar, texto):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS, decreto_texto=texto)
    return cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)


def test_la_caja_dice_que_hay_que_ir_en_persona(montar, falsas):
    caja = _caja(_resolucion(montar, ENCABEZADO + PIDEN[0] + FIRMA))
    plano = _plano(caja)
    assert textos.AUDIENCIA_EN_PERSONA in plano
    # Después de la fecha y antes de dónde es: primero cuándo, después cómo, después adónde.
    assert plano.index("convoca a una audiencia") < plano.index(textos.AUDIENCIA_EN_PERSONA)
    if textos.AUDIENCIA_DONDE in plano:
        assert plano.index(textos.AUDIENCIA_EN_PERSONA) < plano.index(textos.AUDIENCIA_DONDE)


@pytest.mark.parametrize("texto", [CON_HORA, ENCABEZADO + NO_PIDEN["con sus abogados, sin «personalmente»"] + FIRMA,
                                   ENCABEZADO + NO_PIDEN["optativo"] + FIRMA])
def test_la_caja_no_lo_dice_si_la_resolucion_no_lo_pide(montar, falsas, texto):
    caja = _caja(_resolucion(montar, texto))
    assert "convoca a una audiencia" in _plano(caja), "la caja sale igual: el test no prueba nada sin ella"
    assert textos.AUDIENCIA_EN_PERSONA not in _plano(caja)


def test_la_pagina_del_expediente_tambien_lo_dice(montar, falsas):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=ENCABEZADO + PIDEN[0] + FIRMA)
    html = cliente.get("/v/tok").get_data(as_text=True)
    if 'class="limite audiencia"' not in html:
        pytest.fail("la página del expediente no trae la caja de la audiencia: el test no prueba nada")
    assert textos.AUDIENCIA_EN_PERSONA in _plano(_caja(html))


def test_lo_de_ir_en_persona_no_llega_a_la_base(montar, falsas, monkeypatch):
    """R2 y R7: de la audiencia se guarda la fecha y la hora; lo que dice el texto sobre cómo ir no."""
    vistos = []
    original = falsas.guardar

    def espia(conn, expediente_id, aud, *a, **k):
        vistos.append(aud)
        return original(conn, expediente_id, aud, *a, **k)

    monkeypatch.setattr(falsas, "guardar", espia)
    assert textos.AUDIENCIA_EN_PERSONA in _plano(_resolucion(montar, ENCABEZADO + PIDEN[0] + FIRMA))
    assert vistos, "no se guardó ninguna audiencia: el test no prueba nada"
    for aud in vistos:
        assert set(vars(aud)) == {"fecha", "hora", "anio_inferido", "reemplaza"}


def test_sembrar_la_sede_se_niega_fuera_de_una_base_de_prueba():
    with pytest.raises(pj_inventado.Negado):
        pj_inventado.sembrar_sede("postgresql:///expe")


def test_la_sede_sembrada_da_la_direccion_en_la_ficha_del_juzgado(base):
    """Contra Postgres: lo que siembra es lo que la caja de la audiencia lee (`juzgados.ficha` por `sedes.datos_de`), con la
    sede que el Poder Judicial inventado pone en los movimientos. Dos veces, para que repetirlo no rompa ni duplique."""
    from datetime import date
    from tests.test_integracion import DSN
    for _ in range(2):
        pj_inventado.sembrar_sede(DSN)
    sede = pj_inventado.movimientos(pj_inventado.escenarios()["audiencia"])[0][0]["sede"]
    ficha = juzgados.ficha(base, date(2099, 1, 1), sede=sede)
    assert ficha["tiene_datos"] and "Calle Inventada 123" in ficha["direccion"]
    assert base.execute("select count(*) from sedes").fetchone()[0] == 1

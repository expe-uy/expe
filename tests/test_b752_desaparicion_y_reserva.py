"""B752 (B902, situaciones 7 y 8): los avisos de desaparición y de reserva dicen qué es, que el juicio sigue, cuándo
preguntar y las audiencias que conocíamos.

La lista sin mirar (`informes/b902/01-lista.md`) pide, para la desaparición: la fecha, las causas posibles, que no
quiere decir que el juicio terminó, cuándo conviene preguntar y las audiencias que tenía; para la reserva: qué es y que no
quiere decir que hizo algo malo, que ahora depende del abogado o de la oficina, y las audiencias. Lo que es un derecho
(que como parte puede ver el expediente reservado) o un efecto procesal (los plazos) espera al responsable (B755): estos
avisos no lo dicen.

Con los dobles de `test_envio` y datos inventados (R5). Lo esperado va letra por letra, no armado con la constante (14.3).
El lote es del 08/09/2026."""
from datetime import date, time

import pytest

import audiencias_db
import textos
from bot import repositorio as bot_repo
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from tests.test_b747_juzgado_en_los_avisos import BASE_URL, sin_sede  # noqa: F401  (fixture)
from tests.test_envio import correr
from tests.test_integracion import IUE, base  # noqa: F401  (fixture)

PREGUNTAR = "Mientras no lo podamos ver, no podemos avisarte de una audiencia ni de una resolución."
QUE_ES = ("Que tenga reserva quiere decir que la consulta pública no lo muestra, para proteger la intimidad de las "
          "personas. Pasa seguido en los casos de familia, niñez o violencia doméstica. No quiere decir que el juicio "
          "haya terminado.")
QUE_HACER = ("Para saber cómo sigue, preguntale a tu abogado o consultá en el juzgado, con el número del expediente y tu "
             "cédula. Si no tenés abogado, la Defensoría Pública y los consultorios jurídicos gratuitos atienden sin "
             "costo.")
UNA = ("Teníamos registrada una audiencia el martes 1 de diciembre de 2026 a las 10:30. Que no podamos ver el expediente "
       "no quiere decir que se haya suspendido, pero si la cambian no nos enteramos: confirmala en el juzgado.")
DOS = ("Teníamos registradas estas audiencias:\n- el martes 1 de diciembre de 2026 a las 10:30\n"
       "- el jueves 4 de febrero de 2027\n\nQue no podamos ver el expediente no quiere decir que se hayan suspendido, "
       "pero si las cambian no nos enteramos: confirmalas en el juzgado.")
AUD_1 = {"fecha": date(2026, 12, 1), "hora": time(10, 30), "anio_inferido": False}
AUD_2 = {"fecha": date(2027, 2, 4), "hora": None, "anio_inferido": False}


def _aviso(mp, motivo, canal="email", auds=()):
    pedidas = []

    def de_la_suscripcion(conn, suscripcion_id, hoy):
        pedidas.append(suscripcion_id)
        return list(auds)
    mp.setattr(audiencias_db, "de_la_suscripcion", de_la_suscripcion)
    datos = {"motivo": motivo}
    tr = transporte.TransporteFalso()
    if canal == "telegram":
        datos.update(destino_tipo="telegram", destino_valor="123")
    _, tr, res = correr(mp, datos, transp=tr)
    assert res == "enviado"
    assert pedidas == [1], "las audiencias son las de la suscripción del aviso"
    return str(tr.enviados[0][1]) if canal == "telegram" else tr.enviados[0].get_content()


def test_el_correo_de_desaparicion_dice_la_fecha_las_causas_y_que_el_juicio_sigue(monkeypatch):
    cuerpo = _aviso(monkeypatch, textos.DESAPARICION)
    assert cuerpo.startswith(
        "El expediente «divorcio» dejó de aparecer en la consulta pública del Poder Judicial el 08/09/2026.\n\n"
        "Puede haber cambiado de sistema, haber pasado a ser reservado o ser una falla. Si vuelve a aparecer, te "
        "escribiremos cuando tenga un movimiento nuevo.\n\n"
        "Para saber qué pasó, consultá en el juzgado.\n\n"
        # B940: la Defensoría con el enlace a /ayuda-gratuita (sin datos de la sede, sin la ficha: test_b940_como_llegar).
        "Si no tenés abogado, la Defensoría Pública y los consultorios jurídicos gratuitos atienden sin costo.\n"
        "Dónde atienden y cómo contactarlos: https://expe.com.uy/ayuda-gratuita\n\n"
        f"{PREGUNTAR}\n\nVer lo último que registramos:\n")


def test_telegram_de_desaparicion_lleva_la_fecha_y_niega_que_haya_terminado(monkeypatch):
    texto = _aviso(monkeypatch, textos.DESAPARICION, "telegram")
    assert texto.startswith("Un expediente que seguís dejó de aparecer en la consulta pública del Poder\n"
                            "Judicial el 08/09/2026.\n\n")
    # B1237: sí a la propuesta de PREGUNTA-B1237.md tal cual.
    assert ("\n\nPuede haber pasado a otro sistema que todavía no podemos consultar, haber pasado a ser reservado, o ser "
            "una falla técnica. No quiere decir que el juicio haya terminado.\n\n"
            "No lo damos de baja: si vuelve a aparecer, seguimos avisándote. Para saber qué pasó, consultá en el juzgado "
            f"o preguntale a un abogado.\n\n{PREGUNTAR}\n\n") in texto
    assert "Lo más común" not in texto


@pytest.mark.parametrize("canal", ["email", "telegram"])
@pytest.mark.parametrize("motivo", [textos.DESAPARICION, textos.RESERVA])
def test_las_audiencias_que_conociamos_van_antes_de_preguntar_pronto(monkeypatch, motivo, canal):
    assert f"{UNA}\n\n{PREGUNTAR}" in _aviso(monkeypatch, motivo, canal, [AUD_1])
    assert f"{DOS}\n\n{PREGUNTAR}" in _aviso(monkeypatch, motivo, canal, [AUD_1, AUD_2])


@pytest.mark.parametrize("canal", ["email", "telegram"])
@pytest.mark.parametrize("motivo", [textos.DESAPARICION, textos.RESERVA])
def test_sin_audiencias_no_queda_el_hueco_ni_la_frase(monkeypatch, motivo, canal):
    texto = _aviso(monkeypatch, motivo, canal)
    assert "Teníamos registrad" not in texto and "\n\n\n" not in texto


@pytest.mark.parametrize("motivo", [textos.DESAPARICION, textos.RESERVA])
def test_si_las_audiencias_fallan_el_aviso_sale_igual(monkeypatch, motivo):
    def revienta(conn, suscripcion_id, hoy):
        raise RuntimeError("la base no contesta")
    monkeypatch.setattr(audiencias_db, "de_la_suscripcion", revienta)
    _, tr, res = correr(monkeypatch, {"motivo": motivo})
    assert res == "enviado" and "Teníamos registrad" not in tr.enviados[0].get_content()


@pytest.mark.parametrize("canal", ["email", "telegram"])
def test_la_reserva_dice_que_es_y_a_quien_preguntar(monkeypatch, canal):
    texto = _aviso(monkeypatch, textos.RESERVA, canal)
    assert (f"{QUE_ES}\n\nNo lo damos de baja: si vuelve a estar disponible, retomamos los avisos.\n\n"
            f"{PREGUNTAR}\n\n{QUE_HACER}") in texto
    assert "consultá en la sede" not in texto and "en la sede te lo pueden decir" not in texto


@pytest.mark.parametrize("canal", ["email", "telegram"])
@pytest.mark.parametrize("motivo", [textos.DESAPARICION, textos.RESERVA])
def test_no_afirma_el_derecho_ni_los_plazos_ni_lleva_la_iue(monkeypatch, motivo, canal):
    texto = _aviso(monkeypatch, motivo, canal, [AUD_1])
    for prohibido in ("podés verlo", "podés ver el expediente", "tenés derecho", "plazo", "1-12345/2025", "IUE"):
        assert prohibido not in texto


def test_la_pagina_y_el_bot_dicen_lo_mismo_de_las_causas():
    assert textos.DESAPARECIDO_QUE_HACER == (
        "Puede haber pasado a otro sistema que todavía no podemos consultar, haber pasado a ser reservado, o ser una "
        "falla técnica. Que no aparezca no quiere decir que el juicio haya terminado: para saber qué pasó, consultá en "
        "el juzgado. No lo damos de baja: si vuelve a aparecer y se mueve, te avisamos.")


# ------------------------------------------------- contra Postgres real: la consulta de verdad, no el doble

@pytest.mark.parametrize("motivo", ["desaparicion", "reserva"])
def test_con_la_base_real_trae_la_audiencia_del_expediente_que_sigue(base, sin_sede, motivo):
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    destino = base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'email', "
                           "'ana@ejemplo.invalid', now()) returning id", (uid,)).fetchone()[0]
    sus = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    exp = base.execute("select expediente_id from suscripciones where id = %s", (sus["id"],)).fetchone()[0]
    base.execute("insert into audiencias (expediente_id, fecha, hora, decreto_fecha, uid) values "
                 "(%s, '2099-12-01', '10:30', '2099-10-01', 'uid-inventado-b752')", (exp,))
    envio = base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo) values (%s, %s, %s, %s) "
                         "returning id", (sus["id"], destino, date(2099, 11, 2), motivo)).fetchone()[0]
    cuerpo = sender_envio.armar(base, sender_repo.datos(base, envio), BASE_URL, canal="email").cuerpo
    assert ("Teníamos registrada una audiencia el martes 1 de diciembre de 2099 a las 10:30. Que no podamos ver el "
            "expediente no quiere decir que se haya suspendido, pero si la cambian no nos enteramos: confirmala en el "
            f"juzgado.\n\n{PREGUNTAR}") in cuerpo
    # B901: el número en su párrafo, después del primero; sin sede en la base, sin renglón del juzgado.
    assert cuerpo.split("\n\n")[1] == f"Número de expediente: {IUE}" and IUE not in cuerpo.split("\n", 1)[0]
    if motivo == "desaparicion":
        assert "Poder Judicial el 02/11/2099.\n\n" in cuerpo

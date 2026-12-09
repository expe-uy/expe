"""B753 (B902, situaciones 3 y 4): la página del edicto dice qué es un edicto, qué tipo es y qué significa, a quién llama,
qué llevarle al abogado y qué no creer.

La lista sin mirar (`informes/b902/01-lista.md`) pide además el plazo, qué pasa si no se presenta y qué derecho tiene:
eso es efecto procesal y espera al responsable (B755), así que un test frena que estos textos lo digan.

LO ESPERADO SE ESCRIBE ACÁ, letra por letra, y no se lee de `textos` (14.3). Datos inventados (R5)."""
import re

import edictos
import resultado_edictos as mod_resultado
import textos
from tests.test_web import FECHA_EDICTO, IUE_EDICTO, NUMERO_EDICTO, _con_edicto, _token_edicto
from tests.test_web import montar  # noqa: F401  (fixture de la página del edicto)

QUE_ES = ("Un edicto es un aviso que el juzgado publica cuando necesita llamar a alguien y no lo puede ubicar. También "
          "lo publica cuando tiene que avisarle a cualquiera que pueda tener interés en un juicio.")
CITA_Y_EMPLAZA = ("Muchos edictos dicen «cita y emplaza». Quiere decir que el juzgado llama a esa persona para que se "
                  "presente en el juicio, dentro del plazo que dice el edicto.")
A_QUIEN = ("A quién llama lo dice el texto, después de palabras como «cita y emplaza a», «llama a» o «notificar a». Si "
           "seguís el caso de un familiar, fijate ahí: puede llamar a otra persona del juicio, como un heredero o la "
           "otra parte.")
QUE_LLEVAR = ("Para consultar con un abogado o en el juzgado, llevá tu cédula, el número del expediente y este enlace o el "
              "texto del edicto.")
EMPLAZAMIENTO = ("Emplazar es llamar a alguien para que se presente en un juicio dentro de un plazo. El juzgado lo "
                 "publica cuando no puede ubicar a esa persona.")
SUCESION = ("Una sucesión es el juicio que reparte lo que dejó una persona que murió. Este edicto llama a sus "
            "herederos, a quienes ella les debía plata y a cualquier interesado. Si creés que tenés derecho a algo, "
            "consultá con un abogado.")
REMATE = ("Avisa que un bien se venderá en un remate público. Qué se remata, dónde y cuándo lo dice el texto del "
          "edicto. Si el bien es tuyo, hablá cuanto antes con un abogado.")


def _plano(t):
    return " ".join(re.sub(r"<[^>]+>", " ", t).split()).replace(" .", ".").replace(" ,", ",")


def _ficha(tipo):
    return mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, True, IUE_EDICTO, "Lo que dice el edicto inventado.", 1,
                               tipo=tipo)


def _pagina(montar, monkeypatch, tipo="EMPLAZAMIENTOS", **token):
    cliente, *_ = _con_edicto(montar, monkeypatch, ficha=_ficha(tipo),
                              fila_token=_token_edicto(**token) if token else None)
    return cliente.get("/e/tok?completo=1").get_data(as_text=True)


def test_cada_tipo_que_reconocemos_tiene_su_explicacion_y_ninguna_sobra():
    """Un tipo sin explicación no falla: se calla (14.3, un índice incompleto omite). Y una clave que no es un tipo
    reconocido no la dibuja nadie."""
    assert set(textos.EDICTOS_TIPO_EXPLICA) == set(edictos.TIPOS_DE_EDICTO.values())
    assert all(v.strip() for v in textos.EDICTOS_TIPO_EXPLICA.values())


def test_la_explicacion_de_los_tipos_que_pide_la_lista():
    assert textos.EDICTOS_TIPO_EXPLICA["EMPLAZAMIENTOS"] == EMPLAZAMIENTO
    assert textos.EDICTOS_TIPO_EXPLICA["APERTURA DE SUCESIONES - PROCESOS SUCESORIOS"] == SUCESION
    assert textos.EDICTOS_TIPO_EXPLICA["REMATES"] == REMATE


def test_por_nombre_la_pagina_dice_el_tipo_y_que_es_debajo(montar, monkeypatch):
    plano = _plano(_pagina(montar, monkeypatch))
    assert "Tipo de edicto: EMPLAZAMIENTOS " + EMPLAZAMIENTO in plano


def test_la_pagina_dice_que_es_un_edicto_a_quien_llama_que_llevar_y_que_no_creer(montar, monkeypatch):
    html = _pagina(montar, monkeypatch)
    assert "<h2>Qué es un edicto</h2>" in html, "con su encabezado, para quien navega por encabezados"
    plano = _plano(html)
    assert "Qué es un edicto " + " ".join((QUE_ES, CITA_Y_EMPLAZA, A_QUIEN, QUE_LLEVAR)) in plano
    # B1055 (el responsable, 02/12/2026 12:48, «quitar los dos»): la advertencia de no creer ya no está en la página.
    assert "desconfiá" not in plano
    assert plano.count(QUE_ES) == 1


def test_por_iue_tambien(montar, monkeypatch):
    plano = _plano(_pagina(montar, monkeypatch, tipo="REMATES", suscripcion_id=1, iue=IUE_EDICTO, motivo="nuevo"))
    assert "Tipo de edicto: REMATES " + REMATE in plano
    assert QUE_ES in plano and "desconfiá" not in plano


def test_con_la_lectura_en_segundo_plano_el_bloque_ya_esta(montar, monkeypatch):
    """El bloque general va fuera del cuerpo que llega después: la página que se arma enseguida ya lo trae."""
    cliente, *_ = _con_edicto(montar, monkeypatch, ficha=_ficha("EMPLAZAMIENTOS"))
    plano = _plano(cliente.get("/e/tok").get_data(as_text=True))
    assert QUE_ES in plano and QUE_LLEVAR in plano


def test_sin_tipo_reconocido_no_explica_ningun_tipo(montar, monkeypatch):
    """El rubro de la consulta por IUE sí sale («Tipo de edicto RUBRO INVENTADO», en la ficha), pero no se explica: su
    grafía es la de otro sistema del Poder Judicial y no está medido que coincida con la de la imagen. Un tipo
    equivocado es peor que ninguno."""
    plano = _plano(_pagina(montar, monkeypatch, tipo=None))
    assert "Tipo de edicto:" not in plano and "Tipo de edicto RUBRO INVENTADO" in plano
    assert not any(v in plano for v in textos.EDICTOS_TIPO_EXPLICA.values())
    assert QUE_ES in plano, "lo que vale para cualquier edicto sale igual"


def test_ninguno_dice_un_plazo_ni_que_pasa_si_no_se_presenta():
    """El plazo, la rebeldía y el defensor de oficio son efecto procesal: esperan al responsable (B755)."""
    todos = " ".join([*textos.EDICTOS_TIPO_EXPLICA.values(), textos.EDICTOS_QUE_ES, textos.EDICTOS_QUE_LLEVAR]).lower()
    assert not re.search(r"\d", todos), "ningún número: ni días ni plazos"
    assert "día" not in todos, "ni en letras"
    assert todos.count("plazo") == 2 and "dentro del plazo que dice el edicto" in todos, (
        "el plazo solo se nombra como el que dice el edicto, y como parte de qué es emplazar")
    for prohibido in ("rebeld", "de oficio", "si no te present", "si no se present", "perd", "vence"):
        assert prohibido not in todos, prohibido

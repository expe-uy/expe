"""B525 (bandeja 26/10/2026; informe de diseño, mejoras 4 y 7): el recibo de `/menos` nombra lo que ese
nivel avisa DE VERDAD, armado desde la tabla de niveles; y «No entendimos» repite el camino principal.

El recibo escrito a mano decía cuatro tipos cuando MENOS avisaba nueve: quien recibía un aviso del
alguacil creía que el bot no le hizo caso. Ahora `{avisa}` sale de `reglas.lo_que_avisa`, y acá se
sostiene que ninguna entrada ALTA queda afuera."""
import pytest

import textos
from scripts import movimientos
from worker import reglas


def _entradas_alta():
    return {clave: ficha for clave, ficha in movimientos.MOVIMIENTOS.items() if ficha["nivel"] == movimientos.ALTA}


def test_hay_dos_entradas_alta_y_todas_llevan_su_palabra_del_recibo():
    """B634 (el responsable, 02/11/2026): eran nueve; MENOS avisa solo el decreto y el pase a otro juzgado."""
    alta = _entradas_alta()
    assert sorted(alta) == ["decreto", "otro juzgado (remite)"], sorted(alta)
    sin = [clave for clave, ficha in alta.items() if not ficha.get("recibo")]
    assert sin == [], f"entradas ALTA sin `recibo`: {sin}"


@pytest.mark.parametrize("clave", sorted(_entradas_alta()))
def test_cada_tipo_alta_figura_en_el_recibo_de_menos(clave):
    ficha = movimientos.MOVIMIENTOS[clave]
    recibo = textos.BOT_NIVEL_MENOS.format(alias="divorcio", avisa=reglas.lo_que_avisa(reglas.MENOS))
    assert ficha["recibo"] in recibo, f"{clave!r} avisa en MENOS y el recibo no lo nombra"


def test_el_recibo_de_menos_es_el_literal_del_informe_con_la_lista_armada_desde_la_tabla():
    # B634 (el responsable, 02/11/2026): el rótulo del nivel dice lo que lleva: «Solo resoluciones del juez y cambios de juzgado».
    assert reglas.lo_que_avisa(reglas.MENOS) == "resoluciones del juez y cambios de juzgado"
    assert textos.BOT_NIVEL_MENOS.format(alias="divorcio", avisa=reglas.lo_que_avisa(reglas.MENOS)) == (
        'Listo, en «divorcio» te avisamos solo resoluciones del juez y cambios de juzgado. No te llegan los demás '
        "movimientos, como los pases internos entre oficinas.\n\nCon /mas volvés a recibir todo.")


def test_una_entrada_alta_sin_palabra_es_un_error_y_no_un_silencio(monkeypatch):
    tabla = {clave: dict(ficha) for clave, ficha in movimientos.MOVIMIENTOS.items()}
    tabla["decreto"].pop("recibo")
    monkeypatch.setattr(reglas, "MOVIMIENTOS", tabla)
    with pytest.raises(ValueError, match="sin `recibo`"):
        reglas.lo_que_avisa(reglas.MENOS)


def test_pasos_parecidos_va_ultimo_aunque_la_tabla_lo_tenga_en_el_medio(monkeypatch):
    """B634 sacó los «pasos parecidos» de MENOS, así que la regla (cierra la lista aunque la tabla lo tenga en el medio) se prueba
    con una tabla donde ETEC vuelve a ser ALTA."""
    tabla = {clave: dict(ficha) for clave, ficha in movimientos.MOVIMIENTOS.items()}
    tabla["etec"]["nivel"] = movimientos.ALTA
    tabla["casillero de edictos"]["nivel"] = movimientos.ALTA
    monkeypatch.setattr(reglas, "MOVIMIENTOS", tabla)
    # en la tabla el ETEC (parecidos) está antes que los edictos: igual cierra la lista
    assert list(tabla).index("etec") < list(tabla).index("casillero de edictos")
    assert reglas.lo_que_avisa(reglas.MENOS).endswith(" y " + movimientos.RECIBO_PARECIDOS)


def test_el_recibo_del_bot_sale_con_la_lista_y_el_de_mas_no_la_necesita():
    from test_bot import RepoFalso, responder, sus
    repo = RepoFalso(activas=[sus(9, "divorcio")])
    r = responder(repo, "MENOS")
    assert ("nivel", 9, "MENOS") in repo.hecho
    assert "resoluciones del juez y cambios de juzgado" in r and '«divorcio»' in r
    repo = RepoFalso(activas=[sus(9, "divorcio")])
    assert responder(repo, "MAS") == textos.BOT_NIVEL_MAS.format(alias="divorcio")


def test_no_entendimos_repite_el_camino_principal_con_el_ejemplo_de_r5():
    assert textos.BOT_NO_ENTENDI == ("No entendimos. Si querés seguir un expediente, mandanos el número "
                                     "(por ejemplo: 1-12345/2025). Con /ayuda o ? ves todo lo que podés hacer.")
    assert "Pulsá" not in textos.BOT_NO_ENTENDI

"""B764 (tablero de B903, n.º 6): todo correo de edictos que trae un edicto dice qué es un edicto, y el de un nombre
dice, una sola vez, que puede ser otra persona con el mismo nombre.

Recorre las mismas combinaciones que `test_correo_edictos_igual.py` (motivo, expediente seguido o nombre, alias,
búsqueda de una sola vez, reenvío, días sin leer, cuántos edictos, con y sin dirección de la web), armando el texto del
bot por las ramas de `procesar`.
"""
import itertools
import re

import textos
from sender import edictos

ENLACE = "https://ejemplo.invalid/e/tok"
# Las dos formas en que los textos dicen que puede ser otra persona: la del correo y la del bot.
HOMONIMO = re.compile(r"puede\s+ser\s+(?:de\s+)?otra\s+persona\s+(?:con\s+el\s+mismo\s+nombre|que\s+se\s+llama\s+igual)", re.I)


def _texto_y_enlace(aviso, alias, solo):
    """El texto y el enlace que `procesar` le pasa a `armar_correo`, con sus mismas ramas."""
    if aviso["motivo"] == edictos.TOPE:
        return textos.EDICTOS_AVISO_TOPE, None
    if aviso["motivo"] == edictos.DEMORA:
        return textos.EDICTOS_AVISO_DEMORA, None
    if aviso["motivo"] == edictos.RASTREO and not aviso["publicaciones"]:
        return edictos.armar_fin_sin_coincidencias(aviso, alias, solo)[0], None
    return edictos.armar_aviso(aviso, ENLACE, alias, solo)[0], ENLACE


def _correos():
    for (sus, motivo, pubs, reenvios, dias, huellas, alias, solo, base) in itertools.product(
            (None, 7), (edictos.RASTREO, edictos.NUEVO, edictos.TOPE, edictos.DEMORA), ([], ["p"]),
            (0, 1), (False, True), (None, ["a"], ["a", "b"]), (None, "Mamá", "la de Rivera"),
            (False, True), (None, "https://ejemplo.invalid/")):
        aviso = {"suscripcion_id": sus, "seguimiento_id": None if sus else 3, "motivo": motivo,
                 "publicaciones": pubs, "reenvios": reenvios, "dias_sin_leer": dias, "huellas": huellas,
                 "chat_id": "a@ejemplo.invalid"}
        texto, enlace = _texto_y_enlace(aviso, alias, solo)
        mensaje = edictos.armar_correo(aviso, texto, enlace, ENLACE + "/apagar", "expe <hola@ejemplo.invalid>",
                                       textos.PIE, None, base, alias=alias, solo_busqueda=solo,
                                       expediente="Expediente 1-12345/2025" if sus else "")
        yield aviso, enlace, mensaje


def _cuerpo_antes_del_pie(mensaje):
    """El cuerpo hasta la firma: el pie legal no cuenta como lo que el aviso dice."""
    return mensaje.get_content().split(textos.FIRMA_CORREO)[0]


def test_todo_correo_con_un_edicto_dice_que_es_y_el_de_un_nombre_que_puede_ser_otra_persona():
    con_enlace = por_nombre = 0
    for aviso, enlace, mensaje in _correos():
        cuerpo = _cuerpo_antes_del_pie(mensaje)
        homonimos = len(HOMONIMO.findall(cuerpo))
        if enlace:
            con_enlace += 1
            assert textos.EDICTOS_CORREO_QUE_ES in cuerpo, aviso
            # Antes del enlace: es lo que se lee antes de decidir si abrirlo.
            assert cuerpo.index(textos.EDICTOS_CORREO_QUE_ES) < cuerpo.index(textos.EDICTOS_CORREO_ENLACE), aviso
            if aviso["suscripcion_id"] is None:
                por_nombre += 1
                assert homonimos == 1, (aviso, cuerpo)
            else:
                assert homonimos == 0, (aviso, cuerpo)
        else:
            # Sin edicto (el tope, la demora, el fin sin coincidencias) no hay nada que explicar.
            assert textos.EDICTOS_CORREO_QUE_ES not in cuerpo, aviso
            assert homonimos == 0, (aviso, cuerpo)
    # Que el recorrido pase por los dos caminos y no por uno solo.
    assert con_enlace > 100 and 0 < por_nombre < con_enlace


def test_el_edicto_nuevo_de_un_nombre_vigilado_dice_que_puede_ser_otra_persona():
    """El caso del tablero (correo 12): antes salía solo «Encontramos un edicto con el nombre «Mamá» que vigilás»."""
    aviso = {"suscripcion_id": None, "seguimiento_id": 3, "motivo": edictos.NUEVO, "publicaciones": ["p"],
             "reenvios": 0, "dias_sin_leer": False, "huellas": ["a"], "chat_id": "a@ejemplo.invalid"}
    texto, enlace = _texto_y_enlace(aviso, "Mamá", False)
    cuerpo = edictos.armar_correo(aviso, texto, enlace, ENLACE + "/apagar", "expe <hola@ejemplo.invalid>",
                                  textos.PIE, None, "https://ejemplo.invalid/", alias="Mamá").get_content()
    assert cuerpo.startswith(textos.EDICTOS_CORREO_NUEVO_NOMBRE.format(alias="Mamá") + "\n\n"
                             + textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO + "\n\n" + textos.EDICTOS_CORREO_QUE_ES)


def test_el_reenvio_del_edicto_de_un_expediente_no_se_lee_como_uno_nuevo():
    """Encontrado al cerrar B764: el reenvío pedido de un expediente seguido salía por correo con «Apareció un edicto
    en el expediente», como uno nuevo. Ahora lleva el texto del bot, como en Telegram (`armar_aviso`)."""
    aviso = {"suscripcion_id": 7, "seguimiento_id": None, "motivo": edictos.NUEVO, "publicaciones": ["p"],
             "reenvios": 1, "dias_sin_leer": False, "huellas": ["a"], "chat_id": "a@ejemplo.invalid"}
    texto, enlace = _texto_y_enlace(aviso, "Mamá", False)
    cuerpo = edictos.armar_correo(aviso, texto, enlace, ENLACE + "/apagar", "expe <hola@ejemplo.invalid>",
                                  textos.PIE, None, "https://ejemplo.invalid/", alias="Mamá").get_content()
    assert cuerpo.startswith(textos.EDICTOS_AVISO_REENVIO_IUE.format(alias="Mamá").replace(
        " " + textos.EDICTOS_FRASE_BOTON, ""))
    assert "Apareció un edicto" not in cuerpo


def test_el_que_es_del_correo_es_el_de_la_pagina():
    """Una sola fuente (14.4): el renglón del correo es el primer párrafo de «Qué es un edicto», sin cortes de línea."""
    assert textos.EDICTOS_CORREO_QUE_ES.startswith("Un edicto es un aviso que el juzgado publica")
    assert "\n" not in textos.EDICTOS_CORREO_QUE_ES
    assert " ".join(textos.EDICTOS_QUE_ES.split()).startswith(textos.EDICTOS_CORREO_QUE_ES)

"""El correo de edictos sale de constantes de `textos.py` y dice lo mismo que
cuando se armaba con expresiones regulares sobre el texto de Telegram (B689).

`_viejo` es la función de antes, copiada tal cual y congelada: es la referencia.
El test recorre cada combinación que `procesar` puede armar (motivo, expediente
seguido o nombre, alias, búsqueda de una sola vez, reenvío, días sin leer,
cuántos edictos, con y sin dirección de la web) y exige el mismo primer párrafo.
"""
import itertools
import re

import pytest

import marcado
import textos
from sender import edictos


def _viejo(plano):
    plano = plano.replace("🔎 ", "")
    esp = r"\s+"
    m = re.fullmatch(r"Encontramos el nombre que buscabas en un edicto\." + esp + r"Buscamos en las publicaciones del Poder Judicial .*? confirmarlo\.(?:" + esp + r"(?:Es el nombre que buscás como «([^»]*)»|Es la búsqueda que pediste)\.)?", plano.strip(), re.S)
    if m:
        return (f"Encontramos un edicto con el nombre {'que guardaste como «' + m.group(1) + '»' if m.group(1) else 'que nos diste'}." + "\n\n"
                "Puede ser otra persona con el mismo nombre: buscamos por nombre, no por cédula.")
    m = re.fullmatch(r"No encontramos el nombre que buscabas en ningún edicto\." + esp + r"Buscamos en las publicaciones del Poder Judicial (.*?)\. Puede estar escrito" + esp
                     + r"de otra forma, o con otro apellido, como el de casada; si querés, probá también" + esp + r"con ese\." + esp + r"(Para probar con otro nombre, entrá acá:" + esp + r"\S+)" + esp
                     + r"Seguimos mirando las publicaciones nuevas\.(?:" + esp + r"(?:Es el nombre que buscás como «([^»]*)»|Es la búsqueda que pediste)\.)?", plano.strip())
    if m:
        return (f"Buscamos {'el nombre que guardaste como «' + m.group(3) + '»' if m.group(3) else 'el nombre que nos diste'} en los edictos {m.group(1)} y no apareció." + "\n\n"
                "Puede figurar escrito de otra forma o con otro apellido, por ejemplo el de casada. Seguimos mirando las publicaciones nuevas." + "\n\n"
                + m.group(2).replace("Para probar con otro nombre, entrá acá:", textos.EDICTOS_CORREO_PROBAR_OTRO_NOMBRE))
    # B909 (n.º 16): el bot cambió de forma (la ventana en la primera línea) y el correo sigue con la suya.
    m = re.fullmatch(r"No encontramos edictos con ese nombre en (?:el|los) (.*?)\." + esp + r"Buscamos en las publicaciones del Poder Judicial\. Puede estar escrito" + esp
                     + r"de otra forma, o con otro apellido, como el de casada; si querés, probá también" + esp + r"con ese\." + esp + r"(Para probar con otro nombre, entrá acá:" + esp + r"\S+)" + esp
                     + r"Seguimos mirando las publicaciones nuevas\.(?:" + esp + r"(?:Es el nombre que buscás como «([^»]*)»|Es la búsqueda que pediste)\.)?", plano.strip())
    if m:
        ventana = "del " + m.group(1) if m.group(1).startswith("último") else "de los " + m.group(1)
        return (f"Buscamos {'el nombre que guardaste como «' + m.group(3) + '»' if m.group(3) else 'el nombre que nos diste'} en los edictos {ventana} y no apareció." + "\n\n"
                "Puede figurar escrito de otra forma o con otro apellido, por ejemplo el de casada. Seguimos mirando las publicaciones nuevas." + "\n\n"
                + m.group(2).replace("Para probar con otro nombre, entrá acá:", textos.EDICTOS_CORREO_PROBAR_OTRO_NOMBRE))
    m = re.fullmatch(r"Encontramos un edicto de un expediente que seguís\." + esp + r"Es el que llamaste «([^»]*)»\.", plano.strip())
    if m:
        return f"Apareció un edicto en el expediente «{m.group(1)}», que seguís."
    # B907 (11): el bot cambió de forma y el correo sigue con la suya; la correspondencia es la misma.
    m = re.fullmatch(r"Apareció un edicto con un nombre que seguís\.\s+En los avisos aparece como «([^»]*)»\. Puede ser de otra persona "
                     r"que se llama igual: con el botón de abajo ves de qué juicio es y qué juzgado lo publicó\.", plano.strip())
    if m:
        return f"Encontramos un edicto con el nombre que guardaste como «{m.group(1)}»."
    return plano


ENLACE = "https://ejemplo.invalid/e/tok"


def _texto_del_bot(aviso, alias, solo):
    """El texto que `procesar` le pasa a `armar_correo`, con sus mismas ramas."""
    if aviso["motivo"] == edictos.TOPE:
        return textos.EDICTOS_AVISO_TOPE
    if aviso["motivo"] == edictos.DEMORA:
        return textos.EDICTOS_AVISO_DEMORA
    if aviso["motivo"] == edictos.RASTREO and not aviso["publicaciones"]:
        return edictos.armar_fin_sin_coincidencias(aviso, alias, solo)[0]
    return edictos.armar_aviso(aviso, ENLACE, alias, solo)[0]


def _casos():
    for (sus, motivo, pubs, reenvios, dias, huellas, alias, solo, base) in itertools.product(
            (None, 7), (edictos.RASTREO, edictos.NUEVO, edictos.TOPE, edictos.DEMORA), ([], ["p"]),
            (0, 1), (False, True), (None, ["a"], ["a", "b"]), (None, "Mamá", "la de Rivera"),
            (False, True), (None, "https://ejemplo.invalid/")):
        aviso = {"suscripcion_id": sus, "seguimiento_id": None if sus else 3, "motivo": motivo,
                 "publicaciones": pubs, "reenvios": reenvios, "dias_sin_leer": dias, "huellas": huellas}
        yield aviso, alias, solo, base


def test_el_correo_dice_lo_mismo_que_con_las_regex():
    vistos = cortos = 0
    for aviso, alias, solo, base in _casos():
        texto = _texto_del_bot(aviso, alias, solo)
        antes = _viejo(edictos._plano_del_bot(texto, base))
        # B1124: un edicto nuevo de un nombre sin alias que mostrar dejó de salir con el texto del bot.
        if (aviso["suscripcion_id"] is None and aviso["motivo"] == edictos.NUEVO and not alias and not aviso["reenvios"]):
            antes = "Encontramos un edicto con el nombre que nos diste."
        # Con varios edictos, la primera línea va en plural.
        if edictos._varios(aviso):
            antes = antes.replace("Encontramos un edicto con el nombre", "Encontramos edictos con el nombre")
        despues = edictos._cuerpo_corto(aviso, alias, solo, base)
        if despues is None:
            despues = edictos._plano_del_bot(texto, base).replace("🔎 ", "")
        else:
            cortos += 1
        assert despues == antes, (aviso, alias, solo, base)
        vistos += 1
    # Que el recorrido pase por las cuatro formas de correo y no solo por la del bot.
    assert vistos == 2 * 4 * 2 * 2 * 2 * 3 * 3 * 2 * 2 and cortos > 100


@pytest.mark.parametrize("aviso,alias,solo,esperado", [
    ({"suscripcion_id": None, "motivo": "rastreo", "publicaciones": ["p"], "dias_sin_leer": False},
     "Mamá", False, textos.EDICTOS_CORREO_ENCONTRADO_ALIAS.format(alias="Mamá")),
    ({"suscripcion_id": None, "motivo": "rastreo", "publicaciones": ["p"], "dias_sin_leer": False},
     "Mamá", True, textos.EDICTOS_CORREO_ENCONTRADO),
    ({"suscripcion_id": 7, "motivo": "nuevo", "publicaciones": ["p"], "dias_sin_leer": False, "huellas": ["a"]},
     "Mamá", False, textos.EDICTOS_CORREO_NUEVO_IUE.format(alias="Mamá")),
    ({"suscripcion_id": None, "motivo": "nuevo", "publicaciones": ["p"], "dias_sin_leer": True},
     "Mamá", False, textos.EDICTOS_CORREO_ENCONTRADO_ALIAS.format(alias="Mamá")),
])
def test_el_correo_lleva_la_constante_de_textos(aviso, alias, solo, esperado):
    texto = _texto_del_bot(aviso, alias, solo)
    mensaje = edictos.armar_correo(aviso | {"chat_id": "a@ejemplo.invalid"}, texto, ENLACE, ENLACE + "/apagar",
                                   "expe <hola@ejemplo.invalid>", textos.PIE, None, "https://ejemplo.invalid/",
                                   alias=alias, solo_busqueda=solo)
    cuerpo = mensaje.get_content()
    assert cuerpo.startswith(esperado)


def test_sin_forma_propia_va_el_texto_del_bot():
    """El tope no tiene forma de correo: el cuerpo es el texto del bot, sin marcas."""
    aviso = {"suscripcion_id": None, "motivo": "tope", "publicaciones": [], "dias_sin_leer": False,
             "chat_id": "a@ejemplo.invalid"}
    mensaje = edictos.armar_correo(aviso, textos.EDICTOS_AVISO_TOPE, None, ENLACE + "/apagar",
                                   "expe <hola@ejemplo.invalid>", textos.PIE, None, "https://ejemplo.invalid/")
    assert mensaje.get_content().startswith(textos.EDICTOS_AVISO_TOPE.split("\n")[0])


def _cuerpo_de_respaldo(aviso, alias, solo):
    texto = _texto_del_bot(aviso, alias, solo)
    assert edictos._cuerpo_corto(aviso, alias, solo, "https://ejemplo.invalid/") is None
    mensaje = edictos.armar_correo(aviso | {"chat_id": "a@ejemplo.invalid"}, texto, ENLACE, ENLACE + "/apagar",
                                   "expe <hola@ejemplo.invalid>", textos.PIE, None, "https://ejemplo.invalid/",
                                   alias=alias, solo_busqueda=solo)
    return mensaje.get_content()


def test_el_respaldo_sin_coincidencias_va_sin_etiquetas_y_lleva_a_la_web():
    """Con días sin leer el fin sin coincidencias sale con el texto del bot: sin
    las etiquetas de Telegram y con la web en lugar del comando del bot."""
    cuerpo = _cuerpo_de_respaldo({"suscripcion_id": None, "seguimiento_id": 3, "motivo": edictos.RASTREO,
                                  "publicaciones": [], "reenvios": 0, "dias_sin_leer": True, "huellas": None},
                                 "Mamá", False)
    assert "<b>" not in cuerpo and "</b>" not in cuerpo
    assert textos.EDICTOS_PROBAR_OTRO_NOMBRE not in cuerpo
    assert "https://ejemplo.invalid/edictos/alta" in cuerpo


def test_el_respaldo_no_nombra_el_boton():
    """Un edicto nuevo de un expediente sin alias sale con el texto del bot, y en el
    correo no hay botón que nombrar."""
    cuerpo = _cuerpo_de_respaldo({"suscripcion_id": 7, "seguimiento_id": None, "motivo": edictos.NUEVO,
                                  "publicaciones": [], "reenvios": 0, "dias_sin_leer": False, "huellas": None},
                                 None, False)
    assert textos.EDICTOS_FRASE_BOTON not in cuerpo

"""B524 (bandeja 26/10/2026, decidido por el responsable): una sola palabra, «resolución», para lo que la persona ve.

Ningún texto que ve la persona dice «decreto», salvo el nombre del comando `/decretos` (un comando es un
identificador) y lo que sea texto del Poder Judicial (el cuerpo de la resolución, el nombre de la dirección
`VerDecreto.php`, lo que viene en un movimiento). Y la página de una resolución lleva la línea de dónde mirar."""
import re
from pathlib import Path

import pytest

import textos
from test_web import fila, montar  # noqa: F401  (el fixture entra por nombre)

RAIZ = Path(__file__).resolve().parent.parent
PALABRA = re.compile(r"decreto", re.I)
# Lo que SÍ puede decir «decreto»: el comando y la dirección del PJ, que no es un texto para nadie.
PERMITIDO = re.compile(r"/decretos\b|VerDecreto\.php|DECRETOS\b")


def _textos_de_la_persona():
    for nombre, valor in vars(textos).items():
        if nombre.startswith("_") or nombre.isupper() is False:
            continue
        if isinstance(valor, str):
            yield nombre, valor
        elif isinstance(valor, (tuple, list)):
            for i, parte in enumerate(valor):
                if isinstance(parte, str):
                    yield f"{nombre}[{i}]", parte
                elif isinstance(parte, (tuple, list)):
                    for j, sub in enumerate(parte):
                        if isinstance(sub, str):
                            yield f"{nombre}[{i}][{j}]", sub


def test_ningun_texto_de_la_persona_dice_decreto_salvo_el_comando_y_la_direccion_del_pj():
    # Los comentarios no están en los valores; las constantes sí. El nombre de la constante no se mira.
    sueltas = [(n, PERMITIDO.sub("", v)) for n, v in _textos_de_la_persona()]
    malas = [(n, PALABRA.search(v).group(0)) for n, v in sueltas if PALABRA.search(v)]
    assert not malas, f"estos textos dicen «decreto»: {malas}"


def test_ninguna_plantilla_dice_decreto_en_lo_que_se_ve():
    malas = []
    for ruta in sorted((RAIZ / "web" / "plantillas").glob("*.html")):
        fuente = re.sub(r"\{#.*?#\}", "", ruta.read_text(encoding="utf-8"), flags=re.S)
        fuente = re.sub(r"<style.*?</style>", "", fuente, flags=re.S)
        fuente = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", "", fuente, flags=re.S)
        visible = PERMITIDO.sub("", re.sub(r"<[^>]+>", " ", fuente))
        if PALABRA.search(visible):
            malas.append(ruta.name)
    assert not malas, f"plantillas con «decreto» a la vista: {malas}"


def test_los_titulos_del_dia_y_de_la_pagina_dicen_resolucion_con_numero():
    assert textos.DIA_RESOLVIO_PAGINA_FECHA.format(fecha="03/09/2026", numeros="123/2026") == "Resolución del 03/09/2026 · 123/2026"
    assert textos.DIA_RESOLVIO_PAGINA_FECHA_VARIOS.format(fecha="03/09/2026", numeros="1, 2") == "Resoluciones del 03/09/2026 · 1, 2"
    # B1331: «Resolución 4204/26», sin «número» ni «nº» delante.
    assert textos.RESOLUCION_ENCABEZADO.format(numero="123/2026", fecha="03/09/2026") == "Resolución 123/2026 del 03/09/2026"
    con_marca = re.compile(r"resoluci(ón|ones)[^.]{0,30}?(\bn[º°]|\bn\.[º°]|\bnro\b|\bnúmero) ?\{", re.I)
    assert not [n for n, v in _textos_de_la_persona() if con_marca.search(v)]
    assert textos.DIA_RESOLVIO_PAGINA_FECHA_SIN_NUMERO.format(fecha="03/09/2026") == "Resolución del 03/09/2026"
    assert textos.BOT_DECRETOS_ITEM.format(fecha="03/09/2026", numero="123/2026") == "03/09/2026, resolución 123/2026"
    assert textos.PREGUNTA_VER_RESOLUCION_EN_PJ == "¿Querés ver esta resolución directamente en el Poder Judicial?"


def test_el_comando_sigue_llamandose_decretos():
    assert "/decretos" in textos.BOT_AYUDA_LISTA if hasattr(textos, "BOT_AYUDA_LISTA") else True
    from bot import comandos
    assert comandos.DECRETOS == "DECRETOS"


def test_la_linea_de_donde_mirar_ya_no_esta_en_la_pagina_de_una_resolucion():
    """B967: «Si acá hay una fecha, una audiencia o un plazo, consultá enseguida» sale de la
    web. Se mira la plantilla y el texto, para que no vuelva por otra constante."""
    fuente = (RAIZ / "web" / "plantillas" / "un_decreto.html").read_text(encoding="utf-8")
    assert "DECRETO_QUE_MIRAR" not in fuente and not hasattr(textos, "DECRETO_QUE_MIRAR")
    plantillas = " ".join(p.read_text(encoding="utf-8") for p in (RAIZ / "web" / "plantillas").glob("*.html"))
    assert "consultá enseguida" not in plantillas

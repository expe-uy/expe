"""Accesibilidad de los textos del bot para lector de pantalla (bandeja `7a65d0e`,
20/10/2026; en desarrollo, no bloquea: `5eef071`).

Telegram no declara conformidad con WCAG: lo que expe controla es el contenido de sus
mensajes y sus botones. Las reglas, sobre TODAS las constantes de texto de usuario:

- un botón dice qué hace: no «Ver», «Acá», «Más» ni un símbolo solo;
- ningún emoji adentro de un botón, y ningún emoji decorativo antes de la información;
- nada que solo se entienda por el formato (negrita, cursiva, monoespaciado);
- los enlaces dicen adónde llevan: la dirección cruda no es el único nombre.

Dos botones del mismo mensaje con el mismo texto es una regla que se arma sobre los
mensajes reales (no sobre las constantes) y queda pendiente del recorrido de B347.
"""
import re

import pytest

import textos

pytestmark = pytest.mark.accesibilidad

_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")
GENERICOS = {"ver", "acá", "aca", "aquí", "aqui", "más", "mas", "clic", "click", "tocá", "tocá acá"}
# UNA PALABRA SUELTA NO ES UNA FALTA: «Cancelar» y «Vigilar» son el verbo de la acción y el
# mensaje de arriba dice sobre qué. Lo que se marca es lo que no dice nada (la lista de arriba).
# Observación para B347: «Vigilar» (BOTON_EDICTOS_SEGUIR_ACTIVAR) es el más corto de los
# verbos; con lector de pantalla conviene oírlo en su mensaje antes de decidir si se alarga.
# Un mismo rótulo para la misma acción en dos pantallas distintas es a propósito.
FORMATO = re.compile(r"\*\*|(?<!\w)__|`|<b>|<i>|<code>")
DIRECCION_CRUDA = re.compile(r"^\s*https?://\S+\s*$")


def botones():
    """Los textos que llevan botones: las constantes `BOTON_*` y las `*_BOTON`."""
    return {n: v for n, v in vars(textos).items()
            if n.isupper() and isinstance(v, str) and (n.startswith("BOTON_") or n.endswith("_BOTON"))
           }


def violaciones_boton(nombre, rotulo):
    palabras = re.findall(r"\w+", rotulo.lower())
    if _EMOJI.search(rotulo):
        yield f"{nombre}: lleva un emoji"
    if not palabras:
        yield f"{nombre}: es solo un símbolo"
    elif rotulo.strip().lower() in GENERICOS:
        yield f"{nombre}: «{rotulo}» no dice qué hace"


def test_los_botones_dicen_que_hacen():
    malos = [v for n, r in botones().items() for v in violaciones_boton(n, r)]
    assert not malos, malos


def test_la_regla_detecta_lo_que_se_le_rompe():
    """La prueba de mutación de esta fila: un botón «Ver», un emoji solo y un símbolo
    solo tienen que ser marcados. Si dejan de serlo, el test de arriba no mira nada."""
    assert list(violaciones_boton("X", "Ver"))
    assert list(violaciones_boton("X", "🔎"))
    assert list(violaciones_boton("X", "➡"))
    assert list(violaciones_boton("X", "Ver 🔎"))
    assert not list(violaciones_boton("X", "Ver la resolución"))
    assert not list(violaciones_boton("X", "Sí"))


def test_ningun_texto_depende_del_formato_ni_es_una_direccion_cruda():
    sueltos = []
    for n, v in vars(textos).items():
        if n.isupper() and isinstance(v, str):
            if FORMATO.search(v):
                sueltos.append((n, "formato"))
            if DIRECCION_CRUDA.match(v) and n not in {"BOT_TELEGRAM_URL", "PJ_BUSCADOR", "PJ_DECRETO", "AYUDA_GRATUITA_URL", "EXPE_MAS_URL", "TESIS_URL", "EUPL_URL", "LICENCIA_URL", "TERMINOS_CAMBIOS_URL", "URCDP_RECLAMO_URL"}:
                sueltos.append((n, "dirección cruda como único texto"))
    assert not sueltos, sueltos


def test_un_emoji_decorativo_no_va_antes_de_la_informacion():
    """El único permitido es el del fin de búsqueda (`EMOJIS_PERMITIDOS`), y ahí la
    información sigue en la primera oración sin depender de él."""
    for n, v in vars(textos).items():
        if n.isupper() and isinstance(v, str) and _EMOJI.match(v.lstrip()):
            resto = _EMOJI.sub("", v).strip()
            assert len(resto.split()) >= 3, f"{n}: el mensaje depende del emoji"

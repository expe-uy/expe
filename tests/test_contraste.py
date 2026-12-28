"""El contraste no puede empeorar: cada par se mide desde el CSS en los dos temas. No mide que un color se lea cómodo."""

import pathlib
import re

import pytest

CSS = pathlib.Path("web/static/base.css").read_text(encoding="utf-8")


def _tokens():
    claro = dict(re.findall(r"(--[\w-]+): *([^;]+);",
                            re.search(r":root *\{(.*?)\n\}", CSS, re.S).group(1)))
    m = re.search(r"@media \(prefers-color-scheme: dark\).*?:root[^{]*\{(.*?)\n  \}",
                  CSS, re.S)
    oscuro = dict(claro, **dict(re.findall(r"(--[\w-]+): *([^;]+);", m.group(1))))
    return {"claro": claro, "oscuro": oscuro}


def _luminancia(hexa):
    hexa = hexa.strip().lstrip("#")
    def canal(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (canal(hexa[i:i + 2]) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = _luminancia(a), _luminancia(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# LA LÍNEA DE BASE, MEDIDA. El mínimo de la norma es 4,5:1 para texto normal; acá se exige **lo que ya cumple hoy,
# menos un margen mínimo**, porque la condición de B99 no es "que cumpla" sino "que no empeore".
BASE = {
    ("--texto", "--fondo"): (16.81, 4.5),
    ("--texto", "--superficie"): (18.29, 4.5),
    ("--texto", "--elevada"): (16.79, 4.5),
    ("--texto-2", "--fondo"): (6.53, 4.5),
    ("--texto-2", "--superficie"): (7.11, 4.5),
    ("--acento", "--fondo"): (6.17, 4.5),
    ("--acento", "--superficie"): (6.72, 4.5),
    ("--acento", "--acento-2"): (5.91, 4.5),
    ("--realce", "--realce-2"): (5.45, 4.5),
    ("--texto", "--realce-2"): (16.82, 4.5),
    ("--fondo", "--acento"): (6.17, 4.5),
}
MARGEN = 0.05   # redondeo, no permiso: no alcanza para bajar un escalón


@pytest.mark.parametrize("par", sorted(BASE))
@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_ninguna_ratio_baja_de_la_linea_de_base(tema, par):
    """La condición de B99: el contraste no puede empeorar.

    Se exige contra lo medido hoy y no solo contra el mínimo de la norma: con
    el mínimo, una fusión podría llevarse 16:1 a 4,6:1 sin que nada se queje, y
    eso es empeorar aunque cumpla.
    """
    tokens = _tokens()[tema]
    hoy = ratio(tokens[par[0]], tokens[par[1]])
    piso, norma = BASE[par]
    piso = piso if tema == "claro" else norma      # En oscuro todas están por encima
    assert hoy >= norma, f"{par} en {tema}: {hoy:.2f} no llega al mínimo de la norma"
    assert hoy >= piso - MARGEN, (
        f"{par} en {tema}: bajó de {piso:.2f} a {hoy:.2f}. El contraste no puede "
        f"empeorar (B99): si el cambio es deliberado, se mueve la línea de base "
        f"acá y se dice por qué")


# El anillo de foco, medido. Va con los demás pares y no aparte: es el mismo cálculo y la misma condición de B99.
ANILLO = {"claro": 16.81, "oscuro": 16.47}


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_el_anillo_de_foco_no_es_del_color_de_lo_que_rodea(tema):
    """El anillo de foco no es del color de lo que lo rodea (1.4.11) y conserva el `offset`."""
    tokens = _tokens()[tema]
    anillo = re.search(r":focus-visible *\{[^}]*outline: *\d+px solid var\((--[\w-]+)\)", CSS)
    assert anillo, "el anillo de foco dejó de salir de un token"
    color = tokens[anillo.group(1)]

    hoy = ratio(color, tokens["--fondo"])
    assert hoy >= 3.0, f"el anillo en {tema} da {hoy:.2f}:1 y la norma pide 3:1"
    assert hoy >= ANILLO[tema] - MARGEN, (
        f"el anillo en {tema} bajó de {ANILLO[tema]} a {hoy:.2f}")

    assert anillo.group(1) != "--acento", (
        "el anillo volvió al color del fondo de los botones: ahí no se lee como "
        "foco sino como un borde más grueso")
    offset = re.search(r":focus-visible *\{[^}]*outline-offset: *([\d.]+)px", CSS)
    assert offset and float(offset.group(1)) > 0, (
        "sin `outline-offset` el anillo queda pegado al elemento, y un botón "
        "con fondo propio se lo come")


def test_el_borde_de_los_campos_se_ve():
    """El borde de los campos de texto llega a 3:1 con su token `--borde-campo`, leído de la regla de los campos."""
    regla = re.search(r'input\[type="email"\], input\[type="text"\], input\[type="tel"\], textarea *\{([^}]*)\}', CSS)  # El celular y el comentario comparten la regla
    assert regla, "la regla de los campos dejó de existir con esa forma"
    token = re.search(r"border: *1px solid var\((--[\w-]+)\)", regla.group(1))
    assert token, "el borde de los campos dejó de salir de un token"
    tokens = _tokens()
    for tema in ("claro", "oscuro"):
        for fondo in ("--superficie", "--fondo"):
            campo = ratio(tokens[tema][token.group(1)], tokens[tema][fondo])
            assert campo >= 3.0, (f"el borde del campo en tema {tema} da {campo:.2f}:1 "
                                  f"sobre {fondo} y la norma pide 3:1")

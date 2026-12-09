"""Las fórmulas frecuentes de una resolución y la frase en llano
que la página muestra debajo del texto.

Las frases viven en `textos.FORMULAS_LLANO` (son texto de usuario); acá viven las variantes con que el juzgado
escribe cada fórmula.

Lee el texto en memoria y devuelve solo los nombres de las fórmulas, nunca una letra del texto (R2).

El matching: sin tildes, sin mayúsculas y con los espacios juntados, frase entera y en bordes de palabra. Que no
distinga mayúsculas no expone a nadie, a diferencia del glosario (`web/glosario.py`): cada variante es una frase de
dos palabras o más, y ningún nombre propio es «cumplido archívese». Un decreto que escribe la fórmula de otra manera no
recibe la frase: es un falso negativo, y la persona queda donde estaba.
"""
import re
import unicodedata

import textos

# La fórmula (la clave de `textos.FORMULAS_LLANO`) y las formas en que se lee en una resolución. Cada variante dice lo
# mismo que la fórmula, palabra por palabra o casi: «téngase presente lo
# informado» no es «lo manifestado» (lo que dijo una de las partes), y «agréguese y estése» no es «téngase presente».
# «Téngase presente lo manifestado» no va en la caja: el glosario ya define «téngase presente»
# en toda resolución que la trae, y la página tendría dos definiciones distintas de lo mismo.
VARIANTES = {
    "Téngase por presentada la demanda":
        ["Téngase por presentada la demanda", "Por presentada la demanda", "Téngase por deducida la demanda"],
    "Confiérese traslado por el término legal":
        ["Confiérese traslado por el término legal", "Córrase traslado por el término legal",
         "De la demanda traslado por el término legal", "Confiérese traslado por el término de ley"],
    "Agréguese y téngase presente":
        ["Agréguese y téngase presente", "Agréguese a sus antecedentes"],
    "Estése a lo dispuesto":
        ["Estése a lo dispuesto", "Estése a lo ordenado", "Estése a lo resuelto"],
    "Vista al Ministerio Público":
        ["Vista al Ministerio Público", "Vista a la Fiscalía", "Vista al Ministerio Público y Fiscal"],
    "Pasen los autos a despacho":
        ["Pasen los autos a despacho", "Pasen los autos al despacho", "Vuelvan los autos a despacho"],
    "Líbrese oficio":
        ["Líbrese oficio a sus efectos", "Ofíciese a sus efectos", "Líbrese el oficio solicitado"],
    "Emplácese al demandado":
        ["Emplácese a la parte demandada", "Emplácese al demandado", "Emplácese a los demandados"],
    "Cúmplase lo dispuesto":
        ["Cúmplase lo dispuesto", "Cúmplase lo ordenado", "Cúmplase lo resuelto"],
    "Por recibidos los autos":
        ["Por recibidos los autos", "Por recibido el expediente", "Por recibidos los presentes autos"],
    "Archívese":
        ["Oportunamente archívese", "Cumplido archívese", "Fecho archívese"],
}


def _normal(texto):
    """Sin tildes, en minúscula y con un solo espacio entre palabras. La «ñ» queda: «año» no es «ano»."""
    salida = []
    for c in unicodedata.normalize("NFD", texto.lower()):
        if unicodedata.category(c) == "Mn" and salida and salida[-1] == "n" and c == "̃":
            salida[-1] = "ñ"
        elif unicodedata.category(c) != "Mn":
            salida.append(c)
    return re.sub(r"\s+", " ", "".join(salida))


_PATRONES = [(nombre, v, re.compile(r"\b" + re.escape(_normal(v)) + r"\b"))
             for nombre, variantes in VARIANTES.items() for v in variantes]


def encontrar(texto):
    """Las fórmulas que trae el texto, cada una una vez y en el orden en que aparecen: [(variante, frase en llano)].

    Lo que se muestra como título es la variante tal como la trae la resolución, no el nombre de la fórmula:
    la caja no puede decir «Téngase presente lo manifestado» de una resolución que no lo dice."""
    if not texto:
        return []
    normal = _normal(texto)
    primera = {}
    for nombre, variante, patron in _PATRONES:
        m = patron.search(normal)
        # La primera en el texto; si dos variantes empiezan en el mismo lugar, la más larga, que es la que está.
        if m and (nombre not in primera or (m.start(), -len(m.group())) < primera[nombre][0]):
            primera[nombre] = ((m.start(), -len(m.group())), variante)
    return [(primera[n][1], textos.FORMULAS_LLANO[n]) for n in sorted(primera, key=lambda n: primera[n][0])]

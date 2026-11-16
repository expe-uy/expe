"""Genera `datos/lenguaje/vocabulario.txt`, el VOCABULARIO CERRADO (lista blanca) de `lenguaje.py`.

.venv/bin/python scripts/lenguaje_vocabulario.py [--salida ARCHIVO]

Bloques, en este orden; una palabra va en el primero que la tiene:
  `# glosario` las palabras de los términos y definiciones de `web/glosario.TERMINOS`
  `# candidatos` los términos candidatos de `consulta-1-movimientos.md` (no se publica; los grupos que lee `scripts/glosario_a_xlsx.candidatos`)
  `# movimientos` los tipos, títulos, detalles y recibos de `scripts/movimientos.MOVIMIENTOS`
  `# textos de usuario` las palabras de los textos que la persona lee (`tests/test_textos.textos_de_usuario`)
  (`datos/lenguaje/excluidas.txt`, a mano, saca de todos los bloques los nombres corrientes y las marcas)
  `# funcionales` escrito a mano y conservado por este script: artículos, preposiciones, conjunciones, pronombres y verbos auxiliares. Es el único bloque que se edita.

**Lista blanca, nunca lista negra.** Un diccionario general del español NO entra en la versión 1 (procedencia y licencia quedan por decidir). Una palabra que además es un nombre propio se cuenta
igual, sin contexto: está en la lista porque es palabra. `tests/test_lenguaje.py::test_el_vocabulario_sale_del_script` compara el archivo con lo que este script genera HOY: si se cambia un texto
de usuario, hay que volver a correrlo.
"""
import pathlib
import re
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ), str(RAIZ / "scripts")]

ARCHIVO = RAIZ / "datos" / "lenguaje" / "vocabulario.txt"
CONSULTA = RAIZ / "consulta-1-movimientos.md"
EXCLUIDAS = RAIZ / "datos" / "lenguaje" / "excluidas.txt"

FUNCIONALES_INICIALES = """\
a ante bajo con contra de del desde durante en entre hacia hasta mediante para por segun sin sobre tras
el la los las un una unos unas lo al
y e o u ni que pero sino aunque como cuando si porque pues donde mientras
se me te le les nos os su sus mi mis tu tus nuestro nuestra nuestros nuestras
este esta estos estas ese esa esos esas aquel aquella aquellos aquellas esto eso aquello
cual cuales quien quienes cuyo cuya cuyos cuyas cuanto cuanta cuantos cuantas
no muy mas menos ya aun tambien tan tanto tanta tantos tantas asi ahi alli aqui
todo toda todos todas otro otra otros otras mismo misma mismos mismas cada algun alguna algunos algunas ningun ninguna
ser es son fue fueron sea sean sido siendo era eran sera seran
estar esta estan estuvo estuvieron este esten estado estando
haber ha han he has habia habian hay hubo haya hayan habra habran habido
tener tiene tienen tuvo tuvieron tenga tengan tenido teniendo
poder puede pueden pudo pueda puedan
deber debe deben debera deberan
hacer hace hacen hizo haga hagan hecho
dar da dan dio de den dado
ir va van fue vaya vayan ido
"""


def _palabras(texto):
    """Las palabras (`[a-z]+`, minúscula, sin tildes) de un texto, con la misma normalización que `lenguaje.py`."""
    from lenguaje import _normal
    return [p for p in re.findall(r"[a-z]+", _normal(texto)) if len(p) >= 2]


def excluidas(archivo=EXCLUIDAS):
    """Las palabras que NO entran (`datos/lenguaje/excluidas.txt`, escrito a mano): nombres de pila y apellidos corrientes, y marcas. Los ejemplos de los textos de usuario traen algunos
    («Rodríguez Silva») y, sin esto, entraban a la lista blanca como si fueran lenguaje judicial."""
    lineas = pathlib.Path(archivo).read_text(encoding="utf-8").splitlines()
    return frozenset(l.strip() for l in lineas if l.strip() and not l.startswith("#"))


def _bloque_funcionales(archivo):
    """El bloque `# funcionales` del archivo actual (para conservarlo), o el inicial."""
    try:
        texto = pathlib.Path(archivo).read_text(encoding="utf-8")
    except OSError:
        return FUNCIONALES_INICIALES
    if "# funcionales\n" not in texto:
        return FUNCIONALES_INICIALES
    return texto.split("# funcionales\n", 1)[1]


def _fuentes():
    from web import glosario
    import glosario_a_xlsx
    import movimientos
    from tests.test_textos import textos_de_usuario

    def glosario_():
        for t in glosario.TERMINOS:
            yield t.frase
            yield t.definicion

    def candidatos_():
        yield from glosario_a_xlsx.candidatos(CONSULTA.read_text(encoding="utf-8"))

    def movimientos_():
        for tipo, ficha in movimientos.MOVIMIENTOS.items():
            yield tipo
            for campo in ("titulo", "detalle", "recibo"):
                yield ficha.get(campo) or ""

    def textos_():
        for _, valor in textos_de_usuario():
            if isinstance(valor, str):
                yield valor

    return (("glosario", glosario_), ("candidatos", candidatos_), ("movimientos", movimientos_), ("textos de usuario", textos_))


def construir(archivo=ARCHIVO):
    """El texto del archivo, determinista."""
    funcionales = _bloque_funcionales(archivo)
    vistas = set(_palabras(funcionales))
    fuera = excluidas()
    if vistas & fuera:
        raise SystemExit(f"el bloque «funcionales» trae palabras excluidas: {sorted(vistas & fuera)}")
    salida = ["# VOCABULARIO CERRADO del conteo del lenguaje judicial: lista blanca, una palabra por línea. LO GENERA `scripts/lenguaje_vocabulario.py`; solo se edita a mano el bloque «funcionales».", ""]
    for nombre, fuente in _fuentes():
        palabras = sorted({p for texto in fuente() for p in _palabras(texto)} - vistas - fuera)
        vistas |= set(palabras)
        salida += [f"# {nombre}", *palabras]
    salida += ["# funcionales\n" + funcionales.rstrip("\n")]
    return "\n".join(salida) + "\n"


def main(argv):
    salida = pathlib.Path(argv[argv.index("--salida") + 1]) if "--salida" in argv else ARCHIVO
    texto = construir(ARCHIVO)
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(texto, encoding="utf-8")
    print(f"{salida}: {len(texto.splitlines())} líneas")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

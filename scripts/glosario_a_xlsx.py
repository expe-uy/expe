#!/usr/bin/env python3
"""
El glosario, entero, a una planilla para que la revise un abogado.

Dos clases de filas, y la planilla las separa:

- **Publicados:** los términos de `web/glosario.py`, que la página ya resalta
  con su definición. Salen del código, así que la planilla dice lo que la
  persona lee hoy.
- **Candidatos:** los de `consulta-1-movimientos.md` (no se publica), que no tienen
  definición y no se muestran. Se leen del documento y no se copian acá: dos
  listas del mismo hecho divergen solas.

Las últimas columnas van vacías, para las respuestas.

Uso:
    python3 scripts/glosario_a_xlsx.py -> glosario.xlsx
    python3 scripts/glosario_a_xlsx.py -o local/glosario.xlsx
"""

import argparse
import pathlib
import re
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from scripts.diccionario_a_xlsx import escribir          # noqa: E402
from web.glosario import TERMINOS                        # noqa: E402

CONSULTA = RAIZ / "consulta-1-movimientos.md"

# Los cuatro grupos de candidatos, con el título de su sección en el documento.
GRUPOS = (
    ("Términos que elegí leyendo", "elegido leyendo decretos"),
    ("Términos que salieron de contar palabras", "medido en los decretos de ocho expedientes"),
    ("Vocabulario penal, todavía sin ninguna definición", "catálogo de datos abiertos del PJ (penal)"),
    # Los de la segunda pasada de diseño, sin medición y sin definición.
    ("Candidatos de la revisión de diseño (26/10/2026)",
     "revisión de diseño del 26/10/2026, por frecuencia en providencias de trámite, sin medición"),
)

COLUMNAS = [
    ("Término", 28),
    ("Estado", 16),
    ("Definición que ve la persona hoy", 60),
    ("De dónde salió", 34),
    ("Cómo se detecta en el texto", 34),
    ("¿La definición es correcta? (sí / no / a medias)", 22),
    ("Definición propuesta, en lenguaje llano", 60),
    ("¿Cambia según el tipo de proceso? ¿En cuáles?", 34),
    ("¿Conviene NO explicarlo? ¿Por qué?", 34),
    ("Comentarios", 40),
]


def _clave(termino):
    return re.sub(r"\s*\(.*?\)", "", termino).strip().lower()


def candidatos(texto):
    """{término: [origen,...]} de las tres listas del documento."""
    salida = {}
    for titulo, origen in GRUPOS:
        partes = texto.split(f"### {titulo}\n", 1)
        if len(partes) != 2:
            raise SystemExit(f"no encuentro la sección «{titulo}» en {CONSULTA.name}")
        seccion = re.split(r"\n#{2,3} ", partes[1], maxsplit=1)[0]
        for linea in seccion.splitlines():
            if linea.startswith("- "):
                salida.setdefault(linea[2:].strip(), []).append(origen)
    return salida


def _deteccion(t):
    if t.patron:
        return f"patrón: {t.patron}"
    if t.es_frase():
        return "frase exacta; admite mayúscula inicial al abrir la oración"
    return "palabra exacta, solo en minúscula (protege apellidos)"


def filas(texto_consulta):
    publicados = {_clave(t.frase): t for t in TERMINOS}
    datos = []
    for t in TERMINOS:
        datos.append([t.frase, "publicado", t.definicion,
                      "borrador propio, sin validar", _deteccion(t), "", "", "", "", ""])
    for termino, origenes in candidatos(texto_consulta).items():
        if _clave(termino) in publicados:
            continue
        datos.append([termino, "candidato", "(sin definición: no se muestra)",
                      "; ".join(origenes), "", "", "", "", "", ""])
    return datos


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-o", "--salida", default="glosario.xlsx")
    args = ap.parse_args()
    datos = filas(CONSULTA.read_text())
    escribir(args.salida, datos, COLUMNAS, "Glosario")
    publicados = sum(1 for f in datos if f[1] == "publicado")
    print(f"{args.salida}: {publicados} publicados, {len(datos) - publicados} candidatos")
    return 0


if __name__ == "__main__":
    sys.exit(main())

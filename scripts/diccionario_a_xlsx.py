#!/usr/bin/env python3
"""
El diccionario de movimientos, entero, a una planilla.

Qué lee el sistema y cómo lo traduce, una fila por tipo. Es para revisar las
traducciones fuera del código: la pregunta que importa no es si el código
funciona, es si lo que le decimos a la persona es cierto.

Sin dependencias nuevas: un.xlsx es un zip con unos XML adentro, y la parte
que usamos es chica. Misma decisión que el conversor a PDF y que el cliente de
Telegram.

Uso:
    python3 scripts/diccionario_a_xlsx.py -> diccionario.xlsx
    python3 scripts/diccionario_a_xlsx.py -o ruta.xlsx
"""

import argparse
import pathlib
import sys
import zipfile
from xml.sax.saxutils import escape

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from scripts.movimientos import MOVIMIENTOS          # noqa: E402
from worker import reglas                                        # noqa: E402

COLUMNAS = [
    ("Tipo (como lo devuelve el WS)", 30),
    ("Nivel", 8),
    ("Avisa en MAS", 12),
    ("Avisa en CLAVE", 14),
    ("Avisa en MENOS", 14),
    ("Procedencia", 22),
    ("Título que ve la persona", 34),
    ("Detalle que ve la persona", 60),
    ("En qué nos apoyamos", 60),
    ("EN DUDA", 50),
]

ORDEN_NIVEL = {"ALTA": 0, "MEDIA": 1, "NULA": 2, None: 3}


def filas():
    """Una por tipo, ordenadas por nivel y después alfabéticamente."""
    for clave, ficha in sorted(MOVIMIENTOS.items(),
                               key=lambda kv: (ORDEN_NIVEL[kv[1]["nivel"]],
                                               kv[0])):
        yield [
            clave,
            ficha["nivel"] or "sin nivel: avisa en los tres",
            *["sí" if reglas.avisa(clave, n) else "no"
              for n in ("MAS", "CLAVE", "MENOS")],
            ficha.get("procedencia", ""),
            ficha.get("titulo", "(se presenta como tipo desconocido)"),
            ficha.get("detalle", ""),
            ficha.get("evidencia", ""),
            ficha.get("duda", ""),
        ]


def _celda(ref, valor, estilo):
    """Todo va como texto: los detalles son párrafos y no hay ningún número
    que sirva para calcular."""
    return (f'<c r="{ref}" t="inlineStr" s="{estilo}">'
            f"<is><t xml:space=\"preserve\">{escape(str(valor))}</t></is></c>")


def _columna(n):
    letra = ""
    while n >= 0:
        letra = chr(ord("A") + n % 26) + letra
        n = n // 26 - 1
    return letra


def hoja(datos, columnas=None):
    columnas = columnas or COLUMNAS
    anchos = "".join(
        f'<col min="{i+1}" max="{i+1}" width="{ancho}" customWidth="1"/>'
        for i, (_, ancho) in enumerate(columnas))
    encabezado = "".join(_celda(f"{_columna(i)}1", t, 1)
                         for i, (t, _) in enumerate(columnas))
    cuerpo = []
    for n, fila in enumerate(datos, start=2):
        celdas = "".join(_celda(f"{_columna(i)}{n}", v, 0)
                         for i, v in enumerate(fila))
        cuerpo.append(f'<row r="{n}">{celdas}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<cols>{anchos}</cols>"
        "<sheetData>"
        f'<row r="1">{encabezado}</row>{"".join(cuerpo)}'
        "</sheetData></worksheet>"
    )


# Dos estilos: normal y encabezado. Los dos con ajuste de línea, porque los
# detalles son párrafos y sin `wrapText` la planilla se lee en una sola línea
# kilométrica.
ESTILOS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border/></borders>'
    '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
    '<cellXfs count="2">'
    '<xf xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
    '<xf xfId="0" fontId="1" applyFont="1" applyAlignment="1">'
    '<alignment vertical="top" wrapText="1"/></xf>'
    "</cellXfs></styleSheet>"
)

def libro(nombre_hoja):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(nombre_hoja)}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )

RELS_LIBRO = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Target="worksheets/sheet1.xml"'
    ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
    '<Relationship Id="rId2" Target="styles.xml"'
    ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"/>'
    "</Relationships>"
)

RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Target="xl/workbook.xml"'
    ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
    "</Relationships>"
)

TIPOS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels"'
    ' ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    '<Override PartName="/xl/styles.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
    "</Types>"
)


def escribir(salida, datos, columnas=None, nombre_hoja="Movimientos"):
    """Lo usan esta planilla y la del glosario (`glosario_a_xlsx.py`)."""
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", TIPOS)
        z.writestr("_rels/.rels", RELS)
        z.writestr("xl/workbook.xml", libro(nombre_hoja))
        z.writestr("xl/_rels/workbook.xml.rels", RELS_LIBRO)
        z.writestr("xl/styles.xml", ESTILOS)
        z.writestr("xl/worksheets/sheet1.xml", hoja(datos, columnas))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-o", "--salida", default="diccionario.xlsx")
    args = ap.parse_args()

    datos = list(filas())
    escribir(args.salida, datos)
    print(f"{args.salida}: {len(datos)} tipos, {len(COLUMNAS)} columnas")
    return 0


if __name__ == "__main__":
    sys.exit(main())

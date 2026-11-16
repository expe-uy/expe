#!/usr/bin/env python3
"""
El reporte semanal del lenguaje judicial: para la validación humana, no para la web.

Imprime, por fuente, las `politicas.LENGUAJE_TOP` palabras y fórmulas más contadas de la semana. De las fórmulas salen solo las que ya tienen `texto` (5 fuentes distintas); las demás
van como «N fórmulas más sin texto todavía, con M apariciones». De los edictos no se guarda nunca el texto: su reporte solo trae cuántas fórmulas y cuántas veces. Sin IUE, sin nombres, sin números de edicto: las tablas no los tienen, así que no hay de dónde sacarlos.

Uso:
    DATABASE_URL=postgresql:///expe python3 scripts/lenguaje_semanal.py [--semana AAAA-MM-DD]
"""
import argparse
import os
import sys
from datetime import date

import psycopg

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import fechas  # noqa: E402
import lenguaje  # noqa: E402
import politicas  # noqa: E402


def reporte(conn, lunes):
    """Las líneas del reporte de la semana que empieza el `lunes`."""
    top = politicas.LENGUAJE_TOP
    salida = [f"Lenguaje judicial, semana del {lunes:%d/%m/%Y}"]
    for fuente in lenguaje.FUENTES:
        salida.append(f"\n== {fuente} ==")
        palabras = conn.execute(
            "select palabra, veces from lenguaje_palabras where semana = %s and fuente = %s"
            " order by veces desc, palabra limit %s", (lunes, fuente, top)).fetchall()
        salida.append("palabras:" + ("" if palabras else " ninguna"))
        salida += [f"  {veces:>7}  {palabra}" for palabra, veces in palabras]
        con_texto = conn.execute(
            "select veces, fuentes_distintas, texto from lenguaje_formulas"
            " where semana = %s and fuente = %s and texto is not null order by veces desc, huella limit %s",
            (lunes, fuente, top)).fetchall()
        salida.append("fórmulas:" + ("" if con_texto else " ninguna con texto todavía"))
        salida += [f"  {veces:>7}  ({fuentes} fuentes)  {texto}" for veces, fuentes, texto in con_texto]
        sin_texto = conn.execute(
            "select count(*), coalesce(sum(veces), 0) from lenguaje_formulas"
            " where semana = %s and fuente = %s and texto is null", (lunes, fuente)).fetchone()
        if sin_texto[0]:
            salida.append(f"  {sin_texto[0]} fórmulas más sin texto todavía, con {sin_texto[1]} apariciones")
    distintas = conn.execute("select count(distinct palabra) from lenguaje_palabras where semana = %s", (lunes,)).fetchone()[0]
    formulas = conn.execute("select count(*) from lenguaje_formulas where semana = %s", (lunes,)).fetchone()[0]
    salida.append(f"\n{distintas} palabras distintas y {formulas} fórmulas contadas en la semana")
    return salida


def main():
    ap = argparse.ArgumentParser(description="El reporte semanal del lenguaje judicial.")
    ap.add_argument("--semana", help="un día cualquiera de la semana, AAAA-MM-DD (por defecto, la actual)")
    args = ap.parse_args()
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    dia = date.fromisoformat(args.semana) if args.semana else fechas.hoy()
    with psycopg.connect(dsn) as conn:
        print("\n".join(reporte(conn, lenguaje.semana(dia))))
    return 0


if __name__ == "__main__":
    sys.exit(main())

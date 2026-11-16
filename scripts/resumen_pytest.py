"""El resumen de una corrida de pytest para el CI.

    python scripts/resumen_pytest.py SALIDA.txt # markdown, para $GITHUB_STEP_SUMMARY
    python scripts/resumen_pytest.py SALIDA.txt --anotaciones # `::error file=…::nombre`, una por test

Por qué existe: el log del CI vive en un almacenamiento que no siempre se puede bajar, y las anotaciones
solo dicen «exit code 1». Un CI cuyo rojo no se puede leer es un rojo que nadie arregla
. El resumen y las anotaciones salen por la API de GitHub (`check-runs/<id>`).

Solo los nombres de los tests y el total, nunca el mensaje de la aserción: puede traer lo que el test
imprimió, y lo que sale del CI queda guardado fuera de nuestro control (R6, R8).
"""
import re
import sys

_FALLO = re.compile(r"^(FAILED|ERROR) (\S+?)(?: - .*)?$")
_TOTAL = re.compile(r"^=*\s*(\d+ (?:failed|passed|error|skipped)[^=]*?) in [\d.]+s")


def leer(texto):
    """({'FAILED': [ids], 'ERROR': [ids]}, línea del total o '')."""
    fallos = {"FAILED": [], "ERROR": []}
    total = ""
    for linea in texto.splitlines():
        m = _FALLO.match(linea.strip())
        if m and m.group(2) not in fallos[m.group(1)]:
            fallos[m.group(1)].append(m.group(2))
        t = _TOTAL.match(linea.strip())
        if t or (re.match(r"^\d+ (failed|passed|error)", linea.strip()) and " in " in linea):
            total = linea.strip(" =")
    return fallos, total


def markdown(fallos, total):
    n = sum(len(v) for v in fallos.values())
    sal = ["## Resultado de la suite", "", f"**{total or '(sin línea de total: la corrida no llegó al final)'}**", ""]
    if n:
        sal.append(f"### Tests que fallan ({n})")
        sal += [f"- `{i}` ({tipo})" for tipo, ids in fallos.items() for i in ids]
    else:
        sal.append("Ningún test falló.")
    return "\n".join(sal) + "\n"


def anotaciones(fallos):
    sal = []
    for tipo, ids in fallos.items():
        for i in ids:
            archivo = i.split("::")[0]
            sal.append(f"::error file={archivo}::{tipo} {i}")
    return "\n".join(sal)


def main(argv):
    if not argv:
        sys.exit("uso: resumen_pytest.py SALIDA.txt [--anotaciones]")
    with open(argv[0], encoding="utf-8", errors="replace") as f:
        fallos, total = leer(f.read())
    if "--anotaciones" in argv[1:]:
        print(anotaciones(fallos))
    else:
        print(markdown(fallos, total), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

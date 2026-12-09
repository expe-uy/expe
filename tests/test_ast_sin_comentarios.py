"""Una limpieza de comentarios no cambia el código (B666).

Para cada módulo de producción se guarda el hash de su árbol sintáctico SIN docstrings (los comentarios con `#` no entran en el árbol).
Si una pasada de comentarios toca una sola instrucción, este test lo dice. Cuando el código cambia a propósito (otra fila), se regenera:

    .venv/bin/python tests/test_ast_sin_comentarios.py regenerar

y el cambio del archivo `ast_sin_comentarios.txt` va en el mismo commit, a la vista.
"""
import ast
import hashlib
import os
import pathlib
import subprocess
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUARDADO = pathlib.Path(__file__).with_name("ast_sin_comentarios.txt")
FUERA = {"tests", "scripts", "informes", "docs", ".venv", ".git", "local", "datos", "node_modules", "__pycache__", "migraciones", ".claude"}

# B1000: corre solo al publicar (`scripts/exportar_publico.py` lo prende con EXPE_PUBLICANDO=1), no en CI ni en el cierre.
solo_al_publicar = pytest.mark.skipif(not os.environ.get("EXPE_PUBLICANDO"), reason="corre al exportar el público (B1000)")


def _sin_docstrings(arbol):
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and nodo.body:
            primero = nodo.body[0]
            if isinstance(primero, ast.Expr) and isinstance(primero.value, ast.Constant) and isinstance(primero.value.value, str):
                nodo.body = nodo.body[1:] or [ast.Pass()]
    return arbol


def huella(ruta):
    arbol = _sin_docstrings(ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta)))
    return hashlib.sha256(ast.dump(arbol).encode()).hexdigest()


def modulos():
    ls = subprocess.run(["git", "ls-files", "*.py"], cwd=RAIZ, capture_output=True, text=True, check=True).stdout.split()
    return sorted(f for f in ls if not set(pathlib.PurePath(f).parts[:-1]) & FUERA and (RAIZ / f).is_file())


def actuales():
    return {f: huella(RAIZ / f) for f in modulos()}


@solo_al_publicar
def test_el_codigo_no_cambio_salvo_los_comentarios():
    guardado = {l.split()[1]: l.split()[0] for l in GUARDADO.read_text(encoding="utf-8").splitlines() if l.strip()}
    ahora = actuales()
    cambiados = sorted(f for f in ahora if f in guardado and ahora[f] != guardado[f])
    nuevos = sorted(set(ahora) - set(guardado))
    # El repo público es un subconjunto: allá no están todos los módulos, y no tiene que fallar por eso.
    faltan = sorted(set(guardado) - set(ahora)) if (RAIZ / "BACKLOG.md").exists() else []
    assert not (cambiados or nuevos or faltan), (
        f"código distinto del guardado (regenerar con `python tests/test_ast_sin_comentarios.py regenerar` si fue a propósito): "
        f"cambiados={cambiados} nuevos={nuevos} faltan={faltan}")


if __name__ == "__main__" and sys.argv[1:] == ["regenerar"]:
    GUARDADO.write_text("".join(f"{h}  {f}\n" for f, h in sorted(actuales().items())), encoding="utf-8")
    print("regenerado:", len(actuales()), "módulos")

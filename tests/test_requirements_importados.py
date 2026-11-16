"""Todo paquete de `requirements.txt` lo importa el código que corre, salvo los que se declaran acá con su motivo.

Un paquete que nadie importa es una dependencia de más: algo que instalar, auditar y mantener sin que haga nada. La lista de
excepciones es corta y cada una dice por qué."""
import pathlib
import re
import subprocess

RAIZ = pathlib.Path(__file__).resolve().parents[1]

# nombre del paquete -> nombre con el que se importa
IMPORTA_COMO = {"psycopg": "psycopg", "pypdfium2": "pypdfium2"}

# Los que no se importan a propósito, y por qué.
NO_SE_IMPORTAN = {
    "gunicorn": "es el servidor que lanza la unit de la web; no lo importa ningún módulo",
    "certifi": "transitiva de requests y boto3, fijada por un aviso de seguridad",
    "urllib3": "transitiva de requests y botocore, fijada por avisos de seguridad",
    "werkzeug": "transitiva de flask, fijada por un aviso de seguridad",
}


def _paquetes():
    nombres = []
    for linea in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines():
        linea = linea.split("#", 1)[0].strip()
        if linea:
            nombres.append(re.split(r"[\[=<>~! ]", linea, maxsplit=1)[0].lower())
    return nombres


def _codigo_que_corre():
    versionados = subprocess.run(["git", "ls-files", "*.py"], cwd=RAIZ, capture_output=True, text=True, check=True).stdout.split()
    return [RAIZ / f for f in versionados if not f.startswith(("tests/", "informes/"))]


def test_todo_paquete_de_requirements_se_importa_en_el_codigo_que_corre():
    fuentes = "\n".join(f.read_text(encoding="utf-8") for f in _codigo_que_corre())
    sin_usar = []
    for paquete in _paquetes():
        if paquete in NO_SE_IMPORTAN:
            continue
        modulo = IMPORTA_COMO.get(paquete, paquete)
        if not re.search(rf"^\s*(?:import|from)\s+{re.escape(modulo)}\b", fuentes, re.M):
            sin_usar.append(paquete)
    assert not sin_usar, f"requirements.txt pide paquetes que ningún módulo importa: {sin_usar}"


def test_las_excepciones_siguen_en_requirements():
    """Si una excepción ya no está en el archivo, sobra de esta lista."""
    assert set(NO_SE_IMPORTAN) <= set(_paquetes())

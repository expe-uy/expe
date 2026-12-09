"""Configuración de la corrida de tests.

1. Bytecode cacheado: se apaga, porque un `.pyc` viejo puede correr en lugar del fuente editado.
2. Los salteos se cuentan y se dicen al final. Un test que se saltea en
   silencio es un test que no existe, con la apariencia de que existe.
"""

import os
import pathlib
import shutil
import socket
import sys

# ---------------------------------------------------------------------------
# 1. El .pyc viejo que se da por bueno
# ---------------------------------------------------------------------------
# CÓMO FALLA. Python decide si un `.pyc` sirve comparando el mtime y el tamaño
# del fuente contra los que guardó en la cabecera del bytecode. Si un archivo
# se edita dejándolo del MISMO LARGO y dentro del MISMO SEGUNDO, los dos
# coinciden y Python corre el bytecode viejo.
# No es hipotético y no es raro: es exactamente lo que pasa al cambiar un
# dígito por otro, que es la edición más común cuando uno prueba si un test
# agarra algo. `MINUTOS_MARGEN_CHEQUEO = 5` -> `= 0` tiene el mismo largo.
# Lo peor es la forma del síntoma: el test pasa. No hay error ni aviso, y la conclusión que uno saca («el test no lo
# agarra» o «el arreglo anduvo») es la contraria de la verdad.
# El arreglo es no tener bytecode. `dont_write_bytecode` corta la mitad que
# crea; el barrido de abajo corta la mitad que queda de corridas anteriores.
# Cuesta recompilar en cada corrida, que en este proyecto es menos de un
# segundo, y no se paga en producción: los procesos no pasan por acá.
sys.dont_write_bytecode = True

RAIZ = pathlib.Path(__file__).resolve().parent


def _barrer_bytecode():
    for d in RAIZ.rglob("__pycache__"):
        if ".venv" not in d.parts:
            shutil.rmtree(d, ignore_errors=True)


_barrer_bytecode()


# ---------------------------------------------------------------------------
# La suite no sale a la red
# ---------------------------------------------------------------------------
# Una prueba que se olvida de poner el doble no puede mandar un aviso real, ni
# llamar a SES, a GitHub o al Poder Judicial. Dos cortes: el `connect` de este
# proceso, y para los subprocesos un proxy que no existe y ninguna credencial.
# La única que sale es la del contrato con el PJ, que se pide con
# `EXPE_CONTRATO_PJ=si`. `ssh` no pasa por ninguno de los dos.

class RedCortada(OSError):
    pass


def _es_local(direccion):
    if not isinstance(direccion, tuple):  # Un socket de archivo
        return True
    host = str(direccion[0])
    return host in ("localhost", "::1", "0.0.0.0", "::", "") or host.startswith("127.")


def _cortar_la_red():
    for nombre in ("connect", "connect_ex"):
        def cortado(self, direccion, _real=getattr(socket.socket, nombre)):
            if not _es_local(direccion):
                raise RedCortada(f"la suite no sale a la red: {direccion[0]}")
            return _real(self, direccion)
        setattr(socket.socket, nombre, cortado)
    for variable in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        os.environ[variable] = os.environ[variable.lower()] = "http://127.0.0.1:9"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1,::1"
    for variable in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "ALERTAS_TELEGRAM_TOKEN", "ALERTAS_CHAT_ID", "EXPE_ALERTAS_REAL",
                     "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE"):
        os.environ.pop(variable, None)
    os.environ["AWS_SHARED_CREDENTIALS_FILE"] = os.environ["AWS_CONFIG_FILE"] = os.devnull
    os.environ["AWS_EC2_METADATA_DISABLED"] = "true"


if os.environ.get("EXPE_CONTRATO_PJ") != "si":
    _cortar_la_red()


# ---------------------------------------------------------------------------
# 2. Los salteos no pueden ser silenciosos
# ---------------------------------------------------------------------------
# `tests/test_integracion.py` se saltea entero si no hay Postgres, y es el que
# sostiene las reglas que los dobles no pueden cubrir: un `ON CONFLICT` que no
# encuentra su índice, una función que parsea y no existe, el lote contaminado.
# En una máquina sin base esas reglas no están sostenidas y la corrida termina
# diciendo «N passed, M skipped», con el número de salteados perdido entre
# miles. Del lado de quien lee, verde es verde.
# Acá se dice con todas las letras al final, con el motivo y con qué quedó sin
# verificar.

_SALTEOS = []


def pytest_runtest_logreport(report):
    # `setup` es el salteo por módulo o por fixture —el caso de Postgres— y
    # `call` el `pytest.skip` de adentro del test. Los dos cuentan: los dos
    # dejan una regla sin verificar.
    if report.skipped and report.when in ("setup", "call"):
        motivo = report.longrepr[2] if isinstance(report.longrepr, tuple) else ""
        _SALTEOS.append((report.nodeid, motivo.replace("Skipped: ", "").strip()))


def pytest_terminal_summary(terminalreporter):
    if not _SALTEOS:
        return
    por_motivo = {}
    for nodeid, motivo in _SALTEOS:
        por_motivo.setdefault(motivo, []).append(nodeid)

    tr = terminalreporter
    tr.write_sep("=", "REGLAS SIN VERIFICAR EN ESTA CORRIDA", yellow=True)
    for motivo, ids in sorted(por_motivo.items(), key=lambda x: -len(x[1])):
        archivos = sorted({i.split("::")[0] for i in ids})
        tr.write_line(f"  {len(ids)} tests salteados: {motivo}")
        for a in archivos:
            tr.write_line(f"      {a}")
    tr.write_line("")
    tr.write_line("  Un test que se saltea en silencio es un test que no "
                  "existe, con la")
    tr.write_line("  apariencia de que existe. Estas reglas NO quedaron "
                  "sostenidas hoy.")


import itertools

import pytest as _pytest


@_pytest.fixture(autouse=True)
def _sin_canal_de_alertas(monkeypatch):
    """Ningún test avisa de verdad: sin esto, un bot de prueba corrido con las
    credenciales del entorno le mandaría un mensaje real a quien opera."""
    monkeypatch.delenv("ALERTAS_TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("ALERTAS_CHAT_ID", raising=False)
    monkeypatch.delenv("REMITENTE", raising=False)  # El aviso también sale por correo si el entorno lo trae; ningún test lo hereda
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("EXPE_ALERTAS_REAL", raising=False)  # El envío real exige esta variable y ningún test la hereda


@_pytest.fixture(scope="session")
def _aislados(tmp_path_factory):
    """La carpeta madre de las de `_latido_aislado`. Una por corrida y no `tmp_path` por test: pytest numera cada `tmp_path`
    recorriendo todas las anteriores, y con 14.000 casos de claridad eso eran 100 de sus 130 segundos."""
    return tmp_path_factory.mktemp("aislados"), itertools.count()


@_pytest.fixture(autouse=True)
def _latido_aislado(monkeypatch, _aislados):
    """Ningún test escribe el latido real de la cola (`local/cola/estado.json`).
    Los scripts de la cola heredan COLA_DIR, así que esto cubre también a los subprocesos."""
    base, numeros = _aislados
    propia = base / str(next(numeros))
    propia.mkdir()
    monkeypatch.setenv("COLA_DIR", str(propia / "cola_aislada"))
    # El cerrojo de la lectura de edictos es un archivo; que no se comparta entre tests.
    monkeypatch.setenv("EXPE_LOCK_LECTURA", str(propia / "lectura-aviso.lock"))
    # En Linux la extracción de PDF corre en un proceso hijo con techo de memoria; los tests extraen cientos de PDF de juguete y no
    # tienen por qué lanzar un proceso por cada uno. Los tests del hijo (`tests/test_pdf_hostil.py`) borran esta variable.
    monkeypatch.setenv("EXPE_PDF_SIN_HIJO", "1")


def pytest_configure(config):
    # Los chequeos de accesibilidad INFORMAN y no bloquean:
    # corren con la suite y se pueden correr aparte con `-m accesibilidad`.
    config.addinivalue_line("markers", "accesibilidad: chequeo de accesibilidad (informa, no bloquea)")


# Si está `scripts/pytest_taller.py`, la corrida suma al terminar los controles del repositorio de desarrollo;
# la copia pública no lo trae y corre sin ellos.
_TALLER = RAIZ / "scripts" / "pytest_taller.py"
if _TALLER.exists():
    import runpy

    pytest_sessionfinish = runpy.run_path(str(_TALLER))["pytest_sessionfinish"]


@_pytest.fixture
def llaves_apagadas(monkeypatch):
    """`ALTA_WEB_ACTIVA` y `BOT_PUBLICO` apagadas en este test, sin depender de lo que valga el módulo.

    Un test que describe el estado apagado leyendo la constante del módulo se pondría rojo el día que el commit del
    lanzamiento las prende, sin que nada esté mal. Con esto dicen «apagado» porque lo apagaron ellos. Los tests que guardan el valor de producción (`... Is False`) NO la usan: esos sí
    tienen que mirar la constante, y el commit del lanzamiento los cambia a propósito."""
    import politicas
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", False)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)


@_pytest.fixture
def textos_apagados(monkeypatch):
    """Las llaves apagadas Y `textos` RECARGADO: buena parte de su contenido se arma al importar según las llaves (las
    preguntas frecuentes tapadas, el texto del correo), así que parchear la constante no alcanza. Se
    recarga con las llaves apagadas y, al terminar, se deshace el parche y se vuelve a recargar con las del módulo. Es la
    misma técnica de `con_correo` en `tests/test_textos_con_correo.py`."""
    import importlib
    import politicas
    import textos
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", False)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    importlib.reload(textos)
    try:
        yield textos
    finally:
        monkeypatch.undo()
        importlib.reload(textos)

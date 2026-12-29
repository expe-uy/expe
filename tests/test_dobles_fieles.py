"""Los dobles imitan la firma del real, comparando nombres de parámetros."""

import importlib
import inspect

import pytest

CASOS = [
    ("tests.test_bot", "RepoFalso", "bot.repositorio"),
    ("tests.test_bot_edictos", "RepoEdictos", "bot.repositorio"),
    ("tests.test_telegram", "BotRepoFalso", "bot.repositorio"),
    ("tests.test_telegram", "RepoTelegramFalso", "telegram.repositorio"),
    ("tests.test_envio", "RepoFalso", "sender.repositorio"),
    ("tests.test_dry_run", "RepoSobreConexion", "sender.repositorio"),
    ("tests.test_chequeo", "RepoFalso", "worker.repositorio"),
    # B9, la salida del seguimiento desde el correo.
    ("tests.test_edictos_apagar_web", "Repo", "web.repositorio"),
    ("tests.test_sender_edictos", "RepoCorreo", "sender.edictos"),
    ("tests.test_correos_edictos", "RepoConBaja", "sender.edictos"),   # Suma `token_de_baja` al doble de correo
    # LOS CINCO QUE FALTABAN. La lista estaba escrita a mano y
    # cubría siete de las catorce clases de doble que hay en `tests/`: el test
    # de abajo ya no deja que una nueva quede afuera.
    ("tests.test_alta", "RepoFalso", "web.repositorio"),
    ("tests.test_alta", "BotRepoFalso", "bot.repositorio"),
    ("tests.test_web", "RepoFalso", "web.repositorio"),
    # EL MISMO DOBLE IMITA DOS MÓDULOS: la página lee cosas
    # del bot (los decretos, la consulta) así que su repositorio falso responde
    # por los dos. Declarado uno solo, las cuatro funciones del bot no se
    # comparaban contra nada: no eran «helpers propios», eran el otro contrato.
    ("tests.test_web", "RepoFalso", "bot.repositorio"),
    ("tests.test_inactividad", "RepoFalso", "inactividad.repositorio"),
    ("tests.test_sender_edictos", "RepoFalso", "sender.edictos"),
    # Volver a mandar el enlace de un resultado.
    ("tests.test_edictos_reenviar", "RepoConResultado", "bot.repositorio"),
    ("tests.test_edictos_reenviar", "RepoWeb", "web.repositorio"),
]

# Los dobles que NO imitan un repositorio real, con su motivo. Una lista de
# excepciones explícita, no un filtro que los deje pasar en silencio.
SIN_REAL = {
    ("tests.test_bot", "RepoConRefresco"): "subclase de RepoFalso, que ya se cruza",
    ("tests.test_telegram", "BotRepoConPendiente"): "subclase de BotRepoFalso",
    ("tests.test_bot_edictos", "RepoEdictos"): "subclase de RepoFalso, y ya está arriba",
}


def _forma(f, saltar=0):
    """(cantidad de parámetros, opcionales): los posicionales se comparan por cantidad y los que tienen default, por nombre."""
    ps = list(inspect.signature(f).parameters.values())[saltar:]
    return len(ps), tuple(sorted(p.name for p in ps
                                 if p.default is not inspect.Parameter.empty))


@pytest.mark.parametrize("modulo, clase, real", CASOS)
def test_el_doble_tiene_la_firma_de_lo_que_imita(modulo, clase, real):
    doble = getattr(importlib.import_module(modulo), clase)
    verdadero = importlib.import_module(real)

    comparados = 0
    for nombre, crudo in vars(doble).items():
        estatico = isinstance(crudo, (staticmethod, classmethod))
        metodo = getattr(doble, nombre)
        if nombre.startswith("_") or not callable(metodo):
            continue
        original = getattr(verdadero, nombre, None)
        if original is None:
            # Helper propio del doble, no algo que imite. Se permite.
            continue
        comparados += 1
        # El doble lleva `self` de más salvo que sea estático o de clase.
        assert _forma(metodo, 0 if estatico else 1) == _forma(original), (
            f"{clase}.{nombre} ya no imita a {real}.{nombre}")

    assert comparados, f"{clase} no imita ningún método de {real}"


def test_ningun_doble_inventa_un_metodo_que_el_real_no_tiene():
    """Ningún doble inventa un método que el real no tiene, contra la unión de los reales que imita (un método así dio 500 en
    producción).
    """
    reales = {}
    for modulo, clase, real in CASOS:
        reales.setdefault((modulo, clase), []).append(real)
    inventados = []
    for (modulo, clase), rs in reales.items():
        doble = getattr(importlib.import_module(modulo), clase)
        mods = [importlib.import_module(r) for r in rs]
        for nombre in vars(doble):
            if nombre.startswith("_") or not callable(getattr(doble, nombre, None)):
                continue
            if not any(hasattr(m, nombre) for m in mods):
                inventados.append(f"{clase}.{nombre} (contra {', '.join(rs)})")
    assert not inventados, (
        "dobles con métodos que ningún real tiene: " + str(inventados))


def test_ningun_doble_queda_sin_cruzar():
    """Avisa cuando aparece un doble nuevo que nadie cruzó con su real."""
    import pathlib
    import re

    cubiertos = {(m, c) for m, c, _ in CASOS} | set(SIN_REAL)
    sueltos = []
    for ruta in sorted(pathlib.Path("tests").glob("test_*.py")):
        modulo = f"tests.{ruta.stem}"
        for clase in re.findall(r"^class (\w*Repo\w*)\b", ruta.read_text(), re.M):
            if (modulo, clase) not in cubiertos:
                sueltos.append(f"{modulo}.{clase}")
    assert sueltos == [], (
        "dobles de repositorio que nadie cruza contra el real: "
        f"{sueltos}. Agregalos a CASOS, o a SIN_REAL con su motivo.")

"""
Los dobles imitan la firma de lo que dicen imitar.

Sección 14. Un doble que quedó con la firma vieja es un test que miente por
otro camino: pasa en verde ejercitando un contrato que ya no existe. Pasó con
`BotRepoFalso.guardar_estado(..., borrar_pedido=False)`, que siguió verde
después de que `borrar_pedido_at` se reemplazara por `confirmacion`.

Esto compara nombres de parámetros, no comportamiento. Es barato y agarra
justo el caso que se escapa: la firma que se quedó atrás.
"""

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
    # B9, la salida del seguimiento desde el correo (16/09/2026).
    ("tests.test_edictos_apagar_web", "Repo", "web.repositorio"),
    ("tests.test_sender_edictos", "RepoCorreo", "sender.edictos"),
    ("tests.test_b617_correos", "RepoConBaja", "sender.edictos"),   # B617 (1): suma `token_de_baja` al doble de correo
    # LOS CINCO QUE FALTABAN (15/09/2026). La lista estaba escrita a mano y
    # cubría siete de las catorce clases de doble que hay en `tests/`: el test
    # de abajo ya no deja que una nueva quede afuera.
    ("tests.test_alta", "RepoFalso", "web.repositorio"),
    ("tests.test_alta", "BotRepoFalso", "bot.repositorio"),
    ("tests.test_web", "RepoFalso", "web.repositorio"),
    # EL MISMO DOBLE IMITA DOS MÓDULOS (24/09/2026, B266): la página lee cosas
    # del bot —los decretos, la consulta— así que su repositorio falso responde
    # por los dos. Declarado uno solo, las cuatro funciones del bot no se
    # comparaban contra nada: no eran «helpers propios», eran el otro contrato.
    ("tests.test_web", "RepoFalso", "bot.repositorio"),
    ("tests.test_inactividad", "RepoFalso", "inactividad.repositorio"),
    ("tests.test_sender_edictos", "RepoFalso", "sender.edictos"),
    # B266, volver a mandar el enlace de un resultado (24/09/2026).
    ("tests.test_edictos_reenviar", "RepoConResultado", "bot.repositorio"),
    ("tests.test_edictos_reenviar", "RepoWeb", "web.repositorio"),
    # B1055, «Edicto erróneo».
    ("tests.test_b1055_edicto_erroneo_web", "_RepoWeb", "web.repositorio"),
    ("tests.test_b1055_edicto_erroneo_web", "_RepoSender", "sender.edictos"),
]

# Los dobles que NO imitan un repositorio real, con su motivo. Una lista de
# excepciones explícita, no un filtro que los deje pasar en silencio.
SIN_REAL = {
    ("tests.test_bot", "RepoConRefresco"): "subclase de RepoFalso, que ya se cruza",
    ("tests.test_telegram", "BotRepoConPendiente"): "subclase de BotRepoFalso",
    ("tests.test_bot_edictos", "RepoEdictos"): "subclase de RepoFalso, y ya está arriba",
}


def _forma(f, saltar=0):
    """(cuántos parámetros, qué opcionales hay).

    Los posicionales se comparan por CANTIDAD y no por nombre: el doble puede
    llamarle `uid` a lo que el real llama `usuario_id` y sigue siendo fiel,
    porque se pasan por posición. Los que tienen default sí se comparan por
    nombre, porque los call sites los pasan por nombre y son justo los que
    cambian cuando cambia el contrato.
    """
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
        # EL DOBLE LLEVA `self` DE MÁS, SALVO QUE SEA ESTÁTICO O DE CLASE
        # (16/09/2026). El descuento fijo de 1 daba un falso ROJO con un doble
        # de `@staticmethod` —le restaba un parámetro que no existe— y, peor,
        # PODÍA DAR UN FALSO VERDE: un doble estático con un parámetro de más
        # quedaba igualado con el real. Un `classmethod` accedido por la clase
        # ya viene ligado, así que tampoco lleva uno de más.
        #
        # Es la forma de 14.3 adentro del instrumento que existe para
        # encontrarla: una verificación con una suposición sobre lo que mide.
        assert _forma(metodo, 0 if estatico else 1) == _forma(original), (
            f"{clase}.{nombre} ya no imita a {real}.{nombre}")

    assert comparados, f"{clase} no imita ningún método de {real}"


def test_ningun_doble_inventa_un_metodo_que_el_real_no_tiene():
    """LA DIRECCIÓN QUE FALTABA, Y POR LA QUE PASÓ EL BUG DEL 24/09/2026.

    `test_el_doble_tiene_la_firma_de_lo_que_imita` compara **los métodos que los
    dos tienen**, y a los que están solo en el doble los saltea con un
    `continue` que dice «helper propio del doble». Ahí se coló `resolver_edicto`:
    el doble de `/e/<token>/apagar` la traía, el real no, y **las dos rutas daban
    500 en producción desde el 16/09** sin que nada se pusiera rojo.

    UN MÉTODO QUE SOLO EXISTE EN EL DOBLE ES UNA AFIRMACIÓN SOBRE UN CONTRATO
    QUE NO EXISTE. Da lo mismo que se llame helper: el test que lo usa pasa en
    verde sobre un camino que en producción revienta.

    SE MIRA CONTRA LA UNIÓN de los reales que el doble declara imitar, porque uno
    puede imitar dos —el de la web responde también por el del bot— y exigirlo
    contra uno solo marcaría como inventado lo que es el otro contrato.

    MEDIDO AL ESCRIBIRLO: con los reales bien declarados sobran **cero**, así que
    no hace falta ninguna lista de excepciones. Si algún día hace falta una, va
    con su motivo escrito, como `SIN_REAL`: una lista de permitidos sin motivo es
    cómo un test de este archivo se desactiva solo (14.3).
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
    """LA LISTA DE ARRIBA ESTABA ESCRITA A MANO Y CUBRÍA LA MITAD (15/09/2026).

    Siete de catorce: quedaban afuera los dos del alta web, el de la web, el de
    inactividad y el del sender de edictos. Una lista escrita no tiene
    verificación (sección 14.5), y acá lo que se pierde es justo lo que este
    archivo existe para encontrar: un doble con la firma vieja pasa en verde.

    Esto no adivina a qué real imita cada uno —eso hay que decirlo— pero sí
    avisa cuando aparece uno nuevo que nadie cruzó.
    """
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

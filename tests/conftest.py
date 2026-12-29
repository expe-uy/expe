"""Ninguna prueba lee el Llavero real de quien la corre: con la clave guardada, una prueba de
«sin clave» pasaría o fallaría según la Mac. `EXPE_LLAVERO_CMD=false` = el Llavero siempre vacío."""
import pytest


@pytest.fixture(autouse=True)
def _llavero_vacio(monkeypatch):
    monkeypatch.setenv("EXPE_LLAVERO_CMD", "false")


@pytest.fixture(autouse=True)
def _sin_lanzar_la_busqueda_de_edictos(monkeypatch):
    """La web y el bot lanzan `tanda_edictos --solo-rastreos` en otro proceso, con el entorno de quien corre la suite (que puede
    apuntar a la base local, R6). Ninguna prueba lo lanza; la que mira el disparo lo vuelve a parchear."""
    import tanda_edictos
    monkeypatch.setattr(tanda_edictos, "disparar_busqueda", lambda: True)


@pytest.fixture(autouse=True)
def _resultado_primero_apagado_por_defecto(monkeypatch):
    """`ALTA_RESULTADO_PRIMERO` vale True en producción, y casi todos los tests del alta son del flujo de siempre (el
    correo primero). Acá nace APAGADA para la suite; el test que la necesita la prende a mano, y el valor de
    producción lo prueba `tests/test_resultado_primero.py` llamando a `politicas._alta_resultado_primero({})`,
    no leyendo este atributo."""
    import politicas
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", False)


@pytest.fixture(autouse=True)
def _alta_sin_prueba_de_trabajo(monkeypatch):
    """Casi todos los tests del alta mandan el formulario a mano, sin navegador que haga el cálculo. La prueba del envío la
    mira `tests/test_captcha_del_alta.py`, que la vuelve a poner."""
    monkeypatch.setattr("web.alta.motivo_de_la_prueba", lambda conectar, form, ahora: None)


def pytest_configure(config):
    """`CI_PARTE` y `CI_PARTES` se leen acá una vez, se guardan en `config` y se sacan de `os.environ`: un test que
    lanza pytest en un subproceso no las hereda (heredadas, el subproceso partía su colección y devolvía
    «deselected» en vez de «skipped»). Con `pytest -n`, cada worker con su propia base. `DATABASE_URL_TEST` (la del
    CI, `expe_integracion`) se reescribe en cada worker a `expe_integracion_gwN`... con el sufijo de prueba al
    final: `expe_gwN_integracion`. Así la guarda de `bases.es_base_de_prueba` la sigue aceptando. Sin xdist no hace
    nada."""
    import os
    config._ci_partes = getattr(config, "workerinput", {}).get("ci_partes") or _partes_pedidas()
    if config.pluginmanager.hasplugin("xdist"):
        config.pluginmanager.register(_PasaLaParticion(), "pasa-la-particion")
    os.environ.pop("CI_PARTE", None)
    os.environ.pop("CI_PARTES", None)
    trabajador = os.environ.get("PYTEST_XDIST_WORKER")
    dsn = os.environ.get("DATABASE_URL_TEST")
    if not (trabajador and dsn) or "://" not in dsn:
        return
    import bases
    nombre = bases.nombre_de_base(dsn)
    sufijo = next((x for x in bases.SUFIJOS_DE_PRUEBA if nombre.endswith(x)), None)
    if not sufijo or nombre.endswith(f"_{trabajador}{sufijo}"):
        return   # ya es la de este worker: un test que vuelve a llamar acá no le agrega otra vez el sufijo
    propio = f"{nombre[: -len(sufijo)]}_{trabajador}{sufijo}"
    cabeza, _, cola = dsn.partition("://")[2].partition("/")
    _, signo, consulta = cola.partition("?")
    os.environ["DATABASE_URL_TEST"] = f"{dsn.partition('://')[0]}://{cabeza}/{propio}{signo}{consulta}"


def _duraciones_conocidas():
    """`{archivo: segundos}` de `tests/duraciones_ci.txt` (JSON con extensión .txt: la guarda de datos crudos rechaza
    los .json; lo regenera `scripts/duraciones_ci.py`); `{}` si no está o está roto."""
    import json
    import pathlib
    try:
        datos = json.loads((pathlib.Path(__file__).with_name("duraciones_ci.txt")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: float(v) for k, v in datos.items() if isinstance(v, (int, float))} if isinstance(datos, dict) else {}


def repartir_archivos(conteos, partes, duraciones=None):
    """B1076: `{archivo: parte}` (1..partes) que equilibra el tiempo de cada parte, sin partir un archivo (los fixtures
    de módulo no corren dos veces). Cada archivo pesa lo que dice `duraciones` (segundos); uno que no está pesa la
    mediana de los conocidos, y sin ningún dato pesa su cantidad de tests. Los archivos de más a menos peso (empate:
    por nombre) van, uno a uno, a la parte con menos peso acumulado. Es función de la colección y del json
    versionado, iguales en las dos máquinas del CI."""
    duraciones = duraciones or {}
    conocidas = sorted(duraciones[a] for a in conteos if a in duraciones)
    mediana = conocidas[len(conocidas) // 2] if conocidas else None
    peso = {a: (duraciones[a] if a in duraciones else (mediana if mediana is not None else n)) for a, n in conteos.items()}
    carga = [0.0] * partes
    reparto = {}
    for archivo, w in sorted(peso.items(), key=lambda kv: (-kv[1], kv[0])):
        i = min(range(partes), key=lambda k: (carga[k], k))
        reparto[archivo] = i + 1
        carga[i] += w
    return reparto


def _partes_pedidas(env=None):
    """`(parte, partes)` si `CI_PARTE` y `CI_PARTES` están puestas y son válidas; `None` si no (la Mac, el cierre: no cambia nada).
    Si están puestas pero rotas falla fuerte: una parte mal escrita que no corre nada sería un CI verde sin tests."""
    import os
    env = os.environ if env is None else env
    parte, partes = env.get("CI_PARTE"), env.get("CI_PARTES")
    if not parte and not partes:
        return None
    if not (parte and partes and parte.isdigit() and partes.isdigit() and 1 <= int(parte) <= int(partes)):
        raise pytest.UsageError(f"CI_PARTE={parte!r} y CI_PARTES={partes!r}: tienen que ser dos enteros con 1 <= parte <= partes")
    return int(parte), int(partes)


class _PasaLaParticion:
    """Los workers de xdist nacen después de `pytest_configure` del controlador, ya sin las variables: se las pasamos por acá.
    Se registra solo si xdist está (con `-p no:xdist` el hook no existe y pytest rechazaría el nombre)."""

    def pytest_configure_node(self, node):
        node.workerinput["ci_partes"] = getattr(node.config, "_ci_partes", None)


def pytest_collection_modifyitems(config, items):
    pedido = getattr(config, "_ci_partes", None)
    if pedido is None:
        return
    parte, partes = pedido
    conteos = {}
    for i in items:
        archivo = i.nodeid.partition("::")[0]
        conteos[archivo] = conteos.get(archivo, 0) + 1
    reparto = repartir_archivos(conteos, partes, _duraciones_conocidas())
    quedan = [i for i in items if reparto[i.nodeid.partition("::")[0]] == parte]
    ids = {id(i) for i in quedan}
    afuera = [i for i in items if id(i) not in ids]
    if afuera:
        config.hook.pytest_deselected(items=afuera)
    items[:] = quedan

"""
El banco de pruebas sin los límites de R8, y la lista de lo que tiene distinto
de producción (B234, 21/09/2026, pedido del responsable).

Nombres inventados (R5).
"""

import pathlib
import re
from datetime import datetime

import pytest

import marcado
import politicas
import textos
from bot import sesion
from tests.test_bot_edictos import (BUSQUEDA_HECHA, BUSQUEDA_PEDIDA, SIN_CUPO,
                                    RepoEdictos, activo, hablar)  # noqa: F401

RAIZ = pathlib.Path(__file__).resolve().parent.parent
PRUEBA = {"DATABASE_URL": "postgresql:///expe_prueba"}
PRODUCCION = {"DATABASE_URL": "postgresql:///expe"}


# --- la variable ---------------------------------------------------------------

def test_sin_la_variable_los_limites_corren():
    assert politicas._limites_edictos({}) is True


def test_la_variable_apaga_los_limites_solo_en_una_base_de_prueba():
    assert politicas._limites_edictos({**PRUEBA, "EDICTOS_SIN_LIMITES_PRUEBA": "1"}) is False
    with pytest.raises(RuntimeError, match="base de prueba"):
        politicas._limites_edictos({**PRODUCCION, "EDICTOS_SIN_LIMITES_PRUEBA": "1"})
    with pytest.raises(RuntimeError, match="solo acepta 1"):
        politicas._limites_edictos({**PRUEBA, "EDICTOS_SIN_LIMITES_PRUEBA": "si"})


# --- la lista única de diferencias -------------------------------------------------

# LO QUE SE LEE DEL ENTORNO, no cualquier nombre que termine en _PRUEBA: una
# constante como `bases.SUFIJOS_DE_PRUEBA` no cambia nada entre las dos máquinas.
_LEE = re.compile(r'(?:environ\.get\(|environ\[|entorno\.get\(|entorno\[|getenv\()'
                  r'\s*"([A-Z][A-Z0-9_]*_PRUEBA)"')
# Las que no son del banco, con su motivo.
NO_SON_DEL_BANCO = {
    "IUE_PRUEBA": "despliegue/prueba_pj_remota.py, la prueba de bloqueo por IP "
                  "que corre en una máquina alquilada, no en el banco",
}


def _variables_de_prueba():
    """Toda variable `*_PRUEBA` que el código lee o que el env del banco pone."""
    vistas = set()
    for ruta in [*RAIZ.glob("*.py"), *RAIZ.glob("*/*.py")]:
        if ".venv" in ruta.parts or "tests" in ruta.parts:
            continue
        vistas |= set(_LEE.findall(ruta.read_text(encoding="utf-8", errors="ignore")))
    env = RAIZ / "local" / "prueba.env"
    if env.exists():
        vistas |= set(re.findall(r"^([A-Z][A-Z0-9_]*_PRUEBA)=", env.read_text(), re.M))
    return vistas - set(NO_SON_DEL_BANCO)


def test_la_busqueda_de_variables_encuentra_las_que_hay():
    """Que el instrumento vea algo (14.3): sin esto, un patrón que no encuentra
    nada daría verde siempre."""
    assert {"EDICTOS_ACTIVO_PRUEBA", "EDICTOS_MESES_PRUEBA",
            "EDICTOS_SIN_LIMITES_PRUEBA"} <= _variables_de_prueba()


def test_la_puerta_de_prueba_del_alta_web_exige_una_base_de_prueba():
    """B186, 03/10/2026, y sale de la regla del responsable: lo que no se ve en
    el banco no se aprueba.

    Las dos puertas de la portada y el alta de edictos por web cuelgan de
    `ALTA_WEB_ACTIVA`, que era un `False` literal: **no había forma de mirarlas
    en ningún lado**, ni en el banco. La variable de prueba es la única puerta, y
    exige una base de prueba por el mismo motivo que la de edictos: el alta
    escribe en `altas_pendientes` y la de desarrollo tiene expedientes reales
    (R6).

    LO QUE NO CUBRE: que la portada efectivamente muestre las dos puertas con
    esto prendido. Eso lo cubre `tests/test_portada.py`, que las mira.

    Desde B698 (03/12/2026) la llave está prendida sin la variable
    (`tests/test_llaves_de_lanzamiento.py`); la puerta de prueba sigue igual.
    """
    assert politicas._alta_web_prendida({}) is True
    assert politicas._alta_web_prendida(
        {"ALTA_WEB_ACTIVA_PRUEBA": "1",
         "DATABASE_URL": "postgresql:///expe_prueba"}) is True
    with pytest.raises(RuntimeError, match="base de"):
        politicas._alta_web_prendida(
            {"ALTA_WEB_ACTIVA_PRUEBA": "1", "DATABASE_URL": "postgresql:///expe"})
    with pytest.raises(RuntimeError, match="solo acepta 1"):
        politicas._alta_web_prendida({"ALTA_WEB_ACTIVA_PRUEBA": "si"})


def test_bot_publico_tiene_su_puerta_de_prueba_y_exige_base_de_prueba():
    """25/10/2026: `BOT_PUBLICO` era un `False` literal y el banco no podía mostrar las puertas de B481. Misma forma que
    la de la alta web: solo con `BOT_PUBLICO_PRUEBA=1` y solo con una base de prueba. Desde B707 (17/11/2026), sin la variable da
    `True` (`tests/test_llaves_de_lanzamiento.py`)."""
    assert politicas._bot_publico({}) is True
    assert politicas._bot_publico(
        {"BOT_PUBLICO_PRUEBA": "1", "DATABASE_URL": "postgresql:///expe_prueba"}) is True
    with pytest.raises(RuntimeError, match="base de"):
        politicas._bot_publico({"BOT_PUBLICO_PRUEBA": "1", "DATABASE_URL": "postgresql:///expe"})
    with pytest.raises(RuntimeError, match="solo acepta 1"):
        politicas._bot_publico({"BOT_PUBLICO_PRUEBA": "si"})


def test_toda_variable_de_prueba_esta_en_la_lista_de_diferencias():
    """UN SOLO LUGAR (B234): si aparece una variable de prueba que no está en
    `politicas.DIFERENCIAS_PRUEBA`, el banco se comporta distinto de producción
    sin que el bot lo diga."""
    faltan = sorted(_variables_de_prueba() - set(politicas.DIFERENCIAS_PRUEBA))
    assert not faltan, f"variables de prueba fuera de DIFERENCIAS_PRUEBA: {faltan}"


def test_las_diferencias_se_dicen_en_palabras_y_solo_las_que_estan_prendidas():
    assert politicas.diferencias_prueba({}) == []
    dichas = politicas.diferencias_prueba({"EDICTOS_ACTIVO_PRUEBA": "1",
                                           "EDICTOS_MESES_PRUEBA": "1",
                                           "EDICTOS_SIN_LIMITES_PRUEBA": "1"})
    assert dichas[0] == ("las dos ventanas de edictos son de 1 mes: el archivo y "
                         "la búsqueda por nombre")
    assert "se puede repetir" in dichas[1]
    assert len(dichas) == 2, "prender edictos no cambia el comportamiento"
    assert "2 meses" in politicas.diferencias_prueba({"EDICTOS_MESES_PRUEBA": "2"})[0]


def test_ayuda_y_start_dicen_que_es_el_bot_de_prueba(monkeypatch):
    monkeypatch.setenv("EDICTOS_SIN_LIMITES_PRUEBA", "1")
    ayuda = marcado.sin_marcas(sesion.ayuda())
    assert "Este es el bot de prueba. Distinto de producción:" in ayuda
    assert "Este es el bot de prueba" in marcado.sin_marcas(
        sesion.con_entorno(marcado.Marcado("bienvenida")))
    monkeypatch.delenv("EDICTOS_SIN_LIMITES_PRUEBA")
    monkeypatch.delenv("EDICTOS_MESES_PRUEBA", raising=False)
    monkeypatch.delenv("EDICTOS_ACTIVO_PRUEBA", raising=False)
    assert "bot de prueba" not in marcado.sin_marcas(sesion.ayuda())


# --- los tres límites apagados ---------------------------------------------------

@pytest.fixture
def sin_limites(monkeypatch):
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", False)


def test_sin_limites_la_busqueda_terminada_se_puede_repetir(activo, sin_limites):
    repo = RepoEdictos(seguimiento=BUSQUEDA_HECHA, busquedas=SIN_CUPO)
    assert hablar(repo, "buscar_edictos", explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS
    hablar(repo, "Otro Inventado")
    hablar(repo, "Nombre")
    hablar(repo, "si")
    hechos = [h[0] for h in repo.hecho if h[0] != "estado"]
    assert hechos == ["apagar", "activar"], "la búsqueda nueva reemplaza a la terminada"


def test_con_limites_y_sin_cupo_la_busqueda_terminada_no_se_repite(activo):
    repo = RepoEdictos(seguimiento=BUSQUEDA_HECHA, busquedas=SIN_CUPO)
    r = " ".join(hablar(repo, "buscar_edictos", explicito=True).split())
    assert "se libera" in r
    assert "activar" not in [h[0] for h in repo.hecho]


def test_sin_limites_la_pendiente_no_se_pisa(activo, sin_limites):
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=SIN_CUPO)
    hablar(repo, "buscar_edictos", explicito=True)
    assert "apagar" not in [h[0] for h in repo.hecho]


def test_sin_limites_el_nombre_se_cambia_sin_tope(sin_limites):
    ahora = datetime.now(politicas.TZ)
    repo = RepoEdictos(cambios=[ahora] * 10)
    assert sesion._edictos_tope(None, repo, 1, ahora=ahora) is None


def test_con_limites_el_tope_de_cambios_sigue(monkeypatch):
    ahora = datetime.now(politicas.TZ)
    repo = RepoEdictos(cambios=[ahora] * 10)
    assert sesion._edictos_tope(None, repo, 1, ahora=ahora)


def test_sin_limites_los_textos_que_anuncian_un_limite_lo_aclaran(activo, sin_limites):
    """Si el texto dice «una sola búsqueda» y te deja buscar tres veces, se lee
    como un error (B234, punto 3)."""
    cual = hablar(RepoEdictos(), "edictos", explicito=True)
    assert textos.PRUEBA_SIN_LIMITES in cual
    borrar = " ".join(hablar(RepoEdictos(seguimiento=BUSQUEDA_HECHA, busquedas=SIN_CUPO),
                             "borrar_nombre", explicito=True).split())
    assert textos.BORRAR_NOMBRE_NO_DEVUELVE not in borrar, "sin límites es falso"
    pendiente = " ".join(hablar(RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=SIN_CUPO),
                                "borrar_nombre", explicito=True).split())
    assert textos.PRUEBA_SIN_LIMITES in pendiente


def test_con_limites_ningun_texto_lleva_la_salvedad_del_banco(activo):
    cual = hablar(RepoEdictos(), "edictos", explicito=True)
    assert textos.PRUEBA_SIN_LIMITES not in cual


def test_el_usuario_del_bot_es_el_de_produccion_salvo_en_el_banco_y_con_base_de_prueba():
    """B485 (25/10/2026): el banco enlazaba al bot de producción. Producción no cambia: sin la variable, `ExpeUYbot`."""
    assert politicas._bot_usuario({}) == "ExpeUYbot" == politicas.BOT_USUARIO_PRODUCCION
    assert politicas._bot_usuario({"BOT_USUARIO_PRUEBA": "ExpeUYpruebabot",
                                   "DATABASE_URL": "postgresql:///expe_prueba"}) == "ExpeUYpruebabot"
    with pytest.raises(RuntimeError, match="base de"):
        politicas._bot_usuario({"BOT_USUARIO_PRUEBA": "ExpeUYpruebabot", "DATABASE_URL": "postgresql:///expe"})
    for malo in ("sin-guion", "x/y?z=bot", "corto", "ExpeUYpruebaBOTS"):
        with pytest.raises(RuntimeError, match="usuario de Telegram"):
            politicas._bot_usuario({"BOT_USUARIO_PRUEBA": malo, "DATABASE_URL": "postgresql:///expe_prueba"})


def test_la_web_arma_el_enlace_al_bot_con_el_usuario_configurado():
    import textos
    assert textos.BOT_TELEGRAM_URL == f"https://t.me/{politicas.BOT_USUARIO}"
    assert textos.bot_telegram_url("edictos") == f"https://t.me/{politicas.BOT_USUARIO}?start=edictos"

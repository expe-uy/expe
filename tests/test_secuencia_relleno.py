"""La secuencia desatendida del relleno y el despliegue (27/09/2026).

CORRE CONTRA UN DOBLE Y NO CONTRA EL SERVIDOR, así que lo que verifica es lo
único que se puede verificar sin producción: **el orden de los pasos y qué pasa
en un aborto**. Es lo que pidió el responsable antes de lanzarla —«sin test no se
lanza»— y lo que no cubre está escrito en cada docstring.

POR QUÉ ESTE ES EL TEST QUE IMPORTA: la secuencia corre sin nadie mirando, así
que un paso en el orden equivocado no lo ve nadie hasta que el archivo quedó a
medias y la bajada de las 23:00 lo podó. El aborto antes del código tiene que
dejar el archivo **como estaba**, y eso es un efecto y no una declaración (14.3).
"""
from tests.taller_marca import solo_en_el_taller
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import pytest

from scripts import secuencia_relleno as s


class CorridaFalsa(s.Corrida):
    """Anota los comandos y contesta lo que el caso necesite.

    `huecos` es la serie de respuestas a la consulta de huecos, en orden: así se
    puede armar un relleno que avanza y uno que no.
    """

    def __init__(self, huecos, fechas=("2026-09-01",), fallar_en=None):
        super().__init__(log=None, seco=False)
        self.huecos = list(huecos)
        self.fechas = list(fechas)
        self.fallar_en = fallar_en
        self.ordenes = []
        self.dormido = 0

    def correr(self, *orden, salida=False):
        self.ordenes.append(list(orden))
        if self.fallar_en and any(self.fallar_en in o for o in orden):
            raise s.Aborto(self.fallar_en)
        if orden[0] == "sudo" and "psql" in orden:
            return self._sql(orden[-1])
        if orden[0] == "curl":
            return "200"
        if "cat-file" in orden:
            return "commit"
        if orden[0] == "sh" and "ls" in orden[-1]:
            return "12"
        if orden[0] == "systemd-run":
            return "ok"
        return ""

    def _sql(self, consulta):
        if "generate_series" in consulta:
            return str(self.huecos.pop(0) if self.huecos else 0)
        if "select fecha from edictos_dias" in consulta:
            return "\n".join(self.fechas)
        return ""


@pytest.fixture(autouse=True)
def con_entorno(monkeypatch):
    """La unidad corre con `EnvironmentFile=/etc/expe/env`, así que la secuencia
    encuentra `DATABASE_URL`. El doble tiene que tenerla igual: sin ella, el
    script aborta en la precondición, que es lo que verifica el test de abajo."""
    monkeypatch.setenv("DATABASE_URL", "postgresql:///expe")


def test_sin_DATABASE_URL_no_arranca(monkeypatch):
    """Es una falla de configuración, así que muere al arrancar (14.7).

    Sin esto, la unidad lanzada sin su `EnvironmentFile` llega hasta el paso 4
    —con el relleno ya hecho— y ahí falla: el peor momento posible."""
    monkeypatch.delenv("DATABASE_URL")
    c = CorridaFalsa(huecos=[183])
    llego, falla = _correr(c)
    assert llego is False and "DATABASE_URL" in falla
    assert _dichos(c, "worktree add") == [] and _dichos(c, "llenar") == []


def _correr(c, **kw):
    from datetime import datetime, timedelta, timezone
    opciones = {"commit": "abc1234", "dias_archivo": 365, "dias_nombre": 182,
                "cuantas": 5, "espera": 0,
                "limite": datetime.now(timezone.utc) + timedelta(hours=3)}
    opciones.update(kw)
    return s.correr(c, **opciones)


def _dichos(c, aguja):
    """Las órdenes que contienen la aguja, buscándola sobre la orden ARMADA.

    Buscarla dentro de cada argumento por separado no encuentra «worktree
    remove», que son dos: el primer matcher de este archivo daba vacío y parecía
    que el script no sacaba el worktree (14.3, el instrumento).
    """
    return [o for o in c.ordenes if aguja in " ".join(o)]


def test_el_camino_feliz_hace_los_ocho_pasos_en_orden():
    """Y el orden es lo que importa: las migraciones NO pueden ir antes de que el
    relleno esté verificado, y el código no puede ir antes de los derivados."""
    c = CorridaFalsa(huecos=[183, 183, 100, 0, 0])
    llego, falla = _correr(c)
    assert (llego, falla) == (True, "")
    hitos = []
    for o in c.ordenes:
        texto = " ".join(o)
        for nombre, aguja in (("worktree", "worktree add"), ("tanda", "llenar"),
                              ("migración", "db/migraciones"), ("derivados", "precomputar"),
                              ("código", "desplegar.sh"), ("salud", "/salud"),
                              ("saca worktree", "worktree prune")):
            if aguja in texto:
                hitos.append(nombre)
    assert hitos == ["saca worktree", "worktree", "tanda", "tanda", "migración",
                     "migración", "migración", "derivados", "código", "salud",
                     "saca worktree"], hitos


def test_las_tandas_paran_cuando_la_ventana_queda_cubierta():
    """No son «cinco tandas» sino «hasta que no falte ninguna»: cinco es el tope.
    Pedirle una tanda de más al Poder Judicial es tráfico que no hace falta (R8).
    """
    c = CorridaFalsa(huecos=[183, 183, 0, 0])
    _correr(c)
    assert len(_dichos(c, "llenar")) == 1


def test_una_tanda_que_no_cierra_ningun_dia_aborta_y_no_insiste():
    """R8: si el Poder Judicial contesta raro se frena y se anota, en vez de
    insistir. Una tanda que deja los mismos días sin cerrar es eso."""
    c = CorridaFalsa(huecos=[183, 183, 183])
    llego, falla = _correr(c)
    assert llego is False and "no cerró ningún día" in falla
    assert _dichos(c, "desplegar.sh") == [], "no se toca producción"


def test_el_aborto_antes_del_codigo_borra_LO_QUE_ESTA_CORRIDA_AGREGO():
    """El estado final tiene que ser idéntico a no haber corrido.

    Se compara contra la foto de antes de empezar, así que las fechas que ya
    estaban NO se tocan: borrarlas dejaría el archivo peor que como estaba.
    """
    c = CorridaFalsa(huecos=[183, 183, 183], fechas=["2026-09-01"])
    # La foto sale primero; recién después el relleno agrega dos fechas.
    original, vistas = c._sql, []

    def con_las_nuevas(consulta):
        if "select fecha from edictos_dias" in consulta:
            vistas.append(1)
            if len(vistas) > 1:
                c.fechas = ["2026-09-01", "2026-03-30", "2026-03-31"]
        return original(consulta)
    c._sql = con_las_nuevas

    llego, falla = _correr(c)
    assert llego is False
    borrados = {o[-1] for o in _dichos(c, "rm") if s.ARCHIVO in o[-1]}
    assert borrados == {f"{s.ARCHIVO}/2026-03-{d}.{e}"
                        for d in ("30", "31") for e in s.DERIVADOS}, borrados
    assert "2026-09-01" not in " ".join(str(o) for o in _dichos(c, "rm")), (
        "la fecha que ya estaba no se toca")
    borrado_sql = [o for o in c.ordenes if "delete from edictos_dias" in o[-1]]
    assert len(borrado_sql) == 1
    assert "2026-03-30" in borrado_sql[0][-1] and "2026-09-01" not in borrado_sql[0][-1]
    assert _dichos(c, "worktree prune"), "el worktree se saca igual"


def test_una_falla_EN_EL_CODIGO_no_revierte_nada_sola():
    """Desde las migraciones, volver atrás es decisión de una persona:
    `volver.sh` frena cuando hay migraciones en el medio, y este despliegue trae
    tres. El script para y lo deja escrito, no intenta arreglar producción.
    """
    c = CorridaFalsa(huecos=[183, 183, 0, 0], fallar_en="desplegar.sh")
    llego, falla = _correr(c)
    assert llego is True and "desplegar.sh" in falla
    assert _dichos(c, "volver.sh") == [], "no se revierte solo"
    del_archivo = [o for o in _dichos(c, "rm") if s.ARCHIVO in " ".join(o)]
    assert del_archivo == [], "y no se borra nada del archivo"


def test_pasada_la_hora_limite_no_se_arranca_otra_tanda():
    """La bajada de las 23:00 UTC con el código viejo poda a seis meses: un
    relleno a medias es peor que ninguno, así que el reloj aborta y limpia."""
    from datetime import datetime, timedelta, timezone
    c = CorridaFalsa(huecos=[183, 100])
    llego, falla = _correr(c, limite=datetime.now(timezone.utc) - timedelta(minutes=1))
    assert llego is False and "hora límite" in falla
    assert _dichos(c, "llenar") == [], "ni la primera tanda"


def test_sin_huecos_no_se_le_pide_nada_al_poder_judicial():
    """Si el archivo ya está lleno, la corrida no existe: es la precondición que
    evita pedir 122 publicaciones para nada."""
    c = CorridaFalsa(huecos=[0])
    llego, falla = _correr(c)
    assert llego is False and "no falta ninguna" in falla
    assert _dichos(c, "worktree add") == [] and _dichos(c, "llenar") == []


def test_ningun_comando_parte_el_archivo_de_entorno():
    """La forma prohibida, verificada sobre lo que la secuencia ejecuta de verdad
    y no sobre el fuente: lo que corre como `expe` va por `systemd-run` con su
    `EnvironmentFile`, porque el User-Agent hacia el Poder Judicial tiene
    espacios (14.7)."""
    c = CorridaFalsa(huecos=[183, 183, 0, 0])
    _correr(c)
    for orden in c.ordenes:
        texto = " ".join(orden)
        assert "cat /etc/expe/env" not in texto, texto
        assert "xargs" not in texto, texto
    como_expe = [o for o in c.ordenes if "--uid=expe" in o]
    assert como_expe, "algo tiene que correr como expe"
    for o in como_expe:
        assert "--property=EnvironmentFile=/etc/expe/env" in o, o


# EL LANZADOR (B283). Corre desde la Mac y lo único que hace es dejar la
# secuencia andando en el servidor: lo que se puede verificar sin servidor es
# QUÉ COMANDOS ARMA, que es donde estuvo el defecto del archivo de entorno.
LANZADOR = pathlib.Path(__file__).resolve().parent.parent / "despliegue/lanzar_secuencia.sh"


@solo_en_el_taller
def test_el_lanzador_no_parte_el_archivo_de_entorno():
    """La unidad recibe el entorno por `EnvironmentFile`, nunca por `env $(cat …)`:
    el User-Agent hacia el Poder Judicial tiene espacios (14.7)."""
    texto = LANZADOR.read_text(encoding="utf-8")
    for linea in texto.splitlines():
        if linea.lstrip().startswith("#"):
            continue          # la prosa puede nombrar la forma mala para explicarla
        assert "xargs" not in linea, linea
        assert "cat /etc/expe/env" not in linea, linea
    assert "--property=EnvironmentFile=/etc/expe/env" in texto


@solo_en_el_taller
def test_el_lanzador_verifica_el_commit_ANTES_de_copiar_nada():
    """Si el commit no llegó al servidor, la secuencia abortaría en la
    precondición **después** de haber copiado cosas. El orden importa."""
    lineas = LANZADOR.read_text(encoding="utf-8").splitlines()
    cat_file = next(i for i, l in enumerate(lineas) if "cat-file" in l)
    copia = next(i for i, l in enumerate(lineas) if l.startswith("scp "))
    assert cat_file < copia, "el chequeo del commit va antes de copiar"


@solo_en_el_taller
def test_el_lanzador_pide_el_commit_y_la_hora_y_no_los_inventa():
    """Sin la hora límite no hay reloj, y sin reloj un relleno a medias se queda
    esperando la bajada de las 23:00, que con el código viejo lo poda."""
    texto = LANZADOR.read_text(encoding="utf-8")
    assert "${1:?" in texto and "${2:?" in texto
    assert "--limite-utc $LIMITE" in texto


def test_la_medicion_lee_el_precomputado_y_no_una_cuenta_de_fechas():
    """El paso 8 dice «medir lo que lee una búsqueda»: la primera versión
    cronometraba `inicio_ventana`, o sea una resta de días, y reportaba ese
    número como si fuera la búsqueda (14.5).

    Y no imprime ninguna entrada: sólo cantidades y segundos (R8)."""
    c = CorridaFalsa(huecos=[183, 183, 0, 0])
    _correr(c)
    medir = _dichos(c, "expe-medir")
    assert len(medir) == 1
    codigo = " ".join(medir[0])
    assert "leer_precomputado" in codigo, "tiene que recorrer el precomputado"
    assert 'print("publicaciones"' in codigo and "segundos" in codigo
    assert "print(entrada" not in codigo and "print(e)" not in codigo

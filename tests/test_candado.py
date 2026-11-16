"""Un solo proceso haciendo `getUpdates` con el mismo token (B291).

El 17/09/2026 el bot de producción murió 14 veces en 22 minutos por 409: dos
procesos se repartieron los mensajes de las personas. El candado hace que el
segundo **no llegue a pedir el primer update**, y que el que ya corre no se
toque.

LO QUE CADA MITAD VERIFICA, porque son dos cosas distintas:

- el test con el doble verifica **qué se hace con la respuesta**: que un
  `false` se convierta en un motivo y un `true` en `None`;
- el de integración verifica **que el candado excluya de verdad**, con dos
  conexiones a Postgres. Los dobles no alcanzan para el SQL (14.3), y acá el
  SQL es todo lo que hay.
"""

import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import candado
import politicas
from bases import dsn_de_prueba

DSN = dsn_de_prueba(pathlib.Path(__file__).resolve().parents[1])


class ConnFalso:
    """Imita lo único que `tomar` le pide a una conexión: `execute(...)
    .fetchone()`. La firma se copió del real, no se dedujo."""

    def __init__(self, respuesta):
        self.respuesta = respuesta
        self.pedidos = []

    def execute(self, sql, params=None):
        self.pedidos.append((sql, params))
        return self

    def fetchone(self):
        return (self.respuesta,)


def test_si_lo_toma_no_hay_motivo():
    conn = ConnFalso(True)
    assert candado.tomar(conn) is None


def test_si_no_lo_toma_el_motivo_dice_que_el_otro_sigue():
    motivo = candado.tomar(ConnFalso(False))
    assert motivo
    # Lo que la persona que lea el log tiene que entender: por qué no arranca,
    # que el que corre no se tocó, y qué hacer si el que corre es un zombi.
    assert "409" in motivo
    assert "no se toca" in motivo
    assert "matalo" in motivo


def test_usa_la_clave_de_politicas_y_no_la_de_edictos():
    conn = ConnFalso(True)
    candado.tomar(conn)
    (sql, params), = conn.pedidos
    assert "pg_try_advisory_lock" in sql
    assert params == (politicas.CANDADO_TELEGRAM,)
    assert politicas.CANDADO_TELEGRAM != politicas.CANDADO_EDICTOS


# --- lo que el doble no puede contestar ------------------------------------

@pytest.fixture
def dos_conexiones():
    psycopg = pytest.importorskip("psycopg")
    try:
        from bases import asegurar_base
        asegurar_base(DSN)                       # B598: la base de esta carpeta se crea sola
        a = psycopg.connect(DSN, autocommit=True, connect_timeout=3)
    except Exception as e:                       # pragma: no cover
        pytest.skip(f"sin Postgres disponible: {type(e).__name__}")
    b = psycopg.connect(DSN, autocommit=True, connect_timeout=3)
    yield a, b
    a.close()
    b.close()


def test_el_segundo_proceso_no_lo_consigue_y_el_primero_lo_mantiene(dos_conexiones):
    """Con Postgres de verdad: el primero entra, el segundo se niega."""
    primero, segundo = dos_conexiones
    clave = politicas.CANDADO_TELEGRAM + 909     # propia, para no pisar nada
    assert candado.tomar(primero, clave=clave) is None
    assert candado.tomar(segundo, clave=clave), (
        "el segundo proceso consiguió el candado: se repartirían los mensajes")
    # Y EL PRIMERO SIGUE TENIÉNDOLO: que el segundo se niegue no puede
    # costarle el candado al que ya estaba atendiendo.
    assert primero.execute(
        "select count(*) from pg_locks where locktype = 'advisory' "
        "and objid = %s and granted", (clave,)).fetchone()[0] == 1


def test_cuando_el_primero_se_va_el_candado_queda_libre(dos_conexiones):
    """Es por lo que el candado es de la base y no un archivo de pid: lo
    libera Postgres pase lo que pase del otro lado."""
    primero, segundo = dos_conexiones
    clave = politicas.CANDADO_TELEGRAM + 910
    assert candado.tomar(primero, clave=clave) is None
    primero.close()
    # `close()` SOLO LE AVISA A POSTGRES QUE SE CIERRA: el candado se libera cuando
    # el proceso de esa sesión termina de salir en el servidor, y eso es asíncrono
    # (CI del 17/10/2026: en el runner lento el segundo preguntó antes y recibió
    # «ya hay otro proceso»). Se espera hasta 5 s a que lo libere; si nunca lo
    # libera, el test sigue fallando, que es lo que protege.
    import time
    motivo = "no se intentó"
    for _ in range(50):
        motivo = candado.tomar(segundo, clave=clave)
        if motivo is None:
            break
        time.sleep(0.1)
    assert motivo is None, "el candado quedó tomado después de irse su conexión"


# --- que el arranque lo llame ----------------------------------------------

def test_el_adaptador_toma_el_candado_al_arrancar_y_muere_si_no_lo_tiene():
    """Que el módulo ande no dice que alguien lo use: `maquina.revisar` tiene
    su test desde el 16/09 y nada cruzaba que el main lo llamara.

    LO QUE NO CUBRE, y es la mitad que falta: esto lee el FUENTE, así que
    verifica cómo se declara y no qué pasa (14.3, un test de forma puede dar
    falso verde). Lo que sí agarra es el olvido: que alguien saque la guarda o
    la deje sin el `return`.
    """
    fuente = (pathlib.Path(__file__).resolve().parent.parent
              / "telegram" / "adaptador.py").read_text()
    main = fuente[fuente.index("def main("):]
    assert "candado.conectar_y_tomar(" in main, "el adaptador no toma el candado"
    # LA CONEXIÓN SE RETIENE: el candado se va con ella, así que la variable no
    # es de más y un `with` la cerraría.
    despues = main.split("candado.conectar_y_tomar(")[1]
    assert "with candado" not in main
    assert "_candado, motivo = candado.conectar_y_tomar(" in main, (
        "la conexión del candado no se guarda: se cierra al salir del scope y "
        "el candado se libera con ella")
    # Y el motivo mata el arranque, no se loggea y sigue.
    assert "return 1" in despues[:300], (
        "el motivo del candado no mata el arranque: un segundo proceso "
        "atendiendo es exactamente lo que B291 vino a evitar")

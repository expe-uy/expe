"""
Detección de días no hábiles que el calendario no tiene.

El problema que resuelve. `calendario.py` se carga a mano, y un calendario a
mano falla de dos maneras: puede quedar viejo —eso lo cubre `VIGENTE_HASTA`—
y puede estar completo y estar mal. Existen ferias EXTRAORDINARIAS: en 2020 la
Suprema Corte declaró feria sanitaria de un día para el otro, y ningún archivo
cargado en enero la tenía.

LA IDEA. Consultamos todos los expedientes seguidos todos los días. **Si un
día que el calendario da por hábil no se movió NINGUNO, ese día probablemente
no fue hábil.** No es una deducción sobre un expediente, es sobre el padrón
entero: que un expediente esté quieto es normal, que lo estén todos el mismo
día no.

Es la misma medición que va a ser el calendario. Con pocos expedientes sirve
solo para alertar, porque el silencio de un día no dice nada. Con volumen, la
misma cuenta reemplaza a la lista cargada a mano y detecta la feria
extraordinaria el día que ocurre, que es lo único que ninguna lista puede
hacer: **el dato y la alerta salen del mismo lugar**.

Qué hace mientras tanto. Nada automático. Marca la anomalía, el resumen la
reporta, y **la página deja de mostrar el número de días hábiles hasta que se
resuelva**: es la segunda de las dos condiciones (`calendario.hay_calendario`
es la primera). Preferimos no mostrar el dato antes que mostrarlo mal.
"""

from datetime import timedelta

import calendario
import fechas
import metricas

# Debajo de esto la señal no significa nada: con pocos expedientes, que
# ninguno se mueva un martes es perfectamente normal. El número es
# deliberadamente alto para hoy, o sea que el detector va a estar callado
# hasta que haya padrón. **Callado es el estado correcto mientras no pueda
# distinguir silencio de feria.**
MINIMO_EXPEDIENTES = 25

# Cuántos días hábiles seguidos sin un solo movimiento hacen falta. Uno solo
# sería ruido; dos seguidos ya es raro con padrón suficiente.
MINIMO_DIAS = 2

# Cuánto hacia atrás se mira, y cuánto dura la anomalía abierta.
VENTANA = 10
DIAS_ABIERTA = 7


def _expedientes_seguidos(conn):
    fila = conn.execute(
        """
        select count(distinct e.id)
          from expedientes e
          join suscripciones s on s.expediente_id = e.id and s.activa
        """).fetchone()
    return fila[0] if fila else 0


def _dias_con_movimiento(conn, desde, hasta):
    cur = conn.execute(
        "select distinct fecha from movimientos"
        " where fecha between %s and %s", (desde, hasta))
    return {f[0] for f in cur.fetchall()}


def sospechosos(conn, hoy=None):
    """Días hábiles recientes en los que no se movió ningún expediente.

    Devuelve la lista, o vacía si no hay padrón suficiente para que el
    silencio signifique algo.
    """
    hoy = hoy or fechas.hoy()
    if _expedientes_seguidos(conn) < MINIMO_EXPEDIENTES:
        return []

    # El día de hoy no se mira: puede no haber corrido el worker todavía.
    hasta = hoy - timedelta(days=1)
    desde = hasta - timedelta(days=VENTANA)
    con_movimiento = _dias_con_movimiento(conn, desde, hasta)

    quietos, dia = [], desde
    while dia <= hasta:
        if calendario.es_habil(dia) and dia not in con_movimiento:
            quietos.append(dia)
        dia += timedelta(days=1)
    return quietos


def _corridas(dias):
    """Agrupa fechas consecutivas. Dos días hábiles seguidos sin nada en todo
    el padrón es la forma que tiene una feria; uno suelto es ruido."""
    corridas, actual = [], []
    for dia in sorted(dias):
        if actual and (dia - actual[-1]).days <= 3:  # Salta el fin de semana
            actual.append(dia)
        else:
            if len(actual) >= MINIMO_DIAS:
                corridas.append(actual)
            actual = [dia]
    if len(actual) >= MINIMO_DIAS:
        corridas.append(actual)
    return corridas


def revisar(conn, hoy=None):
    """Corre la detección y marca la anomalía si la hay. Devuelve las corridas.

    La marca va a `metricas_diarias`, que es agregada y no guarda de quién ni
    de qué expediente: acá no hace falta más que la fecha.
    """
    hoy = hoy or fechas.hoy()
    corridas = _corridas(sospechosos(conn, hoy))
    if corridas:
        metricas.contar(conn, hoy, metricas.ANOMALIA_CALENDARIO)
    return corridas


def abierta(conn, hoy=None):
    """¿Hay una anomalía sin resolver?

    Es la SEGUNDA condición para mostrar el número de días hábiles. Mientras
    esté abierta, el número no se muestra: el calendario puede estar completo
    y estar mal, y un número mal contado sobre si tu juicio está parado es
    peor que no decir nada.

    Se cierra sola pasados `DIAS_ABIERTA` sin volver a detectarse; cargar la
    feria que faltaba no la cierra antes.
    """
    hoy = hoy or fechas.hoy()
    fila = conn.execute(
        "select coalesce(sum(valor), 0) from metricas_diarias"
        " where clave = %s and fecha > %s",
        (metricas.ANOMALIA_CALENDARIO, hoy - timedelta(days=DIAS_ABIERTA))
    ).fetchone()
    return bool(fila and fila[0])


def se_puede_mostrar(conn, hasta=None, hoy=None):
    """Las dos condiciones, juntas y en un solo lugar.

    Que estén acá y no repartidas es a propósito: si cada pantalla decidiera
    por su cuenta, alcanzaría con que una se olvidara de una para que el
    número volviera a mostrarse mal, y eso no falla, se ve bien.
    """
    return calendario.hay_calendario(hasta) and not abierta(conn, hoy)

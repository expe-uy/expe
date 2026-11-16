"""
El cupo de búsquedas hacia atrás: la tabla B (B284, 27/09/2026).

REEMPLAZA A «UNA SOLA POR CUENTA» (R8, medida 1) y a los tres intentos de B236.
Lo que acota ahora son dos límites con una sola cuenta: el TRAMO fija el promedio
—cuántas en una ventana, según la edad de la cuenta— y el DÍA fija la ráfaga.

ESTOS TRES CÁLCULOS NO TENÍAN TEST PROPIO hasta este archivo, y son los que
deciden si a una persona le dejamos buscar. El cableado del bot está en
`tests/test_bot_edictos.py`; acá va la cuenta sola.

Fechas inventadas (R5).
"""

from datetime import datetime, timedelta

import edictos
import politicas

AHORA = datetime(2099, 6, 15, 10, 0, tzinfo=politicas.TZ)
PRIMER_TRAMO, PRIMER_TECHO, PRIMERA_VENTANA = politicas.TRAMOS_BUSQUEDAS_EDICTOS[0]
ULTIMO_TECHO = politicas.TRAMOS_BUSQUEDAS_EDICTOS[-1][1]


def _hace(dias=0, horas=0):
    return AHORA - timedelta(days=dias, hours=horas)


# --- el tramo ------------------------------------------------------------------

def test_la_tabla_de_tramos_termina_en_none():
    """Sin el `None` final, una cuenta más vieja que el último tramo no tiene
    techo y `tramo_de_busquedas` no puede contestar: es la condición que hace
    total a la tabla, y por eso la función levanta en vez de devolver nada."""
    assert politicas.TRAMOS_BUSQUEDAS_EDICTOS[-1][0] is None
    for hasta, techo, ventana in politicas.TRAMOS_BUSQUEDAS_EDICTOS:
        assert techo >= 1 and ventana >= 1


def test_cada_tramo_cubre_su_borde_y_el_siguiente_empieza_pasado():
    """El borde va INCLUIDO (`edad <= hasta`): una cuenta de exactamente 30 días
    sigue en el primer tramo. Un `<` dejaría un día sin techo declarado."""
    assert edictos.tramo_de_busquedas(0) == (PRIMER_TECHO, PRIMERA_VENTANA)
    assert edictos.tramo_de_busquedas(PRIMER_TRAMO) == (PRIMER_TECHO, PRIMERA_VENTANA)
    assert edictos.tramo_de_busquedas(PRIMER_TRAMO + 1)[0] < PRIMER_TECHO


def test_el_techo_baja_y_nunca_sube_con_la_edad():
    techos = [edictos.tramo_de_busquedas(d)[0] for d in range(0, 400, 5)]
    assert techos == sorted(techos, reverse=True)
    assert techos[-1] == ULTIMO_TECHO


# --- cuántas quedan ------------------------------------------------------------

def test_sin_ninguna_hecha_quedan_las_del_primer_tramo():
    """Y NO HAY FECHA DE LIBERACIÓN: `None` es «todavía quedan», que es lo que
    distingue el estado con cupo del estado sin cupo."""
    assert edictos.busquedas_restantes([], AHORA) == (PRIMER_TECHO, None)


def test_el_tramo_sale_de_la_edad_desde_la_primera_busqueda():
    """NO DESDE EL ALTA, que es lo que se rompe en silencio si se implementa al
    revés: una cuenta vieja que nunca buscó tendría el techo más chico.

    LAS DOS LISTAS TIENEN LA MISMA CANTIDAD DENTRO DE LA VENTANA, y una sola
    cosa distinta: cuándo fue la primera. Si lo que decidiera fuera otra cosa,
    las dos darían lo mismo."""
    vieja = [_hace(dias=300), _hace(dias=1)]
    nueva = [_hace(dias=2), _hace(dias=1)]
    assert edictos.busquedas_restantes(vieja, AHORA)[0] == ULTIMO_TECHO - 1
    assert edictos.busquedas_restantes(nueva, AHORA)[0] == PRIMER_TECHO - 2


def test_solo_cuentan_las_que_estan_en_la_ventana():
    """Con el techo lleno pero todas fuera de la ventana, vuelve el techo entero:
    el del tramo que le toca por la edad, que con la primera hace un mes ya no es
    el primero."""
    fuera = [_hace(dias=PRIMERA_VENTANA + 1)] * PRIMER_TECHO
    techo = edictos.tramo_de_busquedas(PRIMERA_VENTANA + 1)[0]
    assert edictos.busquedas_restantes(fuera, AHORA) == (techo, None)


def test_con_el_techo_lleno_dice_cuando_se_libera_la_proxima():
    """La fecha sale de lo guardado: con N en la ventana y un techo de M, se
    vuelve a poder cuando sale de la ventana la número N-M+1 desde la más vieja.
    Con el techo justo lleno, esa es la más vieja."""
    hechas = sorted(_hace(dias=d) for d in range(PRIMER_TECHO, 0, -1))
    quedan, libre = edictos.busquedas_restantes(hechas, AHORA)
    assert quedan == 0
    assert libre == hechas[0] + timedelta(days=PRIMERA_VENTANA)


def test_por_encima_del_techo_devuelve_cero_y_su_fecha():
    """CON EL CONTEO POR ENCIMA DEL TECHO —que pasa al cambiar de tramo— devuelve
    cero, NUNCA un número negativo: la persona lee «no te quedan» con el día en
    que vuelve (decisión del responsable, 26/09/2026). Acá seis búsquedas hechas
    en el primer tramo con la cuenta ya en el último, que tiene techo dos."""
    hechas = sorted([_hace(dias=300)] + [_hace(dias=d) for d in range(5, 0, -1)])
    quedan, libre = edictos.busquedas_restantes(hechas, AHORA)
    assert quedan == 0
    assert libre is not None and libre > AHORA - timedelta(days=PRIMERA_VENTANA)


# --- el tope del día -----------------------------------------------------------

def test_el_dia_se_cuenta_por_calendario_en_la_zona_del_proyecto():
    """POR DÍA DE CALENDARIO, así que «mañana» es cierto. Una de anoche no cuenta
    hoy, aunque hayan pasado menos de 24 horas."""
    anoche = AHORA.replace(hour=23, minute=0) - timedelta(days=1)
    assert edictos.busquedas_del_dia([anoche], AHORA) == 0
    temprano = AHORA.replace(hour=0, minute=1)
    assert edictos.busquedas_del_dia([temprano, anoche], AHORA) == 1


def test_el_dia_se_cuenta_en_la_zona_y_no_en_la_del_dato():
    """Una fecha guardada en UTC es la misma hora: lo que decide es el día local,
    que es el que la persona lee en «mañana»."""
    from datetime import timezone
    misma = AHORA.astimezone(timezone.utc)
    assert edictos.busquedas_del_dia([misma], AHORA) == 1


def test_el_tope_del_dia_es_mas_chico_que_el_techo_del_primer_tramo():
    """Si fueran iguales, el tope del día no acotaría ninguna ráfaga y el techo
    del primer tramo se gastaría en una tarde, que es lo que separa los dos
    límites (`politicas.MAX_BUSQUEDAS_EDICTOS_DIA`)."""
    assert politicas.MAX_BUSQUEDAS_EDICTOS_DIA < PRIMER_TECHO

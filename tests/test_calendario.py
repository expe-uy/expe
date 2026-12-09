"""
El calendario judicial y las dos condiciones para mostrar días hábiles.

LO QUE MÁS IMPORTA ACÁ NO ES QUE LA CUENTA DÉ BIEN, es que el número
DESAPAREZCA cuando no lo podemos sostener. Un calendario vencido o una feria
extraordinaria sin cargar hacen que la cuenta siga dando un número, y ese
número le dice a alguien si su juicio está parado.
"""

from datetime import date, timedelta

import pytest

import anomalia
import calendario
import dobles
import metricas
import textos


# --- feriados nacionales ---------------------------------------------------

def test_la_pascua_es_la_conocida():
    """Aritmética, no una afirmación sobre Uruguay: de acá salen Carnaval y
    Semana de Turismo, que son móviles."""
    assert calendario.pascua(2026) == date(2026, 4, 5)
    assert calendario.pascua(2025) == date(2025, 4, 20)
    assert calendario.pascua(2027) == date(2027, 3, 28)


def test_los_fijos_y_los_moviles_de_un_año():
    f = calendario.feriados(2026)
    assert date(2026, 1, 1) in f and date(2026, 12, 25) in f
    # Carnaval: 48 y 47 días antes de Pascua.
    assert date(2026, 2, 16) in f and date(2026, 2, 17) in f
    # Jueves y Viernes de Turismo.
    assert date(2026, 4, 2) in f and date(2026, 4, 3) in f


def test_los_feriados_laborables_no_estan():
    """Son días en que se trabaja, y si los juzgados abren es pregunta abierta
    para el abogado. Incluirlos de más haría que la cuenta diga MENOS días de
    los que pasaron, que es el error que le resta urgencia a un expediente
    quieto."""
    f = calendario.feriados(2026)
    for laborable in [(6, 1), (19, 4), (18, 5), (19, 6), (12, 10), (2, 11)]:
        assert date(2026, laborable[1], laborable[0]) not in f


# --- ferias judiciales -----------------------------------------------------

# --- las ordinarias las fija la ley ----------------------------------------

def test_la_feria_mayor_arranca_el_25_de_diciembre():
    """LA CARGA ANTERIOR DECÍA 1 AL 31 DE ENERO Y ESTABA MAL.

    El artículo 86 de la Ley 15.750, redacción de la Ley 19.830, dice "del
    veinticinco de diciembre de cada año al treinta y uno de enero
    subsiguiente". Faltaban seis días, todos los años, todos los diciembres.
    """
    for dia in (date(2026, 12, 25), date(2026, 12, 31), date(2027, 1, 1),
                date(2027, 1, 31)):
        assert calendario.es_feria(dia), dia
    assert not calendario.es_feria(date(2026, 12, 24))
    assert not calendario.es_feria(date(2027, 2, 1))


def test_la_feria_menor_es_del_1_al_15_de_julio():
    """También por ley, no por resolución anual: la Resolución 78/2026 designa
    ministros DENTRO de ese período, no lo fija."""
    for dia in (date(2026, 7, 1), date(2026, 7, 8), date(2026, 7, 15)):
        assert calendario.es_feria(dia), dia
    assert not calendario.es_feria(date(2026, 6, 30))
    assert not calendario.es_feria(date(2026, 7, 16))


def test_las_ordinarias_valen_todos_los_años_sin_cargar_nada():
    """Si dependieran de FERIAS, un año sin entradas quedaría sin ferias y el
    número de días hábiles saldría inflado sin que nada fallara."""
    assert calendario.FERIAS == (), "FERIAS es solo para extraordinarias"
    for anio in (2025, 2026, 2027, 2031):
        assert calendario.es_feria(date(anio, 7, 7)), anio
        assert calendario.es_feria(date(anio, 1, 15)), anio


def test_toda_feria_extraordinaria_lleva_su_fuente():
    """Sin fuente no entra. Una fecha sin fuente no se puede verificar ni
    actualizar, y en un año nadie sabe si salió de una acordada o de una
    suposición. Misma regla que `procedencia` en el diccionario."""
    for desde, hasta, fuente in calendario.FERIAS:
        assert desde <= hasta
        assert fuente and fuente.strip(), (desde, hasta)


def test_un_dia_cualquiera_no_es_feria():
    assert not calendario.es_feria(date(2026, 3, 15))


def test_la_feria_no_cuenta_como_dia_habil():
    """En enero un mes corrido es casi cero días hábiles. Decir "hace 30 días
    que no pasa nada" sería alarmante y falso."""
    assert calendario.dias_habiles(date(2026, 1, 5), date(2026, 1, 30)) == 0


# --- la primera condición: vigencia ----------------------------------------

def test_el_calendario_declara_hasta_cuando_vale():
    assert calendario.hay_calendario(calendario.VIGENTE_HASTA)
    assert not calendario.hay_calendario(
        date(calendario.VIGENTE_HASTA.year + 1, 1, 2))


def test_la_caducidad_avisa_antes_de_llegar():
    """El día que llega, el dato desaparece de la página sin que nadie haya
    decidido nada. Tiene que avisar antes."""
    v = calendario.VIGENTE_HASTA
    assert calendario.por_caducar(v.replace(month=1, day=1)) is None
    assert calendario.por_caducar(v) == 0
    assert calendario.por_caducar(v.toordinal() and v) is not None


# --- la segunda condición: la anomalía -------------------------------------

class ConexionConMetrica(dobles.ConexionFalsa):
    """Una conexión que contesta la consulta de anomalía abierta."""

    def __init__(self, abierta=0):
        super().__init__()
        self._abierta = abierta

    def execute(self, sql, params=None):
        super().execute(sql, params)
        cur = dobles.CursorFalso()
        if "metricas_diarias" in sql and "select" in sql:
            cur.fetchone = lambda: (self._abierta,)
        return cur


def test_sin_anomalia_y_con_calendario_vigente_se_muestra():
    assert anomalia.se_puede_mostrar(
        ConexionConMetrica(0), calendario.VIGENTE_HASTA,
        calendario.VIGENTE_HASTA)


def test_con_anomalia_abierta_no_se_muestra_aunque_el_calendario_este_bien():
    """LA SEGUNDA CONDICIÓN. El calendario puede estar completo y estar mal:
    la Corte declara una feria extraordinaria de un día para el otro y ningún
    archivo cargado en enero la tiene."""
    assert not anomalia.se_puede_mostrar(
        ConexionConMetrica(1), calendario.VIGENTE_HASTA,
        calendario.VIGENTE_HASTA)


def test_con_calendario_vencido_no_se_muestra_aunque_no_haya_anomalia():
    fuera = date(calendario.VIGENTE_HASTA.year + 1, 6, 1)
    assert not anomalia.se_puede_mostrar(ConexionConMetrica(0), fuera, fuera)


def test_sin_padron_suficiente_el_detector_se_queda_callado():
    """Con pocos expedientes, que ninguno se mueva un martes es normal.
    Callado es el estado correcto mientras no pueda distinguir silencio de
    feria."""
    class Pocos(ConexionConMetrica):
        def execute(self, sql, params=None):
            cur = super().execute(sql, params)
            if "count(distinct e.id)" in sql:
                cur.fetchone = lambda: (3,)
            return cur

    assert anomalia.sospechosos(Pocos(), date(2026, 9, 10)) == []


def test_una_corrida_necesita_dias_seguidos():
    """Un día suelto es ruido; dos hábiles seguidos sin nada en todo el padrón
    es la forma que tiene una feria."""
    assert anomalia._corridas([date(2026, 9, 8)]) == []
    assert anomalia._corridas([date(2026, 9, 8), date(2026, 9, 9)])
    # El fin de semana no corta la corrida: viernes y lunes son seguidos.
    assert anomalia._corridas([date(2026, 9, 11), date(2026, 9, 14)])


# --- lo que ve la persona --------------------------------------------------

def test_sin_dato_la_frase_se_corta_sin_explicar_nada():
    """None no es cero: es "no lo sabemos". Y no se reemplaza por un texto:
    contarle a alguien que nuestro calendario venció, mientras mira su juicio,
    no le sirve para nada. La fecha sigue estando."""
    assert textos.habiles(None) == ""
    frase = textos.BOT_DONDE_ESTA.format(
        oficina="Oficina Actuaria", fecha="09/09/2026",
        habiles=textos.habiles(None))
    assert frase == "Desde el 09/09/2026 está en Oficina Actuaria."
    assert "hábiles" not in frase
    assert "calendario" not in frase.lower()


def test_con_dato_la_frase_lo_dice():
    frase = textos.BOT_DONDE_ESTA.format(
        oficina="Oficina Actuaria", fecha="09/09/2026",
        habiles=textos.habiles(4))
    assert "Oficina Actuaria. Hace 4 días hábiles." in frase


def test_cero_dias_habiles_no_dice_nada():
    """LA REGLA CAMBIÓ el 14/09/2026. Decía "hoy mismo" si la fecha era la de
    hoy, y la fecha ya lo dice. Con cero no se dice nada, sea hoy o no: del
    viernes al domingo también da cero, y "hoy mismo" un 13/09 sobre un
    movimiento del 11/09 era una fecha falsa."""
    from datetime import date
    assert calendario.dias_habiles(date(2026, 9, 11), date(2026, 9, 13)) == 0
    assert textos.habiles(0) == ""
    assert not hasattr(textos, "HABILES_HOY")


def test_los_dias_inhabiles_nacionales_no_son_habiles():
    """Declarados por la Suprema Corte, fuera de las ferias (14/09/2026). El
    24/12/2025 es un día antes de la feria mayor, y se contaba como hábil."""
    for dia in (date(2025, 2, 10), date(2025, 2, 11), date(2025, 12, 24)):
        assert not calendario.es_habil(dia), dia
    # y los vecinos siguen siendo hábiles
    assert calendario.es_habil(date(2025, 2, 12))
    assert calendario.es_habil(date(2025, 12, 23))


def test_la_cuenta_de_dias_habiles_descuenta_los_inhabiles_sueltos():
    # del viernes 7 al miércoles 12 de febrero: el lunes y el martes no cuentan
    assert calendario.dias_habiles(date(2025, 2, 7), date(2025, 2, 12)) == 1
    # el 24 inhábil, el 25 feriado y el 26 ya es feria
    assert calendario.dias_habiles(date(2025, 12, 23), date(2025, 12, 26)) == 0


def test_todo_dia_inhabil_lleva_su_circular():
    import re
    assert calendario.DIAS_INHABILES, "la lista está cargada"
    for dia, fuente in calendario.DIAS_INHABILES:
        assert re.match(r"Circular \d+/\d{4}", fuente), dia


def test_la_cuenta_de_dias_habiles_usa_la_MISMA_regla_que_es_habil():
    """LA REGLA ESTABA ESCRITA DOS VECES (16/09/2026, B107). `es_habil` y
    `dias_habiles` repetían las cuatro condiciones, sin que ninguna mandara
    sobre la otra (14.4): romper la feria en una dejaba la cuenta intacta, y el
    test de la feria seguía en verde con la feria desactivada. Lo encontró una
    mutación.

    Esto cruza las dos: día por día, la cuenta tiene que dar exactamente los
    que `es_habil` acepta. Si alguien vuelve a escribir las condiciones adentro
    del bucle, se pone rojo apenas divergen.
    """
    desde, hasta = date(2025, 12, 20), date(2026, 3, 1)
    uno, dia = 0, desde
    while dia < hasta:
        dia += timedelta(days=1)
        uno += 1 if calendario.es_habil(dia) else 0
    assert calendario.dias_habiles(desde, hasta) == uno
    assert uno > 0, "un rango sin ningún día hábil no probaría nada"


# --- B48: los días inhábiles de una sola sede --------------------------------

def test_un_dia_inhabil_de_una_sede_cuenta_solo_para_esa_sede(monkeypatch):
    """B48 (sección 6.4): la mayoría de las inhabilidades son de una sede —17
    circulares en 2024, 6 en 2025— y el calendario nacional las contaba como
    hábiles, así que para esa sede la cuenta daba de más. La tabla va aparte y
    la cuenta la recibe junto con la sede del expediente. Con la sede escrita
    distinto (mayúsculas, tildes, espacios) tiene que ser la misma."""
    dia = date(2026, 9, 9)          # un miércoles cualquiera
    monkeypatch.setattr(calendario, "_INHABILES_SEDE", calendario._indice_por_sede(
        ((dia, "Jdo.Ldo. Ejemplo 2ºT", "circular inventada para el test"),)))
    desde, hasta = date(2026, 9, 7), date(2026, 9, 11)
    general = calendario.dias_habiles(desde, hasta)
    assert calendario.dias_habiles(desde, hasta, sede="Jdo.Ldo. Ejemplo 2ºT") == general - 1
    assert calendario.dias_habiles(desde, hasta, sede="JDO.LDO. EJEMPLO  2ºT") == general - 1
    assert calendario.dias_habiles(desde, hasta, sede="Jdo.Ldo. Otro 1ºT") == general
    assert calendario.dias_habiles(desde, hasta, sede=None) == general


def test_cada_dia_inhabil_de_sede_trae_su_fuente():
    """Sin fuente no entra (sección 6.4), igual que los nacionales."""
    for dia, sede, fuente in calendario.DIAS_INHABILES_SEDE:
        assert sede.strip() and fuente.strip(), (dia, sede)

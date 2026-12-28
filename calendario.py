"""Calendario de días hábiles judiciales, para decir hace cuántos días hábiles que un expediente está donde está.
No calcula plazos ni vencimientos, y no debe hacerlo: el WS no dice si hay un plazo, así que contar hacia adelante sería
asesoramiento (no agregar `dias_habiles_hasta`).
Se calculan los feriados nacionales y las dos ferias ordinarias (art. 86 de la Ley 15.750). A mano van las ferias
extraordinarias y los días inhábiles sueltos.
El número se muestra solo si el calendario está vigente (`VIGENTE_HASTA`, `hay_calendario`) y no hay una anomalía abierta
(`anomalia.py`), que detecta lo que ningún calendario cargado de antemano tiene.
"""

from datetime import date, timedelta

import fechas

# Hasta cuándo me consta que el artículo 86 de la Ley 15.750 sigue con la misma redacción (se verifica en IMPO). No cubre ferias
# extraordinarias: para eso está `anomalia.py`.
VIGENTE_HASTA = date(2027, 12, 31)

# Cuánto antes de caducar empieza a avisar, y el aviso sale todos los días
# desde ahí hasta que se resuelva. No es un recordatorio único: un mail que se
# puede perder no es una alerta, es una casualidad.
DIAS_DE_AVISO = 15

# --- Feriados nacionales ---
# Ley 16.805, art. 2: los cinco de abajo se observan siempre en su fecha, por eso se calculan fijos. La ley no distingue
# laborables de no laborables: excluir los laborables (6/1, 19/4, 18/5, 19/6, 12/10, 2/11) es decisión nuestra, a confirmar con
# un abogado. Incluirlos de más haría contar menos días de los que pasaron.
FIJOS = (
    (1, 1),    # Año Nuevo
    (1, 5),    # Día de los Trabajadores
    (18, 7),   # Jura de la Constitución
    (25, 8),   # Declaratoria de la Independencia
    (25, 12),  # Navidad
)

# Los que dependen de la Pascua, en días DESDE el domingo de Pascua.
MOVILES = {
    -48: "Carnaval (lunes)",
    -47: "Carnaval (martes)",
    -3: "Jueves de Turismo",
    -2: "Viernes de Turismo",
}


def pascua(anio):
    """Domingo de Pascua, por el algoritmo anónimo gregoriano.

    Es aritmética, no una afirmación sobre Uruguay: la misma fecha vale para
    todo el mundo occidental. De acá salen Carnaval y Semana de Turismo.
    """
    a = anio % 19
    b, c = divmod(anio, 100)
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * l) // 433
    mes = (h + l - 7 * m + 90) // 25
    dia = (h + l - 7 * m + 33 * mes + 19) % 32
    return date(anio, mes, dia)


def feriados(anio):
    """Los feriados nacionales no laborables de ese año."""
    p = pascua(anio)
    return ({date(anio, mes, dia) for dia, mes in FIJOS} |
            {p + timedelta(days=n) for n in MOVILES})


# --- Ferias judiciales ordinarias ---
# Las fija el art. 86 de la Ley 15.750 (redacción de la Ley 19.830): del 25 de diciembre al 31 de enero y del 1 al 15 de julio.
# La Corte solo designa la guardia, así que se calculan y no se cargan.

FERIA_MAYOR_DESDE = (25, 12)  # Hasta el 31/01 del año siguiente
# `ferias_ordinarias` las lee de acá, y el texto de mantenimiento manda a corregirlas acá.
FERIA_MAYOR_HASTA = (31, 1)
FERIA_MENOR = ((1, 7), (15, 7))


def ferias_ordinarias(anio):
    """Los dos recesos que toca ese año, como (desde, hasta) inclusive.

    La mayor se parte en dos porque cruza el año: la que empieza en diciembre
    de este año y la que viene de diciembre del anterior.
    """
    return (
        (date(anio - 1, *reversed(FERIA_MAYOR_DESDE)), date(anio, *reversed(FERIA_MAYOR_HASTA))),
        (date(anio, *reversed(FERIA_MENOR[0])),
         date(anio, *reversed(FERIA_MENOR[1]))),
        (date(anio, *reversed(FERIA_MAYOR_DESDE)), date(anio + 1, *reversed(FERIA_MAYOR_HASTA))),
    )


# --- Ferias EXTRAORDINARIAS ------------------------------------------------
# Las que no están en ninguna norma previa: en 2020 la Suprema Corte declaró
# feria sanitaria de un día para el otro. **Este bloque es solo para esas.**
# Cada entrada lleva su fuente. Sin fuente no entra, y eso no alcanza: la
# fuente citada también se verifica, porque una cita falsa es
# peor que ninguna. Formato: (desde, hasta, fuente), inclusive.
FERIAS = ()


# --- Días inhábiles sueltos, de alcance nacional ---
# Los declara la Suprema Corte por circular, fuera de las ferias. Solo los de todo el país, cada uno con su circular
# (poderjudicial.gub.uy/circulares); los de una sede van en `DIAS_INHABILES_SEDE`. Cuentan como no hábiles porque los plazos
# están suspendidos.
DIAS_INHABILES = (
    (date(2025, 2, 10), "Circular 7/2025: resolución SCJ nº 6 del 11/02/2025, todas las sedes del país"),
    (date(2025, 2, 11), "Circular 7/2025: resolución SCJ nº 6 del 11/02/2025, todas las sedes del país"),
    (date(2025, 12, 24), "Circular 180/2025: resolución SCJ nº 1688/2025 del 19/12/2025, todas las oficinas"),
)
_INHABILES = frozenset(dia for dia, _ in DIAS_INHABILES)

# Días inhábiles de una sola sede: (día, sede como la escribe el WS, fuente). Se compara normalizada. Cargar una fila es leer
# una circular y decidir a qué sedes se refiere; un mapeo adivinado cuenta mal en silencio. Sin fuente no entra.
DIAS_INHABILES_SEDE = ()


def _indice_por_sede(filas):
    from worker.reglas import normalizar
    return frozenset((dia, normalizar(sede)) for dia, sede, _ in filas)


_INHABILES_SEDE = _indice_por_sede(DIAS_INHABILES_SEDE)


def es_feria(dia):
    """Ordinarias por ley, más las extraordinarias cargadas a mano."""
    return (any(a <= dia <= b for a, b in ferias_ordinarias(dia.year))
            or any(a <= dia <= b for a, b, _ in FERIAS))


def hay_calendario(hasta=None):
    """¿El calendario cubre hasta esta fecha?

    Es la PRIMERA de las dos condiciones para mostrar el número. La segunda
    (que no haya una anomalía abierta) la aporta quien llama, porque un
    calendario completo también puede estar mal (feria extraordinaria).
    """
    return (hasta or fechas.hoy()) <= VIGENTE_HASTA


def por_caducar(hoy=None):
    """Días que faltan para que caduque, o None si todavía falta mucho.

    Lo usa el resumen diario: la caducidad tiene que avisar ANTES de llegar,
    porque el día que llega el dato desaparece de la página sin que nadie
    haya decidido nada.
    """
    hoy = hoy or fechas.hoy()
    faltan = (VIGENTE_HASTA - hoy).days
    return faltan if faltan <= DIAS_DE_AVISO else None


def es_habil(dia, del_anio=None, sede=None):
    """Un día hábil judicial, hasta donde este archivo sabe. Antes hay que preguntar por `hay_calendario`: fuera de la vigencia
    contesta con datos viejos. `del_anio` son los feriados ya calculados; `sede` suma sus días inhábiles.
    """
    if del_anio is None:
        del_anio = feriados(dia.year)
    return (dia.weekday() < 5
            and dia not in del_anio
            and dia not in _INHABILES
            and not _inhabil_en(dia, sede)
            and not es_feria(dia))


def _inhabil_en(dia, sede):
    if not sede or not _INHABILES_SEDE:
        return False
    from worker.reglas import normalizar
    return (dia, normalizar(sede)) in _INHABILES_SEDE


def dias_habiles(desde, hasta, sede=None):
    """Días hábiles ENTRE dos fechas, sin contar la de partida.

    Cuenta el día de llegada si es hábil: del viernes al lunes es 1, que es lo
    que la persona siente. Si `hasta` es anterior a `desde`, devuelve 0 en vez
    de un número negativo: una fecha futura en el expediente es un dato raro
    del PJ, no algo que la persona tenga que interpretar.
    """
    if hasta <= desde:
        return 0
    # Los feriados se calculan una vez por año y no por día: un expediente
    # quieto hace ocho meses son 240 vueltas.
    cache = {a: feriados(a) for a in range(desde.year, hasta.year + 1)}
    n, dia = 0, desde
    while dia < hasta:
        dia += timedelta(days=1)
        # La regla vive en `es_habil` y no se repite acá: escrita dos veces,
        # romper una dejaría la cuenta intacta, y el test de la feria seguiría en
        # verde con la feria desactivada.
        # El caché de feriados se pasa para no recalcularlos por día: un
        # expediente quieto hace ocho meses son 240 vueltas.
        if es_habil(dia, cache[dia.year], sede):
            n += 1
    return n

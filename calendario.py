"""
Calendario de días hábiles judiciales. Cargado a mano, con fuente y con
fecha de caducidad.

Para qué. Decirle a la persona hace cuántos días hábiles que su expediente
está donde está. "Hace 3 días" cuenta sábado y domingo, y en enero, con feria
judicial, un mes corrido puede ser casi cero días hábiles: decir "hace 30 días
que no pasa nada" sería alarmante y falso.

Lo que no hace, y no va a hacer. **No calcula plazos procesales ni
vencimientos.** El web service no dice si hay un plazo ni de quién es, así que
cualquier cuenta hacia adelante sería inventar. Medir hacia atrás es
aritmética sobre una fecha que ya ocurrió; medir hacia adelante sería
asesoramiento. Si alguien viene a agregar `dias_habiles_hasta`, esto es lo
que se lo prohíbe.

Qué se calcula y qué no. Casi todo se calcula: los feriados nacionales
(fechas fijas más la aritmética de Pascua) y **las dos ferias judiciales
ordinarias, que las fija el artículo 86 de la Ley 15.750**. Lo único que se
carga a mano son las ferias EXTRAORDINARIAS, que por definición no están en
ninguna norma previa, y los días inhábiles sueltos de alcance nacional, que
declara la Suprema Corte por resolución.

`catalogodatos.gub.uy` no tiene dataset de feriados nacionales (ni con
`feriados`, `feriado`, `asueto` ni `días inhábiles`). No hace falta: son
computables.

Las dos condiciones para mostrar el número. Un calendario cargado a mano falla
de dos maneras distintas y hay que cubrir las dos:

1. **Puede quedar viejo.** Por eso `VIGENTE_HASTA`: pasada esa fecha el dato
   no se muestra y el resumen diario avisa. La caducidad es explícita y
   ruidosa, no silenciosa.
2. **Puede estar completo y estar mal.** Existen ferias EXTRAORDINARIAS: en
   2020 la Corte declaró feria sanitaria de un día para el otro. Ningún
   calendario cargado en enero la tiene. Por eso la segunda condición es que
   no haya una anomalía abierta (`anomalia.py`), que se detecta midiendo.

`hay_calendario` es la primera; la segunda la aporta quien llama.

La lista de acá abajo vale mientras no haya algo mejor: el calendario MEDIDO.
Si ningún expediente seguido se mueve en todo un día, ese día probablemente no
fue hábil. Con pocos expedientes la señal alcanza solo para alertar; con
volumen alcanzaría para reemplazar la lista y detectar la feria extraordinaria
el día que ocurre. **La alerta y el dato salen de la misma medición**, y
`anomalia.py` es la alerta.
"""

from datetime import date, timedelta

import fechas

# Hasta cuándo es válido este archivo: **"hasta cuándo me consta que el
# artículo 86 de la Ley 15.750 sigue con la misma redacción"**. Las fechas de
# las ferias las fija esa ley, y las circulares solo designan qué magistrados
# actúan durante el receso. Es una afirmación mucho más barata de sostener: se
# verifica en IMPO en un minuto, y se puede extender un año entero sin
# mentir, porque una ley no cambia sin que quede registrado ahí.
# Lo que NO cubre, y por eso sigue existiendo: una feria EXTRAORDINARIA, que
# no está en ninguna norma previa. Para eso está `anomalia.py`.
VIGENTE_HASTA = date(2027, 12, 31)

# Cuánto antes de caducar empieza a avisar, y el aviso sale todos los días
# desde ahí hasta que se resuelva. No es un recordatorio único: un mail que se
# puede perder no es una alerta, es una casualidad.
DIAS_DE_AVISO = 15

# --- Feriados nacionales ---------------------------------------------------
# La cita, verificada, y lo que no dice.
# La Ley 16.805 regula CUÁNDO se observan los feriados, no cuáles son
# laborables. Su artículo 2 lista los que se observan siempre en su fecha, sin
# moverse al lunes más cercano, y **los cinco de acá abajo están en esa
# lista**: eso es lo que hace que calcularlos por fecha fija sea correcto. Si
# alguno se moviera al lunes, esta tabla estaría mal todos los años.
# Lo que la ley NO hace es separar laborables de no laborables: esa distinción
# viene de otro lado y no está verificada. Por eso la exclusión de los
# laborables, más abajo, es una decisión nuestra a confirmar con un abogado, y
# no sale de esta cita.
# Los llamados "feriados laborables" (6/1, 19/4, 18/5, 19/6, 12/10, 2/11) NO
# están: son días en que se trabaja, y si las oficinas judiciales abren o no
# está sin confirmar. Incluirlos de más haría que
# la cuenta diga MENOS días de los que pasaron, que es el error que le resta
# urgencia a un expediente quieto.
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


# --- Ferias judiciales ordinarias ------------------------------------------
# Las fija la ley, no una circular. Artículo 86 de la Ley 15.750, en la
# redacción dada por el artículo 4º de la Ley 19.830 del 18/09/2019:
# "los períodos de receso de los Tribunales, que serán dos: uno del
# veinticinco de diciembre de cada año al treinta y uno de enero
# subsiguiente, y del primero al quince de julio"
# Y el inciso siguiente aclara qué hace la Corte cada año:
# "La Suprema Corte de Justicia designará los magistrados y funcionarios
# que actuarán durante los periodos de receso."
# o sea que la resolución anual reparte la guardia, no fija las fechas. La
# Resolución 78/2026, comunicada por la Circular 60/2026, designa ministros en
# dos tramos —01 al 07 y 08 al 15 de julio— DENTRO del período que la ley ya
# fijaba.
# Por eso estas dos se calculan y no se cargan: cargarlas a mano sería copiar
# todos los años un dato que la norma ya da, con la posibilidad de copiarlo
# mal. La mayor va del **25 de diciembre** al 31 de enero, no del 1 de enero.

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


# --- Días inhábiles SUELTOS, de alcance NACIONAL ---------------------------
# La Suprema Corte declara inhábiles días puntuales por resolución y los
# comunica por circular, fuera de las ferias: el 24/12/2025 cae un día antes de
# que empiece la mayor. Sin esta lista la cuenta de días hábiles los sumaría, y
# `anomalia.py` no los vería, porque sin padrón suficiente está callado.
# Solo los de todas las sedes del país, con su circular. Los de una sede, una
# ciudad o un edificio van en
# `DIAS_INHABILES_SEDE`, abajo; mientras esa tabla no los tenga, para esas
# sedes la cuenta da de más.
# La inhabilidad de los plazos procesales cuenta como día no hábil, a propósito:
# el número le dice a la persona cuánto tiempo judicial
# pasó, y con los plazos suspendidos no pasó.
# Fuente: la circular que nombra cada fila, en poderjudicial.gub.uy/circulares,
# con el dato en el texto de la página. La 036/2021 trae el suyo solo en el PDF
# y no está en la tabla.
DIAS_INHABILES = (
    (date(2025, 2, 10), "Circular 7/2025: resolución SCJ nº 6 del 11/02/2025, todas las sedes del país"),
    (date(2025, 2, 11), "Circular 7/2025: resolución SCJ nº 6 del 11/02/2025, todas las sedes del país"),
    (date(2025, 12, 24), "Circular 180/2025: resolución SCJ nº 1688/2025 del 19/12/2025, todas las oficinas"),
)
_INHABILES = frozenset(dia for dia, _ in DIAS_INHABILES)

# Los días inhábiles de una sola sede. Son la
# mayoría de las circulares —por un juzgado, una ciudad o un edificio— y el
# calendario nacional no los ve, así que van en una tabla
# aparte y la cuenta los recibe junto con la sede del expediente.
# CADA FILA: (día, la sede tal como la escribe el web service, la fuente). Se
# compara normalizada (`worker.reglas.normalizar`), así que las mayúsculas, las
# tildes y los espacios no importan; el nombre sí.
# Arranca vacía, a propósito. Cargar una fila es leer una circular —las avisa
# la alerta semanal del resumen— y decidir a qué sede, con su nombre del
# web service, se refiere. Un edificio o una ciudad son varias sedes, y un
# mapeo adivinado da una cuenta mal en silencio, que es peor que una cuenta de
# más con el calendario nacional. Sin fuente no entra, como las de arriba.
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
    —que no haya una anomalía abierta— la aporta quien llama, porque un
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
    """Un día hábil judicial, hasta donde este archivo sabe.

    Es la única definición, y `dias_habiles` la usa en vez de repetirla.

    No consultar sin haber preguntado antes por `hay_calendario`: fuera de
    la vigencia esto sigue contestando, y contestaría con datos viejos.

    `del_anio` son los feriados ya calculados, para quien cuenta muchos días
    seguidos. Sin él se calculan acá. `sede`, la del expediente tal como la
    escribe el web service, suma sus días inhábiles propios.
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

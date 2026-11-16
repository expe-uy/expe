"""¿Un decreto CONVOCA a una audiencia, y con qué datos?

Cuatro clases y no dos, decidido después de
abrir los decretos de la primera medición. Esa medición estaba mal **en las dos
direcciones**: no veía la hora de dos decretos que la traen, y contaba como
«nombran audiencia» otros tres que solo usan la palabra.

    CON_FECHA_Y_HORA convoca, y se puede armar el aviso
    CON_FECHA convoca y no dice a qué hora
    SIN_FECHA convoca y difiere la fecha («se señalará oportunamente»)
    MENCIONA usa la palabra sin convocar: NO es una audiencia

**Solo las tres primeras cuentan para.** La cuarta es la que inflaba el
número viejo.

Lo que separa una de otra es la proximidad, y está medido. El verbo solo no
alcanza: `prorrógase` aparece en un decreto clasificado a mano como
MENCIONA, **a 166 palabras de «audiencia»**, mientras que en los dos que
convocan el verbo está **a 6**. La fecha, a 139 contra 3. O sea que lo que
decide no es qué palabras hay sino si están juntas, igual que las partes de un
nombre en un edicto.

El umbral está acotado, no ajustado: con 6 contra 166, cualquier valor entre 7
y 138 acierta los cinco casos de calibración, así que la muestra **no distingue**
dentro de ese rango. Se usa 10, que es el que el proyecto ya eligió para las
partes de un nombre (`politicas.PALABRAS_ENTRE_PARTES_EDICTOS`), y queda
escrito que es una elección y no una medición.

No devuelve ni una letra del texto: la clase, los patrones que
coincidieron y las distancias.

La hora y la fecha no se miden contra «audiencia» a la misma distancia que el
verbo. Las dos formas que convocan con fecha y hora (descritas sin el texto, R2): «Convócase para audiencia a {partes} con asistencia
letrada para el día {N} de {mes} de {AAAA} a la hora {HH.MM}» (la fecha a unas 16
palabras de «audiencia») y «Convócase a las partes a audiencia {tipo} a
celebrarse el día {N} de {Mes} de {AAAA} a la hora {HH.MM}» (a unas 11). Un solo
número no sirve para tres cosas distintas, y cada una tiene su propia distancia:

  - EL VERBO contra «audiencia»: `PALABRAS = 10`, SIN CAMBIOS. Es lo que separa
    convocar de mencionar (6 contra 166) y no se toca.
  - LA FECHA contra el verbo que convoca o contra «audiencia»: `PALABRAS_FECHA`.
  - LA HORA contra el FINAL de la fecha que se encontró, y solo DESPUÉS de ella:
    `PALABRAS_HORA`. La hora no es de la audiencia sino de la fecha; medirla contra
    «audiencia» la perdía apenas había partes con nombres largos de por medio.

Cómo se eligió cada ventana, con lo medido y no con lo que hace falta para que
salgan los casos. LA FECHA: el peor caso que SÍ convoca está a 16 palabras de
«audiencia» (las dos formas de arriba); el mejor caso que solo menciona, a 139
(`prorrógase`). Cualquier valor de 17 a 138 separa las dos
muestras, así que la muestra no distingue dentro de ese rango; se usa 30, que es
**el doble del peor caso que convoca** y queda a un quinto de 139. LA HORA: en
todas las formas medidas (las cinco de calibración y las dos nuevas) la hora
empieza entre 0 y 3 palabras después del final de la fecha; se usa 6, **el doble
del peor caso**. Las dos son elecciones acotadas y no mediciones finas, y se dice
acá para que nadie las «corrija» creyendo que son un redondeo.

Lo que esto no cubre, y se dice: una hora escrita ANTES de la fecha («a las 10
horas del día 17 de marzo») no cuenta como hora de esa fecha (se busca solo
después); si aparece en decretos reales saldrá como «convoca con fecha, sin
hora», que avisa igual y cuenta como alarma.
"""
import re

CON_FECHA_Y_HORA = "convoca con fecha y hora"
CON_FECHA = "convoca con fecha, sin hora"
SIN_FECHA = "convoca sin fecha"
MENCIONA = "menciona sin convocar"
# No es una de las cuatro clases: un decreto que no dice «audiencia» no
# habla de ninguna, así que queda FUERA de la clasificación. Mezclarlo en
# MENCIONA infla esa clase y borra la pregunta que importa —cuántos hablan
# de una audiencia sin convocarla— que es la mitad del error que el
# responsable encontró (un contador para dos hechos).
NO_NOMBRA = "no nombra audiencia"

# Cuántas palabras puede haber entre «audiencia» y el verbo, la fecha o la hora
# para que cuenten como suyos. Ver el encabezado: acotado, no ajustado.
PALABRAS = 10
# La fecha contra el verbo que convoca o contra «audiencia» (el doble del peor caso que convoca, 16) y la hora contra el FINAL de la fecha (el doble del
# peor caso, 3). Ver el encabezado: acotadas, no ajustadas.
PALABRAS_FECHA = 30
PALABRAS_HORA = 6

AUDIENCIA = re.compile(r"audiencia", re.I)

# Verbos de señalamiento, los enumerados a mano y
# las formas que aparecieron de verdad en los cinco de calibración.
VERBOS = {
    "señálase": r"se[ñn][aá]la(?:se|ndo|r[aá]|miento|da)?\b",
    "cítase": r"c[ií]ta(?:se|ndo|ci[oó]n)?\b",
    "convócase": r"conv[oó]ca(?:se|ndo|toria)?\b",
    "fíjase": r"f[ií]ja(?:se|ndo|r|rse|da)?\b",
    "prorrógase": r"prorr[oó]ga(?:se|ndo|r)?\b",
}

FECHAS = {
    "día N de MES": r"\bd[ií]a\s+\d{1,2}\s+de\s+[a-záéíóú]+",
    "N de MES de N": r"\b\d{1,2}\s+de\s+[a-záéíóú]+\s+de\s+\d{4}\b",
    "N/N/N": r"\b\d{1,2}/\d{1,2}/\d{2,4}\b",
}

# Las dos que faltaban, leídas de 172/2026 y 445/2026 (paso 1):
# «a las NN horas» — la hora entera, sin minutos
# «a las NN, NN horas» — los minutos separados por COMA
# El patrón viejo buscaba `a la hora` y `HH:MM`, así que no veía ninguna de las
# dos. Es la forma de 14.3: el instrumento no encontraba y se concluyó sobre la
# fuente.
HORAS = {
    "a las N[,.:N] horas": r"a\s+las\s+\d{1,2}\s*(?:[,.:]\s*\d{1,2}\s*)?(?:horas|hs\.?|h\b)",
    "a las N.N": r"a\s+las\s+\d{1,2}[.:,]\d{2}\b",
    "a la hora N[.N]": r"a\s+la\s+hora\s+\d{1,2}(?:[.:,]\d{2})?",
    "N.N horas": r"\b\d{1,2}[.:,]\d{2}\s*(?:horas|hs\.?)",
    "N horas": r"\b\d{1,2}\s*(?:horas|hs\.?)\b",
    # Dos introductores de la hora que aparecen pegados a la fecha y que ninguno de los cinco de calibración usaba
    "siendo las N[.N]": r"siendo\s+las\s+\d{1,2}(?:[.:,]\d{2})?",
    "hora N.N": r"\bhora\s*:?\s*\d{1,2}[.:,]\d{2}\b",
}
# «15 y 30» SE DESCARTÓ: se mantenía
# solo si 172 o 445 escribieran la hora así, y **ninguno lo hace** —445 usa la
# coma—. En los 33 de la primera medición marcó una vez y era una enumeración,
# así que hoy ese patrón **solo puede marcar de más**, y una verificación que
# grita por nada se deja de escuchar.

DIFERIDAS = {
    "se señalará oportunamente": r"se\s+se[ñn]alar[aá]\s+oportunamente",
    "a fijarse": r"a\s+fijarse",
    "en su oportunidad": r"en\s+su\s+oportunidad",
}


def _cerca(texto, patrones, posiciones):
    """Los nombres de los patrones que coinciden a menos de `PALABRAS` de alguna
    de `posiciones`, con la distancia mínima de cada uno."""
    salida = {}
    for nombre, patron in patrones.items():
        for m in re.finditer(patron, texto, re.I):
            for p in posiciones:
                i, j = sorted((m.start(), p))
                d = len(texto[i:j].split())
                if d <= PALABRAS and d < salida.get(nombre, 10**9):
                    salida[nombre] = d
    return salida


def _posiciones_cerca(texto, patrones, posiciones, maximo):
    """Las posiciones de inicio de las coincidencias que están a `maximo` palabras o menos de alguna de `posiciones`."""
    salida = []
    for patron in patrones.values():
        for m in re.finditer(patron, texto, re.I):
            for p in posiciones:
                i, j = sorted((m.start(), p))
                if len(texto[i:j].split()) <= maximo:
                    salida.append(m.start())
                    break
    return salida


def _fechas_y_horas(texto, anclas):
    """(fechas, horas), cada una {patrón: distancia mínima en palabras}.

    LA FECHA se mide contra las anclas (el verbo que convoca y «audiencia») con `PALABRAS_FECHA`. LA HORA se mide contra el FINAL de cada fecha aceptada y solo
    hacia adelante, con `PALABRAS_HORA`: la hora es de la fecha, no de la audiencia."""
    fechas, finales = {}, []
    for nombre, patron in FECHAS.items():
        for m in re.finditer(patron, texto, re.I):
            for p in anclas:
                i, j = sorted((m.start(), p))
                d = len(texto[i:j].split())
                if d <= PALABRAS_FECHA:
                    fechas[nombre] = min(d, fechas.get(nombre, 10**9))
                    finales.append(m.end())
                    break
    horas = {}
    for nombre, patron in HORAS.items():
        for m in re.finditer(patron, texto, re.I):
            for fin in finales:
                if m.start() >= fin:
                    d = len(texto[fin:m.start()].split())
                    if d <= PALABRAS_HORA:
                        horas[nombre] = min(d, horas.get(nombre, 10**9))
    return fechas, horas


def anclas_de_convocatoria(texto):
    """Las posiciones a las que se ancla la FECHA de una audiencia: «audiencia» y los verbos que convocan (cerca de ella). Vacío si el texto no convoca."""
    auds = [m.start() for m in AUDIENCIA.finditer(texto)]
    if not auds or not _cerca(texto, VERBOS, auds):
        return []
    return auds + _posiciones_cerca(texto, VERBOS, auds, PALABRAS)


def en_ventana_de_fecha(texto, posicion, anclas):
    """¿Esa posición está a `PALABRAS_FECHA` palabras o menos de alguna ancla? Es la MISMA ventana con que `clasificar` cuenta una fecha."""
    for p in anclas:
        i, j = sorted((posicion, p))
        if len(texto[i:j].split()) <= PALABRAS_FECHA:
            return True
    return False


def clasificar(texto):
    """La clase, y qué patrones la sostienen. Nunca una letra del texto."""
    auds = [m.start() for m in AUDIENCIA.finditer(texto)]
    if not auds:
        return {"clase": NO_NOMBRA, "nombra": False, "verbos": {},
                "fechas": {}, "horas": {}, "diferidas": {}}
    verbos = _cerca(texto, VERBOS, auds)
    # Solo la fecha y la hora de un decreto que convoca: las anclas son «audiencia» y los verbos que están cerca de ella.
    if verbos:
        anclas = auds + _posiciones_cerca(texto, VERBOS, auds, PALABRAS)
        fechas, horas = _fechas_y_horas(texto, anclas)
    else:
        fechas, horas = {}, {}
    diferidas = _cerca(texto, DIFERIDAS, auds)
    if not verbos:
        clase = MENCIONA
    elif fechas and horas:
        clase = CON_FECHA_Y_HORA
    elif fechas:
        clase = CON_FECHA
    elif diferidas:
        clase = SIN_FECHA
    else:
        # Convoca y no dice ni cuándo ni que lo vaya a decir: entra en
        # SIN_FECHA, que es la clase que manda a leer la resolución. No se
        # inventa una cuarta: lo que la persona necesita saber es que hay algo
        # que puede fijar una audiencia y que la fecha no la sabemos.
        clase = SIN_FECHA
    return {"clase": clase, "nombra": True, "verbos": verbos,
            "fechas": fechas, "horas": horas, "diferidas": diferidas}


AVISABLES = (CON_FECHA_Y_HORA, CON_FECHA, SIN_FECHA)

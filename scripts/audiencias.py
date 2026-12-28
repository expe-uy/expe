"""¿Un decreto convoca a una audiencia, y con qué datos? Cuatro clases: CON_FECHA_Y_HORA, CON_FECHA, SIN_FECHA (difiere) y MENCIONA
(usa la palabra sin convocar, no cuenta). No devuelve texto (R2).
Decide la proximidad, con tres distancias en palabras:
- verbo que convoca contra «audiencia»: `PALABRAS = 10` (en lo medido, 6 cuando convoca y 166 cuando solo menciona);
- fecha contra el verbo o «audiencia»: `PALABRAS_FECHA = 30` (peor caso que convoca, 16);
- hora después del final de la fecha: `PALABRAS_HORA = 6` (lo visto va de 0 a 3).
Son elecciones acotadas y no mediciones finas. Una hora escrita antes de la fecha no se toma.
"""
import re

CON_FECHA_Y_HORA = "convoca con fecha y hora"
CON_FECHA = "convoca con fecha, sin hora"
SIN_FECHA = "convoca sin fecha"
MENCIONA = "menciona sin convocar"
# No es una de las cuatro clases: un decreto que no dice «audiencia» no
# habla de ninguna, así que queda FUERA de la clasificación. Mezclarlo en
# MENCIONA infla esa clase y borra la pregunta que importa (cuántos hablan
# de una audiencia sin convocarla) que es la mitad del error que el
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
# las formas que aparecieron en los cinco de calibración.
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
# «a las NN horas» (la hora entera, sin minutos
# «a las NN, NN horas») los minutos separados por COMA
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
# solo si 172 o 445 escribieran la hora así, y **ninguno lo hace** (445 usa la
# coma). En los 33 de la primera medición marcó una vez y era una enumeración,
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

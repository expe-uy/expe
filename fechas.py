"""Cómo se escribe una fecha para la persona, en un solo lugar: dd/mm/aaaa (`CORTA`).
Un número de decreto y una IUE son identificadores y no fechas, y lo que lee una máquina (`.ics`, logs, resumen, base) usa su
formato. Excepciones: `dia_y_mes` (sin año, en `/ultimos`) y `larga` (día de la semana y mes en letras, para una audiencia). El
parseo (`worker/reglas.py`) es tolerante.
"""

from datetime import date, datetime

CORTA = "%d/%m/%Y"
SIN_ANIO = "%d/%m"
CON_HORA = "%d/%m/%Y %H:%M"
# El formato de administración (el resumen diario y los avisos de mantenimiento),
# siempre con el año en cuatro cifras: quien lo lee compara fechas de meses y años
# distintos. Hoy vale lo mismo que `CORTA`, y es otra constante para que un cambio
# en lo que ve la persona no arrastre a administración.
CORTA_COMPLETA = "%d/%m/%Y"

# Cómo puede venir escrita una fecha del Poder Judicial, para las que llegan
# como texto (la tabla por medio de la consulta de edictos). Es la misma lista
# que acepta el parseo del worker, y por el mismo motivo: no controlamos cómo
# escribe la fuente.
_LEIBLES = ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y")


def corta(f):
    """dd/mm/aaaa, o None si no hay fecha.

    None y no "sin registrar": "Último movimiento: sin registrar" se lee como
    una falla nuestra. Sin fecha, quien llama omite la línea.
    """
    return f"{f:{CORTA}}" if f else None


def corta_completa(f):
    """dd/mm/aaaa, o None. **Solo para lo que le llega a administración.**

    No es una segunda forma de escribir una fecha para la persona: la persona
    lee `corta`. Es una excepción escrita, y
    `tests/test_fechas.py` exige que no se use fuera de `resumen/`, porque una
    excepción que se estira sola es otra forma de que dos pantallas escriban la
    misma fecha distinto.
    """
    return f"{f:{CORTA_COMPLETA}}" if f else None


def dia_y_mes(f):
    """dd/mm, sin año. Solo para las fechas de adentro de un rango ya nombrado."""
    return f"{f:{SIN_ANIO}}" if f else None


# Los nombres van acá y no con `strftime("%A")`, que depende del locale de la
# máquina: en el servidor sale «Tuesday» y nada falla.
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre", "octubre", "noviembre",
         "diciembre")
DIAS_DE_LA_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def dia_de_mes(f):
    """«2 de diciembre», sin año: solo junto a una fecha `larga` que ya lo dice."""
    return f"{f.day} de {MESES[f.month - 1]}"


def larga(f):
    """«martes 2 de diciembre de 2026», en minúscula para ir en medio de la frase. La fecha de una audiencia."""
    return f"{DIAS_DE_LA_SEMANA[f.weekday()]} {dia_de_mes(f)} de {f.year}"


def con_hora(f):
    """dd/mm/aaaa HH:MM. Para cuándo se armó una pantalla o cuándo consultamos."""
    return f"{f:{CON_HORA}}" if f else None


def de_texto(valor):
    """Una fecha que llega como texto de una fuente externa, escrita a la nuestra; si no se puede leer vuelve tal cual, porque la
    persona igual la puede usar.
    """
    if isinstance(valor, (date, datetime)):
        return corta(valor)
    texto = (valor or "").strip()
    for formato in _LEIBLES:
        try:
            return f"{datetime.strptime(texto, formato):{CORTA}}"
        except ValueError:
            continue
    return texto


def hoy():
    """El día de HOY en Montevideo, no en la zona de la máquina.

    Los timers fijan `America/Montevideo` en `OnCalendar` porque el servidor puede no estar en esa zona: con la fecha local de la máquina en un servidor en UTC, entre las 21:00 y las 24:00 de Montevideo
    el día ya es el siguiente, y la vigencia del calendario, de `hola@` y de los recursos vence tres horas antes de lo que dice la fecha.
    """
    import politicas
    return datetime.now(politicas.TZ).date()

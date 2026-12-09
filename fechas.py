"""Cómo se escribe una fecha de cara a la persona. Un solo lugar.

Toda fecha que ve la persona pasa por acá: las plantillas, `dias.py`, `sender/`, `bot/sesion.py`, `textos.py` y
`resumen/`. Escribir el formato a mano en cada lugar diverge solo y no falla: una fecha escrita distinto en dos
pantallas no rompe nada, solo se lee como dos sistemas. Y lo que devuelve el Poder Judicial es ISO (`2026-09-01`), que
es el formato de la base y no el de una persona.

La regla general: **dd/mm/aaaa**, con el año completo, que es como lo escribe el Poder Judicial. Es UNA constante:
`CORTA` y `CORTA_COMPLETA` valen lo mismo, y `corta_completa` (solo para administración) la usa el resumen.

**Lo que no entra en esta regla, y es la distinción que importa: un NÚMERO de
decreto («123/2026») y una IUE son IDENTIFICADORES y no fechas.** Llevan el año
completo porque es parte de lo que son, y escribirlos en dos cifras los volvería
otro número. Tampoco entra nada que lea una máquina: el `.ics` de audiencias, los
logs, el resumen a administración y la base usan su propio formato.

Las dos excepciones, las dos a propósito:

- **`dia_y_mes`**, sin año, para el resumen de `/ultimos`: ahí las fechas son
  del rango que se acaba de nombrar y el año se repetiría en cada una.
- **`larga`**, con el día de la semana, el mes en letras y el año, para la
  fecha de una audiencia: es el día en que la persona tiene que estar en un
  lugar, se agenda y lo lee un lector de pantalla, y «el 2 de diciembre» solo
  no dice qué día cae ni de qué año es.
- **Esto no toca el parseo.** `worker/reglas.py` acepta las formas en que el
  Poder Judicial escribe una fecha, ISO incluida, y eso se queda: leer es
  tolerante y escribir es una sola forma.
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
    lee `corta`. Es una excepción escrita a propósito, y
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
    """Una fecha que llega COMO TEXTO de una fuente externa, escrita a la
    nuestra. Si no se puede leer, vuelve tal cual.

    Volver tal cual y no vacío: una fecha que no supimos leer sigue siendo un
    dato que la persona puede usar para verificar el edicto en otro lado, y
    ocultarla la deja peor (las reglas son para que el sistema no mienta,
    no para que no diga nada). Lo que no puede es quedar en ISO sin que nadie
    lo haya decidido.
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

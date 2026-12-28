"""La fecha y la hora de la audiencia que un decreto convoca. `scripts/audiencias.py` dice si convoca; este módulo saca día, mes,
año y hora, leyendo el texto en memoria sin devolver nada más (R2).
- Con día y mes y sin hora se toma igual, con la hora en `None`, para que la persona sepa que falta.
- Con dos fechas distintas no se ofrece nada.
- Sin año se toma la próxima ocurrencia posterior al decreto y se avisa (`anio_inferido`). Una fecha imposible no se ofrece.
"""
import re
from dataclasses import dataclass
from datetime import date, time

from scripts import audiencias as clas

MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "setiembre": 9, "septiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

# Día, mes y año opcional, en las tres formas que reconoce el clasificador
_DIA_MES = re.compile(
    r"(?:\bd[ií]a\s+)?\b(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+de(?:l\s+año)?\s+(\d{4}))?", re.I)
_BARRAS = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
# La hora: entera, con minutos o con «horas» detrás; el introductor ya lo filtra el clasificador
_HORA = re.compile(
    r"(?:a\s+las|a\s+la\s+hora|siendo\s+las|\bhora)\s*:?\s*(\d{1,2})(?:\s*[,.:]\s*(\d{2}))?"
    r"|\b(\d{1,2})[.:,](\d{2})\s*(?:horas|hs\.?)|\b(\d{1,2})\s*(?:horas|hs\.?)\b", re.I)


# Las formas que indican reemplazo: «prorrógase» aparece en decretos que pasan la audiencia; «nueva fecha» y
# «nuevo señalamiento» son formas esperables, sin un decreto que las confirme. «Déjase sin efecto» SIN fecha nueva NO se maneja acá:
# cancelar pide un decreto que lo diga y, con uno ambiguo, se mantiene la vigente.
_REEMPLAZO = re.compile(r"nueva\s+fecha|nuevo\s+se[ñn]alamiento", re.I)


@dataclass(frozen=True)
class Audiencia:
    fecha: date
    hora: time | None
    anio_inferido: bool
    reemplaza: bool = False


def _fecha(dia, mes, anio, del_decreto):
    """(fecha, anio_inferido) o None si no existe o cae a más de un año."""
    try:
        if anio is not None:
            return date(anio, mes, dia), False
        f = date(del_decreto.year, mes, dia)
        if f < del_decreto:
            f = date(del_decreto.year + 1, mes, dia)
        if (f - del_decreto).days > 366:
            return None
        return f, True
    except ValueError:
        return None


# El encabezado «lugar, fecha» con que empieza todo decreto («Montevideo, 3 de setiembre de 2026.»): es la fecha del propio decreto y queda a tres palabras del verbo
# que convoca, así que SIEMPRE caería dentro de la ventana, se leería como una segunda fecha y el extractor no ofrecería nada.
_ENCABEZADO = re.compile(r"\A\W*[A-ZÁÉÍÓÚÑ][\w .áéíóúñÁÉÍÓÚÑ]{0,40},\s*(\d{1,2}\s+de\s+[a-záéíóú]+(?:\s+de(?:l\s+año)?\s+\d{4})?)", re.I)


# Una fecha NUMÉRICA que va pegada a «resolución del», «expediente», «de fecha» o parecidos es una cita de OTRA
# actuación o un número, no la fecha de la audiencia. Con una sola candidata en la ventana se armaría una audiencia que no existe: el peor caso.
# Solo vale para la forma numérica; la escrita en palabras no se confunde con un número de expediente.
_CITADA = re.compile(r"(?:resoluci[óo]n|sentencia|decreto|expediente|ficha|auto|escrito|oficio|de\s+fecha)\s*(?:n[º°o.]*\s*)?(?:del?\s+)?(?:fecha\s+)?$", re.I)


def _fechas(texto, del_decreto):
    """{fecha: (dónde termina, año inferido)} de las fechas distintas que el texto escribe dentro de la ventana de la convocatoria y sin el encabezado.

    `None` es la clave de una imposible. Una fecha lejos del verbo y de «audiencia» (la de una sentencia que se cita, la de un escrito) no es de la audiencia
    y no entra: con dos que sí lo son, no se ofrece nada."""
    salida = {}
    anclas = clas.anclas_de_convocatoria(texto)
    h = _ENCABEZADO.match(texto)
    encabezado = h.span(1) if h else (-1, -1)

    def util(m):
        return not (encabezado[0] <= m.start() < encabezado[1]) and clas.en_ventana_de_fecha(texto, m.start(), anclas)

    def sumar(r, fin):
        salida.setdefault(r[0] if r else None, (fin, r[1] if r else False))

    for m in _DIA_MES.finditer(texto):
        mes = MESES.get(m.group(2).lower())
        if mes and util(m):
            sumar(_fecha(int(m.group(1)), mes, int(m.group(3)) if m.group(3) else None, del_decreto), m.end())
    for m in _BARRAS.finditer(texto):
        if not util(m) or _CITADA.search(texto[max(0, m.start() - 40):m.start()]):
            continue
        anio = int(m.group(3))
        anio += 2000 if anio < 100 else 0
        sumar(_fecha(int(m.group(1)), int(m.group(2)), anio, del_decreto), m.end())
    return salida


def _hora(texto, desde):
    """La primera hora que sigue a `desde` dentro de `PALABRAS_HORA` palabras, o None."""
    for m in _HORA.finditer(texto, desde):
        if len(texto[desde:m.start()].split()) > clas.PALABRAS_HORA:
            return None
        h, mi = m.group(1) or m.group(3) or m.group(5), m.group(2) or m.group(4) or "0"
        if 0 <= int(h) <= 23 and 0 <= int(mi) <= 59:
            return time(int(h), int(mi))
    return None


# Si la resolución les pide a las partes ir EN PERSONA a la audiencia. Lo que decide es el texto de una sola oración, y
# la regla es esta: si no se puede detectar con seguridad, no se dice nada; nunca al revés.
# Por eso pide las cuatro cosas en la MISMA oración («audiencia», una obligación con el verbo de ir, «personalmente» y que
# el sujeto sean las partes) y basta una sola de las salvedades para callarse. Un falso negativo deja la caja como estaba;
# un falso positivo le dice a alguien que tiene que ir cuando la resolución no lo pide, o se lo pide a otro.
_DEBE_IR = re.compile(r"\b(?:deber[áa]n?|debiendo|tendr[áa]n?\s+que)\s+(?:(?:las|ambas)\s+partes\s+)?"
                      r"(?:comparecer|concurrir|asistir|presentarse)\b", re.I)
_PERSONAL = re.compile(r"\bpersonalmente\b|\ben\s+forma\s+personal\b|\bde\s+(?:forma|manera|modo)\s+personal\b"
                       r"|\ben\s+persona\b", re.I)
# Solo las partes: un testigo, un perito o «el actor» solo no son la persona que lee, o no sabemos si lo son.
_LAS_PARTES = re.compile(r"\b(?:las|ambas)\s+partes\b", re.I)
# Lo que vuelve optativo, condicional, negado o ajeno lo de ir en persona: con cualquiera de estas, nada.
_SALVEDAD = re.compile(
    r"\bno\s+(?:ser[áa]n?\s+necesari|deber[áa]n?|es\s+necesari|se\s+requiere)|\bpodr[áa]n?\b|\bsalvo\b|\bexcepto\b"
    r"|\bapoderad|\brepresentad|\brepresentante|\bvideoconferencia|\bvirtual|\bremot|\bzoom\b|\bsi\s+as[íi]\s+lo\b"
    r"|\btestigo|\bperito|\bnotif[íi]quese\s+personalmente", re.I)
# Una oración termina en un punto que no está entre dos cifras («hora 10.30» sigue), en «;» o en un salto de línea.
_FIN_DE_ORACION = re.compile(r"(?<!\d)\.|\.(?!\d)|;|\n")


def pide_ir_en_persona(texto):
    """True solo si una oración de la resolución les pide a las partes ir personalmente a la audiencia; si hay duda, False.

    Lee el texto en memoria y devuelve un booleano, nunca una letra del texto (R2), y no se guarda en ningún lado."""
    for oracion in _FIN_DE_ORACION.split(texto or ""):
        if (clas.AUDIENCIA.search(oracion) and _DEBE_IR.search(oracion) and _PERSONAL.search(oracion)
                and _LAS_PARTES.search(oracion) and not _SALVEDAD.search(oracion)):
            return True
    return False


def extraer(texto, fecha_decreto):
    """La audiencia que el decreto convoca, o None si no hay una que se pueda ofrecer.

    None también cuando el decreto tiene dos fechas distintas, una fecha imposible
    o una que cae a más de un año de la del decreto."""
    r = clas.clasificar(texto)
    if r["clase"] not in (clas.CON_FECHA_Y_HORA, clas.CON_FECHA):
        return None
    fechas = _fechas(texto, fecha_decreto)
    if None in fechas or len(fechas) != 1:
        return None
    (f, (fin, inferido)), = fechas.items()
    reemplaza = "prorrógase" in r["verbos"] or bool(_REEMPLAZO.search(texto))
    return Audiencia(f, _hora(texto, fin), inferido, reemplaza)


# Lo que un edicto escribe después de la hora para los minutos («a la hora 14 y 30»).
_Y_MINUTOS = re.compile(r"\s*y\s*(15|30|45)\b")


def de_edicto(texto, publicado):
    """La audiencia a la que cita un edicto publicado el `publicado`, o None. En la duda, None.

    Un edicto transcribe decretos viejos, así que solo cuentan las fechas posteriores a su publicación: tiene que quedar UNA, y tener
    la palabra «audiencia» cerca. Dos fechas por venir son dos audiencias o dos edictos pegados, y no se ofrece ninguna."""
    if not clas.AUDIENCIA.search(texto or "") or clas.clasificar(texto)["clase"] == clas.MENCIONA:
        return None
    fechas = _fechas(texto, publicado)
    if None in fechas:
        return None
    futuras = {f: v for f, v in fechas.items() if f > publicado}
    if len(futuras) != 1:
        return None
    (f, (fin, inferido)), = futuras.items()
    if not clas.AUDIENCIA.search(texto[max(0, fin - 250):fin + 80]):
        return None
    hora = _hora(texto, fin)
    if hora is not None and hora.minute == 0:
        m = _HORA.search(texto, fin)
        y = _Y_MINUTOS.match(texto, m.end())
        if y:
            hora = hora.replace(minute=int(y.group(1)))
    return Audiencia(f, hora, inferido, False)

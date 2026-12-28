"""
Decisiones puras sobre un movimiento: si dispara aviso, cómo se identifica,
cómo se normaliza. Sin I/O, sin base, sin red, para poder testearlo.

El diccionario de tipos vive en `scripts/movimientos.py` y no se duplica acá:
si divergen, el filtrado deja de coincidir con lo que se midió.
"""

import collections
import hashlib
import unicodedata
from datetime import date, datetime

from scripts.movimientos import ALTA, MEDIA, MOVIMIENTOS, NULA, RECIBO_PARECIDOS, clasificar


def normalizar(texto):
    """Saca tildes, pasa a mayúsculas y colapsa espacios. La única versión, para el parser de comandos y la comparación de estados."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto or "")
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(sin_tildes.split()).upper()


# Los tres estados que devuelve el WS, en su forma canónica y normalizada.
# La comparación va normalizada: con igualdad exacta, si el PJ escribiera «Datos
# del Expediente» o con un espacio de más, el worker no reconocería ninguno de
# los tres y el sistema se apagaría entero, para todos los expedientes, sin dejar
# rastro. Y el PJ escribe sin tildes.
ESTADO_OK = "DATOS DEL EXPEDIENTE"
ESTADO_RESERVA = "EL EXPEDIENTE MANTIENE RESERVA"
ESTADO_NO_ESTA = "NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA"

_ESTADOS = {normalizar(e): e for e in
            (ESTADO_OK, ESTADO_RESERVA, ESTADO_NO_ESTA)}


def dejo_de_aparecer(estado):
    """¿El estado guardado del expediente es «NO SE ENCUENTRA»? Normalizado, como todo estado."""
    return bool(estado) and clasificar_estado(estado) == ESTADO_NO_ESTA


def clasificar_estado(texto):
    """El estado canónico, o None si el WS devolvió algo que no conocemos.

    Devolver None y no adivinar es intencional: un estado desconocido tiene
    que poder contarse aparte, porque es la señal de que el PJ cambió algo que
    no previmos. **La normalización no salva de eso; el conteo sí.**
    """
    return _ESTADOS.get(normalizar(texto))

MAS, CLAVE, MENOS = "MAS", "CLAVE", "MENOS"
NIVELES = (MAS, CLAVE, MENOS)

# Qué nivel de movimiento deja pasar cada nivel de suscripción.
# MAS todos los movimientos, incluido trámite interno
# CLAVE resoluciones, audiencias, plazos, notificaciones, ETEC, archivo, cambio de sede
# MENOS solo lo ALTA; lo que eso nombra lo dice `lo_que_avisa`, desde la tabla
PASA = {
    MAS: {ALTA, MEDIA, NULA},
    CLAVE: {ALTA, MEDIA},
    MENOS: {ALTA},
}


def avisa(tipo, nivel_suscripcion):
    """True si un movimiento de este tipo dispara aviso en ese nivel.

    Un tipo desconocido avisa SIEMPRE, incluso en MENOS. El diccionario se
    completa en producción, y mientras tanto el costo de los dos errores no
    es simétrico: un falso positivo molesta, un falso negativo hace que
    alguien se pierda una audiencia.
    """
    if nivel_suscripcion not in PASA:
        raise ValueError(f"nivel desconocido: {nivel_suscripcion!r}")

    ficha = clasificar(tipo)
    # La regla, escrita: sin nivel asignado, avisa en los tres niveles. Vale
    # igual para un tipo que no está en la tabla y para uno que está con su
    # explicación y sin clasificar (`movimientos.SIN_NIVEL`, que es None). Una
    # explicación no es una clasificación. Lo sostiene
    # `tests/test_explicaciones.py`.
    if ficha["nivel_asignado"] is None:
        return True
    return ficha["nivel"] in PASA[nivel_suscripcion]


def lo_que_avisa(nivel_suscripcion):
    """Lo que avisa un nivel, en palabras de la persona, armado desde la tabla (`recibo`, sin repetir, más `RECIBO_PARECIDOS`). Una
    entrada ALTA sin `recibo` es un error (hay test).
    """
    palabras = []
    for ficha in MOVIMIENTOS.values():
        if ficha["nivel"] is None or ficha["nivel"] not in PASA[nivel_suscripcion]:
            continue
        palabra = ficha.get("recibo")
        if not palabra:
            raise ValueError(f"una entrada {ficha['nivel']} sin `recibo`: {ficha['titulo']!r}")
        if palabra not in palabras:
            palabras.append(palabra)
    if RECIBO_PARECIDOS in palabras:
        palabras.remove(RECIBO_PARECIDOS)
        palabras.append(RECIBO_PARECIDOS)
    if len(palabras) == 1:
        return palabras[0]
    return ", ".join(palabras[:-1]) + " y " + palabras[-1]


def tiene_texto_detras(mov):
    """True si hay un decreto que traer con consultaDecreto.

    Se mira el campo `decreto`, no el tipo. El manual del PJ (pág. 4) muestra
    un decreto `5/2010` colgando de un movimiento `BAJO DE DESPACHO`, así que
    filtrar por tipo == 'Decreto' perdería texto que existe.
    """
    return bool((mov.get("decreto") or "").strip())


def hash_de(fecha, tipo, decreto, sede, ocurrencia=1):
    """Identidad de un movimiento (el WS no da id). Va normalizada, para que una tilde que cambie el PJ no reenvíe todo, y con la
    fecha en ISO para que dé igual desde el WS o la base. La ocurrencia entra solo desde la segunda, así ningún hash guardado
    cambia.
    """
    partes = [fecha.isoformat() if fecha else "",
              normalizar(tipo), normalizar(decreto), normalizar(sede)]
    if ocurrencia > 1:
        partes.append(str(ocurrencia))
    return hashlib.sha256("|".join(partes).encode("utf-8")).hexdigest()


def hash_movimiento(mov):
    """El hash de un movimiento tal como viene del WS."""
    return hash_de(parse_fecha(mov.get("fecha")), mov.get("tipo"),
                   mov.get("decreto"), mov.get("sede"))


def fila_movimiento(mov):
    """El movimiento del WS como fila, o None. R2: se copia el número del decreto y nunca el texto (la carátula ni se mira, R1).
    Fila y hash salen de la misma derivación.
    """
    fecha = parse_fecha(mov.get("fecha"))
    if fecha is None:
        return None
    tipo = " ".join((mov.get("tipo") or "").split())
    decreto = (mov.get("decreto") or "").strip() or None
    sede = (mov.get("sede") or "").strip() or None
    return (fecha, tipo, decreto, sede, hash_de(fecha, tipo, decreto, sede))


def filas_de(movimientos):
    """Las filas de toda la respuesta, con posición y ocurrencia, que dependen de todos los del día. El WS lista de lo más nuevo a
    lo más viejo; la posición cuenta desde la más vieja (`order by fecha, posicion`) y se recalcula en cada consulta.
    """
    leidas = []
    for mov in movimientos:
        fecha = parse_fecha(mov.get("fecha"))
        if fecha is None:
            continue
        leidas.append((fecha,
                       " ".join((mov.get("tipo") or "").split()),
                       (mov.get("decreto") or "").strip() or None,
                       (mov.get("sede") or "").strip() or None))
    filas = {}
    for fecha in dict.fromkeys(f[0] for f in leidas):
        # Del más viejo al más nuevo: el WS los trae al revés.
        del_dia = [i for i, f in enumerate(leidas) if f[0] == fecha][::-1]
        vistas = collections.Counter()
        for posicion, i in enumerate(del_dia, start=1):
            _f, tipo, decreto, sede = leidas[i]
            vistas[(tipo, decreto, sede)] += 1
            ocurrencia = vistas[(tipo, decreto, sede)]
            filas[i] = (fecha, tipo, decreto, sede,
                        hash_de(fecha, tipo, decreto, sede, ocurrencia),
                        posicion, ocurrencia)
    return [filas[i] for i in sorted(filas)]


def parse_fecha(texto):
    """'01/02/2010' -> date. Devuelve None si no se puede leer, porque un
    movimiento con fecha rara no puede tumbar la corrida entera."""
    texto = (texto or "").strip()
    if not texto:
        return None
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    return None


# El tipo de la remisión, normalizado como lo normaliza `clasificar`. La sede de
# ESE movimiento es la que envía, no la que recibe.
_REMITE = "OTRO JUZGADO (REMITE)"


def sede_actual(movimientos):
    """La sede donde está hoy: la del movimiento más reciente, no `origen`. La remisión trae la sede que envía y el mismo día hay
    movimientos en las dos, así que dentro del día la remisión se mira última.
    """
    def orden(mov):
        return (parse_fecha(mov.get("fecha")) or date.min,
                normalizar(mov.get("tipo")) != _REMITE)

    for mov in sorted(movimientos, key=orden, reverse=True):
        sede = (mov.get("sede") or "").strip()
        if sede:
            return sede
    return None

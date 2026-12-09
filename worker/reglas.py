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
    """Saca tildes, pasa a mayúsculas y colapsa espacios.

    Una sola versión de esto en todo el proyecto. La usa el parser de comandos
    para tolerar el tipeo de la persona, y la comparación de estados para
    tolerar cómo escribe el PJ. Dos copias serían dos criterios distintos de
    qué es "el mismo texto", y la divergencia no rompe nada: solo hace que una
    de las dos deje de reconocer algo.
    """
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

    Devolver None y no adivinar es a propósito: un estado desconocido tiene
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
    """Lo que avisa un nivel, en palabras de la persona, ARMADO desde el diccionario.

    Devuelve «resoluciones, audiencias, cambios de juzgado, notificaciones, edictos y pasos
    parecidos»: una palabra por entrada que pasa en ese nivel (`recibo`, en el orden de la tabla,
    sin repetir) y `RECIBO_PARECIDOS` al final si alguna la lleva. Sale de la tabla y no se
    escribe a mano, para que el recibo diga los tipos que el nivel avisa. Una entrada ALTA sin `recibo` es un error
    acá, no un silencio: el test lo sostiene.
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
    """Identidad de un movimiento dentro de su expediente.

    El WS no da id, así que la clave es el contenido.

    VA NORMALIZADA, y por dos motivos distintos.

    El primero: si el PJ le saca la tilde a un tipo, o le cambia la caja, el
    mismo movimiento pasa a tener otro hash, entra como nuevo y **se avisa de
    vuelta**. Si lo hiciera en una normalización global, todos los movimientos
    de todos los expedientes cambiarían a la vez y cada persona recibiría un
    aviso con su historial entero.

    El segundo, y es el que obliga a la forma de esta función: el hash tiene
    que salir igual desde la respuesta del WS y desde la fila guardada, así que
    entra la fecha ya parseada y sale en ISO, que es una sola forma: sobre el
    string del WS, recalcularlo desde la base exigiría adivinar el formato original.

    La ocurrencia solo entra cuando es mayor que 1. Es la
    k-ésima vez que la misma oficina aparece ese día, contada desde la más
    vieja, y sirve para que la segunda pasada por una oficina no se
    colapse con la primera. Sumarla
    siempre cambiaría el hash de TODO lo guardado y dispararía la migración
    completa; sumándola solo desde la segunda, **ningún hash guardado cambia** y
    lo que entra nuevo es exactamente la fila que sin ella se colapsaría.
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
    """Traduce un movimiento del WS a la fila de la tabla. None si no se puede.

    Acá se materializa R2: se copia `decreto`, que es el NÚMERO, y se descarta
    cualquier texto. La carátula del expediente ni se mira (R1).

    Vive acá y no en el worker porque el alta también la usa: el alta consulta
    el WS y guarda lo que vio, y dos versiones de esto serían dos ideas
    distintas de qué es un movimiento.

    La fila y su hash salen de la misma derivación: si cada uno derivara tipo,
    decreto y sede del movimiento crudo por su cuenta, el día que alguien cambie
    cómo se deriva un campo en uno, el otro dejaría de seguirlo **y nada
    fallaría**: el movimiento entraría como nuevo y se avisaría de vuelta.
    """
    fecha = parse_fecha(mov.get("fecha"))
    if fecha is None:
        return None
    tipo = " ".join((mov.get("tipo") or "").split())
    decreto = (mov.get("decreto") or "").strip() or None
    sede = (mov.get("sede") or "").strip() or None
    return (fecha, tipo, decreto, sede, hash_de(fecha, tipo, decreto, sede))


def filas_de(movimientos):
    """Las filas de la respuesta entera del WS, con su posición y su ocurrencia.

    Las dos son del día, así que no se pueden calcular movimiento por
    movimiento: hacen falta todos los del día. Por eso esto recibe la respuesta
    entera y `fila_movimiento` sigue existiendo solo para lo que traduce una
    fila suelta.

    El web service lista de lo más nuevo a lo más viejo, también dentro del día
    (verificado contra la consulta pública del Poder Judicial,
    que dice que ordena por fecha descendente). **La posición cuenta desde la
    más vieja**: 1 es la primera del día, así que `order by fecha, posicion` es
    el orden en que se lee, que es el único que usan todas las lecturas
    («dos caminos que muestran el mismo dato en distinto orden»).

    **Y se recalcula en cada consulta, no solo al insertar.** Ese es el punto
mientras todas las filas de un día entren en la misma consulta, el
    orden de inserción alcanza; el día que un día reciba movimientos en dos
    consultas —con la cadencia de producción puede pasar— la fila nueva entra
    con un id más alto y se ordena mal. El web service manda la respuesta
    entera cada vez, así que la posición se puede volver a fijar siempre.

    LA OCURRENCIA es la k-ésima vez que la misma oficina aparece ese día,
    contada desde la más vieja, y entra al hash solo desde la segunda
    (`hash_de`).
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
    """La sede donde está hoy el expediente: la del movimiento más reciente.

    No se usa `origen`, que es donde entró (en el ejemplo del manual,
    'Recepcion y Distrib.de Asuntos MONTEVIDEO'), no donde tramita.

    El día del traspaso, la remisión va última. Dos hechos verificados:

    - El movimiento de remisión trae **la sede que ENVÍA**, no la que recibe;
    - El mismo día hay movimientos en las DOS sedes, el expediente sale de una
      y entra a la otra, las dos filas con la misma fecha.

    El orden dentro del día es el de la lista, de lo más nuevo a lo más viejo
    (como dicen `filas_de` y `dias.donde_esta`). Si ese día la remisión queda
    primera, el sistema nombra la sede que acaba de dejar de tener el
    expediente —con su dirección y su teléfono— justo el día que cambió de
    sede, que es cuando más importa.

    Por eso la remisión se mira última dentro del día, y es lo único que se
    cambia: entre las demás manda el orden de la lista. **Lo que no cubre:** un día cuyos únicos movimientos sean
    remisiones devuelve igual la sede que envía, porque no hay otra cosa que
    devolver, y eso es mejor que no devolver nada.
    """
    def orden(mov):
        return (parse_fecha(mov.get("fecha")) or date.min,
                normalizar(mov.get("tipo")) != _REMITE)

    for mov in sorted(movimientos, key=orden, reverse=True):
        sede = (mov.get("sede") or "").strip()
        if sede:
            return sede
    return None

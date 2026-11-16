"""Contar las fórmulas y las palabras del lenguaje judicial, sin nombres y sin guardar el caso.

**Toca privacidad (R2, R8).** Este módulo es PURO en el sentido que importa: `contar` no tiene estado y no escribe nada; lo único que escribe, `registrar`, suma en dos tablas que NO tienen ninguna
columna de persona, suscripción, token, IUE, número de edicto ni hash de unidad.

Tres barreras, en este orden, para que un nombre no llegue a una tabla:
(a) las PALABRAS se cuentan solo si están en el vocabulario cerrado (`datos/lenguaje/vocabulario.txt`): una lista blanca no deja pasar un apellido que nadie previó;
(b) las FÓRMULAS se arman solo con oraciones cuyos tokens son TODOS palabras del vocabulario o marcadores: una oración con un solo token desconocido se descarta entera (no se marca);
(c) el UMBRAL: por debajo de `politicas.FUENTES_PARA_GUARDAR_FORMULA` fuentes distintas se guarda huella y conteo, nunca texto.

Una palabra que además es nombre propio (Rosa, Paz) se cuenta igual, sin contexto: está en la lista porque es palabra; y si una oración con ella pasa la barrera (b), la (c) exige que aparezca igual en 5 publicaciones
o expedientes distintos, que es lo que una fórmula es y un nombre no.

**Límite:** la (c) no frena a un nombre que se repite: una persona citada en cinco edictos distintos dejaría su nombre como fórmula si TODAS sus palabras están en el vocabulario.
Por eso `datos/lenguaje/excluidas.txt` saca de la lista blanca los nombres de pila y apellidos corrientes (y un test lo exige). Esa lista no es completa: un nombre que sea una palabra del vocabulario y no esté en ella sigue pasando.
De los edictos no se guarda nunca el texto (`politicas.FUENTES_SIN_TEXTO`), solo huella y conteo, porque ahí viven los nombres; movimientos y decretos siguen con el umbral.
"""
import hashlib
import logging
import pathlib
import re
from collections import Counter
from datetime import timedelta

import errores
import fechas
import metricas
import politicas
from worker.reglas import normalizar

log = logging.getLogger(__name__)
FUENTES = ("edictos", "movimientos", "decretos")
RAIZ = pathlib.Path(__file__).resolve().parent
ARCHIVO_VOCABULARIO = RAIZ / "datos" / "lenguaje" / "vocabulario.txt"

MARCADORES = ("<iue>", "<cedula>", "<fecha>", "<monto>", "<n>", "<sede>")
MIN_TOKENS = 4

_MESES = "enero|febrero|marzo|abril|mayo|junio|julio|agosto|setiembre|septiembre|octubre|noviembre|diciembre"
# En este orden: lo más específico primero, para que un número de una IUE no quede como «<n>» suelto.
_PATRONES = (
    ("<iue>", re.compile(r"\b\d{1,4}\s*-\s*\d{1,6}\s*/\s*\d{4}\b")),
    ("<cedula>", re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-?\d\b")),
    ("<fecha>", re.compile(rf"\b\d{{1,2}}/\d{{1,2}}/\d{{2,4}}\b|\b\d{{1,2}} de (?:{_MESES}) de \d{{4}}\b")),
    ("<monto>", re.compile(r"(?:u\$s|\$|\bui\b|\bur\b)\s*\d[\d.,]*")),
    ("<n>", re.compile(r"\b\d+\b")),
)
_TOKEN = re.compile(r"<[a-z]+>|[a-z0-9]+|[^\sa-z0-9<>]")


def _normal(texto):
    """Minúscula, sin tildes y con los espacios colapsados: `reglas.normalizar` (la misma de todo el proyecto) llevada a minúscula."""
    return " ".join(normalizar(texto).lower().split())


def cargar_vocabulario(archivo=ARCHIVO_VOCABULARIO):
    """Las palabras del archivo: una por línea en los bloques que genera el script, y varias separadas por espacio en el bloque `# funcionales`, que se escribe a mano. `#` abre un comentario o el encabezado de un bloque."""
    try:
        lineas = pathlib.Path(archivo).read_text(encoding="utf-8").splitlines()
    except OSError:
        return frozenset()
    return frozenset(p for l in lineas if not l.lstrip().startswith("#") for p in l.split())


VOCABULARIO = cargar_vocabulario()


def marcar(oracion, sedes=()):
    """La oración normalizada con IUE, cédulas, fechas, montos, números sueltos y sedes reemplazados por `<iue>`, `<cedula>`, `<fecha>`, `<monto>`, `<n>` y `<sede>`.

    `sedes`: los nombres de sede YA normalizados (`_normal`) que pueden estar en el texto. Van DESPUÉS de los números: un nombre de sede con un número («2º turno») no
    coincide y la oración se descarta entera por la barrera (b), que es el lado seguro."""
    marcada = oracion
    for marcador, patron in _PATRONES:
        marcada = patron.sub(marcador, marcada)
    for sede in sorted(sedes, key=len, reverse=True):
        if sede:
            marcada = marcada.replace(sede, "<sede>")
    return marcada


def oraciones(texto):
    """Las oraciones del texto, normalizadas: se corta por `.`, `;`, `:` y salto de línea; se descartan las de menos de `MIN_TOKENS` tokens.

    Los puntos de una IUE, una fecha o una cédula no son cortes: se protegen antes (los patrones los toman enteros) cortando solo el punto que va seguido de espacio o del final."""
    salida = []
    for trozo in re.split(r"\.(?=\s|$)|;|:|\n", texto or ""):
        o = _normal(trozo)
        if len([t for t in _TOKEN.findall(o) if re.match(r"[a-z0-9<]", t)]) >= MIN_TOKENS:
            salida.append(o)
    return salida


def _palabras_de(texto):
    return [t for t in _TOKEN.findall(texto) if re.fullmatch(r"[a-z]+", t)]


def formula(oracion, sedes=()):
    """La oración marcada, o None si ALGÚN token no es un marcador, una palabra del vocabulario ni puntuación (la oración se descarta entera)."""
    marcada = marcar(oracion, sedes)
    for token in _TOKEN.findall(marcada):
        if token in MARCADORES or not re.match(r"[a-z0-9<]", token):
            continue
        if token not in VOCABULARIO:
            return None
    return marcada


def huella(f):
    return hashlib.sha256(f.encode()).hexdigest()[:32]


def contar(texto, sedes=()):
    """(palabras, fórmulas): `palabras` cuenta SOLO las del vocabulario; `fórmulas` es {huella: fórmula}, una vez por oración distinta. Sin estado y sin escribir."""
    palabras = Counter(p for p in _palabras_de(_normal(texto or "")) if p in VOCABULARIO)
    formulas = {}
    for o in oraciones(texto):
        f = formula(o, sedes)
        if f is not None:
            formulas[huella(f)] = f
    return palabras, formulas


def semana(fecha):
    """El lunes de la semana ISO de `fecha`."""
    return fecha - timedelta(days=fecha.weekday())


def registrar(conn, lunes, fuente, conteo, unidad_nueva):
    """Suma `conteo` (lo que devolvió `contar`) en las dos tablas de la semana `lunes` (`semana`).

    `unidad_nueva`: True si es una publicación o un expediente que todavía no se contó; es lo que suma `fuentes_distintas`. Los decretos pasan siempre False: una persona puede abrir el mismo
    decreto veinte veces y no hay forma de saberlo sin guardar la asociación. El `texto` de una fórmula se guarda solo al llegar a `politicas.FUENTES_PARA_GUARDAR_FORMULA` y nunca se borra. Una fórmula
    se cuenta una vez por unidad, no una vez por aparición."""
    if fuente not in FUENTES:
        raise ValueError("fuente desconocida")
    palabras, formulas = conteo
    for palabra, veces in palabras.items():
        conn.execute(
            "insert into lenguaje_palabras (semana, fuente, palabra, veces) values (%s, %s, %s, %s)"
            " on conflict (semana, fuente, palabra) do update set veces = lenguaje_palabras.veces + excluded.veces",
            (lunes, fuente, palabra, veces))
    suma = 1 if unidad_nueva else 0
    for h, texto in formulas.items():
        if fuente in politicas.FUENTES_SIN_TEXTO:  # Huella y conteo, nunca el texto
            texto = None
        conn.execute(
            "insert into lenguaje_formulas (semana, fuente, huella, veces, fuentes_distintas, texto)"
            " values (%(s)s, %(f)s, %(h)s, 1, %(n)s, case when %(n)s >= %(u)s then %(t)s end)"
            " on conflict (semana, fuente, huella) do update set"
            "   veces = lenguaje_formulas.veces + 1,"
            "   fuentes_distintas = lenguaje_formulas.fuentes_distintas + %(n)s,"
            "   texto = case when lenguaje_formulas.texto is not null then lenguaje_formulas.texto"
            "                when lenguaje_formulas.fuentes_distintas + %(n)s >= %(u)s then %(t)s end",
            {"s": lunes, "f": fuente, "h": h, "n": suma, "u": politicas.FUENTES_PARA_GUARDAR_FORMULA, "t": texto})
    # La línea del resumen diario: cuántas palabras y fórmulas entraron hoy. Solo sumas.
    if palabras:
        metricas.contar(conn, fechas.hoy(), metricas.LENGUAJE_PALABRAS, sum(palabras.values()))
    if formulas:
        metricas.contar(conn, fechas.hoy(), metricas.LENGUAJE_FORMULAS, len(formulas))


def registrar_seguro(conn, texto, fuente, unidad_nueva, sedes=(), hoy=None):
    """Lo que llaman los puntos de conteo: cuenta y registra SOLO con `politicas.LENGUAJE_ACTIVO`, y NUNCA rompe a quien lo llama (un aviso no se pierde por una estadística).
    Si falla, loguea la clase y el SQLSTATE por `errores.loguear`, jamás el mensaje. Devuelve True si registró."""
    if not politicas.LENGUAJE_ACTIVO:
        return False
    try:
        with conn.transaction():
            registrar(conn, semana(hoy or fechas.hoy()), fuente, contar(texto, sedes), unidad_nueva)
        return True
    except Exception as exc:
        errores.loguear(log, "lenguaje: no se pudo registrar el conteo (%s)", exc, fuente)
        return False

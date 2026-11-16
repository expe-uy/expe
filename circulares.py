"""La alerta de circulares nuevas de la Suprema Corte.

POR QUÉ. El calendario judicial se carga a mano y su límite conocido está
escrito: las inhabilidades **de una sede** no entran, y son
la mayoría. Nadie se entera de una circular
nueva salvo que la busque, y buscarla es lo que no pasa. Un pedido por semana
lo vuelve algo que llega solo.

Qué se lee, y qué no se imprime. La primera página del listado trae las veinte
más recientes, con su año, su número y su título. **Se imprimen solo los
títulos que coinciden con uno de los temas declarados acá abajo**, y del resto
va el número y nada más: los títulos nombran personas —ascensos, ceses,
designaciones— y esta es la lista de lo que PASA, nunca la de lo que se tapa.

Lo que no cubre, y va escrito porque se reporta cada vez:

- **No dice qué dice la circular.** Solo que existe y de qué tema parece ser,
  por su título. Leer la bajada o el PDF es trabajo de quien la abra.
- **No carga nada en el calendario.** Cargar un día inhábil sigue siendo a
  mano, con su circular como fuente.
- **Un tema escrito con otras palabras no se reconoce**, y entonces la
  circular cuenta como "de otro tema". Por eso el resumen dice también cuántas
  hubo en total: si el número total sube y el de temas nuestros es siempre
  cero, el patrón dejó de reconocer.
- **No mira las páginas siguientes.** Con tres circulares por semana, veinte
  alcanzan salvo que el chequeo no corra por más de un mes.
"""

import re

import politicas

URL = "https://www.poderjudicial.gub.uy/circulares"

# Los temas que nos tocan, declarados antes de leer: inhabilidades de sedes, ferias, horario,
# supresión de juzgados y creación.
TEMAS = {
    "inhabilidad": re.compile(r"inhábil|inhabil|inhabilidad", re.I),
    "feria": re.compile(r"\bferia\b", re.I),
    "horario": re.compile(r"\bhorario", re.I),
    "supresión": re.compile(r"supres|suprim", re.I),
    "creación": re.compile(r"\bcrea(ci[oó]n|ci[oó]n de|r)\b.{0,40}\b(juzgado|sede|turno)", re.I),
}

# "102/2026 - Título de la circular". El separador es un guion con espacios.
FILA = re.compile(r"\b(\d{2,3})/(\d{4})\s*-\s*(.+)")


def clave(numero, anio):
    """Un entero comparable, porque la numeración se reinicia cada año.

    Mil por año alcanza: el Poder Judicial publica unas pocas centenas por año.
    """
    return anio * 1000 + numero


def parsear(texto):
    """[(clave, número, año, título)] de lo que el listado muestra, sin filtrar.

    Se parsea el texto visible y no el HTML: lo que hace falta es el número y
    el título, los dos están en la misma línea, y un selector de Drupal
    envejece con el sitio.
    """
    vistas = {}
    for linea in texto.splitlines():
        m = FILA.search(linea.strip())
        if not m:
            continue
        numero, anio, titulo = int(m[1]), int(m[2]), m[3].strip()
        vistas.setdefault(clave(numero, anio), (clave(numero, anio), numero, anio, titulo))
    return sorted(vistas.values(), reverse=True)


def tema(titulo):
    """El tema declarado que reconoce el título, o None."""
    for nombre, patron in TEMAS.items():
        if patron.search(titulo):
            return nombre
    return None


def nuevas(texto, desde):
    """Lo que hay que reportar: (las nuestras, cuántas nuevas en total).

    `desde` es la clave de la última circular ya reportada. Con `desde` en
    cero —la primera corrida— **no se reporta ninguna como nueva**: sería
    volcar las veinte de la página como si acabaran de salir. Lo que devuelve es
    la marca para la próxima.
    """
    filas = [f for f in parsear(texto) if f[0] > desde]
    if not desde:
        return [], 0
    nuestras = [(c, n, a, t, tema(t)) for c, n, a, t in filas if tema(t)]
    return nuestras, len(filas)


def marca(texto, previa=0):
    """La clave más alta del listado, para guardar. Nunca baja."""
    filas = parsear(texto)
    return max([f[0] for f in filas] + [previa])


def toca_mirar(fecha):
    """Un día por semana, el que diga `politicas.DIA_CIRCULARES`.

    Va colgado del resumen diario y no de un timer propio: el resumen es el
    único canal de alertas que existe, y un timer más es una cosa
    más que puede morirse en silencio.
    """
    return fecha.weekday() == politicas.DIA_CIRCULARES


def leer(session, encabezados):
    """El listado, en un pedido. Devuelve el texto o None si no se pudo.

    NUNCA LANZA: esto cuelga del resumen, y el resumen tiene que salir todos
    los días aunque el Poder Judicial no conteste.
    """
    try:
        r = session.get(URL, headers=encabezados,
                        timeout=politicas.SEGUNDOS_ESPERA_CIRCULARES)
        return r.text if r.status_code == 200 else None
    except Exception:
        return None

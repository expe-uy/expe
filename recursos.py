"""
El directorio de asesoramiento jurídico gratuito, con su vigencia por bloque.

Para qué. El pie de cada aviso dice que la Defensoría Pública y los consultorios jurídicos atienden sin costo; esto es el
directorio que dice cuáles son y dónde quedan: las defensorías, los consultorios de Facultad y del CED, la UCU, el CLAEH y los servicios
estatales por materia.

Las personas que atienden cada oficina viven en un archivo aparte (`datos/defensorias-personas.json`), que se suma al directorio si
existe. Sin él, que es lo que pasa en un clon del repo público, cada oficina sale con su dirección y su teléfono y sin nombres. Son
funcionarios en ejercicio, publicados por la fuente oficial para ser contactados: el reparo es de vigencia y no de privacidad, y la
vigencia se resuelve con este módulo.

Dos fechas por recurso, y es el centro del módulo. `verificado_en` no es una
fecha sino dos, `contacto` y `personas`: **con una sola, o expira todo o no
expira nada**, y lo que el diseño pide es lo contrario. Los períodos son
distintos porque las cosas envejecen distinto (`politicas`).

Qué pasa al vencer, y es lo que distingue esto de ocultar el dato: **vence el
bloque, no el recurso.** Sin `personas` vigentes queda la oficina con su
dirección y su teléfono, que es lo estable; sin `contacto` vigente se cae la
dirección. Nunca la página entera, y nunca un nombre viejo servido como fresco.

`null` no es lo mismo que vencido, y se muestra. Un recurso que llega de una
extracción automática entra sin fecha nuestra —la fecha existe solo
cuando alguien nuestro comprobó— y ocultarlo dejaría el
directorio vacío el día que se publica. Se muestra con su fuente al lado, y el
resumen cuenta cuántos siguen así: si ese número no baja nunca, la
re-verificación no está corriendo (medir el efecto y no la actividad).

Una fecha que no se puede leer sí cuenta como vencida. `null` es un estado
válido y una fecha rota es un error, así que el lado seguro es no mostrar el
bloque. Son dos cosas distintas y por eso no comparten camino.

Es la misma familia que `calendario.py` y que el horario de los juzgados: un dato
cargado a mano lleva fecha de hasta cuándo alguien lo verificó, deja de mostrarse
al vencer, y el resumen avisa antes. Lo
que agrega este módulo es que **la unidad de vencimiento es más chica que el
registro**.

Por qué un JSON y no un módulo de python como el glosario o el diccionario de
movimientos: este archivo lo produce `scripts/extraer_defensorias.py` y se
refresca comparando contra la fuente. Un diff legible es el punto de la pieza, y
un dict de Python con comentarios no se compara.
"""

import json
import pathlib
from datetime import date, timedelta

import fechas
import politicas

ARCHIVO = pathlib.Path(__file__).resolve().parent / "datos" / "recursos_legales.json"
# Los nombres de los defensores viven aparte y NO se exportan al repo público: el directorio se publica sin ellos y la web
# de producción los sigue mostrando. Es `{id del recurso: [{"cargo", "nombre", "nota"}]}`. Sin el archivo (un clon público)
# la defensoría se muestra sin nombres, sin fallar.
ARCHIVO_PERSONAS = pathlib.Path(__file__).resolve().parent / "datos" / "defensorias-personas.json"

CONTACTO, PERSONAS = "contacto", "personas"
BLOQUES = (CONTACTO, PERSONAS)

# Cuánto vale cada bloque. Los números viven en `politicas` y acá solo se
# nombran: el que los cambia no tiene que buscar en dos lugares.
VIGENCIA = {CONTACTO: politicas.DIAS_VIGENCIA_CONTACTO_RECURSO,
            PERSONAS: politicas.DIAS_VIGENCIA_PERSONAS_RECURSO}

# Los campos que se caen con cada bloque. Declarados, no deducidos: un campo
# nuevo del directorio no se esconde solo, y al revés —un campo de contacto que
# no esté acá seguiría mostrándose vencido— así que el test los cruza contra el
# archivo publicado.
CAMPOS = {
    CONTACTO: ("direccion", "telefono", "correos", "horario", "agenda",
               "sedes", "sedes_montevideo", "acceso", "contacto",
               "direccion_nacional", "oficina"),
    PERSONAS: ("personas",),
}


def _personas(ruta):
    """`{id: [personas]}` del archivo aparte, o `{}` si no existe o no se puede leer: sin él se muestra la oficina sin nombres."""
    try:
        datos = json.loads(pathlib.Path(ruta).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def cargar(ruta=None, ruta_personas=None):
    """El directorio, o `None` si todavía no hay ninguno, con las personas del archivo aparte si existe.

    Devuelve `None` y no revienta: mientras el archivo no exista, lo que
    corresponde es no mostrar el directorio, igual que el calendario vencido. Un
    error acá tiraría la página del expediente, que no tiene nada que ver con
    esto. Las personas solo se suman a un recurso que no trae las suyas, y solo con la ruta por defecto o una pedida.
    """
    por_defecto = ruta is None
    ruta = pathlib.Path(ruta) if ruta else ARCHIVO
    if not ruta.exists():
        return None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    recursos = datos.get("recursos") if isinstance(datos, dict) else None
    if not isinstance(recursos, list):
        return recursos
    if ruta_personas is None and por_defecto:
        ruta_personas = ARCHIVO_PERSONAS
    nombres = _personas(ruta_personas) if ruta_personas is not None else {}
    for recurso in recursos:
        if isinstance(recurso, dict) and not recurso.get("personas") and nombres.get(recurso.get("id")):
            recurso["personas"] = nombres[recurso["id"]]
    return recursos


def _fecha(recurso, bloque):
    """La fecha de verificación de un bloque: `None` si nadie nuestro miró, y
    `date.min` si está escrita y no se puede leer.

    Tolera que `verificado_en` no sea un diccionario, y eso no es prolijidad
el directorio semilla lo trae como **una cadena** —la
    fecha en que se armó—, y un `.get(bloque)` sobre eso es `AttributeError`:
    `vigente` y `por_vencer` reventarían con el semilla tal cual, y
    `por_vencer` lo llama el resumen diario.

    El contrato de este módulo es el del calendario vencido —no mostrar, nunca
    reventar, porque un error acá tiraría la página del expediente— y `cargar`
    ya lo cumple devolviendo `None`. Esto lo cumple del otro lado: una forma que
    no entendemos es **como si nadie hubiera verificado**, que es el lado
    seguro, y no una fecha inventada.
    """
    por_bloque = recurso.get("verificado_en")
    if not isinstance(por_bloque, dict):
        return None
    crudo = por_bloque.get(bloque)
    if not crudo:
        return None
    try:
        return date.fromisoformat(crudo)
    except (TypeError, ValueError):
        return date.min


def vigente(recurso, bloque, hoy=None):
    """Si ese bloque del recurso se puede mostrar hoy. Sin fecha, se muestra."""
    fecha = _fecha(recurso, bloque)
    if fecha is None:
        return True
    return (hoy or fechas.hoy()) - fecha <= timedelta(days=VIGENCIA[bloque])


def _tiene(recurso, bloque):
    """Si el recurso tiene algo de ese bloque: un bloque vacío no vence."""
    return any(recurso.get(campo) for campo in CAMPOS[bloque])


def por_vencer(recursos, hoy=None):
    """(id, bloque, días que quedan) de lo que vence dentro del aviso o ya venció.

    Los días van negativos cuando ya venció, para que el resumen diga las dos
    cosas con una línea y se vea cuánto lleva así.
    """
    hoy = hoy or fechas.hoy()
    salida = []
    for recurso in recursos or ():
        for bloque in BLOQUES:
            if not _tiene(recurso, bloque):
                continue
            fecha = _fecha(recurso, bloque)
            if fecha is None:
                continue
            quedan = (fecha + timedelta(days=VIGENCIA[bloque]) - hoy).days
            if quedan <= politicas.DIAS_AVISO_VIGENCIA_RECURSO:
                salida.append((recurso.get("id", "?"), bloque, quedan))
    return sorted(salida, key=lambda x: x[2])


def sin_verificar(recursos):
    """Cuántos recursos no tienen ninguna fecha nuestra, por bloque.

    No es una alerta, es un número: un recurso sin verificar se muestra, y esto
    evita que el directorio entero quede así para siempre sin que nadie lo note.
    """
    return {bloque: sum(1 for r in (recursos or ())
                        if _tiene(r, bloque) and _fecha(r, bloque) is None)
            for bloque in BLOQUES}


def para_mostrar(recurso, hoy=None):
    """El recurso con los bloques vencidos afuera, o `None` si no queda nada.

    Si no queda ningún campo útil se devuelve `None`: un nombre de oficina solo,
    sin dirección ni teléfono ni personas, no le sirve a nadie y ocuparía lugar
    en la página como si fuera un recurso al que se puede ir.
    """
    afuera = [b for b in BLOQUES if _tiene(recurso, b) and not vigente(recurso, b, hoy)]
    if not afuera:
        return recurso
    visible = dict(recurso)
    for bloque in afuera:
        for campo in CAMPOS[bloque]:
            if campo != "oficina":  # El nombre queda: es lo que se nombra
                visible.pop(campo, None)
    if not any(visible.get(c) for b in BLOQUES for c in CAMPOS[b] if c != "oficina"):
        return None
    visible["bloques_vencidos"] = afuera
    return visible

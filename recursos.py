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
import re
from datetime import date, timedelta
from urllib.parse import urlsplit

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


# --- La página /ayuda-gratuita -------------------------------------------------------------------------------------------
#
# La página se arma desde este directorio con la fuente al lado de cada recurso, y como nadie nuestro verificó ninguno (`verificado_en` en null), no presenta ninguno como verificado:
# dice de dónde sale cada dato y cuándo lo copiamos. La vigencia por bloque de arriba (`para_mostrar`) se aplica antes que
# todo lo de acá.
#
# Qué campo va y con qué rótulo, en este orden. Lo que no está en esta lista ni en `CAMPOS_QUE_NO_VAN` no se muestra, y el
# test cruza las dos contra el archivo publicado: un campo nuevo del directorio pone el test en rojo en vez de quedar
# afuera sin que nadie lo decida (14.3, un índice incompleto no falla: omite).
CAMPOS_PAGINA = (
    ("servicio", "Qué hace"),
    ("cobertura", "Dónde atiende"),
    ("materias", "Temas"),
    ("excluye", "No atiende"),
    ("requisitos", "Requisitos"),
    ("direccion", "Dirección"),
    ("direccion_nacional", "Oficina central"),
    ("oficina", "Oficina"),
    ("horario", "Horario"),
    ("telefono", "Teléfono"),
    ("contacto", "Teléfono"),
    ("correos", "Correo"),
    ("acceso", "Cómo pedir hora"),
    ("agenda", "Cómo pedir hora"),
    ("como_ubicar", "Cómo encontrarlo"),
)
# Las sedes de un recurso, cada una con su nombre y sus datos.
CAMPOS_SEDE_NOMBRE = ("barrio", "municipio", "lugar", "tema", "nombre")
CAMPOS_SEDE = (
    ("direccion", "Dirección"),
    ("horario", "Horario"),
    ("telefono", "Teléfono"),
    ("contacto", "Contacto"),
    ("primera_vez", "La primera vez"),
    ("modalidad", "Cómo se atiende"),
    ("requisitos", "Requisitos"),
)
CAMPOS_CON_SEDES = ("sedes", "sedes_montevideo")
# Lo que está en el directorio y no va a la página, cada uno con su motivo.
CAMPOS_QUE_NO_VAN = {
    "id": "es nuestro, no de la persona",
    "nombre": "va como título del recurso",
    "tipo": "una categoría nuestra; el grupo de la página ya la dice",
    "fuente_url": "va aparte, como la fuente del recurso",
    "verificado_en": "nadie nuestro verificó ninguno: la página lo dice una vez, arriba",
    "personas": "los nombres de los funcionarios no hacen falta para ir a la oficina y son lo que primero envejece",
    "nota": "son notas de quien armó el directorio («el agente debe confirmar…»), no para la persona",
    "periodo": "es el semestre de un servicio, y el único que hay ya terminó",
    "estudios_fundadores": "de la fundación, que no atiende al público",
    "enfoque": "de la fundación, que no atiende al público",
    "como_llegan_los_casos": "de la fundación, que no atiende al público",
}
CAMPOS_SEDE_QUE_NO_VAN = {
    "fuente": "va con las fuentes del recurso",
    "fechas_2026": "fechas de un semestre que ya terminó",
}
# Recursos enteros que no van, con su motivo. Mandar a alguien a una puerta que no lo va a atender es peor que no
# nombrarla (el comentario de `textos.PIE_PAGINA`).
RECURSOS_QUE_NO_VAN = {
    "fundacion-pro-bono-uy": "no atiende al público directamente; su propia ficha dice que se llega por una ONG",
    "ucu-clinica-juridica": "atendía hasta el 3 de noviembre de 2026 y el directorio no dice cuándo vuelve",
}
# Un dato de un recurso que no va, con su motivo.
DATOS_QUE_NO_VAN = {
    ("fder-udelar-consultorio-central", "agenda"):
        "la dirección de la agenda no parece real",
    ("defensoria-de-oficio-de-maldonado-maldonado", "direccion"):
        "dice «Defensor Público de la Cap. RESERVADO», que no es una dirección",
}
# Los grupos de la página, en orden, por el comienzo del id. El último no tiene comienzo: junta el resto, así que ningún
# recurso queda afuera por no tener grupo.
GRUPOS = (
    ("defensoria", ("defensoria-publica", "defensoria-de-", "dinadef")),
    ("consultorios", ("fder-", "ced-", "ucu-", "claeh-")),
    ("mediacion", ("pj-centros-mediacion", "centro-de-mediacion-")),
    ("otros", ()),
)


def _grupo(recurso):
    ident = str(recurso.get("id") or "")
    for clave, comienzos in GRUPOS:
        if not comienzos or ident.startswith(comienzos):
            return clave


def _texto(valor):
    """Un valor del directorio como texto de una línea: las listas, separadas por coma. Vacío si no hay nada."""
    if isinstance(valor, (list, tuple)):
        return ", ".join(str(v).strip() for v in valor if str(v).strip())
    return str(valor).strip() if valor else ""


def _fuentes(recurso):
    """`(sitio, dirección)` de cada página https de donde sale el recurso, sin repetir: las suyas y las de sus sedes."""
    crudo = recurso.get("fuente_url")
    urls = list(crudo) if isinstance(crudo, list) else [crudo]
    for campo in CAMPOS_CON_SEDES:
        for sede in recurso.get(campo) or ():
            if isinstance(sede, dict):
                urls.append(sede.get("fuente"))
    vistos, salida = set(), []
    for url in urls:
        if isinstance(url, str) and url.startswith("https://") and url not in vistos:
            vistos.add(url)
            sitio = (urlsplit(url).hostname or "").removeprefix("www.")
            if sitio:
                salida.append((sitio, url))
    return salida


def _sedes(recurso):
    salida = []
    for campo in CAMPOS_CON_SEDES:
        for sede in recurso.get(campo) or ():
            if not isinstance(sede, dict):
                continue
            nombre = next((_texto(sede.get(c)) for c in CAMPOS_SEDE_NOMBRE if _texto(sede.get(c))), "")
            datos = [(rotulo, _texto(sede.get(c))) for c, rotulo in CAMPOS_SEDE if _texto(sede.get(c))]
            if datos:
                salida.append({"nombre": nombre, "datos": datos})
    return salida


def para_la_pagina(recursos, hoy=None):
    """Los recursos de /ayuda-gratuita por grupo: `[(grupo, [recurso de la página])]`, sin grupos vacíos.

    Cada recurso de la página es `{"id", "nombre", "datos": [(rótulo, texto)], "sedes", "fuentes"}`. Primero la vigencia
    (`para_mostrar`), después lo que no va. Un recurso sin ninguna forma de llegar (ni dirección, ni teléfono, ni correo,
    ni sede) no entra: un nombre solo no le sirve a nadie y ocuparía lugar como si fuera una puerta.
    """
    por_grupo = {clave: [] for clave, _ in GRUPOS}
    for crudo in recursos or ():
        if not isinstance(crudo, dict) or crudo.get("id") in RECURSOS_QUE_NO_VAN:
            continue
        recurso = para_mostrar(crudo, hoy)
        if recurso is None:
            continue
        recurso = {k: v for k, v in recurso.items() if (recurso.get("id"), k) not in DATOS_QUE_NO_VAN}
        sedes = _sedes(recurso)
        if not sedes and not any(_texto(recurso.get(c)) for c in CAMPOS[CONTACTO] if c not in CAMPOS_CON_SEDES):
            continue
        datos = [(rotulo, _texto(recurso.get(c))) for c, rotulo in CAMPOS_PAGINA if _texto(recurso.get(c))]
        por_grupo[_grupo(recurso)].append({
            "id": recurso.get("id"), "nombre": _texto(recurso.get("nombre")),
            "datos": datos, "sedes": sedes, "fuentes": _fuentes(recurso)})
    return [(clave, por_grupo[clave]) for clave, _ in GRUPOS if por_grupo[clave]]


DEPARTAMENTOS = ("Montevideo", "Artigas", "Canelones", "Cerro Largo", "Colonia", "Durazno", "Flores", "Florida", "Lavalleja",
                 "Maldonado", "Paysandú", "Río Negro", "Rivera", "Rocha", "Salto", "San José", "Soriano", "Tacuarembó", "Treinta y Tres")
_EN_OTRO_DEPARTAMENTO = {"Las Piedras": "Canelones"}


def departamentos_de(donde):
    """Los departamentos donde atiende un recurso según su «Dónde atiende». Sin ninguno reconocible (o «todo el país»), sale en todos."""
    if not donde or "todo el país" in donde:
        return DEPARTAMENTOS
    antes = donde.split("(")[0]
    hallados = [d for d in DEPARTAMENTOS if d in antes]
    hallados += [d for lugar, d in _EN_OTRO_DEPARTAMENTO.items() if lugar in antes and d not in hallados]
    return tuple(hallados) or DEPARTAMENTOS


def del_departamento(grupos, departamento):
    """Lo de `para_la_pagina` que atiende en `departamento`, con «Qué hace» una sola vez por grupo cuando es el mismo en todos.
    Devuelve `([(clave, que_hace, recursos)], fuentes)`; las fuentes van juntas y sin repetir."""
    rotulo_donde, rotulo_que = dict(CAMPOS_PAGINA)["cobertura"], dict(CAMPOS_PAGINA)["servicio"]
    salida, fuentes = [], {}
    for clave, recursos in grupos:
        propios = [r for r in recursos if departamento in departamentos_de(dict(r["datos"]).get(rotulo_donde, ""))]
        if not propios:
            continue
        que = {dict(r["datos"]).get(rotulo_que) for r in propios}
        comun = que.pop() if len(que) == 1 else None
        filas = []
        for r in propios:
            datos = [(k, v) for k, v in r["datos"]
                     if not (k == rotulo_que and comun)
                     # El departamento ya se eligió: «Canelones (Pando)» no suma nada. Lo que dice algo más, queda.
                     and not (k == rotulo_donde and (v == "todo el país" or re.fullmatch(r"(%s)( \([^;,@]*\))?" % "|".join(DEPARTAMENTOS), v)))]
            filas.append(dict(r, datos=datos))
            for sitio, url in r["fuentes"]:
                fuentes.setdefault(sitio, url)   # un enlace por sitio: «gub.uy» ocho veces no dice nada
        salida.append((clave, comun, filas))
    return salida, list(fuentes.items())


def copiado_el(ruta=None):
    """El día en que se copió el directorio de sus fuentes (`_meta.copiado_el`), o `None` si no está o no se lee.

    Es la fecha que la página da como la de la fuente: no es una verificación nuestra (esa va por bloque, arriba), es el
    día en que `scripts/publicar_recursos.py` armó el archivo con lo que publicaban las fuentes.
    """
    ruta = pathlib.Path(ruta) if ruta else ARCHIVO
    try:
        meta = json.loads(ruta.read_text(encoding="utf-8")).get("_meta") or {}
        return date.fromisoformat(meta["copiado_el"])
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, AttributeError, KeyError, TypeError, ValueError):
        return None

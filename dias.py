"""Agrupa movimientos por día. El `tipo` del PJ dice por dónde pasó el expediente, no qué pasó (ver `scripts/movimientos.py`): va
una línea por día y el recorrido plegado. La comparten el correo, la página y Telegram.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

import fechas
import marcado
import textos
import scripts.movimientos as movimientos_mod
from scripts.movimientos import ALTA, clasificar
from worker import reglas

DECRETO = "decreto"


@dataclass(frozen=True)
class Linea:
    titulo: str
    detalle: str
    # ALTA que no es decreto: audiencia, archivo, cambio de juzgado. Va con su
    # detalle TAMBIÉN al mail. La regla no es "el mail no explica nunca", es
    # "el mail explica lo que no puede esperar a que la persona entre", y una
    # audiencia no puede esperar.
    urgente: bool = False
    # El detalle es la explicación de qué es esa oficina, sacada del
    # diccionario, y no algo propio del día ("de 5 movimientos ese día"). La
    # página la muestra UNA vez por tipo aunque el tipo aparezca en muchos
    # días; el contexto del día se muestra en cada día.
    explica: bool = False
    # La clave del diccionario, para explicar cada oficina UNA vez aunque su
    # título cambie de tiempo verbal entre un día y otro.
    clave: str = ""


@dataclass
class Dia:  # Mutable: la vista le cuelga las resoluciones

    fecha: date
    lineas: list  # La principal primero
    decretos: list  # Números, para traer el texto en vivo
    recorrido: list = field(default_factory=list)  # Tipos, para el pliegue
    # Hasta qué día cubre, cuando varios quietos se juntaron.
    # `None` es un día solo, que es el caso normal.
    hasta: date = None
    # El título propio, para un día que no sale de los movimientos.
    # El título de un día de movimientos se DERIVA de su recorrido y de si tuvo
    # decreto; un edicto no tiene ni oficinas ni decreto, así que sin esto
    # `_renglones_aviso` lo dejaría sin título y el día saldría vacío. Con título
    # propio, sus líneas son todas contenido y ninguna se consume como encabezado.
    titulo: str = ""
    # Y de qué edicto es, cuando lo es: solo el token vigente, para el enlace.
    # Ni la IUE, ni el número de edicto, ni el nombre (R1): lo que identifica
    # vive detrás del token.
    edicto: dict = None
    # El orden dentro del día es dato: el
    # recorrido va del primero al último, y el día sabe si TERMINÓ en una
    # oficina. Si el último movimiento del día es una resolución, ninguna
    # oficina es «donde quedó».
    termina_en_oficina: bool = False


def _es_decreto(mov):
    return reglas.tiene_texto_detras(mov)


def agrupar(movimientos, nivel, actual=None):
    """Los días que superan el nivel, del más nuevo al más viejo. El día de `actual` (lo que devuelve `donde_esta`) va en presente
    y los demás en pasado. El nivel decide qué días se muestran, no qué se ve dentro de un día.
    """
    clave_hoy = clasificar(actual[0])["clave"] if actual else None
    por_fecha = {}
    for mov in movimientos:
        por_fecha.setdefault(mov["fecha"], []).append(mov)

    dias = []
    for fecha in sorted(por_fecha, reverse=True):
        movs = por_fecha[fecha]
        if not any(reglas.avisa(m["tipo"], nivel) for m in movs):
            continue
        dias.append(_armar_dia(fecha, movs,
                               clave_hoy if actual and fecha == actual[1] else None))
    return _juntar_quietos(dias, actual)


def _quieto(dia):
    """Un día del que no hay nada que contar: una sola oficina, sin resolución.

    No es «sin importancia»: es que su contenido entero es dónde estuvo, y eso
    se dice igual (mejor) en una línea con el rango. Un día con dos oficinas SÍ
    tiene algo que contar, que es el recorrido.
    """
    return (len(dia.recorrido) == 1 and not dia.decretos
            and dia.edicto is None and not dia.titulo)


def _juntar_quietos(dias, actual=None):
    """Días seguidos en la misma oficina, en una sola línea con su rango. El día actual no se junta, porque va en presente. Está
    acá para que llegue igual a la página, el bot y el correo.
    """
    fecha_actual = actual[1] if actual else None
    salida = []
    for dia in dias:
        previo = salida[-1] if salida else None
        if (previo is not None and _quieto(previo) and _quieto(dia)
                and previo.recorrido == dia.recorrido
                and previo.fecha != fecha_actual and dia.fecha != fecha_actual):
            # Los días vienen del más nuevo al más viejo, así que el que entra
            # es el COMIENZO del rango y el que estaba es su final.
            previo.hasta = previo.hasta or previo.fecha
            previo.fecha = dia.fecha
            continue
        salida.append(dia)
    return salida


def dia_de_edicto(edicto):
    """Un edicto como un día más, fechado el primer día: se publica diez días hábiles (art. 89), así que el texto dice cuántas
    publicaciones y hasta cuándo. Sin IUE ni nombres (R1).
    """
    # Con una sola publicación, otro texto: el de varias dice «en 1
    # publicaciones, del 07/10 al 07/10», que es el plural con uno y un rango
    # contra sí mismo. Y es el caso del PRIMER DÍA de todo edicto, así que lo
    # ve cualquiera que abra la página el día que le salió.
    if edicto["publicaciones"] == 1:
        detalle = textos.DIA_EDICTO_DETALLE_UNA.format(
            desde=fechas.dia_y_mes(edicto["fecha"]))
    else:
        detalle = textos.DIA_EDICTO_DETALLE.format(
            publicaciones=edicto["publicaciones"],
            desde=fechas.dia_y_mes(edicto["fecha"]),
            hasta=fechas.dia_y_mes(edicto["hasta"]))
    # El detalle es el texto de la línea y no la explicación de una oficina: el
    # bot señala y la página explica (`render_bot` omite los detalles
    # propósito), y acá lo que dice en cuántas publicaciones salió es el
    # contenido del día. Por eso va como título de su línea.
    return Dia(fecha=edicto["fecha"], titulo=textos.DIA_EDICTO_TITULO,
               lineas=[Linea(titulo=detalle, detalle="", urgente=True,
                             clave="edicto")],
               decretos=[], recorrido=[], termina_en_oficina=False,
               edicto={"token": edicto.get("token"),
                       # El ancla del bloque: un aviso puede traer VARIOS
                       # edictos y todos comparten su token, así que sin esto
                       # dos líneas con «ver» llevan al mismo lugar. No es un
                       # token nuevo: son dos destinos adentro de la misma
                       # página. La huella es un hash (R8), así que el fragmento
                       # no dice nada que la página no muestre ya.
                       "ancla": edicto.get("huella"),
                       # El aviso, para pedir un enlace nuevo cuando el token
                       # venció. Va siempre y no solo sin token: lo que
                       # decide cuál de los dos mostrar es la plantilla.
                       "aviso": edicto.get("aviso")})


def con_edictos(dias, edictos):
    """Mezcla los días del expediente con sus edictos, por fecha. El nivel no los filtra: un edicto puede valer como notificación
    (art. 89 del CGP).
    """
    if not edictos:
        return dias
    return sorted(list(dias) + [dia_de_edicto(e) for e in edictos],
                  key=lambda d: d.fecha, reverse=True)


def _titulo(ficha, clave_actual):
    """En presente solo la oficina donde el expediente está AHORA.

    Las demás oficinas del mismo día quedan en pasado: el expediente pasó por
    ellas antes de llegar a donde está.
    """
    if clave_actual and ficha.get("clave") == clave_actual:
        # Derivado y no escrito. Si el título no entra en la regla
        # devuelve None y queda el pasado, que es cierto siempre.
        return movimientos_mod.titulo_ahora(ficha) or ficha["titulo"]
    return ficha["titulo"]


# Sin énfasis, aunque sean de nivel alta. Notificaciones y el casillero de cedulones insinúan que hay algo
# dirigido a la persona, y no sabemos a quién se notifica ni para quién es el
# cedulón. Se muestran como cualquier otra oficina: sin título del día, sin línea
# propia en el correo ni en Telegram, sin marca en el recorrido y, en /ultimos,
# con los días de trámite. El nivel no cambia: siguen avisando en /menos
# (`reglas.avisa`), que es otra decisión y no esta.
SIN_ENFASIS = frozenset({"notificaciones", "casillero cedulon para retirar"})

# Su explicación va en el aviso aunque no sea de señal alta. `Archivo` es el único
# nombre del Poder Judicial que se lee como el estado de la causa: «pasó de
# Oficios a Archivo» hace creer que el juicio terminó, la confusión más grave del
# diccionario, y su detalle existe para negar esa lectura. Es una lista escrita a
# mano: lo que la justifica es qué pasa si la persona lee mal, y eso es criterio.
ACLARA_EN_EL_AVISO = frozenset({"archivo"})


def _destacada(ficha):
    # «Destacar» es la línea propia en el aviso y la página; el nivel decide solo quién recibe el aviso.
    return (ficha["nivel"] == ALTA or ficha.get("destacar")) and ficha["clave"] not in SIN_ENFASIS


def numero_para_leer(numero):
    """El número de una resolución como se escribe en pantalla: sin el punto final que a veces trae el dato del Poder
    Judicial, que se leía «Resolución: 59/2026.» antes de la fecha. Para mostrar; el que se pide al Poder Judicial no se toca."""
    return (numero or "").strip().rstrip(". ")


def _armar_dia(fecha, movs, clave_actual=None):
    decretos = [m["decreto"].strip() for m in movs if _es_decreto(m)]
    fichas = [(m, clasificar(m["tipo"])) for m in movs]

    # ALTA que no son decreto: cada uno se gana su línea propia, con detalle,
    # en el mail y en la página. Es el peor caso del sistema: un día con
    # decreto y audiencia donde la audiencia queda tapada por la resolución.
    altos = [f for m, f in fichas if _destacada(f) and not _es_decreto(m)]

    # Dos títulos posibles. El día con decreto conserva el suyo, porque el decreto es el acto y no una
    # ubicación; todos los demás dicen lo mismo, sin nombrar una oficina ni contar oficinas o decretos,
    # porque el recorrido y los textos van justo abajo. En el aviso sí se cuenta (`_titulo_aviso`).
    lineas = [Linea(textos.DIA_RESOLVIO if decretos else textos.DIA_TRAMITE, "")]

    # TODOS los altos conservan su línea, incluido el primero: el título es genérico, y el correo y el
    # bot no tienen recorrido donde marcarlo.
    lineas += [Linea(_titulo(f, clave_actual), f["detalle"], urgente=True,
                     explica=True, clave=f["clave"])
               for f in altos]
    # Las de señal media también: el título genérico vale porque la lista de abajo nombra la oficina, y en el correo no hay
    # lista. Van sin urgencia ni detalle.
    lineas += [Linea(_titulo(f, clave_actual), f["detalle"], explica=True,
                     clave=f["clave"],
                     # `urgente` acá es «lleva su detalle en el aviso», no «es
                     # ALTA»: es lo que hace salir la aclaración de Archivo.
                     urgente=f["clave"] in ACLARA_EN_EL_AVISO)
               for _, f in fichas
               if f["nivel"] != "NULA" and f["clave"] not in SIN_ENFASIS
               and not _destacada(f)]

    # Una oficina por la que pasó dos veces el mismo día se nombra una sola.
    lineas = list({(l.titulo, l.detalle): l for l in lineas}.values())

    # El título de la página lo arma `titulo_pagina`, según lo que tuvo el día
    # (el edicto, la resolución, el rango en la misma oficina, el recorrido o,
    # sin nada de eso, el título de la primera línea):
    # los movimientos llegan del primero al último del día.
    return Dia(fecha=fecha, lineas=lineas, decretos=decretos,
               termina_en_oficina=bool(movs) and not _es_decreto(movs[-1]),
               # Las oficinas del día, sin el decreto ni los tipos en blanco: `recorrido` en `['']` se leería como que hay
               # recorrido y `frase_paso([])` fallaría.
               recorrido=[m["tipo"] for m in movs
                          if not _es_decreto(m) and oficinas_de([m["tipo"]])])


def explicacion_oficina(tipo):
    """Qué es esa oficina, para mostrarlo al tocarla en la página, o None si
    no tenemos ni lectura tentativa.

    Un tipo sin clasificar puede tener explicación sin tener nivel: está en
    la misma tabla con `nivel` en `movimientos.SIN_NIVEL`.

    Es el detalle del diccionario tal cual: en la página cada oficina del
    recorrido se toca y muestra esto.
    """
    return clasificar(tipo)["explicacion"]


def en_minuscula(explicacion):
    """Después de los dos puntos va minúscula, salvo una sigla («ETEC es…»). La usan el aviso y la ficha del bot."""
    if len(explicacion) > 1 and explicacion[1].islower():
        return explicacion[0].lower() + explicacion[1:]
    return explicacion


def oficina_alta(tipo):
    """True si la oficina es de señal alta. La página la marca en el
    recorrido, para que el decreto del día no la tape."""
    return _destacada(clasificar(tipo))


def _titulo_aviso(dia):
    """El título del día en el aviso; con más de un decreto, cuántos. Sin decreto no va el título genérico (se escribe el
    recorrido), y sin decreto ni oficinas devuelve vacío y el día no se muestra.
    """
    # Días seguidos en la misma oficina: el rango en vez de una línea por
    # día. La misma constante para los tres canales.
    if dia.hasta:
        return textos.DIA_ESTUVO_EN.format(
            desde=fechas.corta(dia.fecha), hasta=fechas.corta(dia.hasta),
            oficina=frase_paso(oficinas_de(dia.recorrido)).removeprefix("por "))
    if len(dia.decretos) > 1:
        return textos.dia_resolvio(len(dia.decretos))
    if dia.decretos:
        return dia.lineas[0].titulo
    if dia.recorrido:
        return textos.DIA_PASO_POR.format(
            recorrido=frase_paso(oficinas_de(dia.recorrido)))
    return ""


def titulo_pagina(dia):
    """El título del día en la PÁGINA, que es el único lugar donde abajo va el
    texto de la resolución: ahí los dos puntos abren lo que sigue.

    Sin punto final: en la página son títulos y no oraciones, y abajo va lo que el
    título abre. En el correo y en el bot los mismos textos van con su punto,
    porque ahí la oración termina, así que lo que se
    saca es el punto acá y no el de la constante.
    """
    return _sin_punto_final(_titulo_pagina(dia))


def _sin_punto_final(titulo):
    return titulo[:-1] if titulo.endswith(".") else titulo


def _titulo_pagina(dia):
    # El día de un edicto lleva su fecha en el título: en la página
    # la fecha no se imprime aparte, y este día no tiene recorrido,
    # así que la frase que la trae no existe.
    if dia.edicto is not None:
        return textos.DIA_EDICTO_PAGINA.format(fecha=fechas.corta(dia.fecha))
    if dia.decretos:
        # Por fecha y después el número: la historia se ordena por fecha, y
        # una tarjeta que encabezara con otra cosa obligaría a leer el cuerpo
        # para ubicarla en el tiempo.
        numeros = [numero_para_leer(n) for n in dia.decretos if n]
        fecha = fechas.corta(dia.fecha)
        if not numeros:
            return textos.DIA_RESOLVIO_PAGINA_FECHA_SIN_NUMERO.format(fecha=fecha)
        plantilla = (textos.DIA_RESOLVIO_PAGINA_FECHA_VARIOS if len(numeros) > 1
                     else textos.DIA_RESOLVIO_PAGINA_FECHA)
        return plantilla.format(fecha=fecha, numeros=enumerar(numeros))
    # La frase decidida, la misma que el aviso y el bot.
    # Días seguidos en la misma oficina: el rango en vez de una línea por
    # día. La misma constante para los tres canales.
    if dia.hasta:
        return textos.DIA_ESTUVO_EN.format(
            desde=fechas.corta(dia.fecha), hasta=fechas.corta(dia.hasta),
            oficina=frase_paso(oficinas_de(dia.recorrido)).removeprefix("por "))
    oficinas = oficinas_de(dia.recorrido)
    if len(oficinas) == 1:
        # Una sola: la fecha y el nombre. «pasó por Escrito» hace leer
        # un lugar donde no lo hay; el bot y el correo siguen con su frase.
        return textos.DIA_PAGINA_UNA_OFICINA.format(
            fecha=fechas.corta(dia.fecha), oficina=oficinas[0])
    if dia.recorrido:
        # La misma constante que el bot, sin los días hábiles: dos constantes
        # para la misma oración serían dos oraciones. El punto se saca
        # acá, como con los demás títulos de la página, porque en el bot y en
        # el correo la oración termina.
        return textos.BOT_PASO_POR.format(
            fecha=fechas.corta(dia.fecha), habiles="",
            recorrido=frase_paso(oficinas_de(dia.recorrido)))
    return dia.lineas[0].titulo


def dias_despues(movimientos, fecha):
    """Las fechas con movimiento posteriores a `fecha`, de la más vieja a la más nueva, para «Qué pasó después» en la página del
    aviso. La ubicación la siguen dando `donde_esta` y `paso_por`.
    """
    return sorted({m["fecha"] for m in movimientos if m["fecha"] > fecha})


def frase_despues(movimientos, fecha_aviso, edictos=(), visto="",
                  mostrados=()):
    """«Desde este aviso»: (principal, hechos). Cada hecho posterior va en su renglón con su enlace. La principal nombra la oficina
    y cuándo se consultó.
    """
    posteriores = dias_despues(movimientos, fecha_aviso)
    ubicacion = donde_esta(movimientos)
    paso = paso_por(movimientos)
    if not posteriores:
        principal = (textos.MOV_DESPUES_SIGUE.format(
            oficina=ubicacion[0], visto=visto) if ubicacion
            else textos.MOV_DESPUES_VARIAS_OFICINAS.format(
                fecha=fechas.corta(paso[1]), visto=visto,
                recorrido=frase_paso(oficinas_de(paso[0]))) if paso else visto.lstrip(" —").capitalize())
    else:
        cuando = fechas.corta(posteriores[-1])
        if ubicacion is None and paso:
            principal = textos.MOV_DESPUES_VARIAS_OFICINAS.format(
                fecha=cuando, visto=visto,
                recorrido=frase_paso(oficinas_de(paso[0])))
        elif ubicacion is None:
            # El último día terminó en un decreto: no hay oficina que nombrar, y
            # la resolución ya sale como un hecho abajo. Queda la marca sola,
            # porque **la página dice cuándo consultamos aunque no haya oficina**
            # y sin eso el bloque entero desaparecería.
            principal = visto.lstrip(" —").capitalize()
        elif len(posteriores) > 1:
            principal = textos.MOV_DESPUES_VARIOS_DIAS.format(
                n=len(posteriores), fecha=cuando, oficina=ubicacion[0], visto=visto)
        else:
            principal = textos.MOV_DESPUES_UNA.format(
                fecha=cuando, oficina=ubicacion[0], visto=visto)

    # Un renglón por hecho, del más nuevo al más viejo, con su enlace. Un edicto que ya está visible arriba (`mostrados`) no se
    # repite; el decreto sí, porque su enlace lleva a otro lado.
    hechos = []
    mostrados = set(mostrados or ())
    for e in sorted((e for e in (edictos or []) if e["fecha"] > fecha_aviso
                     and e["fecha"] not in mostrados),
                    key=lambda e: e["fecha"], reverse=True):
        hechos.append({"texto": textos.MOV_DESPUES_EDICTO.format(
            fecha=fechas.corta(e["fecha"])),
            "etiqueta": textos.DIA_EDICTO_VER,
            "token": e.get("token"), "ancla": e.get("huella")})
    # Los decretos salen de los movimientos que ya tenemos, no de otra consulta:
    # un día con decreto se reconoce por su campo, y pedirlo aparte sería
    # una segunda idea de qué es una resolución.
    posteriores_con_decreto = {m["fecha"] for m in movimientos
                               if m["fecha"] > fecha_aviso and _es_decreto(m)}
    for f in sorted(posteriores_con_decreto, reverse=True):
        hechos.append({"texto": textos.MOV_DESPUES_DECRETO.format(
            fecha=fechas.corta(f)), "etiqueta": textos.VER_DECRETO_CORTO,
            "token": None, "ancla": None})
    return principal, hechos


def _renglones_aviso(dia, sin_titulo=False):
    """(título, líneas) del día en el aviso, igual para los dos canales. Con una sola oficina, el nombre y su explicación van
    juntos; con dos o más, el título es el recorrido y las explicaciones van abajo.
    """
    # Un día con título propio no deriva ninguno y no se come su primera línea:
    # sus líneas son todas contenido. Un día de movimientos usa la
    # primera como encabezado, porque ahí el título ES la oficina.
    if dia.titulo:
        return ("" if sin_titulo else dia.titulo), list(dia.lineas)
    lineas = dia.lineas[1:]
    if sin_titulo:
        return "", lineas
    if not dia.decretos and len(oficinas_de(dia.recorrido)) == 1 and lineas:
        # Con su punto: en el aviso el título es una oración y las líneas de
        # abajo son rótulos.
        titulo = lineas[0].titulo
        return (titulo if titulo.endswith(".") else titulo + "."), lineas[1:]
    return _titulo_aviso(dia), lineas


def render_mail(dia, sin_titulo=False):
    """El día tal como va al mail: solo los títulos. El aviso señala y la página explica: qué es cada oficina se lee
    al entrar al expediente.
    """
    # `sin_titulo`: lo que la línea de ubicación ya dijo no se repite («repite la fecha»). Se omite el TÍTULO y no el día: el título
    # de un día sin decreto es su recorrido, que es lo mismo que dice la
    # ubicación, y las líneas de abajo son otra cosa (el título del diccionario
    # de cada oficina, «Está en el casillero de término»), que la ubicación no
    # dice porque cita el nombre crudo del Poder Judicial. Omitir el día entero
    # las borraría.
    titulo, lineas = _renglones_aviso(dia, sin_titulo)
    partes = ([textos.LINEA_DIA.format(fecha=fechas.corta(dia.fecha),
                                       titulo=titulo)] if titulo else [])
    partes += [textos.SANGRIA_DIA + linea.titulo for linea in lineas]
    return "\n".join(partes)


def donde_esta(movimientos):
    """Dónde está el expediente según el último movimiento. El WS no da hora y lista lo más nuevo primero, así que el id más bajo
    es el más nuevo y los días se ordenan `id desc` (hay test). Si el día termina en un decreto devuelve None y la línea la arma
    `paso_por`. El nombre de la oficina va como lo escribe el PJ.
    """
    del_dia = _ultimo_dia(movimientos)
    if not del_dia or _es_decreto(del_dia[-1]):
        return None
    nombres = secuencia(del_dia)
    if not nombres:
        return None
    return (nombres[-1], del_dia[0]["fecha"])


def paso_por(movimientos):
    """(oficinas del último día en orden, fecha) si tuvo dos o más o terminó en un decreto; si no, None. Se juntan solo las pasadas
    seguidas por la misma oficina: sacar otras repetidas falsearía el orden.
    """
    del_dia = _ultimo_dia(movimientos)
    nombres = secuencia(del_dia)
    if not nombres:
        return None
    # Una sola oficina y sin decreto al final: no hay recorrido que contar, y
    # la línea es la de `donde_esta`. Las dos funciones no
    # se excluyen: la página y /ultimos dicen dónde está, y el aviso cuenta el
    # recorrido. Cada canal elige, y lo dice donde elige.
    if len(nombres) == 1 and not _es_decreto(del_dia[-1]):
        return None
    return (nombres, del_dia[0]["fecha"])


def secuencia(movs):
    """Las oficinas de un día, en orden, sin decretos ni repetidas seguidas. Van tal como las escribe el Poder Judicial, sin
    artículo, para que coincidan con lo que se ve en su web.
    """
    return oficinas_de([m["tipo"] for m in movs if not _es_decreto(m)])


# Las siglas que quedan en mayúsculas aunque el resto del nombre vaya en minúscula.
# Las del diccionario (`scripts/movimientos.py`) y las del glosario.
SIGLAS_DE_OFICINA = frozenset({"ALDE", "BADE", "CEPA", "DPS", "ETEC", "ITF", "NOTI", "OFAC", "PRES", "REMI", "TIMP"})


def nombre_de_oficina(tipo):
    """El nombre de una oficina como se muestra: mayúscula solo en la primera palabra, salvo las siglas.
    «Mesa De Prueba» sale «Mesa de prueba». Cambia lo que se ve; el `tipo` guardado queda como lo escribe el Poder
    Judicial."""
    crudas = (tipo or "").split()
    # Una sigla que no tenemos, sola y escrita entera en mayúscula, queda como está.
    if len(crudas) == 1 and len(crudas[0]) <= 4 and crudas[0].isupper():
        return crudas[0]
    palabras = [p.upper() if p.upper() in SIGLAS_DE_OFICINA else p.lower() for p in crudas]
    if palabras and palabras[0] not in SIGLAS_DE_OFICINA:
        palabras[0] = palabras[0][:1].upper() + palabras[0][1:]
    return " ".join(palabras)


def oficinas_de(tipos):
    """Los nombres, sin repetir dos seguidos, escritos para una frase.

    Está aparte de `secuencia` porque el aviso la necesita desde
    `dia.recorrido`, que son los tipos crudos: con dos definiciones, una de las
    dos deduplicaría distinto.
    """
    salida = []
    for tipo in tipos:
        nombre = nombre_de_oficina(tipo)
        if nombre and (not salida or reglas.normalizar(salida[-1]) != reglas.normalizar(nombre)):
            salida.append(nombre)
    return salida


def frase_paso(nombres, envolver=None):
    """Cómo pasó, con palabras y sin flechas: «por A» con una, «de A a B» con
    dos, «de A a B y por último a C» con tres, y «de A a B, a C y por último a D»
    con cuatro o más. Con `envolver`, cada nombre marcado.

    Una sola redacción para el aviso, el correo, la página, la ficha y
    `/ultimos` (`hecho_de`). Es una regla y no una lista de frases: «de {primera}
    a {segunda}», cada una del medio con «, a {x}» y la última con « y por último
    a {z}», así que con cinco oficinas sale bien sin agregar un caso.
    """
    marca = (lambda n: n) if envolver is None else envolver
    ns = [marca(n) for n in nombres]
    # Sin nombres no hay frase, y no lanza: `ns[0]` revienta con una
    # lista vacía, y quien llama la arma dentro de un aviso. Una función que
    # arma texto para un canal no puede ser la que lo deje sin salir.
    if not ns:
        return ""
    if len(ns) == 1:
        return marcado.unir("", ["por ", ns[0]]) if envolver else f"por {ns[0]}"
    partes = ["de ", ns[0], " a ", ns[1]]
    for medio in ns[2:-1]:
        partes += [", a ", medio]
    if len(ns) >= 3:
        partes += [" y por último a ", ns[-1]]
    return marcado.unir("", partes) if envolver else "".join(partes)


def ancla_oficina(tipo):
    """El `id` de la explicación de una oficina en el glosario de la página: el recorrido del día enlaza ahí.
    Sin tildes y en minúsculas, así que «Despacho» y «DESPACHO» van al mismo lugar, y con su prefijo propio, que no
    choca con el `def-` de los términos del glosario."""
    nombre = unicodedata.normalize("NFKD", " ".join((tipo or "").split())).encode("ascii", "ignore").decode()
    return "oficina-" + (re.sub(r"[^a-z0-9]+", "-", nombre.lower()).strip("-") or "sin-nombre")


def oficinas_explicadas(listas):
    """Las oficinas de estas listas de nombres (el recorrido de cada día) que tienen explicación, para el glosario de
    la página: (ancla, nombre, explicación), en el orden en que aparecen y una sola vez por ancla. La que no tiene
    explicación no entra, y en el recorrido va sin enlace: un enlace que lleva a «todavía no sabemos» no dice nada."""
    salida, vistas = [], set()
    for nombres in listas:
        for tipo in nombres or ():
            explicacion = explicacion_oficina(tipo)
            ancla = ancla_oficina(tipo)
            if explicacion and ancla not in vistas:
                vistas.add(ancla)
                salida.append((ancla, nombre_de_oficina(tipo), explicacion))
    return salida


def _ultimo_dia(movimientos):
    if not movimientos:
        return []
    fecha = max(m["fecha"] for m in movimientos)
    return [m for m in movimientos if m["fecha"] == fecha]


def enumerar(nombres, envolver=None):
    """"A", "A y B", "A, B y C". Con `envolver`, cada nombre marcado."""
    if envolver is None:
        if len(nombres) == 1:
            return nombres[0]
        return ", ".join(nombres[:-1]) + " y " + nombres[-1]
    partes = [envolver(n) for n in nombres]
    if len(partes) == 1:
        return partes[0]
    return marcado.unir("", [marcado.unir(", ", partes[:-1]), " y ", partes[-1]])


def render_bot(dia, marcar=False, sin_titulo=False):
    """El día tal como va a un chat: sin la sangría del correo (Telegram no la respeta) y sin la explicación de cada oficina, que
    se repetiría día tras día y ya está en la página.
    """
    # Los renglones salen de `_renglones_aviso`, igual que en el correo: el
    # motivo de cada decisión está escrito ahí.
    titulo, lineas = _renglones_aviso(dia, sin_titulo)
    partes = ([textos.LINEA_DIA_BOT.format(fecha=fechas.corta(dia.fecha),
                                           titulo=titulo)] if titulo else [])
    for linea in lineas:
        partes.append(linea.titulo)
    if not marcar:
        return "\n".join(partes)
    # En el aviso de Telegram, el día con resolución va en negrita: es lo que
    # la persona busca en la lista. Los demás días, sin marca.
    if dia.decretos and partes:
        partes[0] = marcado.negrita(partes[0])
    return marcado.unir("\n", partes)


def hecho_de(dia):
    """El hecho del día sin su fecha, para la lista de `/ultimos`. Sin flechas, que un lector de pantalla anunciaría en cada
    renglón.
    """
    if dia.edicto is not None:
        return textos.HECHO_EDICTO
    if dia.decretos:
        return (textos.HECHO_RESOLUCIONES if len(dia.decretos) > 1
                else textos.HECHO_RESOLUCION)
    oficinas = oficinas_de(dia.recorrido)
    if len(oficinas) <= 1:
        return oficinas[0] if oficinas else ""
    return frase_paso(oficinas)


def render_ultimos_bot(jornadas, enlace_de=None):
    """`/ultimos` como una sola lista cronológica: movimientos, resoluciones y edictos mezclados por fecha. `enlace_de(dia)`
    devuelve la dirección o None y lo arma el adaptador.
    """
    lineas = [marcado.subrayado(textos.BOT_ULTIMOS_LISTA_TITULO)]
    for dia in jornadas:
        hecho = hecho_de(dia)
        if not hecho:
            continue
        fecha = (textos.BOT_ULTIMOS_RANGO.format(
            desde=fechas.dia_y_mes(dia.fecha), hasta=fechas.dia_y_mes(dia.hasta))
            if dia.hasta else fechas.dia_y_mes(dia.fecha))
        # SIN VIÑETA: el renglón empieza con la fecha, y `telegram.api.reflow`
        # lo reconoce por ella para no pegarlo al anterior cuando viene largo.
        linea = marcado.armar(textos.BOT_ULTIMOS_LINEA, fecha=fecha, hecho=hecho)
        enlace = enlace_de(dia) if enlace_de else None
        if enlace:
            # Sin flecha y con un enlace que dice a dónde va: con «→ ver», la
            # lista de enlaces del lector diría «ver, ver, ver, aquí».
            ver = textos.BOT_VER_EDICTO if dia.edicto is not None else textos.BOT_VER_RESOLUCION
            linea = marcado.unir(", ", [linea, marcado.enlace(ver, enlace)])
        lineas.append(linea)
    return marcado.unir("\n", lineas) if len(lineas) > 1 else marcado.Marcado("")


def cta(dias_mostrados):
    """La invitación a entrar, en singular, plural o sin resolución."""
    n = sum(len(d.decretos) for d in dias_mostrados)
    if n == 0:
        return textos.CTA_SIN_DECRETO
    if n == 1:
        return textos.CTA_CON_DECRETO
    return textos.CTA_CON_DECRETOS.format(n=n)

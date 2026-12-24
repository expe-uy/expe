"""
Agrupa movimientos por día.

**Un día no es una lista de novedades: es un día de tránsito.** El campo `tipo`
del PJ registra por dónde pasó el expediente, no qué pasó (ver el encabezado de
`scripts/movimientos.py`). Listar siete movimientos como siete novedades es
tratar el ruteo como hechos, que es el mismo error de traducir "Archivo" como
"el expediente se archivó", en la presentación.

Entonces: **una línea por día**, y el recorrido completo plegado para quien lo
quiera abrir.

Lo comparten el mail, la página y Telegram. Una segunda versión
de esta lógica sería una segunda idea de qué es una novedad.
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
    """Devuelve los días que superan el nivel, del más nuevo al más viejo.

    `actual` es lo que devuelve `donde_esta` sobre el expediente: (tipo,
    fecha) del último movimiento. El día de esa fecha va en PRESENTE, porque
    es el estado de hoy; los demás, en pasado. Sin `actual`, todo en pasado,
    que nunca afirma que algo sigue así.

    El nivel decide **qué días se muestran**, no qué se ve dentro de un día:
    el recorrido plegado trae todas las oficinas, sin filtrar. Quien pidió
    menos avisos igual puede ver el detalle completo del día que sí le
    avisamos.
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
    se dice igual —mejor— en una línea con el rango. Un día con dos oficinas SÍ
    tiene algo que contar, que es el recorrido.
    """
    return (len(dia.recorrido) == 1 and not dia.decretos
            and dia.edicto is None and not dia.titulo)


def _juntar_quietos(dias, actual=None):
    """Días seguidos en la MISMA oficina, en una sola línea.

    Veinte días de Mesa De Giro serían veinte tarjetas que dicen lo mismo. Con
    el rango, lo que la persona lee es cuánto estuvo ahí, que es la pregunta.

    **El día actual no se junta**, y no es un detalle: es el que va en presente
    —«ahora está en…»— y adentro de un rango esa afirmación se pierde. Es la
    misma razón por la que `agrupar` lo marca aparte.

    **Vive acá y no en la página** para que llegue igual al bot y al correo: dos
    ideas de qué es un día serían dos historias distintas del mismo expediente.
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
    """Un edicto como un día más de la historia del expediente.

    Fechado el primer día, que es cuando salió: las otras apariciones son el
    mismo edicto repitiéndose, porque se publica diez días hábiles (artículo
    89). Por eso el texto dice en cuántas publicaciones y hasta cuándo, en vez
    de contar diez edictos.

    No lleva ninguna IUE ni ningún nombre (R1): lo que identifica vive detrás
    del token, igual que en el aviso.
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
    # bot señala y la página explica (`render_bot` omite los detalles a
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
    """Mezcla los días del expediente con sus edictos, por fecha.

    **Es una fuente más y no una sección aparte**: para la persona, que salga un edicto de su expediente es
    algo que pasó ese día, igual que un decreto. Separarlo la obligaría a
    cruzar dos listas por fecha.

    El nivel no lo filtra, y es a propósito: un edicto puede valer como
    notificación (artículo 89 del CGP), así que es de lo que no se puede
    perder quien pidió menos avisos. Es el mismo criterio que la audiencia y
    el cambio de juzgado.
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
    # Y las de señal media también. **El título genérico se justifica porque la lista de
    # abajo cubre la oficina, y en el correo esa lista no existe: sin lista, el
    # genérico borra el dato.**
    # No cambian la página: ahí se dibuja `lineas[0]` y el resto se lee en el
    # recorrido, que es lo que vuelve innecesaria esta línea justamente ahí.
    # `urgente=False`: no son lo que no puede quedar tapado, así que van sin el
    # detalle en el correo. El nivel sigue decidiendo el énfasis, no la
    # presencia.
    lineas += [Linea(_titulo(f, clave_actual), f["detalle"], explica=True,
                     clave=f["clave"],
                     # `urgente` acá es «lleva su detalle en el aviso», no «es
                     # ALTA»: es lo que hace salir la aclaración de Archivo.
                     urgente=f["clave"] in ACLARA_EN_EL_AVISO)
               for _, f in fichas
               if f["nivel"] != "NULA" and f["clave"] not in SIN_ENFASIS
               and not _destacada(f)]

    # El título de la página lo arma `titulo_pagina`, según lo que tuvo el día
    # (el edicto, la resolución, el rango en la misma oficina, el recorrido o,
    # sin nada de eso, el título de la primera línea):
    # los movimientos llegan del primero al último del día.
    return Dia(fecha=fecha, lineas=lineas, decretos=decretos,
               termina_en_oficina=bool(movs) and not _es_decreto(movs[-1]),
               # Las OFICINAS del día. El decreto no es una oficina: es que el
               # juez decretó, y el título del día ya lo dice.
               # **sin los tipos en blanco**: un movimiento que no es decreto y
               # trae el `tipo` vacío dejaría `recorrido` en `['']`, que los
               # llamadores leen como «hay recorrido», y `frase_paso([])` lanzaría
               # `IndexError` en el aviso, la página, `/ultimos` y el bot. Lo que
               # trae el Poder Judicial no lo controlamos. La pregunta «¿hay
               # recorrido?» y la frase salen del mismo dato.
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


def explicaciones_del_aviso(nombres, ya_explicadas=frozenset()):
    """[(nombre, explicación)] de las oficinas que nombra la línea de ubicación del aviso, para que «pasó de Mesa De
    Giro a Oficina Actuaria» no quede en jerga: una vez por oficina, en el orden en que pasó, y sin las que no tienen
    explicación, ni las que el aviso ya explica en su propio renglón (`ya_explicadas`, por clave), ni las que hablan
    de un plazo (`HABLAN_DE_UN_PLAZO`: esas quedan en la página). El nombre va crudo,
    como en el chip de la página, para que la persona lo reconozca en la línea de arriba."""
    vistas, salida = set(ya_explicadas), []
    for nombre in nombres:
        ficha = clasificar(nombre)
        explicacion = (ficha.get("explicacion") or "").strip()
        if not explicacion or ficha["clave"] in vistas or ficha["clave"] in movimientos_mod.HABLAN_DE_UN_PLAZO:
            continue
        vistas.add(ficha["clave"])
        salida.append((" ".join(nombre.split()), explicacion))
    return salida


def explicacion_en_la_frase(explicacion):
    """Lo que va entre paréntesis después del nombre de la oficina en la línea de ubicación del aviso, o None si la
    explicación no entra ahí y va en su propio renglón («Nombre: explicación»).

    Entra la que empieza con «Es …», que dice qué es el lugar: va su primera oración sin el «Es» y sin el punto
    («Oficina actuaria (la oficina administrativa del juzgado)»). Lo que sigue a esa oración queda en la página. Las
    demás («El juzgado escribió…», «Por el nombre, probablemente…», «Un oficio es…») no se leen bien entre paréntesis."""
    texto = " ".join((explicacion or "").split())
    if not texto.startswith("Es "):
        return None
    primera = re.split(r"(?<=\.)\s", texto, maxsplit=1)[0].rstrip(".").strip()
    resto = primera[3:].strip()
    return resto or None


def claves_explicadas_en_el_correo(dia, sin_titulo=False):
    """Las claves de las oficinas cuyo detalle `render_mail` ya escribe ese día, con la misma definición de renglones
    (`_renglones_aviso`): la línea de ubicación no las repite."""
    _, lineas = _renglones_aviso(dia, sin_titulo)
    hecha_titulo = _linea_hecha_titulo(dia, sin_titulo)
    lineas = lineas + ([hecha_titulo] if _detalle_en_el_correo(hecha_titulo) else [])
    return {l.clave for l in lineas if l.urgente and l.detalle and l.clave}


def oficina_alta(tipo):
    """True si la oficina es de señal alta. La página la marca en el
    recorrido, para que el decreto del día no la tape."""
    return _destacada(clasificar(tipo))


def _titulo_aviso(dia):
    """El título del día en el AVISO: con más de un decreto, dice cuántos.
    Sin el título genérico cuando el día no trae decreto: «El expediente estuvo en
    trámite» no dice nada, repite la fecha de la línea de ubicación y el pasado
    sugiere que ya no está en trámite. En el aviso va el recorrido escrito.

    **Y devuelve vacío si no hay ni decreto ni oficinas**, que es un día del
    que no sabemos nada: ahí el día no se renderiza, en vez de ocupar un
    renglón para no decir nada.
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
    porque ahí la oración termina de verdad, así que lo que se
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
        # el correo la oración termina de verdad.
        return textos.BOT_PASO_POR.format(
            fecha=fechas.corta(dia.fecha), habiles="",
            recorrido=frase_paso(oficinas_de(dia.recorrido)))
    return dia.lineas[0].titulo


def dias_despues(movimientos, fecha):
    """Las fechas con movimiento posteriores a `fecha`, de la más vieja a la más
    nueva.

    PARA QUÉ: el bloque «Qué pasó después» de la página del aviso. La tarjeta de
    arriba dice dónde está hoy y la lista de abajo es la del aviso: las dos son
    ciertas en fechas distintas, y esto es lo que dice que el aviso quedó viejo.

    Solo las fechas, y la ubicación la siguen dando `donde_esta` y `paso_por`
    sobre todos los movimientos: una segunda idea de dónde está el expediente
    serían dos. Lo único que esto agrega es CUÁNTOS días se movió.
    """
    return sorted({m["fecha"] for m in movimientos if m["fecha"] > fecha})


def frase_despues(movimientos, fecha_aviso, edictos=(), visto="",
                  mostrados=()):
    """«Desde este aviso»: la línea principal y los hechos posteriores.

    Devuelve `(principal, hechos)`: cada hecho posterior es un renglón propio con
    su enlace, porque pegarlos con «y» juntaría un edicto al final de una oración
    sobre oficinas.

    **La principal siempre nombra la oficina y siempre dice cuándo miramos.**
    Las dos cosas son por lo mismo: este bloque existe para decir que el aviso
    quedó viejo, y «sigue ahí» sin oficina obliga a subir a buscarla, y sin la
    marca afirma el presente sobre una lectura que puede ser de ayer.

    La ubicación sigue saliendo de `donde_esta` y `paso_por`: acá no se decide
    dónde está el expediente, solo desde cuándo.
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

    # Un renglón por hecho, de lo más nuevo a lo más viejo, con su enlace.
    # Un edicto que ya tiene su día arriba no se repite acá: un edicto es un día
    # de la historia, y saldría dos veces con el mismo enlace.
    # La condición es «está visible», no «existe», y por eso la decide quien
    # pagina y no esta función: con la lista cortada el edicto vuelve a ser lo
    # único que lo nombra, y entonces su renglón tiene que salir. `mostrados`
    # son las fechas de los días que la página efectivamente puso arriba.
    # El decreto posterior no entra en esta regla, y es la decisión y no un
    # olvido: su renglón lleva «Ver el decreto», que es un destino distinto del
    # día de la lista, así que no es la misma cosa dos veces.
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
    """(título, líneas) del día en el aviso: UNA sola definición para los dos
    canales, porque dos serían dos ideas de qué lleva un día.

    Con una sola oficina, su explicación es el título del día. Si no, el día saldría con la oficina dos veces en dos
    renglones: «Pasó por Casillero Término.» y debajo «Está en el casillero de
    término». Son el nombre crudo del Poder Judicial y su explicación en
    castellano llano, así que no se puede borrar ninguna de las dos: se junta.

    Con dos oficinas o más no se junta, y es a propósito: ahí el título es el
    recorrido —que es lo que pasó ese día— y las explicaciones de cada oficina
    van abajo, una por renglón.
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


def _linea_hecha_titulo(dia, sin_titulo=False):
    """El renglón que `_renglones_aviso` juntó con el título (el día de una sola oficina), o None. Su título ya salió
    arriba, pero su detalle no: sin esto, «Entró al casillero de edictos» de un día viejo iba al correo sin decir qué es
    un edicto, y el de Archivo sin negar que el juicio terminó. Sale de `_renglones_aviso` y no de otra copia de su
    condición: juntó una línea si devolvió una menos."""
    if dia.titulo or sin_titulo:
        return None
    _, quedan = _renglones_aviso(dia)
    return dia.lineas[1] if len(quedan) < len(dia.lineas) - 1 else None


def _detalle_en_el_correo(linea):
    return bool(linea and linea.urgente and linea.detalle)


def render_mail(dia, sin_titulo=False):
    """El día tal como va al mail.

    Títulos, y detalle SOLO de lo urgente. El mail señala, la página explica;
    la excepción es lo que no puede esperar a que la persona entre.
    """
    import textwrap

    # `sin_titulo`: lo que la línea de ubicación ya dijo no se repite («repite la fecha»). Se omite el TÍTULO y no el día: el título
    # de un día sin decreto es su recorrido, que es lo mismo que dice la
    # ubicación, y las líneas de abajo son otra cosa —el título del diccionario
    # de cada oficina, «Está en el casillero de término»—, que la ubicación no
    # dice porque cita el nombre crudo del Poder Judicial. Omitir el día entero
    # las borraría.
    titulo, lineas = _renglones_aviso(dia, sin_titulo)
    partes = ([textos.LINEA_DIA.format(fecha=fechas.corta(dia.fecha),
                                       titulo=titulo)] if titulo else [])
    hecha_titulo = _linea_hecha_titulo(dia, sin_titulo)
    if _detalle_en_el_correo(hecha_titulo):
        partes += textwrap.wrap(hecha_titulo.detalle, 62, initial_indent=textos.SANGRIA_DIA,
                                subsequent_indent=textos.SANGRIA_DIA)
    for linea in lineas:
        partes.append(textos.SANGRIA_DIA + linea.titulo)
        if linea.urgente and linea.detalle:
            partes += textwrap.wrap(linea.detalle, 62,
                                    initial_indent=textos.SANGRIA_DIA,
                                    subsequent_indent=textos.SANGRIA_DIA)
    return "\n".join(partes)


def donde_esta(movimientos):
    """Dónde está el expediente ahora, según el último movimiento registrado.

    `tipo` no dice qué pasó sino dónde está el expediente, así que el movimiento
    más reciente es su ubicación actual.

    El orden dentro del día: el web service no da hora y lista lo más nuevo
    primero, también dentro de un mismo día (la pantalla del Poder Judicial dice
    que ordena en forma descendente, y el flujo real lo muestra). Guardados en
    ese orden, el id más bajo es el más nuevo, así que toda consulta que arme días
    ordena `id desc` dentro de la fecha
    (`test_dentro_del_dia_todas_las_lecturas_van_del_mas_viejo_al_mas_nuevo`).

    El expediente está en la última oficina del último día, tenga una o varias.
    Si el día termina en un decreto no hay una oficina que sea la última: devuelve
    None y la línea la arma `paso_por`. El nombre de la oficina se cita tal como
    lo escribe el PJ: es lo único que la fuente afirma.
    """
    del_dia = _ultimo_dia(movimientos)
    if not del_dia or _es_decreto(del_dia[-1]):
        return None
    nombres = secuencia(del_dia)
    if not nombres:
        return None
    return (nombres[-1], del_dia[0]["fecha"])


def paso_por(movimientos):
    """Las oficinas del último día, EN ORDEN, cuando no se dice dónde está.

    Devuelve (nombres, fecha) si el último día tuvo dos oficinas o más, o si
    terminó en un decreto; None si no. Los decretos no son oficinas y no se
    nombran.

    En orden y sin sacar repetidas: el orden dentro
    del día es dato, y la frase («de A a B…») lo dice. Sacar la
    repetida —dos pasadas por Mesa De Giro— haría falso el orden. Solo se
    juntan dos pasadas SEGUIDAS por la misma oficina, que no son dos vueltas.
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
    """Las oficinas de un día, del primero al último, sin decretos y sin repetir
    una oficina que sigue a sí misma.

    Sin «la oficina» ni artículo: un solo criterio para todas, el nombre tal como
    lo escribe el Poder Judicial. El riesgo es que «Oficios» se lea como un
    sustantivo común («pasó de Oficios a Oficina Actuaria»), y se acepta a cambio
    de que lo que afirmamos coincida letra por letra con lo que la persona ve en
    la web.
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


def frase_lector(nombres):
    """El recorrido del día escrito para el lector de pantalla.
    Es la misma frase que la visible (`frase_paso`); las flechas de la página
    quedan ocultas para él. Junta las pasadas seguidas por la misma oficina con
    `oficinas_de`, igual que el título visible: lo que se oye es lo que se lee.
    Los chips de la página siguen crudos, porque son el recorrido y no la frase.
    """
    nombres = oficinas_de(nombres)
    if len(nombres) == 1:
        return textos.RECORRIDO_LECTOR_UNA.format(oficina=nombres[0])
    return textos.RECORRIDO_LECTOR.format(recorrido=frase_paso(nombres))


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
    """El día tal como va a un chat.

    Dos diferencias con el mail, y las dos son del medio:

    1. **Sin sangría colgante.** El mail es de ancho fijo y la sangría alinea;
       Telegram envuelve solo y no la mantiene, así que la segunda línea de un
       detalle vuelve al margen y el bloque se lee torcido.
    2. **Sin la explicación de cada oficina.** El bot señala y la página
       explica. Con el detalle de las líneas urgentes día por día, en una
       lista de doce días el mismo texto de Notificaciones saldría una vez
       por cada día que pasó por ahí. La explicación vive en la página, una
       vez por tipo.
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
    """El hecho del día SIN su fecha, para la lista de `/ultimos`.
    En la página la fecha va adentro de la frase y acá no: la lista la alinea en
    su propia columna. Son dos formas del mismo hecho y por eso salen del mismo
    lugar.

    Con una oficina va su nombre solo; con más, la frase de `frase_paso`, sin
    flechas (un lector de pantalla anunciaría «flecha» en cada renglón). Los
    nombres salen de `oficinas_de`, que junta las pasadas seguidas por la misma
    oficina. Un rango de días dice el mismo nombre que un día suelto: la fecha
    «del 04/09 al 09/09» ya dice que fueron varios.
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
    """`/ultimos` como una sola lista cronológica.

    **Qué no lleva:** subtítulo con el rango, el bloque «Días del expediente en
    cada oficina» —que vive en la web, donde hay dónde mirarlo— ni un bloque
    aparte de edictos. Un rango enmarcaría el mensaje con las fechas de los
    movimientos y la lista también trae edictos.

    **Una historia y no tres listas:** movimientos, resoluciones y edictos
    mezclados por fecha, que es la misma decisión para la página.

    `enlace_de` recibe `(dia)` y devuelve la dirección o None; lo arma el
    adaptador, porque el núcleo no sabe la URL base.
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

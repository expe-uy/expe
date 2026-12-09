"""
Todo el texto que le llega al usuario: por Telegram, por correo y en la web.

Está en la raíz y no adentro de `sender/` porque la página también le habla al
usuario, y el conjunto se revisa junto.

Son constantes en un módulo y no strings sueltos en el código,
porque se revisan y se validan con un abogado como conjunto. Cambiar una
palabra de acá es cambiar algo que ya se revisó.

Convenciones: rioplatense, voseo, sin jerga jurídica, sin raya larga (—) y con
comillas «» en lo que lee la persona. `tests/test_textos_rayas_comillas.py` lo fija.

Lo que NO puede aparecer en ningún texto de este módulo:
  - La carátula, ni el nombre de ninguna parte (R1)
  - El texto de un decreto, que se lee solo en la página (R2, y R3 para no
    mandárselo al proveedor de mail)
  - La IUE, que se reemplaza siempre por el alias
"""

import re
import unicodedata

import direcciones
import fechas
import marcado
import politicas

# Los plazos NO se escriben a mano en estos textos: se interpolan de `politicas`
# al definir la constante. Un mail que dice "48 horas" mientras el código aplica
# otra cosa engaña justo en el número en que la persona confía.

MOVIMIENTO, DESAPARICION, INACTIVIDAD = "movimiento", "desaparicion", "inactividad"
# El aviso de inactividad tiene dos textos y un solo motivo en la base
# (`inactividad`); esto elige cuál de los dos cuerpos se arma.
INACTIVIDAD_ARCHIVO = "inactividad_archivo"
RESERVA = "reserva"
RENOVACION = "renovacion"
# El correo que queda en la casilla cuando alguien se da de alta.
BIENVENIDA = "bienvenida"
# El correo que confirma borrar todo, pedido desde la página de la baja.
BORRAR = "borrar"
# El mensaje a quien ya estaba suscripto cuando edictos se prendió. Sale una vez
# por persona, y el histórico de `envios` es la marca de que salió.
EDICTOS_YA_ESTABAS = "edictos_ya_estabas"

# Alias que se asigna al dar de alta cuando la persona no puso ninguno.
# Neutro, y alcanza para distinguir entre tres.
ALIAS_AUTOMATICO = "Expediente {n}"

# El ejemplo de IUE de los textos, en un solo lugar. Es verosímil, de un año
# cerrado, y enseña el formato (la sede va sin ceros adelante).
EJEMPLO_IUE = "1-12345/2025"


# ---------------------------------------------------------------------------
# Pie fijo. Va en TODOS los motivos, sin excepción. Es constante: no se genera,
# no se parametriza, no se acorta.
#
# Alguien que lee "el juez resolvió" puede creer que quedó notificado. La
# notificación judicial tiene efectos legales y plazos que corren desde ella, y
# esto no es eso. Si una persona no se presenta a algo porque ya le avisaron
# por mail, el daño es directo y es nuestro.
# ---------------------------------------------------------------------------

# El nombre va acá y no en el asunto: el asunto no puede identificar nada
# (R1), y el pie es donde la persona necesita saber quién le está escribiendo.
# Decir el nombre es parte de la misma garantía que decir que no somos el PJ:
# un aviso sin remitente claro se parece a uno oficial.
PIE = "Este aviso es automático y no reemplaza las notificaciones del juzgado."

# En un chat el pie no va: la persona está en una conversación con un bot que
# tiene nombre y foto, así que «quién me escribe» ya está contestado, y en un
# aviso corto el pie se come lo que hay que leer. Sigue en la página de detalle
# y en `/faqs`, donde se lee la resolución. Es un diccionario por canal para que
# nadie pueda pasar «sin pie»: se pasa un canal, y cada canal tiene el suyo.
PIE_POR_CANAL = {"email": PIE, "telegram": ""}

BAJA = "Para dejar de seguir este expediente:\n{link_baja}"

# El correo en HTML: los botones dicen la acción y la dirección de respaldo va
# debajo, precedida por esta línea; los enlaces sueltos llevan texto y no la
# dirección entera, que en el teléfono se corta. La parte de texto lleva la dirección.
CORREO_SI_EL_BOTON_NO_FUNCIONA = "Si el botón no funciona, copiá este enlace:"
CORREO_BOTON_POR_DEFECTO = "Abrir el enlace"
CORREO_ENLACE_CUENTA = "Tus expedientes"
CORREO_ENLACE_BAJA = "Dejar de seguir este expediente"
# Los botones secundarios, cortos
CORREO_BOTON_VER_MOVIMIENTOS = "Ver movimientos"
CORREO_BOTON_DEJAR_DE_SEGUIR = "Dejar de seguir"
CORREO_BOTON_DEJAR_DE_SEGUIRLO = "Dejar de seguirlo"
CORREO_ENLACE_APAGAR = "Dejar de recibir estos avisos"
CORREO_ENLACE_ERRONEO = "Edicto erróneo"
CORREO_ENLACE_BORRAR = "Borrar todos mis datos"
# (Frase que precede al enlace, texto del botón): la clave es una expresión sobre
# la frase, sin mayúsculas ni tildes.
CORREO_BOTONES = (
    (r"confirma tu direccion", "Confirmar dirección de correo"),
    (r"^si, avisame", "Sí, avisame"),  # «Primero el detalle»
    (r"para confirmarlo", "Sí, borrar mis datos"),
    (r"^leer la resolucion", "Leer la resolución"),
    (r"^leer las \d+ resoluciones", "Leer las resoluciones"),
    (r"leer la resolucion completa", "Leer la resolución"),
    (r"^ver el detalle", "Ver el detalle"),
    (r"^ver lo ultimo que registramos", "Ver lo último que registramos"),
    (r"^seguir recibiendo avisos", "Seguir recibiendo avisos"),
    (r"^ver mi expediente", "Ver mi expediente"),
    (r"^ver la resolucion", "Ver la resolución"),
    (r"para ver el detalle", "Ver el detalle"),
    (r"lo ultimo que registramos", "Ver lo último que registramos"),
    (r"queres que lo sigamos", "Seguir recibiendo avisos"),
    (r"como esta hoy", "Ver mi expediente"),
    (r"^entra aca", "Ver mi expediente"),
    (r"para verlo", "Ver el edicto"),
    (r"probar con otro nombre", "Probar con otro nombre"),
    (r"^ver el edicto", "Ver el edicto"),
)


# ---------------------------------------------------------------------------
# Asuntos. Ninguno identifica el expediente ni deja ver la materia (R1).
# ---------------------------------------------------------------------------

# El asunto dice qué pasó, sin decir
# qué expediente es. El del movimiento tiene dos valores: con al menos una resolución, el de `ASUNTOS`; con solo pases,
# `ASUNTO_MOVIMIENTO_SIN_RESOLUCION`, que es cierto en todos los casos (el campo tipo dice dónde está, no qué pasó:
# «cambió de oficina» no siempre lo es). Quien decide por el asunto (`html_correo`) mira `ASUNTOS_DEL_MOVIMIENTO`.
ASUNTOS = {
    MOVIMIENTO: "El juzgado escribió algo en un expediente que seguís",
    DESAPARICION: "Un expediente que seguís dejó de aparecer",
    RESERVA: "Un expediente que seguís dejó de poder consultarse",
    # La persona es el sujeto y la baja se nombra «dejar de SEGUIR», no de avisar
    # (test_textos::test_ningun_texto_de_baja_habla_de_silenciar). El segundo aviso lleva `INACTIVIDAD_ASUNTO_SEGUNDO`.
    INACTIVIDAD: "Si no nos decís nada, dejás de seguir un expediente",
    # El mismo asunto, a propósito: la pregunta que se le hace a la persona es
    # la misma, y el asunto no dice en qué estado está el expediente (R1).
    INACTIVIDAD_ARCHIVO: "Si no nos decís nada, dejás de seguir un expediente",
    RENOVACION: "Tu nuevo enlace para ver el expediente",
    # R1: no nombra el expediente ni deja ver la materia, como los demás.
    BIENVENIDA: "Ya estás siguiendo un expediente",
    BORRAR: "Confirmá que querés borrar tus datos",
    # R1: no nombra ningún expediente ni deja ver la materia.
    EDICTOS_YA_ESTABAS: "Ahora también miramos los edictos",
}
ASUNTO_MOVIMIENTO_SIN_RESOLUCION = "Se movió un expediente que seguís"
ASUNTOS_DEL_MOVIMIENTO = (ASUNTOS[MOVIMIENTO], ASUNTO_MOVIMIENTO_SIN_RESOLUCION)
# El segundo aviso de inactividad de la vuelta (los dos motivos), con la fecha de baja que dice el cuerpo. La fecha no
# identifica el expediente (R1).
INACTIVIDAD_ASUNTO_SEGUNDO = "Último aviso: el {fecha} dejás de seguir este expediente"


def asunto_movimiento(hay_decreto):
    """El asunto del aviso de movimiento: con al menos una resolución, o con solo pases."""
    return ASUNTOS[MOVIMIENTO] if hay_decreto else ASUNTO_MOVIMIENTO_SIN_RESOLUCION


# ---------------------------------------------------------------------------
# Cuerpos
# ---------------------------------------------------------------------------

# Una línea por movimiento del día. El título sale del diccionario de
# `scripts/movimientos.py`, ya en lenguaje llano.
LINEA_DIA = "  {fecha} · {titulo}"


# En un chat, sin la sangría del mail: Telegram envuelve solo y no la mantiene.
LINEA_DIA_BOT = "{fecha}, {titulo}"  # «, » y no «·» (el lector de pantalla anuncia el punto medio en cada renglón)

# El título del día sin decreto en el aviso. `{recorrido}` es la misma frase de
# la línea de ubicación (`dias.frase_paso`), así las dos lo dicen igual.
DIA_PASO_POR = "Pasó {recorrido}."

# Dónde está ahora, en presente: el último movimiento registrado es el lugar
# donde el expediente está, con el nombre de la oficina tal como lo escribe el PJ.
# Es lo último que registramos nosotros, y por eso va siempre junto a la marca de
# cuándo consultamos (`visto`). `{habiles}` es la oración de los días hábiles, o
# vacío (en /ultimos, donde competiría con la fecha).
BOT_DONDE_ESTA = "Desde el {fecha} está en {oficina}.{habiles}"


# Qué pasó después del aviso. Sin este bloque la página podría decir arriba
# «Desde el … está en Mesa De Giro» y abajo «El expediente quedó en Oficina Actuaria»
# sin que nadie note que el aviso quedó viejo. Va siempre, también cuando no se
# movió, y cada caso dice dónde y cuándo miramos (`visto(pegado=True)`). Los
# hechos posteriores van de a uno: un edicto y una oficina son cosas distintas.
MOV_DESPUES_TITULO = "Desde el aviso del {fecha}"
MOV_DESPUES_SIGUE = "Sigue en {oficina}{visto}"
MOV_DESPUES_UNA = "El {fecha} pasó a {oficina}, y ahí está ahora{visto}"
MOV_DESPUES_VARIOS_DIAS = ("Se movió {n} veces; la última, el {fecha}, pasó a "
                           "{oficina}, y ahí está ahora{visto}")
MOV_DESPUES_VARIAS_OFICINAS = "El {fecha} pasó {recorrido}, y ahí quedó{visto}"
MOV_DESPUES_DECRETO = "El {fecha} hubo una resolución"
# Un edicto posterior al aviso va como oración aparte: no es un movimiento del
# expediente, es una publicación.
MOV_DESPUES_EDICTO = "El {fecha} se publicó un edicto de este expediente"
# La etiqueta del renglón de la resolución. Corta porque va al final de la línea
# y el renglón ya dice de qué se trata.
VER_DECRETO_CORTO = "Ver"
# El recorrido para el lector de pantalla (las flechas de la página van ocultas
# para él). Es la misma frase que la visible, `dias.frase_paso`.
RECORRIDO_LECTOR = "Ese día pasó {recorrido}."
RECORRIDO_LECTOR_UNA = "Ese día estuvo en {oficina}."
# La última oficina del recorrido, si el día terminó ahí: solo para el lector de pantalla.
RECORRIDO_ULTIMA = "acá quedó"
# El recorrido del día en la página, en una línea de texto: cada oficina que tiene explicación es un enlace a ella en
# el glosario plegado de abajo. Las flechas van ocultas para el lector de pantalla.
RECORRIDO_LINEA = "Ese día el expediente pasó por:"

# Con varias oficinas el último día, el recorrido en palabras («pasó de A a B y
# por último a C»; `dias.frase_paso`): el orden dentro del día es dato.
BOT_PASO_POR = "El {fecha} pasó {recorrido}.{habiles}"
# El título del día en la PÁGINA cuando pasó por una sola oficina: «pasó por Escrito» no se
# entiende, porque muchos nombres del Poder Judicial no son un lugar por el que se pasa. La fecha y el
# nombre, y qué es se ve al tocarlo en el recorrido. Con varias oficinas sigue la frase de arriba: el orden es dato.
DIA_PAGINA_UNA_OFICINA = "El {fecha}: {oficina}"
# Debajo de la línea de ubicación del aviso, una por oficina: qué es ese lugar, con el detalle del diccionario
# (`dias.explicaciones_del_aviso`). Sin esto el aviso más frecuente dice «pasó de Mesa De Giro a Oficina Actuaria» y
# nada más.
OFICINA_EXPLICADA = "{oficina}: {explicacion}"
# Días seguidos en la misma oficina, en una línea. No dice «sin novedades»: dice
# dónde estuvo, que es lo único que consta.
DIA_ESTUVO_EN = "Del {desde} al {hasta} estuvo en {oficina}."

# Cuándo miramos: sin esto no se distingue «el expediente no se movió» de «hace
# un día que no miramos», que son la misma pantalla y significan lo contrario.
BOT_VISTO_HOY = "Última consulta: hoy {hora}."
BOT_VISTO_ANTES = "Última consulta: {fecha} {hora}."

# La marca de cuándo miramos, en tres formas que salen de `visto`: pegada a la
# línea que afirma (en su propio renglón se leería como un movimiento más), suelta
# cuando no hay línea de ubicación, y la de la carátula, en el primer renglón de
# la ficha.
FICHA_CONSULTADO_HOY = "La última revisión en el Poder Judicial fue hoy a las {hora}"
# La misma, cuando la consulta no fue hoy. Lleva su propio comentario porque el
# inventario de textos cuelga cada bloque de la primera constante de abajo.
FICHA_CONSULTADO = "La última revisión en el Poder Judicial fue el {fecha} a las {hora}"

# Un expediente que dejó de aparecer: lo que promete el correo de desaparición («Ver lo último que registramos»), en la
# página y en `/ultimos`. Sin «Consultado hoy»: la consulta anduvo, pero no trajo el expediente.
DESAPARECIDO_TITULO = "Este expediente dejó de aparecer"
DESAPARECIDO_DESDE = "Dejó de aparecer en la consulta pública del Poder Judicial el {fecha}."
DESAPARECIDO_SIN_FECHA = "Dejó de aparecer en la consulta pública del Poder Judicial."
DESAPARECIDO_QUE_HACER = ("Puede haber pasado a otro sistema que todavía no podemos consultar, haber pasado a ser "
                          "reservado, o ser una falla técnica. Que no aparezca no quiere decir que el juicio haya "
                          "terminado: para saber qué pasó, consultá en el juzgado. No lo damos de baja: si vuelve a "
                          "aparecer y se mueve, te avisamos.")
DESAPARECIDO_LO_ULTIMO = "Esto es lo último que registramos."
# Arriba de la ficha del juzgado a la vista: es la sede del último movimiento que vimos, no una que sepamos actual.
DESAPARECIDO_JUZGADO = "El último juzgado que registramos:"


def desaparecido_desde(cuando):
    """«Dejó de aparecer … el DD/MM/AAAA.», o sin la fecha si no la tenemos."""
    if cuando is None:
        return DESAPARECIDO_SIN_FECHA
    import politicas
    return DESAPARECIDO_DESDE.format(fecha=fechas.corta(cuando.astimezone(politicas.TZ)))
BOT_VISTO_HOY_PEGADO = ", consultado hoy {hora}"
BOT_VISTO_ANTES_PEGADO = ", consultado el {fecha} {hora}"


# Lo que ve la persona si entra mientras el poder judicial no responde.
PJ_CAIDO_CON_DATO = ("El Poder Judicial no está respondiendo. Esto es lo último que registramos, el "
                     "{fecha} a las {hora}. Lo volvemos a mirar solos.")
# Cuando lo pedido no se puede traer (el texto de un decreto, que no se guarda):
# sin «lo último que registramos», y con que puede volver a intentar.
PJ_CAIDO_SIN_DATO = "El Poder Judicial no está respondiendo. Podés volver a intentar más tarde."
# La búsqueda de edictos con días sin mirar: en vez de «no apareció nada».
EDICTOS_UN_DIA_FALTA = ("Todavía no pudimos mirar los edictos del {dia}, porque el Poder Judicial no "
                        "respondió. Lo volvemos a intentar solos.")
EDICTOS_VARIOS_DIAS_FALTAN = ("Todavía no pudimos mirar los edictos de {n} días, desde el {dia}, porque el "
                              "Poder Judicial no respondió. Lo volvemos a intentar solos.")
# El día que agotó sus intentos no se vuelve a bajar: sin «lo volvemos a intentar».
EDICTOS_UN_DIA_PERDIDO = "No pudimos mirar los edictos del {dia}, porque el Poder Judicial no respondió."
EDICTOS_VARIOS_DIAS_PERDIDOS = ("No pudimos mirar los edictos de {n} días, desde el {dia}, porque el Poder Judicial "
                                "no respondió.")


def pj_caido(cae, cuando=None):
    """La línea de «el Poder Judicial no responde», o VACÍO si responde. La
    fecha es la de la última consulta que salió bien, nunca la de un intento
    fallido; con `cuando=None` no hay «lo último que vimos» que mostrar."""
    if not cae:
        return ""
    if cuando is None:
        return PJ_CAIDO_SIN_DATO
    local = cuando.astimezone(politicas.TZ)
    return PJ_CAIDO_CON_DATO.format(fecha=fechas.corta(local), hora=f"{local:%H:%M}")


def edictos_faltan(dias_sin_leer, agotados=()):
    """Qué días de edictos quedaron sin mirar, o VACÍO si no falta ninguno. `agotados` son los que no se
    vuelven a intentar; si hay de los dos, van las dos oraciones, primero la de esos."""
    partes = []
    if len(agotados) == 1:
        partes.append(EDICTOS_UN_DIA_PERDIDO.format(dia=fechas.corta(agotados[0])))
    elif agotados:
        partes.append(EDICTOS_VARIOS_DIAS_PERDIDOS.format(n=len(agotados), dia=fechas.corta(agotados[0])))
    if len(dias_sin_leer) == 1:
        partes.append(EDICTOS_UN_DIA_FALTA.format(dia=fechas.corta(dias_sin_leer[0])))
    elif dias_sin_leer:
        partes.append(EDICTOS_VARIOS_DIAS_FALTAN.format(n=len(dias_sin_leer), dia=fechas.corta(dias_sin_leer[0])))
    return " ".join(partes)


def pegar_visto(linea, marca):
    """La línea que afirma con la marca de cuándo consultamos, en un renglón.

    Le saca el punto final a la línea, si lo tiene: un punto seguido del guion
    de continuación es un final y un «sigue» a la vez. No toca nada más.
    """
    import marcado

    if not marca:
        return linea
    recortada = marcado.sin_punto_final(linea)
    # El correo no es HTML de Telegram y `unir` escapa lo que no es `Marcado`:
    # con las dos partes en texto común, se pegan en texto común.
    if isinstance(recortada, marcado.Marcado) or isinstance(marca, marcado.Marcado):
        return marcado.unir("", [recortada, marca])
    return recortada + marca


def visto(cuando, ahora=None, relativo=True, pegado=False, ficha=False, ultimos=False):
    """Cuándo consultamos este expediente por última vez, o VACÍO si no consta.

    `relativo=False` escribe siempre la fecha, nunca "hoy": un aviso se lee
    días después de mandado, y "hoy" pasaría a ser falso.

    `pegado=True` es la forma que va en el mismo renglón que la línea que
    afirma; la suelta sigue existiendo porque la marca sale sola cuando no hay
    línea de ubicación. `ficha=True` va sola en el primer renglón de la
    ficha. Las formas salen de acá para que «hoy» se decida en un solo lugar.

    Vacío y no "no sabemos", como `habiles`: una línea que admite ignorancia
    ocupa la pantalla y deja a la persona donde ya estaba.
    """
    if cuando is None:
        return ""
    from datetime import datetime
    import politicas
    ahora = ahora or datetime.now(politicas.TZ)
    local = cuando.astimezone(politicas.TZ)
    if ultimos:
        # La forma de `/ultimos`, también acá: dos lugares que deciden «hoy» se desfasan.
        hoy, antes = BOT_ULTIMOS_CONSULTADO_HOY, BOT_ULTIMOS_CONSULTADO
    elif ficha:
        hoy, antes = FICHA_CONSULTADO_HOY, FICHA_CONSULTADO
    else:
        hoy = BOT_VISTO_HOY_PEGADO if pegado else BOT_VISTO_HOY
        antes = BOT_VISTO_ANTES_PEGADO if pegado else BOT_VISTO_ANTES
    if relativo and local.date() == ahora.date():
        return hoy.format(hora=f"{local:%H:%M}")
    return antes.format(fecha=fechas.corta(local),
                        hora=f"{local:%H:%M}")

# "Hace 3 días hábiles": el trámite solo se mueve en días hábiles. No dice
# "plazo" ni "vencimiento": un plazo judicial se cuenta con el calendario
# judicial, ferias incluidas, y de eso no hay dato confirmado.
HABILES_DESDE = " Hace {n} día hábil."
HABILES_DESDE_VARIOS = " Hace {n} días hábiles."


def habiles(n):
    """La oración de días hábiles, o VACÍO si no se puede afirmar.

    `None` no es "cero días": es "no lo sabemos". Pasa cuando el calendario
    judicial venció o cuando hay una anomalía abierta (`anomalia.py`), y en
    los dos casos la línea termina en la fecha y no hay ninguna cuenta.

    No se pone un texto en lugar del número: le pediría a la persona que
    entienda un problema nuestro mientras mira su juicio. La fecha sigue.
    """
    # Con cero no se dice nada: la fecha ya lo dice, y cero no es «hoy» (del
    # viernes al domingo también da cero).
    if n is None or n == 0:
        return ""
    plantilla = HABILES_DESDE if n == 1 else HABILES_DESDE_VARIOS
    return plantilla.format(n=n)
SANGRIA_DIA = " " * 15

# La llamada a la acción cambia según haya o no un decreto para leer; el texto
# del decreto no viaja en el mail. En el correo es el nombre del botón; en
# Telegram el enlace es un botón y estas frases no salen.
CTA_CON_DECRETO = "Leer la resolución:"
CTA_CON_DECRETOS = "Leer las {n} resoluciones:"
CTA_SIN_DECRETO = "Ver el detalle:"

# `{ubicacion}` es la misma línea del bot y de la página (`BOT_DONDE_ESTA`), y
# viene vacía cuando el último movimiento del lote es un decreto.
# El alias no va en la primera línea, en ningún canal: es lo que se lee en la
# pantalla bloqueada, y un alias puede revelar tanto como la carátula (R1). Va
# con el sustantivo adelante: un alias suelto como «Cautelar» se lee como jerga.
CUERPO_MOVIMIENTO = """\
Hay novedades en un expediente que seguís.

En los avisos aparece como «{alias}».
{expediente}
{ubicacion}
{lista}

{cta}{link}"""

# El cuerpo de cada aviso dice de qué expediente se trata, con el número y el juzgado, para
# que la persona pueda ir al juzgado o hablar con su abogado sin abrir nada. Nunca en el asunto ni en la primera
# línea, que se ven sin abrir el mensaje (la pantalla bloqueada, la lista de correos). La carátula no va: no se guarda,
# y el enlace lleva a ella. El juzgado es la sede que guardamos; sin sede, el número solo.
EXPEDIENTE_NUMERO = "Número de expediente: {iue}"
EXPEDIENTE_JUZGADO = "Juzgado: {juzgado}"


def expediente_del_aviso(iue, juzgado=None):
    """El renglón del número y el del juzgado, para el cuerpo de un aviso; vacío sin número (el aviso sale como antes)."""
    if not iue:
        return ""
    lineas = [EXPEDIENTE_NUMERO.format(iue=iue)]
    if juzgado:
        lineas.append(EXPEDIENTE_JUZGADO.format(juzgado=juzgado))
    return "\n".join(lineas)


# A dónde mandamos a alguien que no tiene abogado, escrito una sola vez: lo
# dicen el pie de la página de detalle, `/faqs` y los avisos de reserva e inactividad.
DEFENSORIA = ("la Defensoría Pública y los consultorios jurídicos gratuitos "
              "atienden sin costo")
# Los correos que mandan al juzgado sin una página del expediente para seguir (la desaparición, la reserva y el
# edicto de un expediente seguido) llevan, después de la Defensoría, el enlace a la página del
# directorio. Ningún teléfono del directorio entra a un aviso, y Telegram no cambia. La misma dirección que la nota del
# pie de las páginas (`PIE_AYUDA_GRATUITA`), escrita una vez.
AYUDA_GRATUITA_URL = "https://expe.com.uy/ayuda-gratuita"
AYUDA_GRATUITA_CORREO = f"Dónde atienden y cómo contactarlos: {AYUDA_GRATUITA_URL}"
DEFENSORIA_CORREO = f"Si no tenés abogado, {DEFENSORIA}.\n{AYUDA_GRATUITA_CORREO}"

# Lo que llevan los avisos de desaparición y de reserva por los dos canales. Mientras no lo vemos no podemos avisar
# de nada. No afirma qué puede ver la persona en un
# expediente reservado ni qué pasa con sus plazos: eso es un derecho y un efecto procesal, y espera al responsable.
DEJO_DE_VERSE_PREGUNTAR = "Mientras no lo podamos ver, no podemos avisarte de una audiencia ni de una resolución."
# No dice quién decide la reserva: a veces es la ley y a veces el juzgado, y a la persona no le cambia qué hacer.
RESERVA_QUE_ES = ("Que tenga reserva quiere decir que la consulta pública no lo muestra, para proteger la intimidad "
                  "de las personas. Pasa seguido en los casos de familia, niñez o violencia doméstica. No quiere "
                  "decir que el juicio haya terminado.")
RESERVA_QUE_HACER = ("Para saber cómo sigue, preguntale a tu abogado o consultá en el juzgado, con el número del "
                     f"expediente y tu cédula. Si no tenés abogado, {DEFENSORIA}.")
# Las audiencias que el worker leyó de una resolución (`audiencias_db`): fecha y hora, nunca el texto (R2, R7). Que no
# lo veamos no las cambia, pero si una resolución nueva las cambia no nos enteramos, y eso es lo que hay que decir.
DEJO_DE_VERSE_AUDIENCIA = ("Teníamos registrada una audiencia el {cuando}. Que no podamos ver el expediente no quiere "
                           "decir que se haya suspendido, pero si la cambian no nos enteramos: confirmala en "
                           "el juzgado.")
DEJO_DE_VERSE_AUDIENCIAS = ("Teníamos registradas estas audiencias:\n{lista}\n\nQue no podamos ver el expediente no "
                            "quiere decir que se hayan suspendido, pero si las cambian no nos enteramos: "
                            "confirmalas en el juzgado.")
DEJO_DE_VERSE_AUDIENCIA_ITEM = "- el {cuando}"


def audiencias_que_conociamos(auds):
    """El párrafo de las audiencias que vienen, para los avisos de desaparición y de reserva; vacío si no hay ninguna."""
    def cuando(a):
        f = fechas.larga(a["fecha"])
        if a["hora"] is not None:
            f += " a las " + a["hora"].strftime("%H:%M")
        if a.get("anio_inferido"):
            f += AUDIENCIA_ANIO_INFERIDO.format(dia_mes=fechas.dia_de_mes(a["fecha"]))
        return f
    if not auds:
        return ""
    if len(auds) == 1:
        return DEJO_DE_VERSE_AUDIENCIA.format(cuando=cuando(auds[0]))
    return DEJO_DE_VERSE_AUDIENCIAS.format(
        lista="\n".join(DEJO_DE_VERSE_AUDIENCIA_ITEM.format(cuando=cuando(a)) for a in auds))


# «Lo seguimos consultando», sin cadencia: la cadencia es asunto nuestro y
# cambia; lo que la persona necesita saber es que lo seguimos mirando. El alias
# no va en la primera línea, por lo mismo que en `CUERPO_MOVIMIENTO`.
CUERPO_DESAPARICION = """\
Un expediente que seguís dejó de aparecer en la consulta pública del Poder
Judicial el {fecha}.

Lo seguís como «{alias}».
{expediente}

No quiere decir que el juicio haya terminado. Lo más común es que haya pasado
a otro sistema del Poder Judicial que todavía no podemos consultar, o bien es
una falla técnica. También puede haber pasado a ser reservado.

No lo damos de baja: lo seguimos consultando, y si vuelve a aparecer y se
mueve te avisamos como siempre. Si querés saber qué pasó, en el juzgado o a
través de un abogado te lo pueden decir.

{audiencias}

""" + DEJO_DE_VERSE_PREGUNTAR + """

Lo último que registramos:
{link}"""

# El alias va adentro porque la persona puede seguir hasta tres, y el número abajo.
# No lleva link: durante la reserva el WS no devuelve nada, y una página con «lo
# último que registramos» mostraría un estado viejo con cara de actual. Por eso el
# juzgado va en el cuerpo (`juzgados.bloque_aviso`): nombre, dirección, mapa y
# teléfono, que es la única forma de saber qué pasó. Sin datos de la sede, vacío.
CUERPO_RESERVA = """\
Un expediente que seguís pasó a ser reservado: ya no se puede consultar en la web del Poder Judicial.

Lo seguís como «{alias}». No podremos avisarte de sus movimientos.
{expediente}

""" + RESERVA_QUE_ES + """

No lo damos de baja: si vuelve a estar disponible, retomamos los avisos.

{audiencias}

""" + DEJO_DE_VERSE_PREGUNTAR + """

""" + RESERVA_QUE_HACER + """

{juzgado}"""

# Un expediente quieto es algo del juicio, no solo de la suscripción: los dos
# párrafos los llevan los cuatro cuerpos de inactividad (el de Archivo, solo el
# segundo, porque ya niega que haya terminado). No hablan de qué pasa si sigue
# quieto: eso es un efecto procesal y espera al responsable. El número para
# preguntar está más arriba, en el renglón del expediente.
INACTIVIDAD_QUIETO = ("A veces es normal: el expediente puede estar esperando una pericia, un informe o que "
                      "el juez dicte sentencia, o pudo haber una feria judicial en el medio. Que esté quieto "
                      "no quiere decir que el juicio haya terminado, ni que se haya ganado o perdido.")
INACTIVIDAD_QUE_HACER = ("Si tenés abogado, preguntale si el caso está esperando algo. Podés decirle así: "
                         "«¿Mi expediente está esperando algo, o hay que hacer algo para que avance?».\n\n"
                         "Si no tenés abogado, podés preguntar lo mismo en el juzgado, con el número del "
                         f"expediente y tu cédula. También {DEFENSORIA}.")

# La fecha de la baja va en el primer párrafo de los dos avisos, y el segundo empieza diciendo que es el segundo
# (`{segundo}`, que el sender pasa siempre: vacío en el primero, `INACTIVIDAD_SEGUNDO` en el otro). La primera línea
# sigue sin decir qué expediente es (R1).
INACTIVIDAD_SEGUNDO = "Es el segundo aviso que te mandamos. "

CUERPO_INACTIVIDAD = """\
{segundo}Hace {meses} meses que no hay movimientos registrados en un expediente
que seguís. Si no hacés nada, el {fecha_baja} dejaremos de seguirlo.

Lo seguís como «{alias}». El último movimiento que registramos es del {fecha_ultimo}.
{expediente}

""" + INACTIVIDAD_QUIETO + """

""" + INACTIVIDAD_QUE_HACER + """

Si querés que lo sigamos, entrá acá:
{link_seguir}"""

# El mismo aviso cuando el último día que guardamos es un pase por Archivo. «No
# registra movimientos» sería cierto y engañoso: en castellano común «archivo»
# dice que algo terminó, así que el texto niega esa lectura (Archivo es una
# oficina; el cierre lo resuelve el juez por escrito). Dice «el último día que
# registramos» porque el web service no da hora y el orden del día no es nuestro.
CUERPO_INACTIVIDAD_ARCHIVO = """\
{segundo}Hace {meses} meses que no hay movimientos registrados en un expediente
que seguís. Si no hacés nada, el {fecha_baja} dejaremos de seguirlo.

Lo seguís como «{alias}».
{expediente}

El último día que registramos, el {fecha_ultimo}, el expediente pasó por la oficina de Archivo.
Eso no quiere decir que el juicio haya terminado: es una oficina por la que
pasan los expedientes, y el cierre lo resuelve el juez en una resolución.

""" + INACTIVIDAD_QUE_HACER + """

Si querés que lo sigamos, entrá acá:
{link_seguir}"""


# Reemplazo de link, no un aviso: la persona ya sabe qué pasó, perdió la forma
# de entrar. Concatenado y no f-string entero: `{alias}` y `{link}` son del
# `.format` de más abajo y tienen que llegar vivos.
CUERPO_RENOVACION = """\
Pediste un enlace nuevo.

Es para el expediente que seguís como «{alias}».
{expediente}

Entrá acá:
{link}

Este enlace dura """ + f"{politicas.TOKEN_VISTA_DIAS} días."

# Lo que queda en la casilla al darse de alta. Lo que pesa es la salida: hasta el
# primer aviso no habría ningún enlace para dejar de recibirlos. Lleva el alias
# y, debajo, el número y el juzgado. El enlace es un token de vista sin envío
# atado: abre el expediente, que es lo que expe tiene para dar desde el primer día.
# «No te escribimos» a secas contradiría los avisos de inactividad (`CUERPO_INACTIVIDAD`), que sí escriben sin
# novedades. La misma frase en los dos canales.
BIENVENIDA_SIN_NOVEDADES = ("Si no hay novedades, no te escribimos, salvo para preguntarte, si pasan meses sin "
                            "movimiento, si querés seguir.")
CUERPO_BIENVENIDA = """\
Listo: ya estás siguiendo un expediente, bajo el nombre «{alias}».

{expediente}

Te vamos a escribir cuando haya algún movimiento nuevo. """ + BIENVENIDA_SIN_NOVEDADES + """

Para ver cómo está hoy, entrá acá:
{link}"""

# Borrar todo desde el correo: el botón de la página no borra, manda esto, y
# este enlace muestra qué se borra y lo ejecuta. Sin alias ni expediente: se
# borra todo, y el correo puede estar en una casilla que otro mira. «Recibimos
# un pedido» y no «pediste»: lo pudo pedir alguien con un reenvío.
CUERPO_BORRAR = """\
Recibimos un pedido para borrar todos tus datos.

Para confirmarlo, entrá acá:
{link}

El enlace sirve una sola vez y vale """ + f"""{politicas.HORAS_ENLACE_BORRAR} horas. Si no fuiste
vos, no hagas nada: sin ese paso no se borra nada."""

# El mensaje a quien ya estaba. No ofrece salida porque no hay nada que apagar:
# seguir un expediente incluye los avisos de edictos, y la salida es dejar de
# seguirlo. No nombra ningún expediente (R1).
# La definición de edicto que antepone el diccionario de movimientos en los dos casilleros de edictos, la de la
# bienvenida y la de este correo: «edicto» no queda sin explicar.
EDICTO_QUE_ES = "Un edicto es un aviso que publica el juzgado cuando no logra ubicar a una persona."
CUERPO_EDICTOS_YA_ESTABAS = f"""\
Ahora también te avisamos si alguno de los expedientes que seguís aparece en un
edicto.

{EDICTO_QUE_ES}"""


# Los cuerpos propios del correo. Los de arriba son la base de los dos canales:
# cada uno usa el suyo (`CUERPOS_CORREO`, `CUERPOS_TELEGRAM`) si lo tiene, y si
# no, el de arriba (BIENVENIDA, EDICTOS_YA_ESTABAS). El alias va en la primera
# línea del cuerpo (el asunto no lo lleva, R1), y la frase que precede a cada
# enlace es el nombre del botón (`CORREO_BOTONES`).
CUERPO_MOVIMIENTO_CORREO = """\
Novedad en «{alias}»

{expediente}

{ubicacion}
{lista}

{cta}{link}
"""

CUERPO_DESAPARICION_CORREO = """\
El expediente «{alias}» dejó de aparecer en la consulta pública del Poder Judicial el {fecha}.

{expediente}

Puede haber pasado a otro sistema que todavía no podemos consultar, haber pasado a ser reservado, o ser una falla técnica. Que no aparezca no quiere decir que el juicio haya terminado. No lo damos de baja: si vuelve a aparecer, seguimos avisándote.

Para saber qué pasó, consultá en el juzgado.

{juzgado}

""" + DEFENSORIA_CORREO + """

{audiencias}

""" + DEJO_DE_VERSE_PREGUNTAR + """

Ver lo último que registramos:
{link}"""


def juzgado_de_la_desaparicion(ficha):
    """La ficha del juzgado en el correo de la desaparición, con el rótulo de la página
    (`DESAPARECIDO_JUZGADO`): es la última sede que registramos y no sabemos si sigue ahí. Sin ficha, vacío."""
    return f"{DESAPARECIDO_JUZGADO}\n{ficha}" if ficha else ""

CUERPO_RESERVA_CORREO = """\
El expediente «{alias}» pasó a ser reservado: ya no se puede consultar en la web del Poder Judicial, así que no podemos avisarte de sus movimientos.

{expediente}

""" + RESERVA_QUE_ES + """

No lo damos de baja: si vuelve a estar disponible, retomamos los avisos.

{audiencias}

""" + DEJO_DE_VERSE_PREGUNTAR + """

""" + RESERVA_QUE_HACER + "\n" + AYUDA_GRATUITA_CORREO + """

{juzgado}"""

CUERPO_INACTIVIDAD_CORREO = """\
{segundo}Hace {meses} meses que no hay movimientos en el expediente «{alias}». El último que registramos es del {fecha_ultimo}. Si no hacés nada, el {fecha_baja} dejamos de seguirlo.

{expediente}

""" + INACTIVIDAD_QUIETO + """

""" + INACTIVIDAD_QUE_HACER + """

Seguir recibiendo avisos:
{link_seguir}"""

CUERPO_INACTIVIDAD_ARCHIVO_CORREO = """\
{segundo}Hace {meses} meses que no hay movimientos en el expediente «{alias}». Si no hacés nada, el {fecha_baja} dejamos de seguirlo.

{expediente}

El {fecha_ultimo}, el último día que registramos, pasó por la oficina de Archivo: eso no quiere decir que el juicio haya terminado, lo resuelve el juez.

""" + INACTIVIDAD_QUE_HACER + """

Seguir recibiendo avisos:
{link_seguir}"""

# Solo sale desde la página de un enlace vencido (`/v/<token>/renovar`), así que «venció» es cierto siempre.
CUERPO_RENOVACION_CORREO = """\
El enlace anterior venció. Tu seguimiento sigue igual.

Este es tu nuevo enlace para ver el expediente «{alias}».

{expediente}

Ver mi expediente:
{link}

Dura """ + f"{politicas.TOKEN_VISTA_DIAS} días."

CUERPO_BORRAR_CORREO = """\
Recibimos un pedido para borrar todos tus datos.

Se borran los expedientes que seguís con este correo, tu dirección y el nombre
que buscamos en los edictos si pediste esa búsqueda. Dejarás de recibir avisos,
y no se puede deshacer. Tu juicio sigue igual.

Para confirmarlo:
{link}

El enlace sirve una vez y dura """ + f"""{politicas.HORAS_ENLACE_BORRAR} horas. Si no fuiste vos, no hagas nada: sin confirmar, no se borra nada."""

CUERPOS_CORREO = {
    MOVIMIENTO: CUERPO_MOVIMIENTO_CORREO,
    BORRAR: CUERPO_BORRAR_CORREO,
    RENOVACION: CUERPO_RENOVACION_CORREO,
    DESAPARICION: CUERPO_DESAPARICION_CORREO,
    RESERVA: CUERPO_RESERVA_CORREO,
    INACTIVIDAD: CUERPO_INACTIVIDAD_CORREO,
    INACTIVIDAD_ARCHIVO: CUERPO_INACTIVIDAD_ARCHIVO_CORREO,
}

CUERPOS = {
    MOVIMIENTO: CUERPO_MOVIMIENTO,
    BIENVENIDA: CUERPO_BIENVENIDA,
    BORRAR: CUERPO_BORRAR,
    RENOVACION: CUERPO_RENOVACION,
    DESAPARICION: CUERPO_DESAPARICION,
    RESERVA: CUERPO_RESERVA,
    INACTIVIDAD: CUERPO_INACTIVIDAD,
    INACTIVIDAD_ARCHIVO: CUERPO_INACTIVIDAD_ARCHIVO,
    EDICTOS_YA_ESTABAS: CUERPO_EDICTOS_YA_ESTABAS,
}

# Telegram no escribe la dirección: un lector de pantalla deletrearía el token.
# Son los cuerpos de arriba con la frase de la dirección apuntando al botón, por
# reemplazo: si la frase cambia en el cuerpo y no se encuentra, el import revienta.
_A_BOTON = (
    (DESAPARICION, "Lo último que registramos:\n{link}", "Lo último que registramos lo ves en el botón de abajo."),
    (INACTIVIDAD, "Si querés que lo sigamos, entrá acá:\n{link_seguir}", "Si querés que lo sigamos, tocá el botón de abajo."),
    (INACTIVIDAD_ARCHIVO, "Si querés que lo sigamos, entrá acá:\n{link_seguir}", "Si querés que lo sigamos, tocá el botón de abajo."),
    (RENOVACION, "Entrá acá:\n{link}", "Entrá con el botón de abajo."),
)
CUERPOS_TELEGRAM = {}
for _motivo, _antes, _despues in _A_BOTON:
    assert _antes in CUERPOS[_motivo], (_motivo, _antes)
    CUERPOS_TELEGRAM[_motivo] = CUERPOS[_motivo].replace(_antes, _despues)
# La bienvenida de Telegram no lleva el alias en la primera línea: es la vista
# previa de la notificación (R1).
CUERPOS_TELEGRAM[BIENVENIDA] = """\
Listo: ya estás siguiendo tu expediente.

Lo seguís como «{alias}».
{expediente}

Te escribiremos cuando haya un movimiento nuevo. """ + BIENVENIDA_SIN_NOVEDADES + """

Para ver cómo está hoy, entrá acá:
{link}"""
BOTON_VER_ULTIMO_REGISTRO = "Ver lo último que registramos"
BOTON_SEGUIR_EXPEDIENTE = "Seguir este expediente"
BOTON_ABRIR_EXPEDIENTE = "Abrir el expediente"
BOTON_DEL_MOTIVO = {DESAPARICION: BOTON_VER_ULTIMO_REGISTRO, INACTIVIDAD: BOTON_SEGUIR_EXPEDIENTE,
                    INACTIVIDAD_ARCHIVO: BOTON_SEGUIR_EXPEDIENTE, RENOVACION: BOTON_ABRIR_EXPEDIENTE}


# ---------------------------------------------------------------------------
# Página de detalle
# ---------------------------------------------------------------------------

# Token de vista vencido. No es un error, es un trámite.
LINK_VENCIDO_TITULO = "Este enlace ya venció"
LINK_VENCIDO = f"""\
Los enlaces de los avisos duran {politicas.TOKEN_VISTA_DIAS} días. Podemos mandarte uno nuevo por el mismo
canal donde lo recibiste."""
LINK_VENCIDO_BOTON = "Mandame un enlace nuevo"

# El enlace nuevo sale
# por el destino de la cuenta, que puede ser Telegram, como el de edictos (`EDICTOS_ENLACE_NUEVO`).
RENOVACION_PEDIDA_TITULO = "Listo, te lo mandamos"
RENOVACION_PEDIDA = """\
Te mandamos un enlace nuevo por el mismo canal donde recibís los avisos. Puede
demorar unos minutos."""

# Dice dónde buscar en los dos canales aunque el alta por correo esté cerrada: no ofrece elegir el correo, le dice
# dónde mirar a quien ya recibe avisos por ahí.
RENOVACION_TOPE_TITULO = "Ya te mandamos varios enlaces para este aviso"
RENOVACION_TOPE = """\
Buscá el último mensaje que te mandamos: en Telegram, en el chat con el bot;
por correo, en tu casilla y también en la carpeta de spam. Si no lo encontrás,
dejá de seguir el expediente y volvé a anotarlo, por el mismo camino que la
primera vez."""

# La página muestra el lote del aviso que abriste; el estado actual está a un
# clic, y cada uno dice cuál es.
VER_ESTADO_ACTUAL = "Ver estado actual del expediente"
# La salida nuestra, al pie y como único botón lleno. `VER_ESTADO_ACTUAL` queda
# para la página de decretos, que lo usa para volver cuando no hay aviso.
VER_EXPEDIENTE_COMPLETO = "Ver el expediente completo"
# El desplegable del juzgado es corto: comparte renglón con su nombre.
JUZGADO_MAS_INFO = "Datos del juzgado"
# La página del expediente: arriba «Lo nuevo», una tarjeta por resolución y un solo recorrido de oficinas.
LO_NUEVO_TITULO = "Lo nuevo"
LO_NUEVO_RESOLUCION = "Resolución del {fecha}"
LO_NUEVO_EDICTO = "Edicto del {fecha}"
LO_NUEVO_AUDIENCIA = "Audiencia:"
LO_NUEVO_ESTA_EN = "Está en:"
RESOLUCION_ENCABEZADO = "Resolución nº {numero} del {fecha}"
RESOLUCION_LEER_ENTERA = "Leer la resolución entera"
RESOLUCION_LEER_MENOS = "Mostrar menos"
RECORRIDO_TITULO = "Por dónde pasó"
# El botón «Copiar». Los `NOMBRE` son el nombre accesible y empiezan con lo que se ve; los `TITULO` son la primera
# línea de lo copiado, que dice qué es. Ninguno lleva el número del expediente.
COPIAR_BOTON = "Copiar"
COPIAR_LISTO = "Copiado"
COPIAR_A_MANO = "Seleccionado: copialo a mano"
COPIAR_NOMBRE_RESOLUCION = "Copiar la resolución nº {numero}"
COPIAR_NOMBRE_RESOLUCION_SIN_NUMERO = "Copiar la resolución del {fecha}"
COPIAR_TITULO_RESOLUCION_SIN_FECHA = "Resolución nº {numero}"
COPIAR_NOMBRE_EXPLICACION = "Copiar la explicación de la resolución nº {numero}"
COPIAR_TITULO_EXPLICACION = "Explicación de la resolución nº {numero} del {fecha}"
COPIAR_TITULO_EXPLICACION_SIN_FECHA = "Explicación de la resolución nº {numero}"
COPIAR_NOMBRE_EDICTO = "Copiar el edicto"
COPIAR_NOMBRE_EDICTO_N = "Copiar el edicto {n}"
COPIAR_TITULO_EDICTO = "Edicto del sitio de edictos del Poder Judicial"
COPIAR_NOMBRE_AUDIENCIA = "Copiar la audiencia"
COPIAR_TITULO_AUDIENCIA = "Audiencia del {cuando}"
COPIAR_NOMBRE_JUZGADO = "Copiar los datos del juzgado"
COPIAR_TITULO_JUZGADO = "Datos del juzgado"
COPIAR_NOMBRE_RECORRIDO = "Copiar por dónde pasó"
COPIAR_TITULO_RECORRIDO = "Por dónde pasó el expediente"
AUDIENCIA_CORTA_CON_HORA = "{fecha} a las {hora}"
CONSULTADO_AL_PIE = "Datos del Poder Judicial consultados el {fecha} a las {hora}."
SIN_CONSULTAR_DESDE = ("No pudimos consultar el Poder Judicial desde el {fecha} a las {hora}: lo que ves puede estar "
                       "desactualizado.")
# Solo con la suscripción activa: de lo que la persona dejó de seguir el worker no consulta nada.
SIN_CONSULTAR_SEGUIMOS = "Seguimos intentando."


def audiencia_corta(aud):
    """El día y la hora de una audiencia en una línea, o solo el día si no se pudo leer la hora."""
    dia = fechas.larga(aud["fecha"])
    if aud["hora"] is None:
        return dia
    return AUDIENCIA_CORTA_CON_HORA.format(fecha=dia, hora=aud["hora"].strftime("%H:%M"))


def consultado_al_pie(cuando):
    """La hora de la última consulta buena, para el pie de la página; vacío si no consta."""
    if cuando is None:
        return ""
    import politicas
    local = cuando.astimezone(politicas.TZ)
    return CONSULTADO_AL_PIE.format(fecha=fechas.dia_y_mes(local), hora=f"{local:%H:%M}")


def sin_consultar_desde(cuando, siguiendo):
    """El aviso de arriba cuando hace más de un día que no se puede consultar, con el día y la hora de la última vez."""
    import politicas
    local = cuando.astimezone(politicas.TZ)
    aviso = SIN_CONSULTAR_DESDE.format(fecha=fechas.corta(local), hora=f"{local:%H:%M}")
    return f"{aviso} {SIN_CONSULTAR_SEGUIMOS}" if siguiendo else aviso
# La línea de estado, una línea de la ficha: dónde está y desde cuándo, con el rótulo al
# principio, que sirve para las dos formas de abajo: «Último movimiento: Despacho, desde el …» No dice
# «activo» ni «cerrado»: eso es estado procesal y el ruteo no lo tiene.
ESTADO_ROTULO = "Último movimiento:"
ESTADO_UNA_OFICINA = "{oficina}, desde el {fecha}."
# El mismo hecho cuando no hay una oficina sola sino el recorrido de un día: la
# fecha y por dónde pasó. Lleva el mismo rótulo de arriba.
# No hay una tercera redacción, sin fecha: dos redacciones del mismo hecho son
# dos hechos.
ESTADO_PASO = "El {fecha} pasó {recorrido}"
# La banda del hallazgo, **solo el día en que se encontró**. Al día siguiente el edicto queda en la
# historia, que es donde vive.
# Sin enlace: con dos edictos, un enlace a uno solo mentiría. El enlace vive en la
# tarjeta de cada edicto, y con varios la banda dice cuántos (cuenta edictos, no
# apariciones).
FICHA_EDICTO_HOY = "Hoy encontramos un edicto de este expediente."
FICHA_EDICTOS_HOY = "Hoy encontramos {n} edictos de este expediente."
# El «no encontramos» por IUE no se manda después del alta (llega sin pedirlo y
# parece un error): se dice una vez acá. Solo con la búsqueda hacia atrás hecha
# y ningún aviso con publicaciones (`bot.repositorio.sin_edictos_tras_buscar`): antes
# de buscar, o con un edicto sin huellas que la historia no muestra, sería falso. Con
# nuestro sujeto, nunca «no hay».
FICHA_SIN_EDICTOS = "No encontramos edictos publicados de este expediente."
# La fecha del aviso vive en el título del bloque de cierre.
VOLVER_AL_AVISO = "Volver al aviso"

# Una salida al final de cada página que no es el expediente: quien llegó
# buscando ayuda no puede quedar en una pantalla sin salida.
VOLVER_AL_EXPEDIENTE = "Volver al expediente"
# Debajo de la carátula, solo si trae «C/» (la abreviatura de «contra» que usa el Poder Judicial entre las partes):
# quien llega por primera vez no la entiende. La carátula no se toca: es tal como la da el Poder Judicial.
CARATULA_CONTRA = "«C/» quiere decir «contra»."
_RE_CONTRA = re.compile(r"(?<![A-Za-zÁÉÍÓÚÑáéíóúñ/])C/(?!/)", re.IGNORECASE)


def ayuda_caratula(caratula):
    """`CARATULA_CONTRA` si la carátula trae «C/» suelto (no dentro de otra palabra ni de una dirección), y si no vacío."""
    return CARATULA_CONTRA if caratula and _RE_CONTRA.search(caratula) else ""


# Desde la confirmación de un recordatorio de audiencia: el enlace vuelve a la página del enlace, que puede ser una
# resolución y no el expediente entero («Volver al expediente» llevaba a otra cosa).
VOLVER = "Volver"

LINK_INVALIDO_TITULO = "No encontramos este enlace"
# Llega por más de una causa, y las nombra en una frase, sin lista: un
# enlace que no existe es uno incompleto o uno de quien borró todo, porque un
# token solo se va con la cascada de `borrar_todo`. Dar de baja un expediente NO
# lo invalida (`dar_de_baja` pone `activa = false` y `resolver` no lo mira), y un
# aviso viejo tampoco: ese da `LINK_VENCIDO`, con el botón para pedir otro. Por
# eso no dice «abrilo de nuevo desde el mensaje» (lo acaba de abrir de ahí y
# asusta) y dice dónde está lo de hoy.
LINK_INVALIDO = """\
Puede ser que la dirección haya quedado cortada, o que hayas borrado tus datos:
al borrarlos, sus enlaces dejan de funcionar. Lo que seguís hoy está en el
último aviso que te mandamos; en Telegram, también con /expedientes. Si la
dirección quedó cortada, probá de nuevo copiándola entera."""
# `/borrar/<token>`: quien llega acá quería borrar sus datos, y lo que
# necesita saber es si se borraron. El token de borrar solo se va con
# `borrar_todo` (el POST de esta misma ruta, o `/borrar_todo` en Telegram), así
# que si lo usó, se borró. La salida es la de `BORRAR_VENCIDO`: el enlace de
# baja de cualquier correo no vence y ofrece borrar todo.
BORRAR_ENLACE_INVALIDO = """\
Este enlace ya no sirve. Si lo usaste para borrar tus datos, ya están
borrados. Si no, abrí el último correo que te mandamos: al final trae el enlace
para dejar de recibir avisos, y desde ahí podés borrar todo."""
# El del alta tiene su propio texto: el pedido pudo haberse confirmado,
# descartado o vencido, y hoy no se distingue; también sirve para el doble toque.
# La página no puede saber cuál fue (el token se borró), así que dice cómo
# saberlo: la bienvenida sale con cada alta nueva. El asunto sale de
# `ASUNTOS`, que es el que manda el correo.
ALTA_LINK_INVALIDO = f"""\
Este enlace ya se usó o no está completo. Si ya tocaste «Sí», ya
quedó hecho: en tu correo hay uno nuestro con el asunto «{ASUNTOS[BIENVENIDA]}».

Si no, probá abrirlo de nuevo desde el correo, o copiando la dirección entera."""
# La 404 de una dirección que no es de ninguna página: debajo del título,
# las dos formas de empezar, con las mismas llaves que las puertas de la portada.
NO_ENCONTRADA_EMPEZAR = "Si querías empezar, podés hacerlo desde acá:"

# El WS del PJ no contestó. La persona no puede hacer nada con un timeout, y
# un error técnico la deja creyendo que el problema es suyo.
RESOLUCION_NO_DISPONIBLE = (
    "La resolución no está disponible en este momento. Volvé a entrar más "
    "tarde con este mismo enlace."
)

# El WS devolvió ":: DECRETO RESERVADO::".
DECRETO_RESERVADO = """\
Hay una resolución del juzgado, pero tiene reserva y no se puede consultar por
internet. En el juzgado te pueden dar más información, y también tu abogado si
tenés uno."""

# El buscador del PJ es un formulario POST: un GET devuelve un fragmento sin
# `<html>`, así que va un formulario nuestro que hace POST al de ellos. Si el PJ
# agrega CSRF, el botón deja de andar: un test consulta el sitio real (se saltea
# sin red) para que la ruptura se vea en el momento.
PJ_BUSCADOR = "https://expedientes.poderjudicial.gub.uy/Consulta.php"
# La dirección de un decreto en el sistema del PJ. A diferencia del buscador,
# recibe el decreto y la IUE por la dirección, así que el botón lleva al decreto.
PJ_DECRETO = "https://expedientes.poderjudicial.gub.uy/VerDecreto.php"
PJ_VER_DECRETO = "Ver esta resolución en el Poder Judicial"
# El enlace al Poder Judicial es de texto: un solo botón lleno por página, el
# nuestro. Es un `form` porque el buscador del PJ es POST: con un `<a>` la
# persona caería en la portada y tendría que tipear el número de nuevo. No dice
# que abre otra pestaña porque no la abre (`_boton_pj.html`).
# "Ver en" y no "Verificar en": el botón abre el expediente; qué hace la persona
# con eso no lo dice el botón. Es el mismo rótulo en las páginas y en el bot,
# porque el destino es el mismo. Ningún enlace del bot lleva flecha: lo que dice
# a dónde va es su rótulo, y las flechas que quedan separan oficinas de un
# recorrido (`test_ningun_enlace_del_bot_lleva_flecha`).
PJ_VERIFICAR = "Ver en el sitio del Poder Judicial"

# El pie de las páginas con token, debajo del texto del pie. Es cuándo se armó la página, no cuándo miramos el
# Poder Judicial (eso es `FICHA_CONSULTADO`, arriba): con «Página actualizada» al pie y «La última revisión» arriba, una
# usuaria nueva leyó dos horas que se contradecían. Dice lo que pasó del lado de la persona.
PAGINA_GENERADA = "Abriste esta página el {fecha}"


# No presenta la defensoría como opción universal: tiene requisitos de acceso, y
# mandar a alguien a una puerta que le van a cerrar es peor que no decir nada.
# Por eso dice que atienden sin costo, que es lo que consta. Va como una nota de
# una línea (`.nota-abogado`) que nombra a quién consultar.
PIE_PAGINA = (f"Para saber qué significa y qué pasos seguir, consultá con un abogado. "
              f"Si no tenés uno, {DEFENSORIA}.")

MAS_DIAS = "Hay {n} días más con movimientos en este expediente."
VER_MAS_DIAS = "Ver movimientos anteriores"
# «Posteriores» lleva a la página anterior en el orden de lectura, la más
# reciente: el nombre habla de los movimientos, no de la página.
VER_DIAS_POSTERIORES = "Ver movimientos posteriores"
# De la segunda página en adelante, arriba de los días, qué tramo se está viendo y un salto a lo más reciente.
# Sin esto, en el teléfono la página del medio empieza igual que la primera y «posteriores» vuelve de a diez días.
TRAMO_HISTORIA = "Estás viendo los movimientos del {desde} al {hasta}, del más nuevo al más viejo."
TRAMO_HISTORIA_UN_DIA = "Estás viendo los movimientos del {fecha}."
VER_LO_MAS_RECIENTE = "Ir a los movimientos más recientes"


def tramo_historia(mas_viejo, mas_nuevo):
    """La línea del tramo con las dos fechas ya escritas (dd/mm/aaaa). Con un solo día, una sola fecha."""
    if mas_viejo == mas_nuevo:
        return TRAMO_HISTORIA_UN_DIA.format(fecha=mas_nuevo)
    return TRAMO_HISTORIA.format(desde=mas_viejo, hasta=mas_nuevo)

# El glosario va plegado debajo de todo: las palabras subrayadas del texto y las oficinas del recorrido
# llevan a su definición y la abren.
GLOSARIO_TITULO = "¿Qué significan las palabras subrayadas?"
# El botón de la definición que se abre debajo de la palabra.
GLOSARIO_CERRAR = "Cerrar"

# --- Baja -------------------------------------------------------------------
# Dos pasos. El GET del link del cuerpo solo muestra el botón y no ejecuta
# nada, así un escáner de correo que hace GET no da de baja a nadie. El POST
# ejecuta, y es el mismo que usa List-Unsubscribe-Post, o sea que desde el
# cliente de mail sigue siendo un clic sin pantalla intermedia.
BAJA_TITULO = "¿Dejamos de seguir este expediente?"
BAJA_CUERPO = """\
Dejaremos de seguir este expediente y no te llegarán más avisos. Los
otros que sigas quedan igual."""
# Quien llega desde el enlace de baja de un correo (que lleva el número en el cuerpo, no en el asunto)
# y sigue más de uno tiene que saber cuál está dando de baja.
BAJA_QUE_EXPEDIENTE = "Es el que seguís como «{alias}» ({iue})."
BAJA_BOTON = "Sí, dejá de seguirlo"
# La salida sin hacer nada, al lado del botón: lleva a la portada, porque el token de la baja no abre el expediente.
BAJA_NO = "No, dejalo como está"

BAJA_HECHA_TITULO = "Listo, dejamos de seguirlo"
# La vuelta, por canal. Con el alta por correo cerrada, solo la mitad de
# Telegram: la web todavía no da de alta, y la página no puede mandar a hacer lo que no se puede.
BAJA_HECHA = """\
Ya no te llegarán avisos de este expediente. Los otros que sigas quedan
igual.

""" + ("Si más adelante querés volver a seguirlo: en Telegram, mandale el número al bot; por correo, cargalo en "
       "expe.com.uy." if politicas.ALTA_WEB_ACTIVA else
       "Si más adelante querés volver a seguirlo, en Telegram mandale el número al bot.")

# La misma página para una cuenta sin Telegram: solo su camino de vuelta (ningún Telegram en una pantalla de correo).
BAJA_HECHA_CORREO = (BAJA_HECHA.split("\n\n")[0] + "\n\nSi más adelante querés volver a seguirlo, cargalo en expe.com.uy.")

# Borrar todo desde el correo, en la página de la baja, que es donde llega quien
# se dio de alta por correo y quiere irse (en Telegram está /borrar_todo). El
# botón no borra: manda un correo que confirma, y el texto lo dice antes.
BORRAR_OFERTA_TITULO = "¿Querés que borremos todos tus datos?"
BORRAR_OFERTA = """\
Dejar de seguir este expediente no borra tu dirección ni los otros expedientes
que seguís. Si querés que borremos todo, te mandaremos un correo para que lo
confirmes."""
BORRAR_OFERTA_BOTON = "Quiero borrar todo"

BORRAR_PEDIDO_TITULO = "Revisá tu correo"
BORRAR_PEDIDO = """\
Te llegará un correo con un enlace para confirmar, a la misma dirección donde
recibís los avisos. Puede demorar unos minutos. Hasta que lo confirmes, no se
borra nada."""
BORRAR_TOPE_TITULO = "Ya te mandamos varios correos para confirmar"
BORRAR_TOPE = f"""\
Buscá el último en tu casilla. Mandamos
hasta {politicas.MAX_PEDIDOS_BORRAR_DIA} por día; si no te llegó ninguno, probá
mañana."""
# Sin una dirección de correo verificada no hay dónde confirmar: puede estar
# rebotando. Lo único que queda, si usa Telegram, es el comando.
BORRAR_SIN_CORREO_TITULO = "No podemos mandarte el correo para confirmar"
BORRAR_SIN_CORREO = """\
No tenemos una dirección de correo que funcione para mandarte la
confirmación. Si usás expe por Telegram, ahí podés borrar todo con
/borrar_todo."""

# Lo que pasa con el juicio cuando se borra todo, igual en la página y en Telegram: borrar todo se puede leer como
# borrar el juicio. Va en una línea con lo que no tiene vuelta, en pocas palabras (la
# confirmación larga asustaba). No dice qué pasa con las notificaciones del juzgado ni con los plazos, que son un
# efecto procesal y esperan al responsable.
BORRAR_EL_JUICIO_SIGUE = "No se puede deshacer. Tu juicio sigue igual: solo dejás de recibir avisos."
# Las audiencias que vienen, con el alias, la fecha y la hora (`audiencias_lineas`, con el número y sin texto: R2, R7), para
# que se las anote: después de borrar no hay recordatorio, y si una resolución nueva la cambia no se entera por acá.
# Los derechos de la Ley 18.331 y dónde reclamar, con el texto aprobado de /privacidad. La
# confirmación de borrar todo no repite el párrafo: lo nombra con un enlace a esa página (`BORRAR_TUS_DERECHOS`).
DERECHOS_LEY_DATOS = ("La Ley 18.331 de protección de datos personales te da derecho a saber qué datos tenemos tuyos, a corregirlos, "
                      "a actualizarlos y a pedir que los borremos. No cobramos nada por ninguno de estos pedidos.")
DERECHOS_RECLAMO_URCDP = ("Si no te contestamos o no estás de acuerdo con la respuesta, podés reclamar ante la Unidad Reguladora "
                          "y de Control de Datos Personales (URCDP), el organismo del Estado que controla esto.")
# Una sola línea en la confirmación de borrar todo (web y Telegram), con el enlace a /privacidad, donde está el párrafo
# entero. El rótulo es el enlace; sin URL base va sin enlace y dice dónde está.
BORRAR_TUS_DERECHOS = "Tus derechos sobre tus datos"
BORRAR_TUS_DERECHOS_SIN_ENLACE = "Tus derechos sobre tus datos están en nuestra página web, en «Privacidad»."


def borrar_tus_derechos(enlace=None):
    """La línea de los derechos en la confirmación de borrar todo en Telegram: el rótulo es el enlace a /privacidad
    (como `privacidad`); sin URL base, dice dónde está en vez de un enlace que no lleva a ningún lado."""
    if not enlace:
        return BORRAR_TUS_DERECHOS_SIN_ENLACE
    import marcado
    return marcado.armar("{enlace}.", enlace=marcado.enlace(BORRAR_TUS_DERECHOS, enlace))
BORRAR_AUDIENCIAS_TITULO = "Las audiencias que tenemos registradas"
BORRAR_AUDIENCIAS_PIE = ("Anotalas: después de borrar no te las recordamos, y si alguna cambia no te avisamos. "
                         "Confirmalas con tu abogado o en el juzgado.")


def borrar_audiencias(filas):
    """El bloque de las audiencias que vienen en la confirmación de Telegram, con el renglón en blanco antes, o vacío."""
    if not filas:
        return ""
    return ("\n\n" + BORRAR_AUDIENCIAS_TITULO + ":\n" + "\n".join(VINETA + linea for linea in audiencias_lineas(filas))
            + "\n\n" + BORRAR_AUDIENCIAS_PIE)


BORRAR_TITULO = "¿Borramos todos tus datos?"
# La misma verdad que en /borrar_todo, del otro lado.
BORRAR_ESTA_CUENTA = """\
Esto borra lo que anotaste con este correo. Si también usás expe por
Telegram, eso es otra cuenta: se borra allá, con /borrar_todo."""
# Lo mismo que dice /borrar_todo en Telegram, sin la lista por expediente: acá
# la persona entró desde un correo y no hace falta nombrarlos para confirmar.
BORRAR_CUERPO = """\
Borraremos los expedientes que seguís con este correo, tu dirección de correo
y el nombre que buscamos en los edictos si pediste esa búsqueda. Los enlaces de
los correos que ya recibiste dejarán de funcionar.

""" + BORRAR_ESTA_CUENTA + """

""" + BORRAR_EL_JUICIO_SIGUE
# Los expedientes con su número, antes del botón, para que la persona se los
# guarde: después de borrar no hay dónde verlos, y sin el número no puede
# preguntar en el juzgado. La página cuelga del token del correo, así que la IUE
# sí va (y la carátula nunca: no la guardamos).
BORRAR_EXPEDIENTES_TITULO = "Antes de borrar, anotá el número de tus expedientes"
BORRAR_EXPEDIENTES_POR_QUE = ("Con ese número y tu cédula podés preguntar en el juzgado cómo sigue tu juicio. "
                              "Después de borrar no te lo podemos mostrar.")
BORRAR_EXPEDIENTE_ITEM = "«{alias}»: {iue}"
BORRAR_BOTON = "Sí, borrá todo"
# Al lado, la salida que no borra nada. En esta página la salida va llena y el botón que borra solo con borde: es lo
# único que no tiene vuelta, y no puede verse igual que cualquier otro paso.
BORRAR_NO = "No, no borres nada"
# La página a la que lleva «No, no borres nada».
BORRAR_NO_HECHO_TITULO = "No borramos nada."
BORRAR_NO_HECHO = "Tu cuenta sigue como estaba."
# Lo que nombra es lo que borra `bot_repo.borrar_todo` por cascada: las suscripciones, los seguimientos y búsquedas de
# edictos, y los destinos. El texto del documento de los 21 se parte en el título y el cuerpo de la página.
BORRAR_HECHO_TITULO = "Borramos todo: tus expedientes, tus búsquedas y tu contacto."
BORRAR_HECHO = "Desde ahora no vas a recibir avisos de expe. Si volvés a escribirnos, empezás de cero."
BORRAR_VENCIDO_TITULO = "Este enlace ya no sirve"
BORRAR_VENCIDO = f"""\
El enlace para confirmar sirve una sola vez y vale {politicas.HORAS_ENLACE_BORRAR} horas. No borramos
nada. Si todavía querés borrar todo, pedilo de nuevo desde el enlace para
dejar de recibir avisos que viene al final de nuestros correos."""

# --- Seguir -----------------------------------------------------------------
# Un solo uso. Si un prefetch lo consume, la acción que ejecuta es justo la
# que la persona quería, así que al entrar se le muestra igual el resultado.
SEGUIR_HECHO_TITULO = "Listo, lo seguimos mirando"
SEGUIR_HECHO = """\
Te avisaremos cuando el expediente se mueva."""

SEGUIR_VENCIDO_TITULO = "Este expediente ya no lo estamos siguiendo"
# La mitad del correo, como en `BAJA_HECHA`, sale con el alta por correo.
SEGUIR_VENCIDO = """\
Como ya pasó la fecha límite que te avisamos, dejamos de seguir este expediente.

""" + ("Si querés volver a seguirlo, anotalo de nuevo por el mismo camino que la primera vez: en Telegram, "
       "mandándole el número al bot; por correo, desde expe.com.uy." if politicas.ALTA_WEB_ACTIVA else
       "Si querés volver a seguirlo, anotalo de nuevo: en Telegram, mandándole el número al bot.")


# ---------------------------------------------------------------------------
# Armado
# ---------------------------------------------------------------------------

def _un_renglon_entre_bloques(cuerpo):
    """Colapsa los renglones vacíos de más.

    Los cuerpos arman bloques opcionales (la ubicación, la lista de días), y un
    bloque vacío deja sus saltos de línea: tres renglones en blanco en el medio
    se leen como un mensaje mal terminado. `strip` solo toca las puntas.
    """
    import re
    return re.sub(r"\n{3,}", "\n\n", cuerpo)


# Los bloques que pueden faltar: sin datos de la sede, la reserva sale sin el juzgado; y quien arma un aviso sin el
# número lo arma como antes, sin el renglón.
_DATOS_OPCIONALES = {**{m: {"expediente": ""} for m in (MOVIMIENTO, INACTIVIDAD, INACTIVIDAD_ARCHIVO,
                                                        RENOVACION, BIENVENIDA)},
                     **{m: {"juzgado": "", "expediente": ""} for m in (RESERVA, DESAPARICION)}}


def armar(motivo, link_baja, canal="email", enlace_cuenta=None, **datos):
    """Devuelve (asunto, cuerpo en texto plano).

    El pie sale de `PIE_POR_CANAL` y NO es un booleano: no se puede pedir "sin
    pie", se pasa el canal. Un canal que no esté en el diccionario revienta
    acá, que es lo que se quiere: agregar un canal obliga a decidir qué pie
    lleva, en vez de quedarse con el que venía por defecto.
    """
    if motivo not in CUERPOS:
        raise ValueError(f"motivo desconocido: {motivo!r}")
    datos = {**_DATOS_OPCIONALES.get(motivo, {}), **datos}
    if canal not in PIE_POR_CANAL:
        raise ValueError(f"canal sin pie definido: {canal!r}")
    # `link_baja=None` es el canal con botones: la baja es un botón, no texto.
    if canal == "telegram":
        # Telegram va como HTML (`marcado.py`): la plantilla y todo dato no marcado
        # se escapan. El resultado se vuelve a envolver en `Marcado` porque una
        # operación de `str` le pierde la marca y el canal lo escaparía otra vez.
        cuerpo = marcado.Marcado(_un_renglon_entre_bloques(
            marcado.armar(CUERPOS_TELEGRAM.get(motivo, CUERPOS[motivo]), **datos).strip()))
        partes = [cuerpo, PIE_POR_CANAL[canal]]
        if link_baja:
            partes.append(BAJA.format(link_baja=link_baja))
        return ASUNTOS[motivo], marcado.unir("\n\n", [p for p in partes if p])
    partes = [_un_renglon_entre_bloques(CUERPOS_CORREO.get(motivo, CUERPOS[motivo]).format(**datos).strip()),
              FIRMA_CORREO,
              # El aviso de un movimiento y la bienvenida llevan «Menos avisos», que en Telegram es un botón del aviso y un
              # comando que la bienvenida nombra: por correo abre la página de la cuenta, donde se elige. La línea de la cuenta va antes del pie fijo, solo si quien arma la pasa.
              CORREO_MENOS_AVISOS.format(enlace=enlace_cuenta) if enlace_cuenta and motivo in (MOVIMIENTO, BIENVENIDA) else "",
              CUENTA_PIE.format(enlace=enlace_cuenta) if enlace_cuenta else "",
              PIE_POR_CANAL[canal]]
    if link_baja:
        partes.append(BAJA.format(link_baja=link_baja))
    # Sin el filtro, un pie vacío deja dos saltos de línea de más al final.
    return ASUNTOS[motivo], "\n\n".join(p for p in partes if p)


# ---------------------------------------------------------------------------
# Bot
# ---------------------------------------------------------------------------
# Sin conversación libre: cualquier cosa que no sea un comando exacto contesta la
# ayuda. Si el bot conversa, la gente le pregunta qué hacer con su caso, y
# contestar sería asesoramiento legal; esquivar con una genérica suena a que
# entendió y no ayuda.

# Los abogados que figuran, sin decir de qué lado es cada uno: el mapeo de los
# campos `abogado_actor` y `abogado_demandante` no está confirmado y en un
# expediente real se vieron invertidos. Mostrar al de la contraparte como propio
# es el error caro, y lo útil (que figura un abogado) no depende del lado.
BOT_ABOGADO = "Abogado que figura en el expediente: {nombres}"
BOT_ABOGADOS = "Abogados que figuran en el expediente: {nombres}"

# ---------------------------------------------------------------------------
# Edictos: el mensaje y la página del resultado
# El mensaje no dice de qué se trata (R1): aparece en la pantalla bloqueada de
# alguien que puede convivir con otra persona, así que no lleva el nombre, el
# juzgado ni el número. Lo que distingue un homónimo va en la página, detrás del
# token. El de un expediente seguido sí lleva el número y el juzgado, en el cuerpo
# y nunca en la primera línea. Tampoco se lee vacío: dice qué hacer y que es algo que la persona pidió.

# El aviso de fin de búsqueda: la primera línea es la respuesta, distinta si
# encontró o no, y dice «edicto» porque sin la palabra el mensaje sin
# coincidencias no se entiende. Lo que identifica (nombre, juzgado, número) vive
# en la página (R1). La lupa marca estructura: un ícono de alarma le pondría
# urgencia al «no encontramos». Los emojis permitidos están al final del archivo.
EDICTOS_FIN_ENCONTRADO = "🔎 Encontramos el nombre que buscabas en un edicto."
# Sin el nombre y sin la lupa, con la ventana adentro (`en_la_ventana`, de
# `politicas.MESES_NOMBRE_EDICTOS`). Siempre
# «no encontramos», con nuestro sujeto, nunca «no hay»: leemos solo la publicación
# del Poder Judicial, y un edicto también sale en el Diario Oficial.
EDICTOS_FIN_SIN_COINCIDENCIAS = "No encontramos edictos con ese nombre {ventana}."
EDICTOS_AVISO_RASTREO = """\
Buscamos en las publicaciones del Poder Judicial {ventana}. Puede ser de otra
persona que se llama igual: en el enlace están el juzgado y el número de
expediente para confirmarlo."""
# Los edictos como puerta a los expedientes, en la página del resultado y no en
# el aviso (R1). El botón es la pregunta: tocarlo es decir que sí, y recién ahí se
# consulta al Poder Judicial. Lo que se guarda (`optin_texto`) no dice «edicto».
# Es un bloque: el título dice de qué se trata y no repite el número, que va en
# la línea de cada expediente con su enlace y su botón.
EDICTOS_SEGUIR_VARIOS = "Los {n} expedientes que nombra este edicto"
# Con un expediente, una frase con las dos fuentes, en piezas para que cada
# enlace sea una palabra («Edictos», «Expedientes»). La consulta de edictos no
# admite enlace directo por IUE, así que la frase da el número para buscarlo.
EDICTOS_VER_FUENTES_ANTES = "También podés verlo en el Poder Judicial: en "
EDICTOS_VER_FUENTES_EDICTOS = "Edictos"
EDICTOS_VER_FUENTES_IUE = ", buscando el número {iue}"
EDICTOS_VER_FUENTES_O = ", o en "
EDICTOS_VER_FUENTES_PJ = "Expedientes"
EDICTOS_VER_FUENTES_DESPUES = ""
# Los dos botones al final de la página del edicto, según la cuenta: si ya sigue
# ese expediente, lleva a sus movimientos; si no, ofrece seguirlo. El de seguir es
# también el opt-in que se guarda (`web/app.py`): lo tocado y lo guardado coinciden.
EDICTO_BOTON_VER_MOVIMIENTOS = "Ver los últimos movimientos"
EDICTO_BOTON_SEGUIR = "Seguir este expediente"
# La línea junto al botón dice qué recibe quien lo toca, sin la IUE (R1) y sin
# prometer más que el aviso de lo que se ve en el listado. «Medio» y no «canal»:
# «canal» es vocabulario nuestro.
EDICTO_SEGUIR_EXPLICA = ("Si lo seguís, te avisamos cada vez que se mueva, "
                         "por el mismo medio que este aviso.")
# Lo que `destinos.optin_texto` guarda de un primer mensaje que no es `/start`:
# una constante, nunca lo que la persona escribió (podía ser una cédula).
OPTIN_TELEGRAM_PRIMER_MENSAJE = "primer mensaje al bot"
# La constancia del alta es lo que la persona tuvo a la vista al tocar: el
# rótulo más la línea.
EDICTO_SEGUIR_CONSTANCIA = f"{EDICTO_BOTON_SEGUIR}. {EDICTO_SEGUIR_EXPLICA}"
EDICTOS_SEGUIR_YA = "Ya seguís el expediente {iue}."
# Con el tope alcanzado, lo que queda es el enlace de arriba, en la misma línea
# del número, para que el mensaje no termine en una puerta cerrada.
EDICTOS_SEGUIR_TOPE = f"""\
Ya seguís {politicas.TOPE_EXPEDIENTES} expedientes, que es el máximo por cuenta. Para seguir uno
de estos, primero dejá de seguir otro con /baja. Mientras tanto, podés verlo en
el sistema del Poder Judicial."""
EDICTOS_SEGUIR_LISTO_TITULO = "Listo"
EDICTOS_SEGUIR_LISTO = """\
Seguimos el expediente {iue}. Te avisamos por el mismo canal cuando se mueva, y
lo ves con /expedientes."""
# Las dos de arriba nombran comandos de Telegram: quien entra por correo recibe estas.
EDICTOS_SEGUIR_LISTO_CORREO = f"""\
Seguimos el expediente {{iue}}. Te avisamos por correo cuando se mueva, y al pie de
cada correo sobre este expediente tenés «{CORREO_ENLACE_CUENTA}»."""
EDICTOS_SEGUIR_TOPE_CORREO = f"""\
Ya seguís {politicas.TOPE_EXPEDIENTES} expedientes, que es el máximo por cuenta. Para seguir uno
de estos, primero dejá de seguir otro con el enlace «{CORREO_ENLACE_BAJA}», al pie de
sus correos. Mientras tanto, podés verlo en el sistema del Poder Judicial."""
EDICTOS_SEGUIR_NO_TITULO = "No lo podemos seguir"
EDICTOS_SEGUIR_RESERVA = """\
El expediente {iue} mantiene reserva: el Poder Judicial no lo muestra, así que
no lo podemos seguir."""
EDICTOS_SEGUIR_NO_ENCONTRADO = """\
No encontramos el expediente {iue} en el sistema del Poder Judicial que
consultamos. Puede estar en otro sistema que todavía no cubrimos."""
EDICTOS_AVISO_NUEVO = ("Encontramos algo nuevo que conviene que mires. Lo ves "
                       "con el botón de abajo.")
# El alias en el aviso por nombre: con dos nombres vigilados, un aviso que no
# dice cuál no se puede usar, y el nombre no viaja (R1). El alias lo puso la
# persona al dar de alta el nombre.
EDICTOS_AVISO_NUEVO_NOMBRE = ("Apareció un edicto con un nombre que seguís.\n\n"
                              "En los avisos aparece como «{alias}». Puede ser de otra persona que se llama igual: "
                              "con el botón de abajo ves de qué juicio es y qué juzgado lo publicó.")
EDICTOS_NOMBRE_ALIAS = "Es el nombre que vigilás como «{alias}»."
# El aviso de una búsqueda de una sola vez no lleva línea propia: no dice «vigilás» ni el alias automático, y la
# invitación a vigilar va en el botón.
EDICTOS_BOTON_VER = "Ver lo que encontramos"
# Todavía no pudimos buscar, y se lo decimos: el rastreo hacia atrás espera a
# que el archivo cubra la ventana, y el silencio se leería como «no salió nada».
# Sale una vez por episodio, pasadas `politicas.HORAS_RASTREO_TRABADO`. No promete
# cuándo, porque depende del Poder Judicial; sí dice que el pedido sigue en pie.
EDICTOS_AVISO_DEMORA = """\
Todavía no pudimos buscar hacia atrás: faltan cargar publicaciones del Poder
Judicial. Tu pedido queda en espera y te avisamos por acá cuando podamos.
Mientras tanto, miramos cada publicación nueva."""
# Hoy no entró en el día. El tope es nuestro (cuántas búsquedas resolvemos por
# día, sobre el archivo en disco), no del Poder Judicial, y el texto no se lo
# atribuye. No promete «mañana»: con más pedidos que el tope, el turno puede ser
# el tercer día; los postergados van del más viejo primero, y una alerta avisa al
# 75 % del tope para poder subirlo. No dice el número ni por qué existe.
EDICTOS_AVISO_TOPE = """\
Tu búsqueda quedó en espera.

Hoy ya hicimos todas las búsquedas que podemos hacer en un día. La tuya se hace
en los próximos días y te escribimos por acá con el resultado, encontremos algo
o no."""
# La segunda línea dice dónde buscamos y qué hacer: el resultado ya lo dijo la
# primera. «No lo encontramos», con nuestro sujeto, y nunca «no aparece».
# El fin del rastreo sin coincidencias (R8). Sale siempre: sin él, el silencio se
# lee como «no hay nada». Dice qué se leyó y nunca que no haya un edicto; va sin
# enlace y sin la palabra «edicto» (R1). Arranca por la ventana, que se
# dimensiona sola, y la ventana sale de `politicas.MESES_NOMBRE_EDICTOS` (un test
# falla con números con unidad escritos a mano). El nombre va en singular: se
# busca siempre uno, el que la persona declaró para sí misma (R8).
# La ventana va en la primera línea; acá queda dónde buscamos.
EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS = """\
Buscamos en las publicaciones del Poder Judicial. Puede estar escrito
de otra forma, o con otro apellido, como el de casada; si querés, probá también
con ese."""
# Solo en una búsqueda de una sola vez y solo por Telegram, pegada al
# botón «Avisarme si aparece» (`BOTON_EDICTOS_CUAL_SEGUIR`), que es la respuesta. Por
# correo no hay botón, y una pregunta sin cómo contestarla no va.
EDICTOS_QUERES_QUE_TE_AVISEMOS = "¿Querés que te avisemos si aparece uno nuevo?"
# Cómo probar con otro nombre, y si era una vigilancia, que seguimos mirando las
# publicaciones nuevas (una búsqueda de una sola vez no mira nada después).
EDICTOS_PROBAR_OTRO_NOMBRE = "Para probar con otro nombre: /buscar_edictos."
# Por CORREO no hay comandos del bot: la línea lleva a la búsqueda de edictos de la web.
EDICTOS_PROBAR_OTRO_NOMBRE_CORREO = "Para probar con otro nombre, entrá acá:\n{enlace}"
EDICTOS_CORREO_PROBAR_OTRO_NOMBRE = "Probar con otro nombre:"
EDICTOS_SIGUE_MIRANDO = "Seguimos mirando las publicaciones nuevas."


# Se suma cuando hubo días que no pudimos leer.
EDICTOS_AVISO_DIAS_SIN_LEER = """\
Hubo días cuya publicación no pudimos leer. Lo volvemos a intentar y, si
aparece algo, te avisamos por acá."""
# El asunto del aviso de edictos POR NOMBRE no nombra a nadie ni deja ver la
# materia (R1). Dice «edicto», sabiendo que se ve con la pantalla
# bloqueada; queda «el nombre que nos diste», por el homónimo (R8). Con publicaciones (lo nuevo y el fin de una
# búsqueda que encontró algo) y sin ninguna.
EDICTOS_ASUNTO_NOMBRE = "Salió un edicto con el nombre que nos diste"
EDICTOS_ASUNTO_NOMBRE_SIN = "No salieron edictos con el nombre que nos diste"
# El tope y la demora por nombre no traen un edicto: su asunto no lo afirma y queda el de antes.
EDICTOS_ASUNTO_NOMBRE_SIN_EDICTO = "Encontramos algo con el nombre que nos diste"
# El de un expediente seguido dice qué pasó, con «edicto»: con publicaciones, y la búsqueda inicial sin ninguna
# (que hoy no se manda).
EDICTOS_ASUNTO_EXPEDIENTE = "Salió un edicto en un expediente que seguís"
EDICTOS_ASUNTO_EXPEDIENTE_SIN = "No salieron edictos en un expediente que seguís"
# El tope y la demora de un expediente seguido no traen un edicto: su asunto no lo afirma.
EDICTOS_ASUNTO_EXPEDIENTE_SIN_EDICTO = "Novedades en un expediente que seguís"
# En un correo no hay botones, y un enlace suelto sin una línea que diga a dónde
# va se lee como uno que no hay que abrir.
EDICTOS_CORREO_ENLACE = "Ver el edicto:"
# En el correo esta frase de Telegram se saca del cuerpo, que ya trae el enlace.
EDICTOS_FRASE_BOTON = "Lo ves con el botón de abajo."
EDICTOS_CORREO_APAGAR = "Dejar de recibir estos avisos:"
# El correo de edictos no es el texto de Telegram copiado: sin el 🔎 (ningún
# correo lleva emoji) y con el apodo adentro de la primera línea, sin la línea
# suelta «Es el nombre que vigilás como…». Los elige `sender.edictos` según el
# motivo, el alias y si es una búsqueda de una sola vez; lo que no tiene forma
# propia de correo sale con el texto del bot, sin el emoji.
EDICTOS_CORREO_ENCONTRADO_ALIAS = "Encontramos un edicto con el nombre «{alias}»."
EDICTOS_CORREO_ENCONTRADO = "Encontramos un edicto con el nombre que nos diste."
EDICTOS_CORREO_ENCONTRADO_HOMONIMO = (
    "Puede ser otra persona con el mismo nombre: buscamos por nombre, no por "
    "cédula. En el enlace están el juzgado y el número de expediente para "
    "confirmarlo.")
EDICTOS_CORREO_SIN_COINCIDENCIAS_ALIAS = "Buscamos «{alias}» en los edictos {ventana} y no apareció."
EDICTOS_CORREO_SIN_COINCIDENCIAS = "Buscamos el nombre que nos diste en los edictos {ventana} y no apareció."
EDICTOS_CORREO_SIN_COINCIDENCIAS_OTRA_FORMA = (
    "Puede figurar escrito de otra forma o con otro apellido, por ejemplo el de "
    "casada. Seguimos mirando las publicaciones nuevas.")
EDICTOS_CORREO_NUEVO_IUE = "Apareció un edicto en el expediente «{alias}», que seguís."
# Un correo que trae un edicto dice qué hacer, después de qué
# es. Sin plazos ni efectos. El de un expediente seguido lleva debajo la ficha del juzgado, como el recordatorio de una
# audiencia (`juzgados.bloque_aviso`); el de un nombre no (R8: el juzgado de ese edicto está en la página, que lo
# consulta, y el correo ya dice que puede ser otra persona).
EDICTOS_CORREO_SI_ES_PARA_VOS = "Si puede ser para vos, consultá en el juzgado cuanto antes."
EDICTOS_CORREO_NUEVO_NOMBRE = "Encontramos un edicto con el nombre «{alias}» que vigilás."

# La salida desde el correo: sin ella, quien recibe avisos por correo tendría que
# instalar Telegram para apagarlos. La redacción es la del bot, porque es la misma
# operación; lo único propio es el título.
EDICTOS_APAGAR_WEB_TITULO = "¿Dejamos de vigilar el nombre que nos diste?"
EDICTOS_APAGAR_WEB_BOTON = "Sí, dejar de vigilar"
EDICTOS_APAGADO_WEB_TITULO = "Listo, dejamos de vigilarlo"
# Debajo de ese título, sin repetirlo. El segundo párrafo es por dónde pedir que se borre todo lo demás: quien
# solo vigila un nombre no tiene el botón.
EDICTOS_APAGADO_WEB = ("Borramos el nombre.\n\n"
                       "Si además querés que borremos todos tus datos, escribinos desde "
                       "[expe.com.uy/contacto](https://expe.com.uy/contacto).")
# La salida que no borra nada, y lo que se pierde dicho en la página.
EDICTOS_APAGAR_WEB_NO = "No, seguir vigilándolo"
EDICTOS_BORRAR_BUSCADO_NO = "No, no borrarlo"
EDICTOS_APAGAR_WEB_BUSCAR_DE_NUEVO = "Si después querés volver a buscar este nombre, cuenta como una búsqueda nueva."
# Un aviso que no es de ningún nombre vigilado: el enlace de apagar viaja en todo
# correo de edictos, también en el de un expediente, y «dejamos de vigilarlo»
# afirmaría una acción que no hicimos.
EDICTOS_APAGAR_SIN_NOMBRE_TITULO = "Este aviso no viene de un nombre vigilado"
EDICTOS_APAGAR_SIN_NOMBRE = """\
Este aviso no es de un nombre que estemos vigilando, así que desde este
enlace no hay nada para dejar de vigilar. No borramos nada."""

# «EDICTO ERRÓNEO»: quien recibe el aviso de un edicto por nombre lo marca como que no es suyo y no se le
# vuelve a avisar de ese edicto; si el nombre se vigila, sigue (`_UNA_VEZ`: búsqueda sin vigilar). Solo qué hacemos nosotros.
EDICTOS_ERRONEO = "Edicto erróneo"
EDICTOS_ERRONEO_CORREO = "Si este edicto no es sobre vos, marcalo y no te avisamos más de él:"
EDICTOS_ERRONEO_WEB_TITULO = "¿Este edicto no es tuyo?"
EDICTOS_ERRONEO_WEB_CUERPO = """\
Si lo marcás, no te volveremos a avisar de este edicto. Seguimos vigilando tu nombre
y te avisamos de los edictos nuevos."""
EDICTOS_ERRONEO_WEB_CUERPO_UNA_VEZ = "Si lo marcás, no te volveremos a avisar de este edicto."
EDICTOS_ERRONEO_LISTO_TITULO = "Listo, edicto marcado"
EDICTOS_ERRONEO_LISTO = "Listo, no te volveremos a avisar de este edicto. Seguimos mirando los nuevos."
EDICTOS_ERRONEO_LISTO_UNA_VEZ = "Listo, no te volveremos a avisar de este edicto."
EDICTOS_ERRONEO_SIN_MARCA_TITULO = "Este aviso no se puede marcar"
EDICTOS_ERRONEO_SIN_MARCA = """\
Este aviso no es de un nombre vigilado, o es de antes de que existiera este botón, así que desde este
enlace no hay un edicto para marcar. No cambiamos nada."""

EDICTOS_PAGINA_TITULO = "Resultados de la búsqueda de edictos"
# Por un expediente seguido nadie buscó nada: otro título.
EDICTOS_PAGINA_TITULO_IUE = "Edicto de un expediente que seguís"
# Nunca «es tuyo»: un nombre no identifica a una persona (R8). «Al menos un
# edicto»: la página sirve para uno o varios, y mientras se lee el PJ todavía no
# se sabe cuántos son.
EDICTOS_PAGINA_SALVEDAD = """\
Apareció al menos un edicto que coincide con el nombre que nos diste.

Importante: puede ser de otra persona que se llama igual. El juzgado y el
número de expediente te sirven para confirmarlo en la sede.

Si es tuyo, consultá cuanto antes. La publicación de un edicto puede valer
como notificación oficial, aunque no te hayas enterado."""
# Cuando la publicación de la coincidencia no se puede leer, no hay entrada que
# mostrar, pero las fechas y el enlace a la publicación diaria están en el aviso
# (`edictos_avisos.fechas`): una página casi vacía no dejaría saber si no hay
# nada o si fallamos. El enlace es el de la publicación diaria porque sin la
# entrada no hay IUE. Las fechas las dice la línea; el texto dice qué hacer.
EDICTOS_PAGINA_NO_DISPONIBLE = """\
En este momento no podemos mostrarte el detalle. Intentá de nuevo más tarde.

Podés verlo igual en {enlace}: elegís la fecha y ahí está la publicación diaria
entera."""
# Cada caso de enlace dice qué pasó y qué se puede hacer. El vencido ofrece uno
# nuevo con el botón de abajo; el número sale de `TOKEN_VISTA_DIAS`. Un párrafo
# es una línea: el reflow del bot solo junta renglones de 60 caracteres o más
# (un test recorre todas las constantes de edictos).
EDICTOS_ENLACE_VENCIDO = f"""\
Los enlaces de los resultados duran {politicas.TOKEN_VISTA_DIAS} días. Si lo necesitás, te mandamos uno nuevo con el botón de abajo."""
EDICTOS_ENLACE_VENCIDO_BOTON = "Mandame un enlace nuevo"
# El reenvío no repite el aviso del rastreo («terminó la búsqueda» sería falso
# una semana después): dice que va de nuevo el enlace, sin cuántas veces quedan.
EDICTOS_AVISO_REENVIO = "Acá va de nuevo el enlace con lo que encontramos."
# El reenvío del edicto de un expediente que se sigue: sin el 🔎 y sin
# «Encontramos un edicto», para que en el chat no se lea como un edicto nuevo.
EDICTOS_AVISO_REENVIO_IUE = ("Acá tenés el enlace nuevo del edicto que te avisamos "
                             "de «{alias}». Lo ves con el botón de abajo.")
EDICTOS_ENLACE_NUEVO_TITULO = "Listo, te lo mandamos"
EDICTOS_ENLACE_NUEVO = """\
Te mandamos un enlace nuevo por el mismo canal donde recibiste el aviso. Si no
te llega en unos minutos, escribinos."""
# El aviso ya está en camino (el botón se tocó dos veces, o el sender lo está
# despachando). Dice el hecho y qué hacer, sin nombrar la cola ni el sender.
EDICTOS_ENLACE_EN_CAMINO_TITULO = "Ya está en camino"
EDICTOS_ENLACE_EN_CAMINO = """\
El enlace ya está saliendo por el mismo canal donde recibís los avisos. Mirá ahí
en unos minutos."""
# Cuando ya no queda ninguno. No dice cuántos eran: el número no le sirve a quien
# lo lee, y lo que necesita saber es que el juzgado tiene el edicto igual.
EDICTOS_ENLACE_NUEVO_TOPE_TITULO = "Ya te mandamos varios"
EDICTOS_ENLACE_NUEVO_TOPE = """\
Ya te mandamos este enlace varias veces, así que por ahora no podemos mandarte
otro. Buscá el último mensaje que te llegó. También podés ver el edicto en la
consulta de Edictos del Poder Judicial."""
# El enlace que no existe: con la fila borrada no se distinguen las causas, así
# que nombra las que la persona puede reconocer, en llano y sin «vigilar»:
# los avisos de un nombre se van al cambiarlo o dejar de buscarlo
# (`bot/repositorio.py`, los `delete from edictos_avisos`), y todos con
# `borrar_todo`. No dice «el nombre que buscábamos»: por el camino del
# expediente no hay nombre. La otra causa es una dirección cortada.
# Debajo va el «Volver al inicio» de `_volver.html` (`VOLVER_A_LA_PORTADA`).
EDICTOS_ENLACE_INVALIDO = """\
Si cambiaste o dejaste de buscar un nombre, o borraste tus datos, lo que
encontramos se borró también. Si no, revisá que la dirección esté entera y
abrila de nuevo."""
# Cuando la entrada no trae una sola IUE y no consultamos
# (`resultado_edictos.sin_consulta`), el texto dice qué puede hacer la persona y
# el enlace va siempre. Nunca «no pudimos consultar»: no falló nada.
EDICTOS_PAGINA_VARIAS_IUE = """\
Como este edicto menciona más de un expediente, no podemos enlazarte a las
publicaciones ni al documento firmado de forma automática. Para leerlo, entrá a
{enlace} y consultalo usando el número que te corresponda."""
EDICTOS_PAGINA_SIN_IUE = """\
Como este edicto no tiene número de expediente, no podemos mostrarte el
documento acá. Para leerlo, entrá a {enlace}, seleccioná la fecha {fecha} y
buscá el edicto {edicto}."""
EDICTOS_ENLACE_CONSULTA_IUE = "Consulta de edictos del Poder Judicial"
# Qué número escribir al llegar. No se puede precargar: esa consulta es un
# formulario de GeneXus que no mira la dirección, así que el número va pegado al
# renglón del enlace, con el rótulo que usa su buscador («IUE»). Sale solo
# cuando la entrada tiene una IUE.
EDICTOS_PAGINA_ESCRIBIR_IUE = (
    """\
El buscador externo no se completa solo: en el campo que dice IUE,
escribí este número: {iue}.""")
# Con una IUE y la dirección directa del expediente, el error lleva el número
# dentro de su texto y el enlace directo, no el buscador. Con varias IUE o sin
# dirección, queda el texto de siempre con `EDICTOS_PAGINA_ESCRIBIR_IUE`.
EDICTOS_PAGINA_SIN_CONSULTA_DIRECTO = """\
En este momento no pudimos consultar el sistema del Poder Judicial, así que no
podemos mostrarte en qué otros medios salió este edicto ni el documento firmado.
Podés volver a probar por acá en un rato.

Mientras tanto, el expediente de este edicto es el {iue}: {enlace}."""
EDICTOS_ENLACE_EXPEDIENTE_PJ = "podés verlo directamente en el Poder Judicial"
EDICTOS_ENLACE_PUBLICACIONES = "la publicación diaria del Poder Judicial"
# Los cuatro estados de la consulta por IUE (R8, extensión). El 1 no lleva texto
# nuestro: con la tabla por medio y el documento firmado, el edicto habla solo.
# Los otros tres tienen texto propio, porque una página casi vacía no deja saber
# si no hay nada o si fallamos, y en los tres la persona tiene algo delante y algo
# que puede hacer sola: las fechas en que salió en la publicación diaria
# (`edictos_avisos.fechas`) y el enlace a la consulta de edictos. Lo que no
# sabemos es si además salió en el Diario Oficial o en un diario, y eso se dice
# así, sin afirmar ninguna ausencia. Quien sabe en qué medios salió es el sistema
# de edictos; el juzgado, qué es ese edicto y qué hacer.
# El 2: nunca «no hay publicaciones», que sería falso.
EDICTOS_PAGINA_SIN_RESULTADO = """\
Al buscar por este número de expediente, el sistema del Poder Judicial no nos
mostró el edicto. De todas formas, el aviso existe: salió en la publicación
diaria del Poder Judicial en las fechas que ves arriba, y lo podés comprobar
directamente en: {enlace}.

Como no pudimos traer todos los datos, no sabemos si también se publicó en el
Diario Oficial o en algún diario local. Para entender bien de qué se trata y qué
pasos tenés que seguir, te recomendamos consultarlo directamente en el juzgado."""
# El 3: no pudimos consultar (sin respuesta, error o tope global). Con el texto
# del edicto delante, dice además a dónde ir.
EDICTOS_PAGINA_SIN_CONSULTA = """\
En este momento no pudimos consultar el sistema del Poder Judicial, así que no
podemos mostrarte en qué otros medios salió este edicto ni el documento firmado.
Podés volver a probar por acá en un rato.

Si no, lo podés buscar directamente en: {enlace}."""
# Las dos preguntas al Poder Judicial, cada una con su botón: lo que sale del
# documento se muestra, y lo que cuesta un pedido afuera se pide de a uno. Mientras
# carga, una región viva con tres puntos que laten: cuando llega el resultado, el
# lector de pantalla lo anuncia. No promete un plazo más allá del tope real
# (`politicas.SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO`), y va en voseo, en una línea.
EDICTOS_PAGINA_ESPERA = (
    "Cargando la información del Poder Judicial.")
EDICTOS_PAGINA_BUSCANDO = EDICTOS_PAGINA_ESPERA
# Si no llega en ese plazo, la página no afirma nada del edicto, solo que no
# pudimos armarla, y deja el enlace a las publicaciones.
EDICTOS_PAGINA_BUSQUEDA_SIN_RESPUESTA = """\
No pudimos terminar de armar esta página. Podés abrir el enlace de nuevo en un
rato.

Si no, las publicaciones del Poder Judicial están en: {enlace}. Esa página abre
en la publicación de hoy: elegí la fecha en que salió el edicto ({fechas})."""
# Lo que va en `{fechas}` cuando la página no tiene ninguna fecha del edicto.
EDICTOS_PAGINA_FECHA_SIN_DATO = "la del edicto"
EDICTOS_PAGINA_PREGUNTA_JUZGADO = "¿En qué juzgado está?"
EDICTOS_PAGINA_PREGUNTA_MEDIOS = "¿Dónde más se publicó?"
# Las dos esperas de las preguntas dicen lo mismo que la de la página, sin
# prometer un plazo (el real es `politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO`).
EDICTOS_PAGINA_ESPERA_JUZGADO = EDICTOS_PAGINA_ESPERA
EDICTOS_PAGINA_ESPERA_MEDIOS = EDICTOS_PAGINA_ESPERA
# Si la pregunta del juzgado no vuelve con nada, lo dice: un botón que deja la
# pantalla igual promete lo que no cumple.
EDICTOS_PAGINA_SIN_JUZGADO = """\
No pudimos consultar dónde está el expediente en este momento. Podés probar de
nuevo más tarde."""
# El 4: el límite por enlace. Dice qué pasó, desde cuándo se puede de nuevo y
# qué le queda mientras tanto, con nuestro sujeto (quien consultó fuimos
# nosotros). No ofrece el teléfono del juzgado: en este estado la Ventanilla no se
# consulta y no hay número que mostrar. Habla de «preguntas», la unidad que la
# persona ve: «búsqueda» es otra cosa en este producto, una sola por cuenta (R8).
EDICTOS_PAGINA_LIMITE = """\
Por hoy ya le preguntamos varias veces al Poder Judicial por este edicto. A
partir de las {hora} podés volver a preguntar.

Mientras tanto, el texto del edicto sigue disponible acá. También lo podés
buscar directamente en: {enlace}"""
# La tabla por medio, y el rubro tal como lo escribe el Poder Judicial: dice de
# qué clase de edicto se trata. El primer dato es el número de expediente, que
# es lo que sirve para confirmar si es suyo.
EDICTOS_PAGINA_NUMERO = "Número de expediente"
EDICTOS_PAGINA_RUBRO = "Tipo de edicto"
# Qué es cada tipo, en llano, debajo de su rótulo. La clave es el nombre tal como lo
# escribe la imagen del título (`edictos.TIPOS_DE_EDICTO`), y un test exige una explicación por cada tipo que sabemos
# reconocer: un tipo sin explicación no falla, se calla (14.3, un índice incompleto omite). Describen qué clase de
# trámite es y a quién suele llamar; NO dicen qué pasa si la persona no se presenta, ni cuánto es el plazo, ni qué
# derecho tiene: eso es efecto procesal y espera al responsable. Donde el tipo junta casos distintos va
# «suele», y el texto del edicto es el que dice a quién llama. Son borradores para validar con un abogado, como el
# glosario.
EDICTOS_TIPO_EXPLICA = {
    "APERTURA DE SUCESIONES - PROCESOS SUCESORIOS": (
        "Una sucesión es el juicio que reparte lo que dejó una persona que murió. Este edicto llama a sus herederos, a "
        "quienes ella les debía plata y a cualquier interesado. Si creés que tenés derecho a algo, consultá con un "
        "abogado."),
    "DIVORCIOS": (
        "Es un juicio de divorcio. Suele publicarse para llamar a uno de los esposos, cuando el juzgado no lo puede "
        "ubicar."),
    "DISOLUCIÓN Y LIQUIDACIÓN DE SOCIEDADES CONYUGALES": (
        "Es el trámite que reparte los bienes que un matrimonio tenía en común. El edicto avisa a cualquiera que pueda "
        "tener algo que reclamar sobre esos bienes, por ejemplo a quien le deban plata."),
    "EMPLAZAMIENTOS": (
        "Emplazar es llamar a alguien para que se presente en un juicio dentro de un plazo. El juzgado lo publica "
        "cuando no puede ubicar a esa persona."),
    "PRESCRIPCIONES": (
        "Suele ser un juicio en el que alguien pide que lo reconozcan como dueño de un bien, como una casa o un "
        "terreno. Lo pide porque lo tiene desde hace muchos años. El edicto llama a quien pueda tener algo que decir "
        "sobre ese bien."),
    "REMATES": (
        "Avisa que un bien se venderá en un remate público. Qué se remata, dónde y cuándo lo dice el texto del "
        "edicto. Si el bien es tuyo, hablá cuanto antes con un abogado."),
    "INCAPACIDADES": (
        "Es un juicio para nombrarle un curador a una persona que no puede manejar sola sus asuntos. El curador es "
        "quien la cuida y la representa. El edicto lo hace público."),
    "RECTIFICACIONES DE PARTIDAS": (
        "Es un trámite para corregir un dato de una partida de nacimiento, de matrimonio o de defunción. El edicto lo "
        "hace público, por si alguien tiene algo que decir."),
    "NIÑEZ Y ADOLESCENCIA": (
        "Es un juicio sobre un niño o un adolescente: por ejemplo, con quién vive, las visitas, la pensión "
        "alimenticia o una adopción. Suele publicarse para llamar a un padre o una madre que el juzgado no puede "
        "ubicar."),
    "PROCESOS CONCURSALES": (
        "Un concurso es el juicio de una persona o una empresa que no puede pagar sus deudas. El edicto avisa a "
        "quienes les debe plata, para que se presenten."),
    "EXPROPIACIONES": (
        "Es el trámite por el que el Estado se queda con un bien para una obra pública, y paga por él. El edicto llama "
        "a los dueños y a quien tenga algún derecho sobre ese bien."),
    "VARIOS": (
        "El Poder Judicial lo publica entre los que no son de ningún otro tipo. Qué pide y a quién llama lo dice el "
        "texto del edicto."),
}
# Lo que vale para cualquier edicto, una vez por página y después de los edictos. Qué es, la frase que más se
# repite traducida, a quién llama (que en el caso de un familiar puede no ser la persona que la persona conoce), qué
# llevar y qué no creer. Sin plazos ni efectos: el plazo «que dice el edicto» es el del propio texto.
EDICTOS_QUE_ES_TITULO = "Qué es un edicto"
EDICTOS_QUE_ES = """\
Un edicto es un aviso que el juzgado publica cuando necesita llamar a alguien y no lo puede ubicar. También lo publica
cuando tiene que avisarle a cualquiera que pueda tener interés en un juicio.

Muchos edictos dicen «cita y emplaza». Quiere decir que el juzgado llama a esa persona para que se presente en el
juicio, dentro del plazo que dice el edicto.

A quién llama lo dice el texto, después de palabras como «cita y emplaza a», «llama a» o «notificar a». Si seguís el
caso de un familiar, fijate ahí: puede llamar a otra persona del juicio, como un heredero o la otra parte."""
# «Edicto» suena a amenaza, y el correo dice qué es. Va en todo correo que trae un
# edicto, antes del enlace (`sender.edictos.armar_correo`). Es el primer párrafo de arriba en un renglón: el mismo texto
# de la página y una sola fuente, sin plazos ni efectos.
EDICTOS_CORREO_QUE_ES = " ".join(EDICTOS_QUE_ES.split("\n\n")[0].split())
EDICTOS_QUE_LLEVAR = """\
Para consultar con un abogado o en el juzgado, llevá tu cédula, el número del expediente y este enlace o el texto del
edicto."""
# El encabezado (solo para lector de pantalla) de cada edicto de la página.
EDICTOS_PAGINA_EDICTO_UNO = "El edicto"
EDICTOS_PAGINA_EDICTO_N = "Edicto {n}"
# La línea de las fechas lleva nuestro sujeto: las fechas son las publicaciones en
# las que nosotros encontramos el nombre, y se separan de lo que declara el PJ
# justo cuando fallamos (un día sin leer, un edicto anterior a la ventana). Lo que
# el PJ declara está en la tabla por medio, que permite verificarlo afuera.
# La fecha de nuestro archivo y la de los diarios quedan rotuladas por su fuente.
EDICTOS_PAGINA_ENCONTRADO = "Lo encontramos en {veces} del sitio de edictos del Poder Judicial, del {desde} al {hasta}."
EDICTOS_PAGINA_ENCONTRADO_UNA = "Lo encontramos en una publicación del sitio de edictos del Poder Judicial, la del {desde}."
EDICTOS_PAGINA_PUBLICACIONES = "{n} publicaciones"

# En qué zona apareció el nombre; «carátula» se explica. Ninguna afirma que la
# persona sea la del edicto: un nombre no identifica (R8).
EDICTOS_PAGINA_ZONA_CARATULA = (
    "El nombre aparece en la carátula, que es el nombre del juicio.")
EDICTOS_PAGINA_ZONA_MENCIONADO = "El nombre aparece mencionado en el texto del edicto."
# La tercera zona no dice qué papel tiene la persona: eso cambia con el tipo de
# edicto y el juzgado no lo declara. Dice dónde aparece, que es lo que consta.
EDICTOS_PAGINA_ZONA_NOMBRADO = (
    """\
El nombre aparece en la parte del edicto donde el juzgado nombra a las
personas del caso.""")

# Las coincidencias que no son una persona: la página las pliega bajo esta línea
# en vez de callarlas, porque sacarlas convertiría «aparece, pero no como una
# misma persona» en «no apareció». No afirma que sea otra (R8) y solo muestra el
# número y la fecha, para ir a verlo a la publicación.
EDICTOS_PAGINA_DEBILES_UNO = (
    "En un edicto aparecen las palabras pero no como una misma persona.")
EDICTOS_PAGINA_DEBILES = (
    "En {n} edictos aparecen las palabras pero no como una misma persona.")
EDICTOS_PAGINA_DEBIL = "Edicto {edicto}: aparece en la publicación del {fecha}."

# --- El camino por IUE ---------------------------------------
# Los textos del edicto encontrado por el número de expediente que la persona
# declaró. Sin la salvedad del homónimo: una IUE es única, y la duda sería
# inventada. Queda lo que vale por los dos caminos: que la publicación puede
# valer como notificación aunque no se haya enterado.
EDICTOS_PAGINA_SALVEDAD_IUE = """\
Apareció un edicto de un expediente que seguís.

Consultá cuanto antes. La publicación de un edicto puede valer como
notificación oficial, aunque no te hayas enterado."""
# La primera línea es la respuesta, dice «edicto» y es distinta de la del
# nombre: quien la recibe en medio de otra conversación sabe de qué se trata.
EDICTOS_FIN_ENCONTRADO_IUE = "🔎 Encontramos un edicto de un expediente que seguís."
# Con varios, el número: la primera línea es a veces la única que se lee en una
# pantalla bloqueada, y «un edicto» cuando son tres diría algo falso.
# **Cuenta edictos y no apariciones**, que es la distinción entera: un mismo
# edicto se publica diez días hábiles (artículo 89), así que contar
# publicaciones diría «diez edictos» de uno solo. Los distingue el número de
# edicto, que es la misma unidad con la que la página los agrupa.
# Sale de las huellas sin columna nueva: la huella es el hash del número de
# edicto y la IUE, así que «cuántos edictos» son las huellas distintas del aviso.
EDICTOS_FIN_ENCONTRADOS_IUE = (
    "🔎 Encontramos {n} edictos de un expediente que seguís.")
# El alias entre comillas: lo puso la persona o es uno automático que no revela
# nada. El número y el juzgado van debajo, fuera de la primera línea.
EDICTOS_AVISO_NUEVO_IUE = ('Es el que llamaste «{alias}». Lo ves con el botón '
                           "de abajo.")  # El alias entre «», como en el resto de los avisos
# El caso normal: no encontrar. Es el mensaje que más sale y el primero que
# recibe quien acaba de darse de alta. No usa el del nombre: diría «el nombre que
# buscabas», falso por este camino. La ventana es la del archivo
# (`MESES_ARCHIVO_EDICTOS`), y dice qué se miró y qué no: un edicto también sale
# en el Diario Oficial y en un diario de la zona.
EDICTOS_FIN_SIN_COINCIDENCIAS_IUE = (
    "🔎 No encontramos ningún edicto de un expediente que seguís.")
EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS_IUE = """\
Buscamos en las publicaciones del Poder Judicial {ventana} y no apareció
ninguno de «{alias}».

Leemos solo la publicación del Poder Judicial: un edicto también sale en el
Diario Oficial y a veces en algún diario de la zona."""

# Las dos fechas no se llaman «última». Ningún
# texto dice desde cuál corre el plazo de un edicto: eso está preguntado al
# abogado (pregunta 2 del glosario, Acordada 8152). Solo sale cuando la marca
# está: sin ella puede ser un día que no pudimos leer.
EDICTOS_PAGINA_HASTA_SITIO = "Estuvo publicado en el sitio del Poder Judicial hasta el {hasta}."

EDICTOS_PAGINA_MEDIOS = "Dónde se publicó"
EDICTOS_PAGINA_PRIMERA = "Primera salida"
EDICTOS_PAGINA_HASTA_DIARIO = "En el diario, hasta el"
EDICTOS_PAGINA_PDF = "Ver el edicto firmado"
# El límite del documento firmado, que es por día calendario: "mañana" es cierto.
# No es una falla nuestra, así que no comparte texto con el estado 3.
EDICTOS_PAGINA_LIMITE_PDF = """\
Alcanzaste el límite de descargas de este documento por hoy. Podrás volver a
descargarlo mañana."""
# Los medios de la tabla de publicaciones (`consulta_edictos.MEDIOS`). El diario
# va con su nombre; sin nombre, el genérico.
EDICTOS_MEDIO_PJ = "Poder Judicial"
EDICTOS_MEDIO_IMPO = "Diario Oficial"
EDICTOS_MEDIO_DIARIO = "Diario de la zona"

# La ventana se dice en meses («los últimos N meses» se entiende solo; un
# número de días obliga a preguntar de dónde sale), y el número sale de la
# constante de `politicas`, así que si la ventana cambia, el texto cambia.
_MESES_EN_PALABRAS = {1: "un mes", 2: "dos meses", 3: "tres meses",
                      4: "cuatro meses", 5: "cinco meses", 6: "seis meses",
                      7: "siete meses", 8: "ocho meses", 9: "nueve meses",
                      10: "diez meses", 11: "once meses", 12: "doce meses"}


def meses_en_palabras(n):
    return _MESES_EN_PALABRAS[n]


def de_la_ventana(meses):
    """«de los últimos N meses», o «del último mes» con la ventana reducida de
    la prueba del flow (`politicas._meses_prueba`). Con doce, «del último año»:
    la ventana se dice en años cuando son años. La unidad nunca es días
    (`test_ningun_texto_de_edictos_dice_dias_ni_seis`)."""
    if meses == 1:
        return "del último mes"
    if meses == 12:
        return "del último año"
    return f"de los últimos {meses_en_palabras(meses)}"


def en_la_ventana(meses):
    """«en el último año», «en el último mes» o «en los últimos N meses»: la misma
    ventana que `de_la_ventana`, para la primera línea del fin sin coincidencias por
    nombre."""
    if meses == 1:
        return "en el último mes"
    if meses == 12:
        return "en el último año"
    return f"en los últimos {meses_en_palabras(meses)}"


# EL COMANDO /edictos (R8).
# «Si son dos, escribí los dos» va en la pregunta, cuando la persona todavía está
# escribiendo. Un párrafo, sin corte duro: el reflow solo junta renglones de 60
# caracteres o más.
EDICTOS_PREGUNTA_APELLIDOS = """\
Ingresá los apellidos tal como figuran en la cédula (los dos, si son dos). Por ejemplo: Rodríguez Silva"""
EDICTOS_PREGUNTA_NOMBRES = """\
¿Y los nombres? También como figuran en la cédula. Por ejemplo: María Fernanda"""
EDICTOS_SIN_APELLIDOS = """\
No detectamos los apellidos. ¿Podés escribirlos exactamente como aparecen en la
cédula? (Ej: Rodríguez Silva)."""
EDICTOS_SIN_NOMBRES = """\
No detectamos los nombres. ¿Podés escribirlos exactamente como aparecen en la
cédula? (Ej: María Fernanda)."""
# La salvedad del homónimo, en una sola constante que usan el bot y el alta por
# web: es la que R8 no deja sacar (un nombre no identifica a una persona). Un
# párrafo con dos variantes según la cantidad de apellidos (`homonimos`).
def _homonimos(variante):
    return f"Buscamos por nombre, no por cédula: {variante}"


EDICTOS_HOMONIMOS = _homonimos(
    "pueden aparecer otras personas con el mismo nombre o uno parecido.")
EDICTOS_HOMONIMOS_UN_APELLIDO = _homonimos(
    "con un solo apellido pueden aparecer muchas otras personas con el mismo "
    "nombre o uno parecido.")


def homonimos(un_solo_apellido):
    return EDICTOS_HOMONIMOS_UN_APELLIDO if un_solo_apellido else EDICTOS_HOMONIMOS

# Tres párrafos; lo demás está donde la persona lo necesita: los dos apellidos en
# la pregunta, el cambio de nombre en `EDICTOS_CAMBIO_CONFIRMAR`, y cómo dejar de
# vigilar en el mensaje de después del sí (`/vigilar`). El futuro va en sintético
# («vigilaremos», con test). Cada párrafo es una línea: el reflow del bot solo
# junta renglones de 60 caracteres o más.
# No hay un «si ponés el de otra persona, el tuyo no lo buscamos»: se puede buscar
# el nombre de otra persona. Que la búsqueda es una por cuenta (R8) lo dice
# `BUSCAR_EDICTOS_YA_USADA`. {busqueda} es uno de los dos párrafos que arma `sesion`.
EDICTOS_CONFIRMAR = """\
Vigilaremos en los edictos: {nombre}.

{busqueda}

{homonimos}

¿Lo vigilamos?"""
# La ventana es la del nombre (`MESES_NOMBRE_EDICTOS`).
EDICTOS_BUSQUEDA_HACIA_ATRAS = f"""\
Revisamos las publicaciones {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} y después las nuevas. Te avisamos cuando termine la primera búsqueda, aunque no encontremos nada."""
# Sin la ventana: con la búsqueda hacia atrás ya usada, nombrar el período se
# leería como otra búsqueda, y no la hay (R8, con test). Dice lo único cierto
# cuando el cupo está agotado y cuando ese nombre nunca se buscó.
EDICTOS_BUSQUEDA_SOLO_NUEVAS = """\
Por ahora no te quedan búsquedas hacia atrás, así que miramos solo las publicaciones desde hoy."""
# --- /buscar_edictos: la búsqueda hacia atrás, sola -------------------
# Lo que estos textos tienen que decir: que la búsqueda hacia atrás es una por
# persona (R8, medida 1) y que los dos comandos se la reparten, antes de gastarla.
# No dice que no se puede volver a mirar hacia atrás: `BORRAR todo` borra
# `edictos_rastreos_usados` por cascada (R8: una marca que sobreviviera al
# borrado haría falso «borramos todo»). Lo que dice es el cuidado: que el nombre
# esté como en la cédula. La diferencia entre buscar y seguir la dicen
# `EDICTOS_CUAL`, la ayuda y el menú. La salvedad del homónimo va en
# `EDICTOS_HOMONIMOS` y con los resultados (`EDICTOS_UN_SOLO_APELLIDO`).
BUSCAR_EDICTOS_CONFIRMAR = (f"Vamos a buscar {{nombre}} en los edictos {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)}. "
                            "¿Está bien escrito?")
# La búsqueda la resuelve un proceso
# aparte y si el pedido se queda quieto la alerta de rastreos trabados del resumen nos avisa; el «Sí» la dispara en
# el acto, con el aviso en la misma corrida. Sin /vigilar: la invitación a vigilar va como botón en el resultado
# (`sender.edictos.con_boton_de_vigilar`).
BUSCAR_EDICTOS_PEDIDA = ("Estamos buscando. Tarda menos de un minuto, y te avisamos por acá aunque no aparezca "
                         "nada.")
# Con el archivo sin cubrir la ventana, el hecho en vez de una promesa. Quien lo lee tiene que saber si aparece y si
# perdió la búsqueda: dice que no se hizo todavía, que se hace sola (`tanda_edictos --solo-rastreos` la toma cuando la ventana queda cubierta) y que el resultado
# llega aparezca o no. Sin plazo: cuándo se completa el archivo no depende de nosotros. Sin nombrar el período, para no
# decir la ventana del archivo como si fuera la de la búsqueda (`test_archivo_edictos`). La búsqueda cuenta en el cupo
# desde el «Sí» (`registrar_busqueda_edictos`) y el texto lo dice.
BUSCAR_EDICTOS_PEDIDA_SIN_ARCHIVO = """\
Anotamos tu búsqueda, pero todavía no la pudimos hacer: nos faltan las publicaciones de algunos días.

Ya cuenta como una de tus búsquedas, pero no se pierde: la hacemos sola. Apenas tengamos las publicaciones, te escribimos por acá con el resultado, aparezca tu nombre o no."""
# Con el archivo completo y las búsquedas quietas: está el material y falta quien
# haga el trabajo, así que «te escribimos acá» sin salvedad sería una promesa
# vacía. No dice por qué (el motivo es nuestro y la persona no puede hacer nada);
# quien se entera es el resumen, que alerta los rastreos trabados.
BUSCAR_EDICTOS_PEDIDA_DEMORADA = """\
Listo, anotamos tu búsqueda. Hay otras esperando antes, así que puede demorar.

Te escribimos por acá cuando termine, encontremos algo o no."""
BUSCAR_EDICTOS_NO_PEDIDA = "Listo, no la hicimos y no guardamos el nombre."
# Con la búsqueda pedida y sin resolver: todavía va a llegar algo, a diferencia
# de `YA_USADA`, donde ya llegó.
BUSCAR_EDICTOS_YA_PEDIDA = """\
Ya tenés una búsqueda pedida con este nombre: {nombre}.

Te escribimos acá cuando la terminemos, aunque no encontremos nada."""
# El cupo de búsquedas hacia atrás. Nunca «ya la usaste y perdiste»: dice cuándo
# se libera la próxima, que es lo único que puede hacer con esta pantalla. La
# curva de tramos es nuestra y no se explica.
BUSCAR_EDICTOS_SIN_CUPO = """\
Por ahora no podés pedir más búsquedas por nombre.

La próxima búsqueda por nombre se libera el {fecha}."""
# Solo con seguimiento activo: sin él no hay nombre que estemos mirando. «Los
# nombres que seguís» y no «tus nombres»: el nombre puede ser de otra persona.
BUSCAR_EDICTOS_SIN_CUPO_SIGUE = """\
Lo que ya seguís no cambia: si aparece un edicto con alguno de los nombres que
seguís, te avisaremos igual."""
# Las dos formas, porque `{n}` puede ser 1.
EDICTOS_CUPO_QUEDA = "Te queda 1 búsqueda por nombre."
EDICTOS_CUPO_QUEDAN = "Te quedan {n} búsquedas por nombre."
# Para que «ya pediste tu búsqueda» no termine en una puerta cerrada: quien perdió
# el enlace puede volver a ver lo que ya le dimos. Va pegada a los textos de
# arriba y solo cuando hay un resultado que mandar; no es una búsqueda nueva.
BUSCAR_EDICTOS_VOLVER_A_VER = """\
Y si perdiste el enlace de la información que ya encontramos, te lo mandamos
de nuevo."""
BOTON_EDICTOS_VER_DE_NUEVO = "Ver de nuevo lo que encontramos"
# Lo que contesta el botón. El enlace sale por el despacho de siempre, que crea
# el token (R8, medida 2: el resultado llega por el canal verificado). No promete
# un plazo: lo despacha el sender (`despliegue/systemd/expe-sender.timer`).
EDICTOS_REENVIADO = "Listo, te mandamos el enlace de nuevo por acá."
# Los textos de «otra búsqueda», acotados por el cupo. No hay botón para pedir
# otra: con cupo, escribir /buscar_edictos ya es pedirla. Lo que se pierde se dice
# antes del «sí»: el enlace de la búsqueda anterior deja de andar, y con el
# seguimiento prendido el nombre nuevo reemplaza al anterior (`nueva_busqueda_edictos`).
EDICTOS_OTRA_PASA_SEGUIMIENTO = """\
Las próximas alertas de edictos llegarán con este nombre nuevo, y el anterior ya
no lo seguiremos."""
EDICTOS_OTRA_ENLACE_ANTERIOR = "El enlace de la búsqueda anterior deja de funcionar."
EDICTOS_OTRA_PEDIDA = """\
Listo. Búsqueda en marcha con tu nuevo nombre. Suele demorar menos de un
minuto: te mandamos un mensaje por acá apenas termine, aunque no haya
resultados."""
# Un botón es un mensaje congelado en el tiempo: los de búsquedas anteriores no
# tienen a qué contestar, y esto dice qué pasó.
BUSCAR_EDICTOS_BOTON_VIEJO = """\
Ese botón es de una búsqueda anterior. Con /buscar_edictos ves qué podés hacer
ahora."""
# Con el seguimiento activo no se ofrece prenderlo: sería preguntar lo que el
# estado contesta.
BUSCAR_EDICTOS_YA_SIGUE = """\
Ya hicimos tu búsqueda hacia atrás, y ya te avisamos cuando este nombre aparece
en una publicación nueva: {nombre}."""
# /vigilar con una búsqueda ya pedida: escribir el comando ya es decir que quiere
# seguir. Es una pregunta y no «a partir de hoy te avisaremos»: no queda activa
# hasta tocar el botón, y quien no recorre los botones (lector de pantalla)
# creería estar vigilando. Borrar el nombre tiene su comando (/borrar_nombre).
EDICTOS_SEGUIR_OFRECER = """\
¿Querés que te avisemos cuando este nombre aparezca en una publicación nueva?
{nombre}"""
BOTON_EDICTOS_SEGUIR_ACTIVAR = "Vigilar este nombre"
BOTON_EDICTOS_USAR_OTRO = "Usar otro nombre"
# Los dos estados de la búsqueda pierden cosas distintas: sin resolver, la
# búsqueda que todavía no hicimos; resuelta, el enlace con lo que encontramos.
# «Borrar el nombre no te la devuelve» es cierto: el rastreo usado sobrevive a
# borrar el nombre (R8). No se afirma que no haya otra salida (BORRAR TODO la
# devuelve), y tampoco se la nombra.
# /borrar_nombre borra el nombre y apaga el seguimiento; los expedientes no se
# tocan. Las líneas de abajo salen solo cuando corresponden, porque R8 pide que
# el texto diga que apagar borra los avisos con sus enlaces. «Se desactiva: no
# miramos más» y no «dejamos de avisarte», que suena a silenciar (/menos).
BORRAR_NOMBRE_CONFIRMAR = """\
Borraremos este nombre: {nombre}.

Si estabas vigilando ese nombre, dejamos de hacerlo: no miramos más las
publicaciones nuevas. Tus expedientes no se tocan."""
BORRAR_NOMBRE_ENLACES = ("Los enlaces que te mandamos con lo que encontramos dejan de "
                         "abrir. Si querés guardar algo, abrilo y descargalo antes.")
# La búsqueda pendiente que se pierde al borrar el nombre.
BUSCAR_EDICTOS_BORRAR_PENDIENTE = """\
La búsqueda que pediste todavía no terminó, y no la haremos. Borrar el nombre
no te la devuelve."""
# Con la búsqueda ya hecha, que es donde alguien puede creer que borrando el
# nombre la recupera: la marca de búsqueda usada sobrevive (R8, medida 1).
BORRAR_NOMBRE_NO_DEVUELVE = "Borrar el nombre no te devuelve la búsqueda hacia atrás."
# El banco de pruebas: cuando los límites de R8 están apagados, los
# textos que los anuncian llevan esta salvedad, y /ayuda y /start dicen qué
# está distinto de producción. Solo aparecen en el banco.
PRUEBA_SIN_LIMITES = "En el bot de prueba este límite no corre."
BOT_ENTORNO_PRUEBA = "Este es el bot de prueba. Distinto de producción: {diferencias}."
BORRAR_NOMBRE_SIN = "No tenemos ningún nombre guardado."
BOTON_BORRAR_NOMBRE_SI = "Sí, borrar el nombre"
BOTON_BORRAR_NOMBRE_NO = "Cancelar"
BUSCAR_EDICTOS_BORRADO = "Listo, borramos el nombre."
BUSCAR_EDICTOS_BORRAR_CANCELADO = "Listo, no borramos nada."
EDICTOS_SOBRE_BUSQUEDA_ACTIVADO = ("Listo. Te avisaremos por acá cuando ese nombre "
                                   "aparezca en una publicación nueva.")
# Solo con la búsqueda todavía pendiente: su resultado sale en otro mensaje.
EDICTOS_SOBRE_BUSQUEDA_APARTE = "El resultado de la búsqueda que pediste te llega aparte."
# Para un «no» escrito sobre esa pantalla, que no tiene botón para eso.
EDICTOS_SOBRE_BUSQUEDA_NO = "Listo, no lo vigilamos."
# `EDICTO_QUE_ES` está arriba, antes de `CUERPO_EDICTOS_YA_ESTABAS`, que la usa.
# Qué es un edicto y por qué le importa a quien lo lee: abre la página web de edictos. Es la misma afirmación, al
# nivel del «puede», que `FRASE_DEL_EDICTO` de `tests/test_textos.py` con otra redacción: si una se endurece o se suaviza, las
# dos se miran juntas.
EDICTO_QUE_ES_Y_POR_QUE = ("Un edicto es un aviso que publica el juzgado cuando no puede encontrar a una persona para "
                           "notificarla. Si sale a tu nombre, te pueden dar por notificado aunque nunca lo hayas leído.")
# `/edictos` a secas pregunta cuál de los dos solo cuando hay dos: con el
# seguimiento activo o la búsqueda ya pedida, el bot hace lo único que se puede.
# «Edicto» no puede aparecer sin explicar en el primer mensaje de quien llega a
# /edictos, así que abre con qué es y por qué le importa, la misma frase que la
# página web de edictos. Sin emojis y sin nombrar cada cuánto miramos: «cada
# edicto nuevo» es cierto con cualquier cadencia. La ventana sale de la misma
# constante que usa la búsqueda.
EDICTOS_CUAL = EDICTO_QUE_ES_Y_POR_QUE + f"""

Te ayudamos de dos maneras, y podés usar las dos:

Buscar ahora: revisamos los edictos {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} y te contamos si aparece tu nombre. Miramos una vez; si querés que sigamos mirando, tocá «Avisarme si aparece».

Avisarte desde hoy: miramos cada edicto nuevo y te escribimos si aparece tu nombre."""
BOTON_EDICTOS_CUAL_BUSCAR = "Buscar ahora"
# La única excepción a «ningún botón con avisar»; el motivo está en
# `test_ningun_boton_usa_avisar_como_verbo`.
BOTON_EDICTOS_CUAL_SEGUIR = "Avisarme si aparece"
BOTON_BUSCAR_EDICTOS_SI = "Sí, buscar"

# Una línea, solo cuando se escribió un apellido. Empieza y termina con un salto
# para que el hueco de `{advertencia}` quede bien con y sin ella.
EDICTOS_UN_SOLO_APELLIDO = """\

Con un solo apellido aparecerán más personas que se llamen igual o similar.
"""
# **La salida va en un párrafo aparte**: pegada a una primera línea de 77
# caracteres, el reflow las junta en una. **Y es una constante para los cuatro
# mensajes de después del sí**: quien cae en cualquiera tiene que saber cómo parar.
EDICTOS_PARA_DEJAR = "Para dejar de vigilarlo: /vigilar."
# Una sola promesa, y que avisamos también si no encontramos nada. La salida va
# en párrafo aparte (el reflow pega renglones largos).
EDICTOS_ACTIVADO = ("Listo, vigilamos ese nombre. Te avisamos cuando termine la "
                    "primera búsqueda, aunque no encontremos nada.\n\n"
                    + EDICTOS_PARA_DEJAR)
# Con el archivo sin cubrir la ventana, la búsqueda no arranca: la tanda deja el
# rastreo pendiente hasta que el archivo esté completo, y llenarlo lleva días.
# Decirlo es el hecho; callarlo deja a la persona esperando. Si el pendiente se
# queda quieto, la alerta de rastreos trabados del resumen nos avisa. Nombra el
# período que falta, que es el del nombre.
EDICTOS_ACTIVADO_SIN_ARCHIVO = f"""\
Listo, vigilamos ese nombre.

Todavía no tenemos las publicaciones {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)}; cuando las tengamos, revisamos y te avisamos. Después, cada publicación nueva.

{EDICTOS_PARA_DEJAR}"""
# Al activar con el archivo completo y las búsquedas quietas, el texto no promete
# cuándo; que los avisos de publicaciones nuevas salen se mantiene, porque no
# depende del rastreo. Un párrafo es una línea (el reflow, con test).
EDICTOS_ACTIVADO_DEMORADO = f"""\
Listo, vigilamos ese nombre. Si aparece en una publicación nueva, te escribimos acá.

La búsqueda en las publicaciones {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} puede demorar: ahora mismo hay búsquedas esperando desde hace horas. Tu pedido queda anotado y te escribimos acá en cuanto la hagamos.

{EDICTOS_PARA_DEJAR}"""
# Activado con el rastreo ya usado no hay búsqueda que terminar. «El nombre que
# nos diste» y no «tu nombre»: no sabemos si es de quien lo declaró (R8).
EDICTOS_ACTIVADO_SOLO_NUEVAS = ("Listo, vigilamos ese nombre. Si aparece en una "
                                "publicación nueva, te escribimos acá.\n\n"
                                + EDICTOS_PARA_DEJAR)
# Nada se guarda hasta el "Sí", así que es cierto.
EDICTOS_NO_ACTIVADO = "Listo, no lo vigilamos y no guardamos el nombre."
# Varios nombres por cuenta, hasta `EDICTOS_CAMBIO_CONFIRMAR`: lista, tocar uno,
# ficha con sus acciones, como `/expedientes`. El renglón de la lista lleva solo
# el alias y nunca el nombre (R8).
EDICTOS_LISTA = "Los nombres que vigilás"
# La ficha muestra el nombre sin tocar R1: es una pantalla que la persona abrió
# a propósito, y es donde ve a qué nombre corresponde el alias de los avisos.
EDICTOS_FICHA = """\
Vigilamos este nombre: {nombre}.

Miramos cada publicación nueva y te avisamos si aparece."""
# Solo con la búsqueda hacia atrás sin resolver: su resultado llega en otro
# mensaje, y decirlo evita que lo espere en esta pantalla.
EDICTOS_FICHA_BUSQUEDA_APARTE = ("La búsqueda en las publicaciones {ventana} te "
                                 "llega aparte.")
BOTON_EDICTOS_VIGILAR_OTRO = "Vigilar otro nombre"
# «Corregir» es el caso legítimo de cambiar el nombre: el rastreo todavía no
# corrió, así que reemplazarlo no gasta ninguna búsqueda. Corrido el rastreo,
# este botón no sale.
BOTON_EDICTOS_CORREGIR = "Corregir el nombre"
# Solo en la pantalla de una búsqueda suelta: ocupa uno de los lugares hasta que
# se borra.
BOTON_EDICTOS_BORRAR_NOMBRE = "Borrar el nombre"
BOTON_EDICTOS_DEJAR = "Dejar de vigilar"
# El tope de nombres vigilados; el número sale de `politicas.MAX_NOMBRES_VIGILADOS`
# en palabras.
EDICTOS_TOPE_NOMBRES = ("Podés vigilar hasta {n} a la vez. Para agregar otro, "
                        "dejá de vigilar uno.")
# El alias se pide en el alta, como el del expediente: es lo que el aviso puede
# decir sin decir el nombre. No dice «una palabra» (con test): el alias admite
# espacios. Un alias que no sirve se contesta con los textos del alias de un
# expediente. Sin ejemplos: solo un consejo y los límites técnicos.
EDICTOS_ALIAS_CONSEJO = ("Elegí algo corto que solo vos entiendas, porque el aviso se ve en la "
                         "pantalla bloqueada de tu celular.")
EDICTOS_PREGUNTA_ALIAS = f"""\
¿Cómo querés que lo llamemos en los avisos? {EDICTOS_ALIAS_CONSEJO}"""
# Un nombre que ya se vigila no es un fallo nuestro: se contesta antes de pedir
# el alias, en vez de dejar que salte el unique de la base.
EDICTOS_YA_VIGILADO = "Ese nombre ya lo vigilás. Lo ves en /edictos."
EDICTOS_ALIAS_REPETIDO = "Ya estás usando ese nombre corto. Probá con otro."
# Cambiar el alias no es «Corregir el nombre»: ese cambia a quién se busca (con
# los límites de R8) y esto cómo lo llamamos en los avisos, así que el botón sale
# siempre. Dice «alias» porque `/alias` ya es la palabra para los expedientes.
BOTON_EDICTOS_ALIAS = "Cambiar el alias"
# La pregunta dice cuál es el de ahora.
EDICTOS_PREGUNTA_ALIAS_NUEVO = f"""\
Ahora lo llamamos «{{alias}}». ¿Cómo querés que lo llamemos en los avisos? {EDICTOS_ALIAS_CONSEJO}"""
# El recibo dice el nuevo: verlo escrito deja comprobar que quedó como quería.
EDICTOS_ALIAS_CAMBIADO = 'Listo: ahora lo llamamos «{alias}».'


_NOMBRES_EN_PALABRAS = {1: "un nombre", 2: "dos nombres", 3: "tres nombres",
                        4: "cuatro nombres", 5: "cinco nombres"}


def nombres_en_palabras(n):
    """«dos nombres», para el texto del tope.

    En palabras, como la ventana de edictos, y siguiendo el valor de
    `politicas.MAX_NOMBRES_VIGILADOS`. Hasta cinco: más que eso necesita otra frase.
    """
    return _NOMBRES_EN_PALABRAS[n]


# Sin «Desactivar» en la ficha: desactivar borra el nombre (R8), y borrar el
# nombre tiene su acción.
EDICTOS_CAMBIO_CONFIRMAR = """\
Usaremos este nombre para la búsqueda: {nombre}.

Como ya revisamos el historial con el nombre anterior, con este dato nuevo solo
estaremos atentos a las publicaciones que salgan a partir de hoy.
{advertencia}
¿Confirmamos el cambio?"""
# Con la búsqueda pendiente no se cambia el nombre: se descartaría el resultado
# del anterior y el nuevo quedaría sin la búsqueda que la pantalla promete.
# «Suele tardar menos de un minuto» solo con el archivo completo.
EDICTOS_CAMBIO_BUSQUEDA_EN_CURSO = """\
Tenés una búsqueda en curso con este nombre: {nombre}. Podés cambiarlo cuando
termine, que suele tardar menos de un minuto. Te escribimos por acá con el
resultado."""
EDICTOS_CAMBIO_BUSQUEDA_EN_CURSO_SIN_ARCHIVO = """\
Tenés una búsqueda en curso con este nombre: {nombre}. Podés cambiarlo cuando
termine. Te escribimos por acá con el resultado."""
# Sin búsqueda hacia atrás con este nombre: el seguimiento se activó con la
# búsqueda ya usada, así que no hay historial que revisar.
EDICTOS_CAMBIO_CONFIRMAR_SIN_BUSQUEDA = """\
Usaremos este nombre para la búsqueda: {nombre}.

Con este nombre solo estaremos atentos a las publicaciones que salgan a partir
de hoy.
{advertencia}
¿Confirmamos el cambio?"""
EDICTOS_CAMBIADO = "Listo, cambiamos el nombre."
EDICTOS_CAMBIO_CANCELADO = "Listo, vigilamos el nombre de antes."
# «Usar otro nombre» desde /vigilar con una búsqueda, cuando no hay seguimiento.
EDICTOS_CAMBIO_CANCELADO_SIN_SEGUIMIENTO = "Listo, no cambiamos nada."
# Un párrafo es una línea: el reflow del bot solo junta renglones de 60
# caracteres o más (un test recorre todas las constantes de edictos).
EDICTOS_TOPE_CAMBIOS = f"""\
Ya cambiaste el nombre {politicas.MAX_CAMBIOS_NOMBRE_EDICTOS} veces en los últimos {politicas.DIAS_VENTANA_CAMBIOS_NOMBRE} días. Por ahora no podemos cambiarlo de nuevo. Podrás cambiarlo a partir del {{fecha}}."""
EDICTOS_APAGAR_CONFIRMAR = """\
Si dejamos de vigilar ese nombre, lo borramos y ya no podrás abrir los
edictos que te mandamos. Si necesitás guardar alguno, abrilo y descargalo antes."""
EDICTOS_APAGADO = "Listo, dejamos de vigilarlo y borramos el nombre."
EDICTOS_APAGAR_CANCELADO = "Listo, sigue activo y no borramos nada."
BOTON_EDICTOS_ACTIVAR = "Sí, vigilalo"
BOTON_EDICTOS_CAMBIAR_SI = "Sí, cambialo"
BOTON_EDICTOS_NO = "No, cancelar"

# Los edictos de un expediente seguido: la IUE la declaró la propia persona, así
# que no hay homónimos ni nombre que borrar. Nunca la IUE, siempre el alias (R1).
# Seguir un expediente incluye los avisos de edictos, sin interruptor: no hay
# comando, botón ni estado que mostrar (`edictos_avisar` queda en la base para
# operación). Los dos botones de la ficha:
BOTON_EXPEDIENTE_BAJA = "Dejar de seguir"
BOTON_EXPEDIENTE_MOVIMIENTOS = "Ver movimientos"

# LA FICHA. El alias es el título, y debajo lo que define a ese expediente hoy.
# El edicto en la historia: en cuántas publicaciones y hasta cuándo, porque un
# edicto se publica diez días hábiles (artículo 89) y lo que importa es que sigue
# saliendo. No afirma ningún plazo: lo fija cada edicto.
DIA_EDICTO_TITULO = "Edicto"
DIA_EDICTO_DETALLE = ("Se publicó un edicto de este expediente. "
                      "Salió en {publicaciones} publicaciones, del {desde} al {hasta}.")
# Con una sola publicación, otro texto: el primer día de todo edicto, que es
# cuando más se mira, no puede decir «1 publicaciones, del 07/10 al 07/10».
DIA_EDICTO_DETALLE_UNA = ("Se publicó un edicto de este expediente. "
                          "Por ahora salió una vez, el {desde}.")
DIA_EDICTO_VER = "Ver el edicto"
# En la página el título lleva la fecha, que ahí no se imprime aparte. En el bot
# y en el correo no, porque el renglón del día ya la trae.
DIA_EDICTO_PAGINA = "Edicto del {fecha}"
# `/ultimos` es una sola lista cronológica con los movimientos, las resoluciones
# y los edictos mezclados, que es la misma historia; un edicto no se acota al
# rango de los movimientos, porque desaparecería justo cuando más importa. La
# fecha va en su columna (por eso los hechos se escriben sin fecha), los
# renglones van solo con el nombre de la oficina, y las varias de un día se unen
# con `dias.frase_paso`. Un día con resolución dice «Resolución», uno con edicto
# «Edicto», y les sigue un enlace que dice qué abre.
BOT_ULTIMOS_LISTA_TITULO = "Últimos movimientos del expediente:"
BOT_ULTIMOS_LINEA = "{fecha}: {hecho}"
BOT_ULTIMOS_RANGO = "{desde} al {hasta}"
# Con dos resoluciones en un día, el plural: es la misma cuenta del título de la página.
HECHO_RESOLUCION = "Resolución"
HECHO_RESOLUCIONES = "Resoluciones"
HECHO_EDICTO = "Edicto"
# Sin flecha, como los enlaces de la web. El enlace dice qué abre: en la lista de
# enlaces del lector de pantalla, «ver, ver, ver» no distingue nada.
BOT_VER_RESOLUCION = "ver la resolución"
BOT_VER_EDICTO = "ver el edicto"

# Solo sin movimientos en la base: con ellos, la ficha dice qué pasó y dónde está.
BOT_EXPEDIENTE_FICHA_MOVIMIENTO = "Último movimiento: {fecha}."
# «Último movimiento» con la fecha sola no dice qué pasó ese día. Si el último día trajo una resolución, se dice;
# dónde está va debajo con la misma línea del alta (`sesion.linea_donde_esta`) y la explicación de cada oficina,
# como el aviso. El texto de la resolución no se
# guarda (R2): se lee con «Ver movimientos».
BOT_EXPEDIENTE_FICHA_RESOLUCION = "El {fecha} el juzgado dictó una resolución. Para leerla, tocá «{boton}»."
BOT_EXPEDIENTE_FICHA_RESOLUCIONES = "El {fecha} el juzgado dictó {n} resoluciones. Para leerlas, tocá «{boton}»."
# Qué hacemos con este expediente, en una línea: describe, no ofrece, porque no
# hay nada que activar ni desactivar.
BOT_EXPEDIENTE_FICHA_AVISOS = "Te avisamos cuando se mueve y si aparece en un edicto."

# ---------------------------------------------------------------------------
# Qué es esto
# Una sola fuente para los dos canales: la página `/faqs` y el comando del bot
# salen de estas constantes, porque son justo las frases donde dos versiones
# harían daño (qué somos, qué no somos, qué no podemos ver). Son párrafos
# separados por línea en blanco: la página los convierte a `<p>` y el bot los
# reflowea al enviar.

# El título de la página son las preguntas. Es el mismo texto del `<title>` y del
# enlace de la cabecera.
QUE_ES_TITULO = "Preguntas frecuentes"

# Las preguntas frecuentes, en preguntas y respuestas porque así las busca una
# persona (llega con una duda) y así las lee una máquina (el JSON-LD de la página).
# `test_la_faq_conserva_lo_que_decia_la_prosa` exige las afirmaciones revisadas,
# una por una. Una sola fuente para la página y el bot; la derivación entra como
# `DERIVACION`. «¿Qué hago si me llega un aviso y no entiendo nada?» va segunda:
# a esta página se llega desde el pie de una resolución.
# La pregunta a la que enlaza el pie de la página de detalle, constante para que
# el enlace y la pregunta digan lo mismo.
# El botón del resumen en lenguaje llano y la oración de /faqs que dice a dónde va el texto cuando se aprieta.
# Acá y no con los demás textos del botón porque la FAQ de abajo los usa; con la llave apagada la oración no se publica.
EXPLICACION_BOTON_IA = "Explicar esta resolución"
LLANO_IA_FAQ = (f"Si apretás «{EXPLICACION_BOTON_IA}» en una resolución, le mandamos el texto de esa resolución "
                "a un proveedor de inteligencia artificial para que la explique. La explicación no se guarda.")
PREGUNTA_NO_ENTIENDO ='Me llegó un aviso pero no entiendo qué significa, ¿qué hago?'
# La del tope, constante porque la usan la lista, los grupos y el lugar donde
# entra la de límites con edictos.
PREGUNTA_TOPE = '¿Cuántos expedientes puedo seguir al mismo tiempo?'
PREGUNTA_AUDIENCIAS = '¿Dónde veo las audiencias de mi expediente?'
# Para quien busca «consulta audiencias poder judicial». No enlaza la consulta, que no respondía al probarla; en ella
# se busca por materia, sede y fechas, no por número de expediente. La oferta del calendario existe hoy
# (PREGUNTA_AUDIENCIAS).
PREGUNTA_CONSULTA_AUDIENCIAS = '¿Cómo consulto las audiencias en el Poder Judicial?'
# El paréntesis sobre «Seguir por Telegram» en las preguntas frecuentes: nombra Telegram, así que solo sale cuando el bot es público
# (`test_ninguna_tapada_se_publica_con_el_bot_apagado`); con el bot sin anunciar no hay «Seguir por Telegram» que lo justifique.
SALVO_MINUTOS_TELEGRAM = " (salvo unos minutos, si seguís por Telegram)" if politicas.BOT_PUBLICO else ""
PREGUNTA_ATAQUES = '¿Guardan mi dirección IP cuando busco en la web?'

# El bot, por su dirección. Lo enlazan el alta, la portada y «¿Tengo que crear
# una cuenta?».
# El otro nombre del sitio para los buscadores: el dominio, que no coincide con el nombre.
SITIO_NOMBRE_ALTERNATIVO = "expe.com.uy"
# Lo que Telegram muestra del bot antes de tocar «Iniciar»: la corta en la página de `t.me/<bot>` (no «Somos
# expe.com.uy»), la larga en el chat vacío. Las publica el arranque del bot (`api.publicar_descripciones`), así que
# cambian con el despliegue y no a mano en BotFather. Topes de Telegram: 120 y 512 caracteres.
BOT_DESCRIPCION_CORTA = "Te avisamos cuando se mueve tu expediente judicial o aparece un edicto con tu nombre. Gratis."
BOT_DESCRIPCION = ("expe sigue tus expedientes en el Poder Judicial de Uruguay y te escribe por acá cuando hay novedades, "
                   "en palabras claras. También te avisa si sale un edicto con tu nombre. Tocá Iniciar para empezar.")
BOT_TELEGRAM_URL = f"https://t.me/{politicas.BOT_USUARIO}"  # En el banco, el bot de prueba


def bot_telegram_url(origen):
    """El enlace al bot con la puerta de la que viene: el `start` es el
    nombre de la puerta, no un dato de nadie."""
    return f"{BOT_TELEGRAM_URL}?start={origen}"

# Un enlace adentro de una respuesta («Probalo acá»). Las respuestas son texto
# plano que se escapa entero al pasar a HTML (`parrafos`), así que el enlace se
# escribe con esta forma y la página lo convierte después de escapar, solo a una
# dirección https de estos sitios. `sin_enlaces` lo deja como texto para el
# JSON-LD y los canales sin enlaces.
HOSTS_DE_ENLACES_PROPIOS = ("expe.com.uy", "www.expe.com.uy", "t.me", "expedientes.poderjudicial.gub.uy")
# Las direcciones de afuera que pasan, exactas y no por sitio (como `politicas.CODIGO_URL`): la de Expe+, adonde la
# pregunta «¿expe es lo mismo que Expe+?» manda a quien llegó buscándolo.
EXPE_MAS_URL = "https://www.expe.edu.uy"
# La tesis de Miller Genta en Colibrí, el repositorio de la Universidad de la República. La pregunta que la nombra
# sale solo con `politicas.TESIS_EN_FAQ`; el texto va tal cual.
TESIS_URL = "https://www.colibri.udelar.edu.uy/items/50d2b82e-c3b1-440e-8694-864efae53151"
ENLACES_DE_AFUERA_EXACTOS = (EXPE_MAS_URL, TESIS_URL)
PREGUNTA_TESIS = "¿Por qué expe explica con palabras simples?"
RESPUESTA_TESIS = ("Porque entender lo que pasa en tu juicio no debería depender de saber Derecho. Escribimos siguiendo "
                   "las pautas de lenguaje claro, inspirados en la tesis «[El derecho a comprender](" + TESIS_URL + ")», de María Emilia Miller Genta (Universidad de la República, 2025).")
PREGUNTA_EXPE_MAS = "¿expe es lo mismo que Expe+?"
PREGUNTA_CORREO = "¿Puedo recibir los avisos por correo?"
PREGUNTA_EXPEDIENTE_POR_NOMBRE = "¿Se puede consultar un expediente por nombre y apellido?"
ENLACE_EN_TEXTO = re.compile(r"\[([^\]\n]+)\]\((https://[^)\s]+)\)")


def enlace(texto, url):
    return f"[{texto}]({url})"


# /ayuda-gratuita: el directorio de `recursos.py`, con la fuente al lado de cada uno.
# Nadie nuestro verificó ninguno, así que la página no presenta ninguno como verificado: dice de dónde sale cada dato y
# cuándo lo copiamos. La línea de requisitos repite la FAQ revisada («según tus ingresos; preguntá antes si cumplís los
# requisitos»), y no afirma qué juicio pide abogado: eso está en la consulta al abogado.
# Va en la nota del pie de las páginas, debajo de `PIE_PAGINA`, que no cambia: es el mismo texto que llevan los avisos.
PIE_AYUDA_GRATUITA = enlace("Dónde atienden y cómo contactarlos", AYUDA_GRATUITA_URL) + "."
AYUDA_GRATUITA_TITULO = "Asesoramiento legal gratuito"
AYUDA_GRATUITA_RESPUESTA = (f"Si no tenés abogado, {DEFENSORIA}. Atienden según tus ingresos y cada uno tiene sus "
                            "requisitos.")
# Con la fecha de `recursos.copiado_el`. Sin fecha va la segunda forma, que no inventa ninguna.
# Dicho como instrucción. No dice «la página oficial»: varias fuentes son de otro (la guía de oficinas del Poder
# Judicial, ADEPU, la Intendencia), y la página de cada uno nombra la suya.
AYUDA_GRATUITA_DE_DONDE = ("Estos datos los copiamos el {fecha} de la página que figura como fuente en cada uno, y "
                           "pueden haber cambiado: antes de ir, llamá para confirmar.")
AYUDA_GRATUITA_DE_DONDE_SIN_FECHA = ("Estos datos los copiamos de la página que figura como fuente en cada uno, y "
                                     "pueden haber cambiado: antes de ir, llamá para confirmar.")
AYUDA_GRATUITA_GRUPOS = {
    "defensoria": "Defensoría Pública",
    "consultorios": "Consultorios jurídicos gratuitos",
    "mediacion": "Centros de mediación del Poder Judicial",
    "otros": "Otros servicios sin costo",
}
AYUDA_GRATUITA_FUENTE = "Fuente"
AYUDA_GRATUITA_SEDES = "Dónde atiende"
# Sin directorio (el archivo no está o no se lee) la página lo dice y manda a la fuente oficial, en vez de quedar vacía.
AYUDA_GRATUITA_SIN_DATOS = ("Ahora no podemos mostrar la lista. Las defensorías de todo el país están en la guía de "
                            "oficinas del Poder Judicial.")
AYUDA_GRATUITA_SIN_DATOS_ENLACE = ("Guía de oficinas del Poder Judicial", "https://www.poderjudicial.gub.uy/guia-de-oficinas")


def sin_enlaces(texto):
    return ENLACE_EN_TEXTO.sub(r"\1: \2", texto)


# Lo que dicen los textos sobre el código: ninguno lo da por publicado hasta que lo
# esté, y ninguno queda falso después. Los decide `politicas.CODIGO_URL`, la
# dirección del repositorio público, que es None mientras no exista.
def _textos_codigo(url):
    if url:
        return {
            "frase": f"El código de expe es software libre (licencia EUPL) y está publicado en {url}, "
                     "para que cualquiera pueda ver cómo funciona y revisarlo.",
            "pagina": "El código de expe es software libre (licencia EUPL), y "
                      + enlace("está publicado", url) + " para que cualquiera pueda ver cómo funciona y revisarlo.",
            "punto_titulo": "Proyecto abierto, independiente y sin fines de lucro",
            "punto": "Con código libre (licencia EUPL).",
            "pie": "expe · no es una página del Poder Judicial: es independiente y de código abierto",
        }
    return {
        "frase": "Estamos preparando la publicación del código de expe, para que cualquiera pueda ver cómo funciona y revisarlo.",
        "pagina": "Estamos preparando la publicación del código de expe, para que cualquiera pueda ver cómo funciona y revisarlo.",
        "punto_titulo": "Proyecto independiente y sin fines de lucro",
        "punto": "Estamos preparando la publicación de su código.",
        "pie": "expe · no es una página del Poder Judicial: es independiente",
    }


_CODIGO = _textos_codigo(politicas.CODIGO_URL)
CODIGO_FRASE = _CODIGO["frase"]


# Las preguntas frecuentes. Los números salen de `politicas` (el tope de
# expedientes, los nombres vigilados, los cambios, la ventana), el ejemplo de IUE
# es `EJEMPLO_IUE` (R5), y `hola@` sale de `direcciones` y solo se escribe
# mientras esté verificada.
# «Si algún día tenemos que apagar el servicio, te avisaremos por el mismo canal»
# está respaldada por `scripts/avisar_cierre.py`.
# La versión sin edictos (`_sin_edictos`) es la misma página sin nombrar lo que el
# sistema no hace con el seguimiento apagado (R8): sin el grupo «Edictos», y con
# su reescritura en las pocas preguntas que nombran un edicto adentro. Está
# PENDIENTE DE REVISIÓN: no es texto del CSV.

_VECES_EN_PALABRAS = {1: "una vez", 2: "dos veces", 3: "tres veces", 4: "cuatro veces",
                      5: "cinco veces"}

def _probalo(texto, bot_publico):
    """«Probalo acá», solo con el bot público: con el interruptor apagado
    la portada dice «Próximamente», y esta respuesta no puede ofrecer lo que la
    portada niega. Es el mismo `politicas.BOT_PUBLICO` que prende el botón."""
    if not bot_publico:
        return texto
    return f"{texto} Probalo {enlace('acá', BOT_TELEGRAM_URL)}."


_HAY_HOLA = direcciones.publicable(direcciones.HOLA)


def _si_ves_algo_mal():
    """La oración con `hola@`, SOLO mientras la dirección esté verificada."""
    if not _HAY_HOLA:
        return ""
    return f" Si ves algo mal, escribinos a {direcciones.HOLA.direccion}."


def _contacto_de_quienes_somos():
    """El medio del último párrafo de «¿Quiénes están detrás…?»: con la
    dirección, la invitación a escribir; sin ella, solo lo que no hacemos."""
    if not _HAY_HOLA:
        return "\n\nTampoco hacemos"
    return (f"\n\nSi tenés sugerencias o encontraste un error, escribinos a "
            f"{direcciones.HOLA.direccion}. Leemos todo, aunque a veces "
            f"tardamos en responder. Pero por esa vía no hacemos")


# El correo como canal: estos textos dependen del mismo interruptor que el alta
# por correo (`politicas.ALTA_WEB_ACTIVA`), para que nunca se diga que se puede
# elegir correo cuando todavía no se puede. Se lee una vez, al importar.
_CON_CORREO = politicas.ALTA_WEB_ACTIVA
# Las preguntas que no están tapadas dicen «en Telegram» antes de un comando, para que no parezca que se escribe
# en la web; con el bot sin anunciar no nombran Telegram (`test_ninguna_tapada_se_publica_con_el_bot_apagado`).
_CON_BOT = politicas.BOT_PUBLICO

# La frase de la citación por edicto, una sola vez: la usan la FAQ y `/edictos`.
# El defensor de oficio se sostiene con el CGP, artículo 127.1. Sin punto final:
# cada lugar cierra a su manera.
EDICTO_CITADO_FRASE = ("Si un juzgado te cita por edicto y vence el plazo sin "
                       "que te presentes, el juicio sigue adelante igual y el juzgado "
                       "te nombra un defensor de oficio")

# La frase de privacidad, una sola vez, contra `db/schema.sql`: sin carátula, sin
# texto de decretos, y los movimientos son lo que publica la consulta abierta. La
# usan la portada y la pregunta de qué guardamos. No afirma de más: el registro
# de ataques guarda cifrado lo que buscó una conexión que choca con los límites,
# por `politicas.ATAQUES_DIAS_DE_VIDA`.
PRIVACIDAD_FRASE = ("No guardamos los nombres de las partes ni el texto de las resoluciones. Solo si una conexión choca con los límites de búsqueda, "
                    f"guardamos cifrado lo que buscó, por {politicas.ATAQUES_DIAS_DE_VIDA} días y para frenar abusos.")

# Los números y las direcciones salen de `politicas` y `direcciones`. La versión
# publicada es la con edictos (`_FAQ`); la sin edictos (`FAQ_SIN_EDICTOS`) saca el
# grupo de edictos y reescribe con `_SIN_EDICTOS` las pocas preguntas que los
# nombran (R8: con el seguimiento apagado, la página no ofrece lo que el sistema no
# hace). El canario ata cada base derivada a la versión de la que sale.
# El orden es el de la página: grupo, pregunta, respuesta.
_FAQ = (
    ('Empezá por acá',
     '¿Qué es expe y para qué sirve?',
     """\
expe es una herramienta gratuita para que cualquier persona pueda seguir su
propio trámite judicial en Uruguay, sin depender de que alguien más le
avise. Hacemos dos cosas, y cada una se activa por separado:

- Seguimos expedientes: te avisamos cada vez que hay un movimiento y te
mostramos qué pasó, con una explicación de las palabras difíciles.

- Buscamos y vigilamos edictos: revisamos si un nombre aparece en los avisos
que publican los juzgados.

Tomamos los datos del sistema de consulta pública del Poder Judicial. Somos
un proyecto independiente y sin fines de lucro."""),

    # Para quien llega buscando Expe+, con el texto aprobado tal cual. No nombra el organismo que maneja Expe+,
    # porque no está verificado.
    ('Empezá por acá',
     PREGUNTA_EXPE_MAS,
     f"""\
No. expe sigue expedientes judiciales del Poder Judicial de Uruguay y avisa
cuando se mueven. Si buscás Expe+, está en {enlace('expe.edu.uy', EXPE_MAS_URL)}."""),

    ('Empezá por acá',
     '¿Puedo tener expe como una aplicación en el celular?',
     """\
Sí. No hace falta bajarla de ninguna tienda: se instala desde el navegador y
queda con su ícono en la pantalla.

En Android: abrí expe.com.uy en Chrome, tocá ⋮ arriba a la derecha y elegí
«Añadir app a la pantalla de inicio» (en algunas versiones dice «Instalar
aplicación»).

En iPhone: abrí expe.com.uy en Safari, tocá ⬆ Compartir abajo y elegí
«Agregar a pantalla de inicio»."""),

    ('Empezá por acá',
     '¿Sirve para juzgados de todo el país o solo de Montevideo?',
     """\
Sirve para todo el Uruguay. Cualquier expediente que esté en la consulta
pública del Poder Judicial, de Montevideo o del interior, lo podemos seguir.
Si el tuyo no aparece ahí, nosotros tampoco podemos verlo."""),

    ('Empezá por acá',
     '¿Dónde encuentro el número de expediente (IUE)?',
     f"""\
Está en la citación que recibiste o en cualquier escrito del juicio. El
número figura con la sigla IUE (Identificación Única de Expedientes) y tiene
este formato: {EJEMPLO_IUE}. Si tenés abogado o defensor, también se lo
podés pedir.

Si sabés en qué juzgado está el trámite, podés consultarlo en esa sede. Y si
no tenés ni el número ni el juzgado, probá buscando el nombre en los edictos""" + (
         " en la " + enlace("página de edictos", "https://expe.com.uy/edictos/alta")
         + (" o, en Telegram, escribiendo /buscar_edictos" if _CON_BOT else "") if _CON_CORREO else
         " (en Telegram, escribí /buscar_edictos)" if _CON_BOT else "") + """: si salió uno, ahí figura
el número del expediente."""),

    ('Empezá por acá',
     '¿Tengo que crear una cuenta o registrarme con contraseña?',
     ("""\
No. No hay usuario ni contraseña. En Telegram alcanza con escribirle al bot; por
correo, con escribir tu dirección y tocar el enlace que te mandamos para
confirmarla.

Para darte de baja tampoco hay que entrar a ningún panel: cada aviso trae un
enlace para dejar de seguir ese expediente. Para borrar todo, en Telegram
mandás /borrar_todo; por correo, lo pedís desde el enlace para dejar de recibir
avisos que viene al final de cualquier correo.""" if _CON_CORREO else """\
No. No hay usuario ni contraseña: alcanza con escribirle al bot en Telegram.
Para darte de baja tampoco hay que entrar a ningún panel: cada aviso trae un
enlace para dejar de seguir ese expediente, y si en Telegram escribís
/borrar_todo, se borra todo en el acto.""")),

    # Solo con el correo prendido: con el correo cerrado no se ofrece lo que no se puede.
    # La segunda mitad nombra Telegram solo con el bot público.
    *((('Empezá por acá',
        PREGUNTA_CORREO,
        """\
Sí. En la página para seguir un expediente elegís el correo, escribís tu
dirección y te mandamos un enlace para confirmarla. Desde ahí, los avisos te
llegan por correo, y al pie de cada uno está «Tus expedientes», donde ves lo
que seguís, le ponés nombre a cada uno y elegís si querés todos los avisos o
solo los más importantes.""" + ("""

Si también usás Telegram, son dos cuentas separadas, cada una con sus
expedientes.""" if _CON_BOT else "")),) if _CON_CORREO else ()),

    ('Empezá por acá',
     '¿Por qué usan Telegram en vez de WhatsApp?',
     """\
Porque WhatsApp cobra por cada mensaje automático y obliga a pasar por un
intermediario comercial. Como expe es gratuito e independiente, usamos
Telegram, que nos deja avisarte sin costo, varias veces al día.""" + (
         "" if _CON_CORREO else
         " Por ahora expe funciona por Telegram; el aviso por correo está en "
         "preparación.")),

    ('Empezá por acá',
     '¿Cómo sé si el seguimiento ya quedó activo?',
     ("""\
En Telegram, el bot te lo confirma en el momento, en el mismo chat: busca el
expediente, te pregunta si es el tuyo y te muestra en qué estado está.""" + (
         " Por correo, queda activo cuando tocás el enlace del correo de confirmación, y la página que se abre te lo dice."
         if _CON_CORREO else ""))),

    ('Empezá por acá',
     '¿Puedo seguir el expediente de un familiar o de otra persona?',
     """\
Sí, siempre que tengas el número de expediente (IUE). En Uruguay la consulta
de movimientos judiciales es pública. Los avisos te llegan solo a vos.

Ni esa persona, ni los abogados, ni el juzgado reciben ningún aviso de que
lo estás siguiendo."""),

    ('Empezá por acá',
     'Me llegó un aviso pero no entiendo qué significa, ¿qué hago?',
     """\
Entrá al enlace del aviso. Ahí te mostramos el recorrido del expediente y el
texto de la resolución tal como lo escribió el juzgado, con una explicación
de las palabras difíciles más comunes. Lo que no hacemos es interpretar qué
significa para tu caso ni decirte qué hacer: no conocemos el expediente
completo y una suposición nuestra te podría perjudicar.

Si el texto menciona una audiencia, una intimación, una fecha o un plazo, no
lo dejes pasar: consultá enseguida con un abogado o acercate a la ventanilla
del juzgado. Si no podés pagar un abogado, la Defensoría Pública y los
consultorios jurídicos gratuitos (como el de la Facultad de Derecho de la
Udelar) asesoran sin costo según tus ingresos.""" + (f"\n\n{LLANO_IA_FAQ}" if politicas.LLANO_IA_ACTIVO else "")),

    ('Qué te avisamos y qué no',
     '¿Me van a avisar de cada movimiento que tenga el expediente?',
     """\
Por defecto sí: te avisamos cada vez que el sistema del Poder Judicial
registra un movimiento. Tené en cuenta que muchos son simples pases internos
entre oficinas del mismo juzgado.""" + (
         """

Si sentís que son demasiados mensajes, podés pedir solo lo más
importante, como las resoluciones del juez. En
Telegram escribís MENOS, y MAS para volver a recibir todo""" + (
             "; por correo, lo elegís en «" + CORREO_ENLACE_CUENTA + "», el enlace que viene al pie de cada correo."
             if _CON_CORREO else ".") if _CON_BOT else "")),

    ('Qué te avisamos y qué no',
     '¿Con qué frecuencia revisan si mi expediente se movió?',
     """\
Revisamos el sistema del Poder Judicial varias veces al día, de lunes a viernes, y una vez el sábado a la mañana.
Tené en cuenta que los juzgados no siempre cargan la información en el
momento: un movimiento puede tener fecha de ayer y aparecer en la consulta
pública recién hoy."""),

    ('Qué te avisamos y qué no',
     PREGUNTA_AUDIENCIAS,
     """\
Cuando abrís una resolución del expediente que seguís y esa resolución cita
una audiencia con día y hora, te ofrecemos agregarla a tu calendario. También
podés pedir que te la recordemos una semana, un día o una hora antes.

El aviso
de un movimiento no la trae: está en la resolución. Si pediste que te la
recordemos, el recordatorio sí trae el día, la hora y el juzgado.

La fecha sale de la propia resolución, no de la consulta de audiencias del
Poder Judicial.""" + (
         (" En Telegram, las que encontramos las ves con /audiencias"
          + ("; por correo, en «" + CORREO_ENLACE_CUENTA + "», el enlace al pie de cada correo." if _CON_CORREO else "."))
         if _CON_BOT else "")),

    ('Qué te avisamos y qué no',
     PREGUNTA_CONSULTA_AUDIENCIAS,
     """\
El Poder Judicial tiene una consulta pública de audiencias, donde se elige la
materia, la sede y un rango de fechas. expe no la usa para avisarte: si una
resolución del expediente que seguís cita una audiencia, te ofrecemos
agregarla a tu calendario."""),

    ('Qué te avisamos y qué no',
     '¿Alcanza con los avisos de expe para enterarme de todo lo importante?',
     """\
No siempre. Muchas veces la consulta pública del Poder Judicial solo anota
por qué oficina pasó el expediente, sin decir qué se decidió. Cuando el
juzgado publica el texto de la resolución, te lo mostramos completo en el
enlace del aviso.

Ahí adentro es donde pueden aparecer citaciones a audiencias o medidas
importantes."""),

    ('Qué te avisamos y qué no',
     'Puse mi número de expediente y no muestra nada o dice que es reservado, ¿por qué?',
     """\
En los trámites sensibles, como familia, violencia doméstica, niñez y
adolescencia o causas penales, el juzgado limita el acceso público para
proteger la intimidad de las personas. Si tu expediente es reservado, la
consulta pública del Poder Judicial no entrega la información (o muestra lo
mínimo, sin los textos de las resoluciones). En esos casos expe tampoco
puede ver qué pasó, y tendrás que consultar con tu abogado o en el mostrador
del juzgado."""),

    ('Qué te avisamos y qué no',
     '¿Puedo seguir una denuncia penal en Fiscalía o un trámite en un ministerio?',
     """\
No. expe funciona únicamente con expedientes del Poder Judicial, los que
tienen número IUE. Las denuncias penales que lleva la Fiscalía usan otro
sistema que no es de consulta pública.

Tampoco seguimos expedientes administrativos de ministerios, BPS
(Banco de Previsión Social), intendencias ni audiencias de conciliación en
el Ministerio de Trabajo."""),

    ('Qué te avisamos y qué no',
     '¿Me avisan cuándo vence un plazo para presentar algo?',
     """\
No. Cuando un expediente queda esperando que venza un plazo, el sistema del
Poder Judicial no dice a quién le corre. Puede ser para vos, para la otra
parte o para el juzgado.

Te mostramos el texto de la resolución por si menciona una fecha o una
cantidad de días, pero no calculamos vencimientos, porque el dato no está en
la fuente. Los plazos judiciales son estrictos: confirmalos siempre con un
abogado o en la sede."""),

    ('Qué te avisamos y qué no',
     '¿Un aviso de expe tiene valor de notificación judicial?',
     """\
No. Nuestros mensajes son únicamente informativos y no tienen valor legal.
Las notificaciones oficiales llegan por las vías que dispone el juzgado:
cédula en tu domicilio, notificación electrónica a tu abogado o publicación
de edictos."""),

    ('Qué te avisamos y qué no',
     'Si no me llega ningún aviso, ¿puedo quedarme tranquilo de que no pasó nada?',
     """\
No. Que no te llegue un aviso no garantiza que el expediente esté quieto.
Puede haber actuaciones que todavía no se cargaron en la consulta pública, o
una falla nuestra al leerla."""),

    ('Qué te avisamos y qué no',
     'Hace semanas que no recibo avisos, ¿por qué demora tanto?',
     """\
Hay etapas en las que parece que
no pasa nada: cuando el expediente está «al despacho» esperando que el juez
firme, o mientras corren plazos. Además, en Uruguay los juzgados entran en
receso durante las ferias judiciales: la mayor, entre fines de diciembre y
fines de enero, y la menor, dos semanas en julio.

En esas fechas solo avanzan los asuntos urgentes; el resto queda en pausa."""),

    ('Qué te avisamos y qué no',
     '¿Cuántos expedientes puedo seguir al mismo tiempo?',
     f"""\
Hasta {politicas.TOPE_EXPEDIENTES} a la vez por cuenta. Si te anotaste por dos canales,
cada uno es una cuenta aparte, con su propio tope.

expe está hecho para personas
que siguen sus propios trámites o ayudan a alguien cercano, no para llevar
la cartera de un estudio. Con ese tope también evitamos hacerle consultas de
más al Poder Judicial.

Si llegaste al límite y necesitás seguir otro, primero dejá de seguir
alguno."""),

    ('Edictos',
     '¿Qué es un edicto judicial y por qué me sirve buscarlo?',
     """\
Un edicto es un aviso oficial que publica un juzgado. Sirve para hacer
público un trámite, como una sucesión, un remate o una prescripción, o para citar
a una persona cuyo domicilio no conoce. Te sirve porque casi nadie lee los
edictos, pero tienen efectos legales.

""" + EDICTO_CITADO_FRASE + "."),

    ('Edictos',
     '¿Cómo funcionan la búsqueda y la vigilancia de edictos?',
     (f"""\
Son dos cosas distintas:

- Búsqueda: revisa en el momento las publicaciones
{de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} y te dice si ese nombre
apareció.

- Vigilancia: mira cada publicación nueva de acá en adelante y te avisa si
aparece el nombre que anotaste.

En la web, las dos se piden desde la """
      + enlace("página de edictos", "https://expe.com.uy/edictos/alta")
      + "." + (" En Telegram, escribí /buscar_edictos para buscar y /vigilar para vigilar." if _CON_BOT else "")
      if _CON_CORREO else
      f"""\
Son dos cosas distintas:

- Búsqueda: revisa en el momento las publicaciones
{de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} y te dice si ese nombre
apareció.

- Vigilancia: mira cada publicación nueva de acá en adelante y te
avisa si aparece el nombre que anotaste.""" + (
          "\n\nEn Telegram, escribí /buscar_edictos para buscar y /vigilar para vigilar." if _CON_BOT else ""))),

    ('Edictos',
     'Apareció un edicto con el nombre que busqué, ¿qué hago ahora?',
     """\
Primero, tené en cuenta que puede ser un homónimo: otra persona que se llama
exactamente igual. Para salir de dudas, fijate el juzgado y el número de
expediente (IUE) que figuran en el edicto. Acercate o llamá a esa sede para
confirmar si se trata de vos o de tu familiar.

Con ese número también podés dar de alta el seguimiento del expediente en
expe. Si el trámite es tuyo, actuá rápido: la publicación del edicto cuenta
como notificación legal y los plazos corren aunque recién te enteres."""),

    ('Edictos',
     '¿Qué hacen con el nombre que ingreso para buscar edictos?',
     """\
Solo te pedimos un nombre si usás la búsqueda o la vigilancia de edictos, y
lo usamos solo para cruzarlo con las publicaciones. Cuando lo borrás""" + (
         " (en\nTelegram, escribiendo /borrar_nombre o /borrar_todo" + (
             "; por correo, desde el enlace para dejar de recibir avisos que viene al final de cualquier correo)"
             if _CON_CORREO else ")") if _CON_BOT else
         " (por correo, desde el enlace para dejar de recibir avisos que viene al final de cualquier correo)"
         if _CON_CORREO else "") + """ desaparece de nuestra base. No armamos
listas ni perfiles con los nombres que aparecen en los edictos.

Hay una excepción: si una conexión llega a los límites de la búsqueda,
guardamos cifrado lo que escribió. Está explicado en la pregunta de la
dirección IP."""),

    ('Edictos',
     '¿Puedo buscar en los edictos el nombre de un familiar fallecido o de otra persona?',
     """\
Sí. Los edictos son públicos. En una sucesión, por ejemplo, el edicto sale a
nombre de la persona fallecida.

Ese es el nombre que tenés que cargar para enterarte si alguien abrió el
trámite. Lo que encontremos te llega solo a vos. Esto busca nombres en
edictos publicados; no busca expedientes por nombre, porque el Poder
Judicial solo permite consultarlos por número."""),

    # Con las palabras de la búsqueda «consulta de expedientes por nombre y apellido», y el texto aprobado tal cual
    # (partido en dos párrafos, sin cambiarle una palabra). Va en el grupo de edictos, así que la versión sin edictos
    # no la lleva.
    ('Edictos',
     PREGUNTA_EXPEDIENTE_POR_NOMBRE,
     f"""\
No. El Poder Judicial no tiene una consulta pública de expedientes por
nombre: hay que tener el número (IUE). expe tampoco la tiene, y es a
propósito: unir el nombre de una persona con sus juicios es justo lo que no
queremos guardar.

Lo que sí se puede buscar por nombre son los edictos,
porque son publicaciones hechas para que cualquiera las lea. expe busca tu
nombre en ellos, con sus reglas: {enlace('cómo funciona', 'https://expe.com.uy/edictos')}."""),

    ('Edictos',
     '¿Por qué para los edictos sí se usa el nombre y para los expedientes no?',
     """\
Porque son dos cosas distintas. Para consultar un expediente, el Poder
Judicial exige el número (IUE); no existe un buscador público por nombre de
las partes, y nosotros tampoco lo hacemos. Los edictos, en cambio, son
textos publicados para que cualquiera los lea, y la única forma de saber si
hay uno con tu nombre es buscarlo en el texto."""),

    ('Edictos',
     '¿Cuántos nombres puedo dejar en vigilancia?',
     f"""\
Hasta {nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS)} por cuenta.
Conviene escribir el nombre y los apellidos tal como figuran en la cédula de
identidad, porque así es como los escriben los juzgados. El nombre se puede
cambiar{(' en Telegram, escribiendo /vigilar' + (' o por correo, desde la ' + enlace('página de edictos', 'https://expe.com.uy/edictos/alta') if _CON_CORREO else '') + ',') if _CON_BOT else (' por correo, desde la ' + enlace('página de edictos', 'https://expe.com.uy/edictos/alta') + ',' if _CON_CORREO else '')} hasta {_VECES_EN_PALABRAS[politicas.MAX_CAMBIOS_NOMBRE_EDICTOS]}
cada {politicas.DIAS_VENTANA_CAMBIOS_NOMBRE} días."""),

    ('Edictos',
     '¿Qué pasa si en el edicto escribieron mi nombre con errores o incompleto?',
     """\
Detectamos el edicto si en un mismo aviso están todos los apellidos que nos
diste y tu primer nombre. No importan las mayúsculas, las tildes, el orden
ni partículas como «de» o «del». Pero si el juzgado lo publicó con un error
de tipeo, abreviado o con un solo apellido cuando vos cargaste dos, no lo
encontraremos."""),

    ('Edictos',
     'Si aparece un edicto en la búsqueda, ¿significa que todavía estoy a tiempo?',
     f"""\
No lo sabemos. Buscamos en las publicaciones
{de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} y te mostramos lo que
apareció (si hay muchos, los {politicas.MAX_RESULTADOS_EDICTOS} más nuevos y
cuántos son).

Eso lo confirmás en el juzgado que figura en el aviso o con un abogado."""),

    ('Tus datos',
     '¿La otra parte, los abogados o el juzgado se enteran de que estoy siguiendo el expediente?',
     """\
No, nadie se entera. Ni el juez, ni los funcionarios, ni los abogados, ni la
otra parte reciben ningún aviso de que usás expe: las consultas las hace
nuestro sistema, no vos. Además, por tu privacidad, los avisos no muestran
los nombres de las partes, y el número de expediente va adentro, no en el
asunto ni en la primera línea.

Eso sí: cuidá el enlace que viene en cada aviso, porque cualquiera a quien
se lo reenvíes podrá abrir esa página."""),

    ('Tus datos',
     '¿Hay personas leyendo mi expediente o guardando mis datos?',
     f"""\
No hay nadie leyendo tu caso: el chequeo lo hace un programa, de forma
automática. Guardamos lo mínimo para avisarte: el número de expediente, por
qué oficinas pasó y en qué fechas, y tu forma de contacto.

{PRIVACIDAD_FRASE}

Si abrís una resolución que cita una audiencia, guardamos su día y su hora hasta
que pase, y los recordatorios que pidas. De lo que buscás en la web guardamos
solo tu dirección IP durante {politicas.HORAS_REGISTRO_BUSQUEDAS} horas (mirá la pregunta de la dirección IP).

Cuando abrís el enlace, el texto de las resoluciones lo traemos del Poder
Judicial en ese momento y no lo guardamos.

La lista completa, con cada plazo, está en la {enlace('página de privacidad', 'https://expe.com.uy/privacidad')}.
Cómo se usa expe y qué no hace está en los {enlace('términos de uso', 'https://expe.com.uy/terminos')}."""),

    ('Tus datos',
     PREGUNTA_ATAQUES,
     f"""\
Sí. Cuando buscás un expediente o un nombre en los edictos desde la web,
guardamos tu dirección IP, la hora y el navegador que usás. La dirección IP es
el número que identifica tu conexión a internet.

No guardamos el número de expediente ni el nombre que escribiste{SALVO_MINUTOS_TELEGRAM}. La dirección
IP, la hora y el navegador los borramos a las {politicas.HORAS_REGISTRO_BUSQUEDAS} horas. Sirve para detectar abusos, por ejemplo alguien que prueba
cientos de nombres.

Hay dos casos en que se guarda más.

Primero: si en un día hubo muchas búsquedas en total, o una conexión o una red
pasó los límites, conservamos {politicas.ATAQUES_DIAS_DE_VIDA} días lo de las últimas
{politicas.HORAS_REGISTRO_BUSQUEDAS} horas. Eso incluye tu dirección IP aunque tu búsqueda haya sido normal.

Segundo: si tu conexión llega al límite de búsquedas por nombre, aunque sea una
sola vez, la marcamos. Pasa lo mismo si manda varias veces una búsqueda que el
navegador no preparó bien, por ejemplo con JavaScript bloqueado.

Desde ese momento, y hasta {politicas.ATAQUES_MARCA_HORAS} horas después de su último intento, guardamos
también lo que escribió cada pedido que choca contra un límite, nombres
incluidos. Lo conservamos {politicas.ATAQUES_DIAS_DE_VIDA} días. Si hace falta para una
denuncia, se conserva hasta que esta termine.

Eso queda cifrado: el servidor no puede leerlo y solo lo abre quien está a cargo
del proyecto, con una clave que el servidor no tiene.

El límite lo comparten todas las personas que usan tu misma conexión, como una
casa, una oficina o una red de celular. Si no llegás a esos límites, tu nombre
no se guarda."""),

    ('Tus datos',
     'Si alguien me busca en Google, ¿aparece mi expediente o mi edicto en expe?',
     """\
No. Las páginas que abrís desde nuestros enlaces están marcadas para que los
buscadores no las indexen, y solo puede verlas quien tenga el enlace exacto
que te mandamos."""),

    ('Tus datos',
     '¿Por qué cualquier persona puede ver mi expediente en internet?',
     """\
Porque así funciona la consulta pública del Poder Judicial. Cualquiera que
tenga el número exacto puede ver el recorrido del expediente y sus
resoluciones, salvo en los casos que el juzgado declara reservados. expe no
publica nada nuevo: te facilita la lectura de lo que ya es público."""),

    ('Tus datos',
     '¿Cómo me doy de baja y borro todos mis datos?',
     """\
Para dejar de seguir un expediente, tocá el enlace de baja que viene en
cualquiera de nuestros avisos. Para borrar absolutamente todo de una vez
(expedientes, nombres vigilados y tu cuenta), """ + (
         "en Telegram escribí /borrar_todo" if _CON_BOT else "mandá /borrar_todo en el chat") + """:
se elimina en el acto.""" + ("\n\nSi te anotaste por correo, el enlace de baja de cualquier aviso abre una página que abajo dice «"
       + BORRAR_OFERTA_BOTON + "»: te mandamos un correo para confirmarlo."
       "\n\nTelegram y el correo son cuentas separadas: borrar una no borra la otra." if _CON_CORREO else "")),

    ('Si algo falla',
     '¿Puede fallar el sistema o atrasarse un aviso?',
     f"""\
Sí. A veces el sistema del Poder Judicial no responde, o una falla nuestra
hace que un aviso llegue tarde o no salga. Por eso expe es una ayuda, no tu
única fuente.

Si estás pendiente de una fecha o de una resolución importante, confirmalo
en la consulta oficial, en el juzgado o con tu abogado.{_si_ves_algo_mal()}"""),

    ('Si algo falla',
     '¿Qué pasa si algún día expe deja de funcionar?',
     """\
Puede pasar. Somos un proyecto ciudadano, independiente y gratuito, que
además depende de que la consulta pública del Poder Judicial siga accesible.
Si algún día tenemos que apagar el servicio, te avisaremos por el mismo
canal en el que estás registrado, para que no te quedes esperando."""),

    ('Quiénes somos',
     '¿Tienen alguna relación con el Poder Judicial o el Estado?',
     """\
No. No somos parte del Poder Judicial ni de ningún organismo del Estado, ni
tenemos convenios con ellos. Somos una iniciativa independiente que lee la
consulta pública, que puede mirar cualquier persona."""),

    ('Quiénes somos',
     '¿Tiene algún costo usar expe?',
     """\
No. Seguir expedientes, leer sus resoluciones y buscar o vigilar edictos es
gratis."""),

    ('Quiénes somos',
     '¿Usar expe reemplaza tener un abogado?',
     """\
No. En Uruguay la mayoría de los trámites judiciales requieren la firma de
un abogado (patrocinio letrado). expe te ayuda a estar informado y a
entender en qué está tu expediente, pero no reemplaza el consejo ni el
trabajo de un profesional.

Si no podés costear uno, acercate a la Defensoría Pública o a los
consultorios jurídicos gratuitos (como el de la Facultad de Derecho)."""),

    ('Quiénes somos',
     'Soy abogado o tengo un estudio, ¿puedo usar expe para mi cartera de clientes?',
     f"""\
No. expe está hecho para la persona de a pie que quiere saber qué pasa con
su trámite personal o familiar. No ofrecemos planes comerciales ni servicios
para estudios o empresas.

Por eso mantenemos el tope de {politicas.TOPE_EXPEDIENTES} expedientes por
cuenta."""),

    ('Quiénes somos',
     '¿Quiénes están detrás de expe y cómo me puedo comunicar?',
     ('expe es un proyecto independiente y sin fines de lucro, hecho en Uruguay. Nació de una experiencia concreta: la de no poder enterarse de qué estaba pasando en un expediente propio. ' + CODIGO_FRASE
      + _contacto_de_quienes_somos()
      + ' consultas jurídicas ni revisamos casos: no somos abogados ni tenemos más información que la que muestra la consulta pública.')),

) + ((('Quiénes somos', PREGUNTA_TESIS, RESPUESTA_TESIS),) if politicas.TESIS_EN_FAQ else ())

_SIN_EDICTOS = {
    PREGUNTA_ATAQUES:
        (PREGUNTA_ATAQUES,
         f"""\
Sí. Cuando buscás un expediente en la web, guardamos tu dirección IP, la hora y
el navegador que usás. La dirección IP es el número que identifica tu conexión
a internet.

No guardamos el número de expediente que escribiste{SALVO_MINUTOS_TELEGRAM}. Lo borramos a las
{politicas.HORAS_REGISTRO_BUSQUEDAS} horas. Sirve para detectar abusos, por ejemplo alguien que prueba cientos
de números.

Si en un día hubo muchas búsquedas en total, conservamos {politicas.ATAQUES_DIAS_DE_VIDA} días lo de las
últimas {politicas.HORAS_REGISTRO_BUSQUEDAS} horas. Eso incluye tu dirección IP aunque tu búsqueda haya sido
normal."""),
    '¿Qué es expe y para qué sirve?':
        ('¿Qué es expe y para qué sirve?',
         """\
expe es una herramienta gratuita para que cualquier persona pueda seguir su
propio trámite judicial en Uruguay, sin depender de que alguien más le
avise. Seguimos expedientes: te avisamos cada vez que hay un movimiento y te
mostramos qué pasó, con una explicación de las palabras difíciles.

Tomamos los datos del sistema de consulta pública del Poder Judicial. Somos
un proyecto independiente y sin fines de lucro."""),
    '¿Dónde encuentro el número de expediente (IUE)?':
        ('¿Dónde encuentro el número de expediente (IUE)?',
         f"""\
Está en la citación que recibiste o en cualquier escrito del juicio. El
número figura con la sigla IUE (Identificación Única de Expedientes) y tiene
este formato: {EJEMPLO_IUE}. Si tenés abogado o defensor, también se lo
podés pedir.

Si sabés en qué juzgado está el trámite, podés consultarlo en esa sede."""),
    '¿Un aviso de expe tiene valor de notificación judicial?':
        ('¿Un aviso de expe tiene valor de notificación judicial?',
         """\
No. Nuestros mensajes son únicamente informativos y no tienen valor legal.
Las notificaciones oficiales llegan por las vías que dispone el juzgado:
cédula en tu domicilio o notificación electrónica a tu abogado."""),
    'Si alguien me busca en Google, ¿aparece mi expediente o mi edicto en expe?':
        ('Si alguien me busca en Google, ¿aparece mi expediente en expe?',
         dict((p, r) for _, p, r in _FAQ)['Si alguien me busca en Google, ¿aparece mi expediente o mi edicto en expe?']),
    '¿Cómo me doy de baja y borro todos mis datos?':
        ('¿Cómo me doy de baja y borro todos mis datos?',
         """\
Para dejar de seguir un expediente, tocá el enlace de baja que viene en
cualquiera de nuestros avisos. Para borrar absolutamente todo de una vez
(expedientes y tu cuenta), """ + (
         "en Telegram escribí /borrar_todo" if _CON_BOT else "mandá /borrar_todo en el chat") + """: se elimina en el
acto.""" + ("\n\nSi te anotaste por correo, el enlace de baja de cualquier aviso abre una página que abajo dice «"
       + BORRAR_OFERTA_BOTON + "»: te mandamos un correo para confirmarlo."
       "\n\nTelegram y el correo son cuentas separadas: borrar una no borra la otra." if _CON_CORREO else "")),
    '¿Tiene algún costo usar expe?':
        ('¿Tiene algún costo usar expe?',
         """\
No. Seguir expedientes y leer sus resoluciones es gratis."""),
}

GRUPO_EDICTOS = "Edictos"

# Mientras el bot no es público, las preguntas que lo ofrecen como canal no se
# publican: no habría ningún enlace público al bot. Cuelgan del mismo
# interruptor que el botón (`BOT_PUBLICO`). Las que cargan un derecho (borrar
# todo, cuidar los datos) no se tapan nunca: un derecho necesita un lugar donde
# ejercerse.
_TAPADAS_SIN_BOT = (
    '¿Tengo que crear una cuenta o registrarme con contraseña?',
    '¿Por qué usan Telegram en vez de WhatsApp?',
    '¿Cómo sé si el seguimiento ya quedó activo?',
)


def _sin_las_del_bot(pares):
    """Las publicables: sin las que nombran el bot mientras no sea público.

    Se compara contra todos los títulos que una tapada puede tener
    (`tapadas_y_retitulos`): mirando uno solo, la pregunta se publicaría con el otro.
    """
    if politicas.BOT_PUBLICO:
        return pares
    return tuple((p, r) for p, r in pares if p not in tapadas_y_retitulos())


def tapadas_y_retitulos():
    """Las tapadas con todos los nombres que pueden tener, en una sola
    definición para el filtro y los tests. Hoy ninguna tiene otro título en la
    versión sin edictos; la función existe para el día que alguna lo tenga."""
    return frozenset(_TAPADAS_SIN_BOT)


_CON_EDICTOS_PLANA = tuple((p, r) for _, p, r in _FAQ)
FAQ_SIN_EDICTOS = tuple(_SIN_EDICTOS.get(p, (p, r))
                        for g, p, r in _FAQ if g != GRUPO_EDICTOS)


def _armar_grupos():
    """Los grupos, en el orden de `_FAQ`. Una pregunta con dos títulos (uno por
    versión) va con los dos: cada versión muestra uno solo."""
    grupos = {}
    for g, p, _ in _FAQ:
        grupos.setdefault(g, []).append(p)
        if p in _SIN_EDICTOS:
            grupos[g].append(_SIN_EDICTOS[p][0])
    return tuple((g, tuple(dict.fromkeys(ps))) for g, ps in grupos.items())


# Agrupadas por el momento en que alguien pregunta, en seis grupos.
_GRUPOS = _armar_grupos()


def _agrupar(pares):
    """Los pares en grupos, en el orden de `_GRUPOS`. Lo que no está en ningún
    grupo NO se pierde en silencio: el test exige que no quede ninguna suelta.

    Un grupo sin ninguna pregunta no sale: es el de edictos con el seguimiento
    apagado, y un título con nada abajo es una promesa vacía en la página.
    """
    por_pregunta = dict(pares)
    grupos = ((titulo, tuple((p, por_pregunta[p]) for p in preguntas
                             if p in por_pregunta))
              for titulo, preguntas in _GRUPOS)
    return tuple((titulo, pares) for titulo, pares in grupos if pares)


FAQ_CON_EDICTOS_AGRUPADA = _agrupar(_sin_las_del_bot(_CON_EDICTOS_PLANA))
FAQ_SIN_EDICTOS_AGRUPADA = _agrupar(_sin_las_del_bot(FAQ_SIN_EDICTOS))

FAQ_AGRUPADA = (FAQ_CON_EDICTOS_AGRUPADA if politicas.EDICTOS_ACTIVO
                else FAQ_SIN_EDICTOS_AGRUPADA)

# La lista plana se deriva de la agrupada y no al revés: el orden de la página
# es el de los grupos. La usan el JSON-LD, las anclas y los tests.
FAQ_CON_EDICTOS = tuple(par for _, pares in FAQ_CON_EDICTOS_AGRUPADA for par in pares)
FAQ = tuple(par for _, pares in FAQ_AGRUPADA for par in pares)


def ancla_faq(pregunta):
    """El id de una pregunta en `/faqs`, sacado del título y no del orden.

    Por el título y no por posición: agregar o sacar una pregunta no mueve las
    demás. Las anclas `pN` de antes siguen vivas por `ANCLAS_ANTERIORES`.
    """
    plano = unicodedata.normalize("NFKD", pregunta.lower())
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", plano).strip("-")


# Las anclas `pN` publicadas. `/que-es#p22` tiene que seguir llevando a la misma
# pregunta en `/faqs`: el fragmento no llega al servidor, así que la página
# declara cada `pN` dentro de la pregunta a la que apuntaba. El orden y los
# títulos son los de cuando se publicaron; el título de hoy sale de
# `TITULOS_ANTERIORES`.
ANCLAS_ANTERIORES = {
    "p1": "¿Qué es expe?",
    "p2": "¿Cómo consigo el número de mi expediente?",
    "p3": "¿Tengo que crear una cuenta?",
    "p4": "¿Cómo sé si quedé registrado?",
    "p5": "¿Puedo seguir el expediente de otra persona?",
    "p6": PREGUNTA_NO_ENTIENDO,
    "p7": "¿Me avisan de todo lo que pasa en mi expediente?",
    "p8": "¿Me entero de todo lo importante de mi caso a través de los avisos?",
    "p9": "¿Me avisan cuándo vence un plazo?",
    "p10": "¿Nuestros avisos cuentan como una notificación judicial?",
    "p11": "¿Si no recibo avisos, significa que mi expediente no se movió?",
    "p12": PREGUNTA_TOPE,
    "p13": "¿Qué es un edicto y por qué me avisarían de uno?",
    "p14": "¿Cómo funciona el seguimiento de edictos?",
    "p15": "¿Qué hago si aparece un edicto con mi nombre?",
    "p16": "¿Guardan mi nombre?",
    "p17": "¿Pueden buscar el nombre de otra persona?",
    "p18": "¿Por qué me piden el nombre si no buscan por nombre?",
    "p19": "¿Puedo buscar más de un nombre?",
    "p20": "¿Qué pasa si mi nombre está escrito distinto en el edicto?",
    "p21": "¿Los edictos que me muestran siguen vigentes?",
    "p22": "¿Por qué mi expediente se puede consultar por internet?",
    "p23": "¿Cómo cuidan mis datos?",
    "p24": "¿Cómo borro todo?",
    "p25": "¿Quién puede ver los expedientes que sigo?",
    "p26": "¿Ustedes leen los expedientes que sigo?",
    "p27": "¿Qué pasa si se equivocan?",
    "p28": "¿Pueden dejar de funcionar?",
    "p29": "¿Quién está detrás de expe?",
    "p30": "¿Tienen algún vínculo con el Poder Judicial o pertenecen a un estudio de abogados?",
    "p31": "¿El servicio tiene algún costo?",
    "p32": "¿expe reemplaza la necesidad de tener un abogado?",
    "p33": "¿Se puede conectar expe con otro sistema?",
    "p34": "¿Cómo los contacto?",
}

# Los títulos publicados antes: un enlace a `/faqs#como-borro-todo` tiene que
# seguir cayendo en su pregunta, así que cada título viejo declara su ancla
# dentro de la que lo reemplaza (`anclas_anteriores`). El de «cuántas veces puedo
# buscar» lleva a la de búsqueda y vigilancia, que es lo más cercano.
TITULOS_ANTERIORES = {
    '¿Qué es expe?':
        '¿Qué es expe y para qué sirve?',
    '¿Cómo consigo el número de mi expediente?':
        '¿Dónde encuentro el número de expediente (IUE)?',
    '¿Tengo que crear una cuenta?':
        '¿Tengo que crear una cuenta o registrarme con contraseña?',
    '¿Cómo sé si quedé registrado?':
        '¿Cómo sé si el seguimiento ya quedó activo?',
    '¿Puedo seguir el expediente de otra persona?':
        '¿Puedo seguir el expediente de un familiar o de otra persona?',
    '¿Me avisan de todo lo que pasa en mi expediente?':
        '¿Me van a avisar de cada movimiento que tenga el expediente?',
    '¿Me entero de todo lo importante de mi caso a través de los avisos?':
        '¿Alcanza con los avisos de expe para enterarme de todo lo importante?',
    '¿Me avisan cuándo vence un plazo?':
        '¿Me avisan cuándo vence un plazo para presentar algo?',
    '¿Nuestros avisos cuentan como una notificación judicial?':
        '¿Un aviso de expe tiene valor de notificación judicial?',
    '¿Si no recibo avisos, significa que mi expediente no se movió?':
        'Si no me llega ningún aviso, ¿puedo quedarme tranquilo de que no pasó nada?',
    '¿Qué es un edicto y por qué me avisarían de uno?':
        '¿Qué es un edicto judicial y por qué me sirve buscarlo?',
    '¿Cómo funciona el seguimiento de edictos?':
        '¿Cómo funcionan la búsqueda y la vigilancia de edictos?',
    '¿Cómo funciona la vigilancia de edictos?':
        '¿Cómo funcionan la búsqueda y la vigilancia de edictos?',
    '¿Cuántas veces puedo buscar un nombre en los edictos?':
        '¿Cómo funcionan la búsqueda y la vigilancia de edictos?',
    '¿Qué hago si aparece un edicto con mi nombre?':
        'Apareció un edicto con el nombre que busqué, ¿qué hago ahora?',
    '¿Guardan mi nombre?':
        '¿Qué hacen con el nombre que ingreso para buscar edictos?',
    '¿Pueden buscar el nombre de otra persona?':
        '¿Puedo buscar en los edictos el nombre de un familiar fallecido o de otra persona?',
    '¿Por qué me piden el nombre si no buscan por nombre?':
        '¿Por qué para los edictos sí se usa el nombre y para los expedientes no?',
    '¿Puedo buscar más de un nombre?':
        '¿Cuántos nombres puedo dejar en vigilancia?',
    '¿Qué pasa si mi nombre está escrito distinto en el edicto?':
        '¿Qué pasa si en el edicto escribieron mi nombre con errores o incompleto?',
    '¿Los edictos que me muestran siguen vigentes?':
        'Si aparece un edicto en la búsqueda, ¿significa que todavía estoy a tiempo?',
    '¿Por qué mi expediente se puede consultar por internet?':
        '¿Por qué cualquier persona puede ver mi expediente en internet?',
    '¿Cómo cuidan mis datos?':
        '¿Hay personas leyendo mi expediente o guardando mis datos?',
    '¿Cómo borro todo?':
        '¿Cómo me doy de baja y borro todos mis datos?',
    '¿Cómo dejo de seguir un expediente?':
        '¿Cómo me doy de baja y borro todos mis datos?',
    '¿Quién puede ver los expedientes que sigo?':
        '¿La otra parte, los abogados o el juzgado se enteran de que estoy siguiendo el expediente?',
    '¿Quién puede ver los expedientes o edictos que sigo?':
        '¿La otra parte, los abogados o el juzgado se enteran de que estoy siguiendo el expediente?',
    '¿Ustedes leen los expedientes que sigo?':
        '¿Hay personas leyendo mi expediente o guardando mis datos?',
    '¿Ustedes leen los expedientes o edictos que sigo?':
        '¿Hay personas leyendo mi expediente o guardando mis datos?',
    '¿Qué pasa si se equivocan?':
        '¿Puede fallar el sistema o atrasarse un aviso?',
    '¿Pueden dejar de funcionar?':
        '¿Qué pasa si algún día expe deja de funcionar?',
    '¿Quién está detrás de expe?':
        '¿Quiénes están detrás de expe y cómo me puedo comunicar?',
    '¿Tienen algún vínculo con el Poder Judicial o pertenecen a un estudio de abogados?':
        '¿Tienen alguna relación con el Poder Judicial o el Estado?',
    '¿El servicio tiene algún costo?':
        '¿Tiene algún costo usar expe?',
    '¿expe reemplaza la necesidad de tener un abogado?':
        '¿Usar expe reemplaza tener un abogado?',
    '¿Se puede conectar expe con otro sistema?':
        'Soy abogado o tengo un estudio, ¿puedo usar expe para mi cartera de clientes?',
    '¿Cómo los contacto?':
        '¿Quiénes están detrás de expe y cómo me puedo comunicar?',
    '¿Cuántos expedientes se pueden seguir?':
        '¿Cuántos expedientes puedo seguir al mismo tiempo?',
    '¿Qué hago si recibo un aviso y no lo entiendo?':
        'Me llegó un aviso pero no entiendo qué significa, ¿qué hago?',
}


def titulo_de_hoy(titulo_anterior):
    """La pregunta de hoy a la que apuntaba un título de antes."""
    return TITULOS_ANTERIORES.get(titulo_anterior, titulo_anterior)


# Las anclas de la portada: `instalar`, y `android` e `iphone` por los enlaces
# que puedan existir.
PREGUNTA_INSTALAR = '¿Puedo tener expe como una aplicación en el celular?'
# `/faqs?abrir=instalar` llega con esa pregunta desplegada. Lista cerrada:
# cualquier otro valor se ignora, sin error.
PREGUNTAS_QUE_SE_ABREN = {"instalar": PREGUNTA_INSTALAR}


def anclas_extra(pregunta):
    """Las anclas propias de una pregunta, además de la que sale de su título."""
    if pregunta == PREGUNTA_INSTALAR:
        return (ANCLA_FAQ_INSTALAR,)
    return ()


def anclas_anteriores(pregunta):
    """Las anclas viejas que apuntaban a esta pregunta: las `pN` y las de títulos
    anteriores. Las que coinciden con el ancla de otra pregunta no se repiten (un
    `id` repetido lleva a la primera)."""
    vigentes = {ancla_faq(p) for p, _ in (*FAQ_SIN_EDICTOS, *_CON_EDICTOS_PLANA)}
    pn = [a for a, p in ANCLAS_ANTERIORES.items() if titulo_de_hoy(p) == pregunta]
    por_titulo = [ancla_faq(t) for t, hoy in TITULOS_ANTERIORES.items()
                  if hoy == pregunta and ancla_faq(t) not in vigentes]
    return pn + [a for a in dict.fromkeys(por_titulo) if a != ancla_faq(pregunta)]


# PENDIENTE DE REVISIÓN CON EL ABOGADO: la FAQ entera, y sobre todo «no entiendo
# nada», que es donde más fácil se cruza de explicar a asesorar. Lo que está acá
# es lo que va al abogado, y un test exige que cada nombre esté en la consulta
# escrita para él. La otra marca, «PENDIENTE DE REVISIÓN»
# en el comentario de una constante, es la revisión de un texto, y el inventario
# la cuenta bajo el mismo rótulo.
PENDIENTE_REVISION = frozenset({"FAQ", "FAQ_CON_EDICTOS"})

# La presentación, en la ayuda y en el /start: lo que hace expe, en una línea.
# «Te mostramos la resolución» y no «te la explicamos»: explicarla es el resumen
# de R3, que no existe. Nombra el edicto solo con el seguimiento prendido (R8),
# y no dice que un edicto «se mueve»: aparece en la publicación diaria.
# La primera oración sola es la línea de la ayuda (`BOT_AYUDA_QUE_ES`).
PRESENTACION_CORTA = ("Te avisamos cada vez que se mueve tu expediente judicial y te mostramos "
                      "la resolución.")
PRESENTACION = (
    PRESENTACION_CORTA + " Y si aparece un edicto de ese expediente en la publicación "
    "diaria del Poder Judicial, también te avisamos."
    if politicas.EDICTOS_ACTIVO else
    PRESENTACION_CORTA)
# El nombre del producto para lo que no es prosa: el «De» de los correos, que es
# una cabecera, y cualquier módulo que lo necesite.
NOMBRE = "expe"
# La firma de los correos, en tres líneas.
FIRMA_CORREO_RESTO = f"{NOMBRE}\nexpe.com.uy"
FIRMA_CORREO = "Muchas gracias,\n" + FIRMA_CORREO_RESTO
# Va antes de la firma en los correos a todas las cuentas, que no traen enlace propio de baja.
CORREO_DEJAR_DE_RECIBIR = ("Si no querés recibir más correos de expe, usá el enlace para dejar de recibirlos que viene al "
                           "final de tus avisos, o escribinos desde expe.com.uy/contacto.")

# El saludo, en la ayuda y en el /start, separado de `PRESENTACION` para que la
# ayuda siga diciendo qué hace expe y no solo quién es.
SALUDO = "Hola, somos expe."

# La ayuda es una pregunta, los botones con lo que hace una persona, en sus palabras, y debajo la lista de comandos de
# `BOT_COMANDOS`, la misma del menú de Telegram. «Edictos con mi nombre» va solo con el seguimiento prendido,
# por lo mismo que /edictos en el menú.
BOT_AYUDA = "¿Qué querés hacer?"
# Antes de la pregunta va una línea de qué es expe. «Borrar todo» no va en los botones: al lado de los otros tres se
# lee como una opción más. Está en /borrar_todo, que el menú de Telegram nombra (`BOT_COMANDOS`).
BOT_AYUDA_QUE_ES = f"{SALUDO} {PRESENTACION_CORTA}"
BOTON_AYUDA_SEGUIR = "Seguir un expediente"
BOTON_AYUDA_EXPEDIENTES = "Mis expedientes"
BOTON_AYUDA_EDICTOS = "Edictos con mi nombre"

# Los comandos del menú de Telegram (`adaptador.comandos_del_menu`) y de la ayuda, uno por renglón: la descripción va con
# guion, en la voz de la persona («avisarme», «ver los que sigo»). Cada comando
# funciona con barra y sin ella (`test_la_ayuda_nombra_los_comandos_que_existen`).
BOT_COMANDOS = f"""\
/alta - empezar a seguir un expediente
/alias - ponerle un nombre al expediente para reconocerlo
/expedientes - ver los que sigo y su estado
/ultimos - ver los últimos días con movimiento
/decretos - leer las resoluciones del expediente
/juzgado - ver los datos de contacto de la sede
/menos - recibir solo resoluciones del juez y cambios de juzgado
/mas - recibir todos los movimientos
/baja - dejar de seguir un expediente
/audiencias - ver las audiencias que encontramos
/borrar_todo - borrar todos mis datos de {NOMBRE}
/privacidad - ver qué datos guarda {NOMBRE} y cómo se borran
/terminos - ver las condiciones de uso de {NOMBRE}
/preguntas - ver cómo funciona {NOMBRE}
/consulta - anotarme por si se arma una red de abogados gratuitos
/ayuda o ? - ver las opciones"""

# Los de edictos entran al menú solo con el seguimiento prendido: apagado, el
# comando contesta «no entendí», y el menú de Telegram no puede enseñar un
# comando que el bot rechaza.
if politicas.EDICTOS_ACTIVO:
    BOT_COMANDOS = BOT_COMANDOS.replace(
        "\n/borrar_todo - ",
        "\n/buscar_edictos - buscar un nombre en los edictos ya publicados\n"
        "/vigilar - que te avisemos si ese nombre aparece en una "
        "publicación nueva\n"
        "/borrar_nombre - borrar el nombre que buscamos en los edictos\n"
        # Sin /edictos_expediente: los edictos de un expediente van con
        # /expedientes, y el menú no enseña dos caminos para el mismo hecho.
        # El comando escrito sigue andando y contesta esa misma lista.
        "/borrar_todo - ")

# /preguntas lleva a la página, que tiene índice y se navega: con todas las
# preguntas el mensaje sería enorme, y así hay una sola versión. Sin `BASE_URL`
# no hay a dónde llevar, y se dice dónde están.
BOT_PREGUNTAS = "Acá están todas nuestras {enlace}."

# El rótulo del enlace a `/faqs` va adentro de la oración y nombra el destino:
# un enlace que dice «acá» no dice a dónde lleva (WCAG 2.4.4).
BOT_PREGUNTAS_ROTULO = "preguntas frecuentes"
BOT_PREGUNTAS_SIN_ENLACE = "Las preguntas frecuentes están en nuestra página web."
# /privacidad, igual que /preguntas: la lista de lo que se guarda, con sus
# plazos, vive en un solo lugar, la página.
BOT_PRIVACIDAD = "Acá está qué datos guardamos, para qué, cuánto tiempo y cómo borrarlos: la {enlace}."
BOT_PRIVACIDAD_ROTULO = "página de privacidad"
BOT_PRIVACIDAD_SIN_ENLACE = "Qué datos guardamos y cómo borrarlos está explicado en nuestra página web, en «Privacidad»."


def preguntas(enlace=None):
    """El mensaje de /preguntas: el enlace a la página completa.

    Con texto y no con la URL: en un chat una dirección cruda no dice a dónde
    va y ocupa un renglón entero.
    """
    if not enlace:
        return BOT_PREGUNTAS_SIN_ENLACE
    import marcado
    return marcado.armar(BOT_PREGUNTAS,
                         enlace=marcado.enlace(BOT_PREGUNTAS_ROTULO, enlace))


def privacidad(enlace=None):
    """El mensaje de /privacidad: el enlace a la página, con texto y no con la URL (como `preguntas`)."""
    if not enlace:
        return BOT_PRIVACIDAD_SIN_ENLACE
    import marcado
    return marcado.armar(BOT_PRIVACIDAD, enlace=marcado.enlace(BOT_PRIVACIDAD_ROTULO, enlace))

# /terminos en el bot, igual que /privacidad: el enlace a la página.
BOT_TERMINOS = "Acá están las condiciones de uso de expe: los {enlace}."
BOT_TERMINOS_ROTULO = "términos de uso"
BOT_TERMINOS_SIN_ENLACE = "Las condiciones de uso están en nuestra página web, en «Términos de uso»."


def terminos(enlace=None):
    """El mensaje de /terminos: el enlace a la página, con texto y no con la URL (como `privacidad`)."""
    if not enlace:
        return BOT_TERMINOS_SIN_ENLACE
    import marcado
    return marcado.armar(BOT_TERMINOS, enlace=marcado.enlace(BOT_TERMINOS_ROTULO, enlace))

# EL JUZGADO (/juzgado, la ficha de la página y la página del decreto).
# Sin «no es un servicio de consultas»: después del correo y el teléfono, una
# negación seca queda peor que no decir nada.
BOT_JUZGADO_TITULO = "{alias}, se encuentra en este juzgado:"
# "No sabemos" y no "el Poder Judicial no informa": la sede sale del listado
# de movimientos, y es cierto en todos los caminos que llegan acá.
BOT_JUZGADO_SIN_SEDE = 'Todavía no sabemos en qué juzgado está «{alias}».'
# Cada teléfono en su renglón, con "Tel:" adelante y el interno escrito entero.
JUZGADO_TEL = "Tel: {numero}"
JUZGADO_TEL_INTERNO = "Tel: {central} Interno {interno}"
# Con su rótulo, igual que el teléfono.
JUZGADO_CORREO = "Correo: {correo}"
# Los juzgados que se atienden en la OFGECEN: la primera línea va arriba de la
# dirección, con el nombre de la oficina abajo; la segunda reemplaza al horario
# de turnos que la ficha de la oficina no lista. Sin punto final, como las demás.
JUZGADO_SE_ATIENDE_EN = "Los trámites de este juzgado se atienden en:"
JUZGADO_HORARIO_POR_TELEFONO = "Consultá el horario por teléfono"
# El horario de la oficina lleva el rótulo de a quién pertenece: el de la OFGECEN
# no es el del juzgado, y sin rótulo parecería un error nuestro. Es el único
# horario con rótulo; el valor sale de `politicas`.
JUZGADO_HORARIO_DE_LA_OFICINA = "Horario de la oficina: {horario}"
# La sede que la guía da por suprimida. No se vacía la fila: estas sedes
# comparten domicilio con una que la guía no marca, así que el dato lleva al
# edificio donde hay que ir. No dice desde cuándo ni qué oficina atiende sus
# expedientes, porque ninguna fuente lo dice; dice que hay una contradicción.
JUZGADO_SUPRIMIDA = ("Esta sede figura como suprimida en la guía de oficinas "
                     "del Poder Judicial, pero sigue publicada con estos datos "
                     "de contacto.")
# La línea de al lado es un dato, no una deducción: el listado de autoridades
# pone otra sede en esa misma dirección. No dice que la haya absorbido, porque
# eso no lo dice ninguna fuente. Dos formas: una vecina o varias.
JUZGADO_SUPRIMIDA_VECINA = "En la misma dirección figura también {sedes}."
JUZGADO_SUPRIMIDA_VECINAS = "En la misma dirección figuran también {sedes}."
# El enlace al mapa, debajo de la dirección. Lo que viaja a Google es la
# dirección de una oficina pública, nunca nada del expediente, y lo abre ella.
JUZGADO_MAPA = "Ver en el mapa"
# En el correo, que es texto, el mapa va con la dirección escrita.
JUZGADO_MAPA_CORREO = JUZGADO_MAPA + ": {enlace}"
# En la página, «(mapa)» chico al costado de la ciudad, que no se parte al final
# del renglón. El nombre accesible dice «Ver en el mapa» y contiene lo que se ve
# (WCAG 2.5.3).
JUZGADO_MAPA_PAGINA = "(mapa)"
# `/alta` sin el número: lo pide y queda esperándolo (`sesion._atender_alta`, estado PIDIENDO_IUE), así que el número
# puede llegar en el mensaje siguiente. Es lo que pasa en Telegram Web cuando el autocompletado se come el número.
BOT_ALTA_SIN_NUMERO = (f"Ingresá el número del expediente, por ejemplo: {EJEMPLO_IUE}. Figura en las citaciones y "
                       "resoluciones del juzgado; también lo tiene tu abogado.")

# La respuesta a «hola, tengo un juicio y no sé qué pasa», el mensaje más
# probable de quien llega solo: no se conversa, se repite el camino principal. El
# `?` sigue en el parser como atajo de /ayuda; el texto no lo nombra.
BOT_NO_ENTENDI = (f"No entendimos. Si querés seguir un expediente, mandanos el número "
                  f"(por ejemplo: {EJEMPLO_IUE}). Con /ayuda o ? ves todo lo que podés hacer.")

# Confundirnos con el Poder Judicial es el malentendido caro del producto, así
# que esa línea va en la bienvenida y no espera a la página; el resto de
# `QUE_ES` sí espera. El adaptador la antepone también al primer mensaje de
# quien llega por otra puerta (`/start edictos`, o el número pegado).
BOT_NO_SOMOS_PJ = "No somos el Poder Judicial: leemos su sistema público de consulta."
# «Ingresá» y no «Pasanos» (la regla del tono), y con el seguimiento de edictos prendido la
# presentación nombra el edicto: va su definición (`EDICTO_QUE_ES`) para que no quede una palabra sin explicar.
BOT_PEDIR_IUE = f"""\
{SALUDO} {PRESENTACION}{' ' + EDICTO_QUE_ES if politicas.EDICTOS_ACTIVO else ''}

{BOT_NO_SOMOS_PJ}{{link}}

Ingresá el número de expediente (IUE). Está en la citación o en el
escrito, con este formato: {EJEMPLO_IUE}"""

BOT_PEDIR_IUE_LINK = "\nMás info: {enlace}"
# La bienvenida de quien ya sigue expedientes: no se le pide el número como a alguien nuevo. Va arriba de su lista,
# que trae un botón por expediente y el de seguir otro.
BOT_HOLA_DE_NUEVO = "Hola de nuevo. Elegí un expediente para ver cómo está."
# Lo que llega mientras pedimos el número y no es un número: decimos qué esperamos y seguimos esperando.
BOT_ESPERAMOS_EL_NUMERO = (f"Esperamos el número del expediente que querés seguir, con este formato: {EJEMPLO_IUE}. "
                           "Si no querés sumar ninguno, tocá «Cancelar» o escribí /expedientes.")
BOT_ALTA_CANCELADA = "Listo, no sumamos ningún expediente. Cuando quieras seguir otro, mandanos su número."


def pedir_iue(base_url=""):
    """La bienvenida, con el enlace a `/faqs` solo si hay a dónde apuntar.

    Sin `BASE_URL` el enlace se omite entero en vez de escribir una URL rota,
    como `_enlace_vista` en el adaptador: un enlace que no lleva a ningún lado
    es peor que no ofrecerlo, porque la persona lo intenta.
    """
    if not base_url:
        return BOT_PEDIR_IUE.format(link="")
    import marcado
    link = marcado.armar(BOT_PEDIR_IUE_LINK, enlace=marcado.enlace(
        BOT_PREGUNTAS_ROTULO, f"{base_url.rstrip('/')}/faqs"))
    return marcado.armar(BOT_PEDIR_IUE, link=link)

BOT_IUE_AMBIGUA = """\
Encontramos varios números en tu mensaje. Mandanos un solo número de
expediente a la vez."""

# La web dice de qué partes se arma el número, porque ahí se escribe de un papel; el bot sigue con el suyo.
ALTA_IUE_MAL_FORMADA = (f"Ese número no parece tener el formato correcto. Se arma con un número, un guion, otro "
                        f"número, una barra y el año, así: {EJEMPLO_IUE}. Está arriba, en el papel del juzgado.")

BOT_IUE_MAL_FORMADA = f"""\
Ese número no parece tener el formato correcto. Tiene que ser así:
{EJEMPLO_IUE}."""

# PASO 1: la carátula y la pregunta de reconocimiento. Lo que se evita es que
# alguien siga el expediente equivocado por un error de tipeo y espere avisos de
# un juicio ajeno. Va la carátula entera, solo en la pantalla «¿Es tu
# expediente?», detrás del token o del canal verificado y después de probarlo;
# traída en vivo y sin guardarla;
# nunca en un aviso, un asunto, una vista previa ni la página de resultado. Un
# test recorre cada uno de esos lugares.

# Lo que se encontró, cada dato en su línea (lo arma `sesion.info_encontrado`,
# para el bot y la web): el título afirma, los datos van abajo, y la pregunta al
# final, pegada a los botones. La sede lleva su dirección
# (`sesion.direccion_de_sede`) si mapea.
# Afirma y no pregunta: dos preguntas en el mismo mensaje se leen como dos. La única es la de abajo
# (`BOT_RECONOCES`), pegada a los botones.
BOT_ENCONTRADO_TITULO = "Encontramos este expediente:"
# La carátula entera. «Carátula» no va sin explicar: primero lo
# que es para la persona, el nombre del juicio.
ENCONTRADO_CARATULA = "Nombre del juicio (la carátula): «{caratula}»"
ENCONTRADO_ULTIMO = "Último movimiento: {fecha}"
# Sin movimientos: sale solo si el listado del web service vino vacío; si trae
# movimientos y ninguna fecha se pudo leer, la línea se omite. El sujeto es el
# sistema del PJ, no el expediente.
ENCONTRADO_SIN_MOVIMIENTOS = ("El sistema del Poder Judicial todavía no muestra "
                              "movimientos de este expediente.")

# La pregunta de reconocimiento, la misma en la web y en el bot.
# El comienzo de la carátula, recortado antes de la materia (R1), va solo en la
# confirmación del alta, donde la persona acaba de tipear un número y necesita
# saber si es el suyo. La pregunta es «¿Es el que estás buscando?» y su botón,
# `BOTON_RECONOZCO`; el opt-in que se guarda es la pregunta más lo que tocó o escribió.
BOT_RECONOCES = "¿Es el que estás buscando?"
# Qué hace «No estoy seguro», antes de la pregunta (que queda al final, pegada a los botones). Lo que hace es
# `_atender_no`: no lo sigue y manda al sistema del Poder Judicial a comprobarlo (`BOT_NO_RECONOCE`).
BOT_RECONOCES_NO_SEGURO = ("Si tocás «No estoy seguro», no lo seguimos y te decimos dónde comprobarlo en el sistema del "
                           "Poder Judicial.")

# PASO 2: no lo reconoce, o no está seguro. La fuente oficial resuelve la duda
# mejor que nosotros, y mandarla ahí es gratis.
BOT_NO_RECONOCE = """\
Bien, mejor asegurate antes de seguirlo.

En el sitio del Poder Judicial podés ver la carátula completa de ese
expediente y confirmar si es el tuyo: escribí ahí el mismo número.
{link}

Si es, volvé y pasanos el número de nuevo."""

BOT_NO_RECONOCE_SIN_LINK = """\
Por las dudas, mejor asegurate de que sea el expediente correcto antes de
empezar a seguirlo. Podés revisar la carátula completa en la página del Poder
Judicial: https://expedientes.poderjudicial.gub.uy

Si confirmás que es el tuyo, volvé acá y pasánoslo de nuevo."""

BOT_YA_LO_SEGUIS = 'Ese expediente ya lo estás siguiendo, como «{alias}».'

# La misma explicación de la reserva que `CUERPO_RESERVA`, porque es el mismo
# hecho: al dar de alta no se puede empezar, y a uno que ya seguíamos no se lo da
# de baja.
BOT_RESERVA = """\
Ese expediente tiene reserva: no se puede consultar de forma pública, así que
no lo podemos seguir. Para saber cómo está, consultá en el juzgado o con un
abogado."""

# No explica por qué no está: contarle nuestra arquitectura no le sirve. Pero
# quien escribió bien su número no puede quedarse creyendo que se equivocó, así
# que se lo manda a la fuente oficial a verificarlo.
BOT_NO_ENCONTRADO = """\
No encontramos ese expediente.

Revisá el número, y si está bien, verificalo en el sistema del Poder Judicial:
{link}"""

# La dirección a la vista, que Telegram vuelve enlace sola. La web la lleva como
# enlace (`ALTA_NO_ENCONTRADO_AVISO`): como texto suelto no se puede activar y el
# lector la lee entera.
BOT_NO_ENCONTRADO_SIN_LINK = """\
No encontramos ese expediente.

Revisá el número, y si está bien, verificalo en el sistema del Poder Judicial,
en https://expedientes.poderjudicial.gub.uy"""

# El encabezado de la audiencia en la página de la resolución, para quien salta
# por encabezados.
AUDIENCIA_ENCABEZADO = "Audiencia"
# Rótulo del juzgado en la caja y título de lo plegado: lo que no es la fecha ni agendar.
AUDIENCIA_JUZGADO_ROTULO = "El juzgado donde está el expediente:"
AUDIENCIA_MAS = "Qué llevar y cómo confirmar"
# Arriba de la ficha del juzgado, en la caja de la audiencia. No dice si es presencial o por videoconferencia, porque no
# lo sabemos: dice a quién preguntarlo. El juzgado es la sede del último movimiento, y por eso «donde está el expediente».
AUDIENCIA_DONDE = ("Para confirmar dónde es y si es en la sede o por videoconferencia, consultá en el juzgado donde "
                   "está el expediente:")
# Qué llevar y llegar con tiempo. Es un consejo práctico y no afirma qué pide el juzgado ni qué pasa sin eso. Va
# condicionado a «si es en la sede» porque la modalidad no la sabemos. La misma frase va en la caja de la
# audiencia y en el recordatorio, así que es una sola; la caja suma los papeles, que están en el texto de la resolución.
AUDIENCIA_QUE_LLEVAR = ("Si es en la sede, llevá tu cédula de identidad y el número del expediente anotado, y llegá unos "
                        "{minutos} minutos antes para encontrar la sala.").format(minutos=politicas.MINUTOS_ANTES_DE_LA_AUDIENCIA)
AUDIENCIA_PAPELES = "Llevá también los papeles que pida la resolución."
# Cuando la caja ya dijo `AUDIENCIA_EN_PERSONA`, preguntar «si es en la sede o por videoconferencia» y «si es en la
# sede, llevá…» la contradice. Las dos frases pierden la condición y nada más; sin `en_persona` quedan las de arriba.
AUDIENCIA_DONDE_EN_PERSONA = "Para confirmar dónde es, consultá en el juzgado donde está el expediente:"
AUDIENCIA_QUE_LLEVAR_EN_PERSONA = ("Llevá tu cédula de identidad y el número del expediente anotado, y llegá unos "
                                   "{minutos} minutos antes para encontrar la sala.").format(minutos=politicas.MINUTOS_ANTES_DE_LA_AUDIENCIA)
# Literal aprobado. Va en la caja solo cuando la resolución les pide a las partes ir
# personalmente (`audiencia_decreto.pide_ir_en_persona`); el sujeto es la resolución, no nosotros.
AUDIENCIA_EN_PERSONA = "La resolución dice que tenés que ir en persona."
# Las páginas de error de expe: 404 y 405 llevan el título de enlace inválido y
# la salida «Volver al inicio»; el 500, este:
ERROR_500_TITULO = "Algo falló de nuestro lado"
ERROR_500 = "Probá de nuevo en un rato."
WEB_NO_ENCONTRADO = """\
No encontramos ese expediente.

Revisá el número, y si está bien, verificalo en el [sistema del Poder Judicial](https://expedientes.poderjudicial.gub.uy)."""

# El PJ no respondió, o el corte automático está abierto: «no encontramos» sería
# falso, y la persona revisaría un número que está bien.
BOT_PJ_SIN_RESPUESTA = """\
En este momento no logramos comunicarnos con el sistema del Poder Judicial. Por
favor, volvé a probar en unos minutos."""

# Cada número es una consulta al PJ. Sin el número del tope: es nuestro, no algo
# que la persona tenga que administrar.
BOT_CONSULTAS_TOPE_USUARIO = """\
Alcanzaste el límite de búsquedas que se pueden hacer en tan poco tiempo. Esperá
unos minutos y volvé a intentar."""
BOT_CONSULTAS_TOPE_GLOBAL = """\
En este momento no podemos buscar expedientes porque estamos recibiendo muchas
consultas juntas. Por favor, probá de nuevo en un rato."""

# Con un botón por expediente abajo (`sesion` abre la elección de BAJA): cada uno pide la confirmación de siempre.
BOT_TOPE = "Ya seguís {tope} expedientes, que es el máximo. Para agregar este, primero elegí cuál dejar de seguir:"

# Cuando la suscripción vuelve de una baja conserva el nombre que la persona le
# había puesto: decirlo evita que lo renombre creyendo que arranca de cero.
BOT_ALTA_REVIVIDA = """\
Listo, lo volvimos a seguir. Le queda el nombre que le habías puesto:
«{alias}». Cuando haya un movimiento nuevo te avisamos por acá.

Con /alias le cambiás el nombre."""

# La confirmación del alta dice dos cosas: que ya lo seguimos y que le vamos a escribir. Lo que no va —/ultimos,
# /menos, el cupo cuando sobra lugar— amontona el mensaje: /menos está en el botón de cada aviso. Debajo van, si los hay, dónde está hoy con la
# última revisión (`sesion.bloque_donde_esta`) y el cupo.
# El futuro va en sintético: «te escribiremos».
BOT_ALTA_HECHA = ("Listo, ya estás siguiendo este expediente. Te escribiremos por acá cada vez que el juzgado "
                  "registre algo nuevo.")
# Con el seguimiento de edictos prendido, en el mismo párrafo: miramos los edictos de cada expediente que se sigue
# sin interruptor, y el alta es donde la persona se entera.
BOT_ALTA_EDICTOS = "También te escribiremos si aparece en un edicto."

# El cupo, solo cuando queda un lugar: es cuando la persona necesita saberlo antes de sumar otro.
BOT_ALTA_QUEDA_UNO = "Podés seguir uno más: el máximo es {tope} expedientes."

# El alta termina preguntando el nombre, con el estado ALIAS abierto: el alias
# hace legibles todos los avisos (R1: la primera línea no dice el número).
# Cualquier texto es el nombre; un comando lo descarta y queda el automático; la
# pregunta vence como toda pregunta escrita. Sin ejemplos: el alias se ve en la
# notificación. Dice para qué sirve el nombre, sin «con el celular bloqueado», que asusta («¿mi familia se va a
# enterar?»), y pide escribirlo. Dos párrafos: para qué es, y qué hacer.
BOT_ALTA_ALIAS_PREGUNTA = ("¿Con qué nombre querés verlo en los avisos? Elegí uno que no diga de qué es el juicio: así, "
                           "si alguien ve tus notificaciones, no se entera de qué se trata.\n\nEscribí el nombre acá abajo. "
                           "Si preferís no elegir, aparecerá como «{alias}».")

BOT_NADA_QUE_CONFIRMAR = "Por ahora no tenés nada pendiente para confirmar."

BOT_LISTA_VACIA = f"""\
No estás siguiendo ningún expediente todavía.

Pasanos un número de expediente y lo empezamos a seguir. Ej: {EJEMPLO_IUE}"""

BOT_LISTA_TITULO = "Los expedientes que seguís"

# Sin «Seguís N de 3» al pie: la lista ya muestra cuántos sigue, y el cupo se
# dice en el alta cuando queda un lugar (`BOT_ALTA_QUEDA_UNO`).
# El renglón no dice el estado de edictos: todos los tienen.
# Con el número: es con lo que la persona pregunta en el juzgado.
BOT_LISTA_ITEM = "{n}. {alias} ({iue}), último movimiento {fecha}"
# Sin fecha, sin esa parte: «sin registrar» se leería como una falla nuestra.
BOT_LISTA_ITEM_SIN_FECHA = "{n}. {alias} ({iue})"

# El botón del final dispara `ALTA`, con sus confirmaciones: un solo flujo por
# hecho. «Dejar de seguir uno» se hace desde la ficha, donde ya se eligió cuál.
BOTON_EXPEDIENTES_SEGUIR_OTRO = "Seguir otro expediente"

# El botón de la pregunta del nombre cierra la pregunta y dice cómo queda: sin
# él, cualquier texto («gracias») pasaría a ser el alias.
BOT_ALIAS_DEJADO = 'Listo, lo dejamos como «{alias}».'
BOTON_ALIAS_DEJAR = 'Dejarlo como «{alias}»'
# El botón de los pasos que se escriben (apellidos, nombres, alias de edictos):
# sin él la única salida sería un comando con barra que el texto no dice.
BOTON_PASO_CANCELAR = "Cancelar"
BOT_ALIAS_PUESTO = "Ya está: en los avisos aparecerá como «{alias}»."
# Después del nombre, qué sigue. Va detrás de `BOT_ALIAS_PUESTO` y de `BOT_ALIAS_DEJADO`.
BOT_ALIAS_QUE_SIGUE = "Te escribimos por acá cuando haya novedades."
# Con el nombre del alta puesto, ofrecer ver el expediente para que la persona vea el estado
# actual y conozca la página. El botón es el «sí»; el enlace es el mismo /v/<token> de los avisos. La segunda oración,
# solo con el resumen en lenguaje llano prendido (`politicas.LLANO_IA_ACTIVO`), y con el texto exacto del botón de la
# página (`EXPLICACION_BOTON_IA`).
BOT_VER_AHORA_PREGUNTA = "¿Querés ver cómo está ahora?"
BOTON_VER_EXPEDIENTE = "Ver el expediente"
BOT_VER_AHORA_ENLACE = "Ahí ves todos los movimientos."
BOT_VER_AHORA_IA = "En cada resolución podés tocar «Explicar esta resolución»."
# El «no» a ver el expediente (y, sin la dirección de la web, que solo pasa en desarrollo, lo mismo): cómo verlo después.
BOT_VER_DESPUES = "Cuando quieras, con /ultimos ves los últimos movimientos."
# Sin el comando adentro: ya hay una pregunta nuestra esperando en
# `conversaciones`, así que alcanza con responder. El comando con argumento sigue
# existiendo para renombrar sin que se lo preguntemos. Va el consejo de la
# pantalla bloqueada.
BOT_NOMBRE_SIN_ARGUMENTO = f"""\
¿Qué nombre le querés poner a «{{alias}}»? {EDICTOS_ALIAS_CONSEJO} Podés usar hasta {{tope}} caracteres."""

BOT_ALIAS_PARECE_NUMERO = """\
Ese nombre es solo un número, y los números ya los usamos para la posición en
la lista."""

BOT_ALIAS_PARECE_IUE = """\
Ese nombre parece un número de expediente, y el nombre que elijas es el que
aparece en los avisos."""
BOT_CUAL_EXPEDIENTE = """\
¿De cuál de tus expedientes?"""
# La pregunta de /consulta dice para qué se pregunta.
BOT_CUAL_EXPEDIENTE_CONSULTA = "¿Por cuál de tus expedientes querés consultar?"

# Una respuesta que no contesta la pregunta: la primera vez se dice por qué no
# sirve y se repite la pregunta; la segunda, se deja de preguntar y se dice cómo
# volver a empezar, para que nadie quede enganchado.
BOT_ELEGI_DE_LA_LISTA = "Esa no es una opción válida. Tocá un botón, o escribí el número de la lista."
# «Contestá» y no «Respondé»: el bot no conversa.
BOT_CONTESTA_SI_O_NO = "Esa respuesta no la entendemos. Contestá sí o no."
# Dice que no entendimos (nosotros, sin acusar), que dejamos de preguntar, cómo
# volver.
BOT_PREGUNTA_CANCELADA = "No entendimos eso, así que dejamos de preguntar. Si querés {accion}, escribí /{comando} de nuevo."

BOT_NOMBRE_DESCONOCIDO = "No tenemos ningún expediente denominado «{nombre}». Con /expedientes ves los nombres."

BOT_FUERA_DE_RANGO = ("Ese número no está en tu lista. Tenés {total}. "
                      "Con /expedientes los ves.")

# --- DECRETOS ---
BOT_DECRETOS_TITULO = "{alias}, resoluciones (de la más reciente a la más antigua)"
BOT_DECRETOS_ITEM = "{fecha}, resolución {numero}"
# La misma línea en la página de la lista: una sola forma.
DECRETOS_LISTA_ITEM = BOT_DECRETOS_ITEM
# «Todavía no registramos», en primera persona: la afirmación es nuestra, como en
# `BOT_DONDE_ESTA`.
BOT_DECRETOS_VACIO = """\
Todavía no registramos ninguna resolución en «{alias}».
En cuanto haya una, te avisamos por acá."""
# Con el número resuelto: «del/los decreto/s» le pediría a la persona que elija
# la forma que ya sabemos.
BOT_DECRETOS_CTA = "Para leer el contenido de la resolución, entrá acá:"
BOT_DECRETOS_CTA_VARIOS = "Para leer el contenido de las resoluciones, entrá acá:"
# El aviso del tope, partido en dos porque la segunda oración solo tiene sentido
# con un enlace detrás. El número sale de `politicas.DECRETOS_EN_EL_BOT`, la
# misma constante que corta la lista, y cuando recorta reemplaza al «Para leer
# el contenido…». Los enlaces dicen a dónde llevan: la lista de resoluciones.
BOT_DECRETOS_TOPE = "Mostramos las últimas {tope} resoluciones."
BOT_DECRETOS_VER_TODAS = "Ver todas las resoluciones"
BOT_DECRETOS_VER = "Ver las resoluciones"

# Dice lo mismo que el bot: «de la más reciente a la más antigua».
DECRETOS_NOTA = """\
Las resoluciones que registramos del expediente, de la más reciente a la más
antigua."""
DECRETOS_VACIO = "Todavía no registramos ninguna resolución en este expediente."
VOLVER_A_DECRETOS = "Volver a las resoluciones"

# --- ULTIMOS ---
# /ultimos lo arma `dias.render_ultimos_bot`; la página sigue mostrando cada día.
# Las marcas: el alias es el título, subrayado y en negrita; en negrita, lo que
# la persona busca (el rango y los decretos); en cursiva, lo nuestro o agrupado.
BOT_ULTIMOS_CABECERA = "{alias}, {sede}"
BOT_ULTIMOS_CABECERA_SIN_SEDE = "{alias}"
# «Consultado hoy a las {hora}» en su renglón, pegado arriba de la línea que
# afirma dónde está: la hora de la consulta acompaña a esa línea.
BOT_ULTIMOS_CONSULTADO_HOY = "Consultado hoy a las {hora}."
BOT_ULTIMOS_CONSULTADO = "Consultado el {fecha} a las {hora}."
BOT_ULTIMOS_ESTA_EN = "Está en {oficina} desde el {fecha}."
# El cierre es un solo enlace que dice a dónde va: en la lista de enlaces del
# lector de pantalla, «aquí» no nombra nada.
BOT_ULTIMOS_CTA = "Ver el expediente completo, con más detalle"

BOT_ULTIMOS_VACIO = """\
Todavía no registramos ningún movimiento en «{alias}».

Te avisamos por acá cuando haya uno."""

# Nombran el expediente: un cambio de nivel en el que no era no se nota, solo
# llegan avisos del otro.
CUENTA_NIVEL_MAS = "Listo, te avisaremos de todos los movimientos del expediente de «{alias}»."
BOT_NIVEL_MAS = CUENTA_NIVEL_MAS
# Lo que MENOS avisa no se escribe a mano: `{avisa}` lo llena
# `reglas.lo_que_avisa(MENOS)` desde el diccionario. Un texto que promete un
# aviso que no llega hace que la persona deje de mirar confiando en nosotros.
# Dice «Lo más importante» y no «lo que puede pedirte algo»: qué movimiento le
# pide algo a la persona lo tiene que confirmar el abogado. Dice cómo volver atrás porque este botón está pegado al de
# la baja: MENOS se puede deshacer y deja un recibo con la salida. El botón además pregunta antes
# (`BOT_MENOS_CONFIRMAR`); escrito, `/menos` cambia de una.
CUENTA_NIVEL_MENOS = ('Listo, en «{alias}» te avisamos solo {avisa}. No te llegan los demás movimientos, '
                      "como los pases internos entre oficinas.")
BOT_NIVEL_MENOS = CUENTA_NIVEL_MENOS + "\n\nCon /mas volvés a recibir todo."
# El botón «Menos avisos» (el de la ficha y el del aviso) pregunta primero, diciendo qué sigue llegando: de un
# toque, la persona no sabría qué deja de recibir. `{avisa}` es `reglas.lo_que_avisa(MENOS)`, como el recibo. Escrito, `/menos` no pregunta:
# la persona eligió el comando, y el recibo muestra la vuelta.
# «De los movimientos»: el nivel filtra solo el aviso de movimiento (`worker/chequeo.py`); los edictos, el
# recordatorio de la audiencia y la reserva llegan igual, y decir «solo» a secas los dejaría afuera.
BOT_MENOS_CONFIRMAR = ("Con menos avisos, de los movimientos de «{alias}» te avisamos solo {avisa}. No te llegan "
                       "los demás, como los pases internos entre oficinas.\n\n¿Querés recibir menos avisos?")
BOTON_MENOS_SI = "Sí, menos avisos"
BOTON_MENOS_NO = "No"
BOT_MENOS_CANCELADO = "Listo, en «{alias}» te seguimos avisando de todos los movimientos."

# La confirmación de la baja es por la inferencia y por la proximidad: en un
# teclado de Telegram el botón de baja está pegado a otros dos y se toca sin leer
# (el `callback_data` es exacto, la intención no), y una baja accidental deja a
# alguien sin enterarse de su juicio. No dice «escribí SI»: sale con sus botones
# (el parser sigue aceptando SI y NO escritos). Borrar todo, en cambio, no tiene
# botón a propósito: retipear el comando es la fricción sobre lo único
# irreversible del sistema.
BOT_BAJA_CONFIRMAR = '¿Dejamos de seguir «{alias}»?'
BOT_BAJA_CANCELADA = "Listo, lo dejamos como está."
BOTON_BAJA_SI = "Sí, dejá de seguirlo"
BOTON_BAJA_NO = "No, dejalo como está"

BOT_BAJA_HECHA = 'Listo, dejamos de seguir «{alias}».'
BOT_BAJA_SIN_REFERENCIA = """\
No nos queda claro qué expediente querés dejar de seguir. Tocá /expedientes para
ver tu lista y, una vez que lo ubiques, escribí /baja seguido del número."""
BOT_BAJA_FUERA_DE_RANGO = """\
No tenemos un expediente con ese número en tu lista. Con /expedientes la ves."""

# La viñeta de las listas, una sola para los dos canales: el guion con espacio,
# que no necesita codificación especial en ningún cliente de correo.
# `telegram/api.reflow` la lee de acá para no pegar un ítem con el siguiente.
VINETA = "- "

# La confirmación de la única acción que no se puede deshacer contesta, en orden:
# qué se borra (la lista, con alias y nunca la IUE, en el formato de
# `BOT_LISTA_ITEM`); que no se puede deshacer y que el juicio sigue igual
# (borrar todo puede leerse como borrar el juicio); la salida más chica, para
# quien quería dejar de seguir uno; los derechos, en una línea con el enlace a
# /privacidad (corta y sin asustar); y cómo confirmar. El nombre de edictos se muestra escrito, porque la persona tiene que
# reconocer qué se va, y los enlaces de los correos van con la lista, porque es
# lo que se nota después. Sin «Atención»: dos alertas en un mensaje se leen como
# ninguna. El texto variable va al final de su línea.
BOT_BORRAR_TITULO = "Borraremos:"
# Singular y plural, y el plural los lista en una viñeta; la lista nunca pasa de
# `politicas.TOPE_EXPEDIENTES`.
BOT_BORRAR_ITEM_EXPEDIENTE = "El expediente {alias}"
BOT_BORRAR_ITEM_EXPEDIENTES = "Los expedientes {alias}"
# El nombre declarado, escrito: es el de la propia persona en su propia pantalla
# (R8 protege el nombre de terceros).
BOT_BORRAR_ITEM_EDICTOS = "El nombre que buscamos en los edictos: {nombre}"
BOT_BORRAR_ITEM_CONTACTO = "Tu correo y tu contacto de Telegram"
BOT_BORRAR_ITEM_CONTACTO_TELEGRAM = "Tu contacto de Telegram"
# Debajo de la lista y sin viñeta: no es algo que se borre, es lo que pasa cuando
# se borra. Separado por un renglón en blanco, que lo deja fuera del `reflow`.
BOT_BORRAR_ITEM_ENLACES = "Los enlaces de los correos que ya recibiste dejan de funcionar."

# Telegram y el correo son cuentas separadas: borrar en una no toca la otra, y
# se dice con dónde se borra la otra.
BOT_BORRAR_ESTA_CUENTA = """\
Esto borra lo de esta cuenta de Telegram. Si también te anotaste por correo,
eso es otra cuenta: se borra desde el enlace para dejar de recibir avisos que
viene al final de cualquier correo de expe."""
BOT_BORRAR_CONFIRMAR = """\
{cuantos}

""" + BOT_BORRAR_ESTA_CUENTA + """

""" + BORRAR_EL_JUICIO_SIGUE + """{audiencias}

{cierre}"""

# Las salidas más chicas, cada una solo si aplica: mandar a alguien a una que no
# tiene sería mandarlo a una pared.
BOT_BORRAR_ALTERNATIVA = "Si solo querés dejar de seguir un expediente, usá /baja."
# Lo que se puede hacer con un nombre de edictos sin borrar todo es dejar de
# buscarlo (con la búsqueda hecha, cambiar el nombre no existe). Sin «vigilar».
BOT_BORRAR_ALTERNATIVA_EDICTOS = (
    "Si solo querés que dejemos de buscar un nombre en los edictos, usá /borrar_nombre.")

# El texto del botón es la confirmación: un botón que dice lo que hace es difícil
# de apretar por error, y «Sí» solo no.
BOTON_BORRAR_SI = "Sí, borrar todo"
BOTON_BORRAR_NO = "Cancelar"
BOT_BORRAR_CANCELADO = "Listo, no borramos nada."
# Ante cualquier otro texto, una línea y no la pantalla entera otra vez. Los
# nombres salen de los botones de arriba.
BOT_BORRAR_TOCA_UN_BOTON = f"Tocá «{BOTON_BORRAR_SI}» o «{BOTON_BORRAR_NO}»."
BOT_BORRADO = """\
Listo, borramos todo. Desde ahora no vas a recibir avisos de expe. Si alguna
vez querés volver, pasanos un número de expediente y arrancamos de nuevo."""

# --- La explicación de una resolución ---------------------------
# El botón «No entiendo lo que dice» cuenta cuánta gente necesitaría la
# explicación (R3 decide el resumen con el volumen real de pedidos). Habla de lo
# que la persona necesita y no promete que se lo expliquemos, porque no pasa.
EXPLICACION_BOTON = "No entiendo lo que dice"
# Una línea tenue debajo del botón dice lo que hace: cuenta, no explica.
EXPLICACION_AVISO = "Todavía no explicamos resoluciones; tocarlo nos dice que lo necesitás."

# Dice que todavía no podemos y para qué sirve el pedido. No dice «te avisamos
# cuando esté»: el contador no guarda quién apretó, así que no habría a quién.
# Con la llave prendida (`politicas.LLANO_IA_ACTIVO`): el botón explica de verdad. Bajo demanda
# (condición 6 de R3), con la espera dicha antes de apretar y el bloque debajo de la cita (5). El título
# es «En lenguaje llano», sin «(lo escribió un programa)». El botón va adentro de esa
# caja y la espera no es una frase sino tres puntos que laten; el lector de pantalla oye `LLANO_IA_ESPERANDO`.
# `EXPLICACION_BOTON_IA` está arriba, antes de la FAQ que la nombra.
LLANO_IA_ESPERANDO = "Preparando la explicación…"
LLANO_IA_TITULO = "En lenguaje llano"
# Debajo del resumen. «Gracias por responder.» es igual para Sí y para No y
# no promete nada que se vaya a hacer con la respuesta.
LLANO_ENTENDIO_PREGUNTA = "¿Se entendió?"
LLANO_ENTENDIO_SI = "Sí"
LLANO_ENTENDIO_NO = "No"
LLANO_ENTENDIO_GRACIAS = "Gracias por responder."
# Cuando no hay resumen, por el motivo que sea, una sola frase: la persona no necesita el motivo. Sin «Por el
# momento», porque no se reintenta solo.
LLANO_IA_SIN_RESUMEN = ("No pudimos explicar esta resolución sin riesgo de equivocarnos. "
                        "Leé el texto o consultá con tu abogado.")
def llano_punto_sin_explicar(numero):
    """El renglón que ocupa, en un resumen por puntos, el punto que no pasó la verificación."""
    return (f"El punto {numero} no lo pudimos explicar sin riesgo de equivocarnos: leelo en el texto de la "
            "resolución.")


# Las frases de sentido fijo no pasan por la IA. Cada una con su versión validada, que
# usan la caja (`llano_fija`) y el prompt (`llano_ia.PROMPT`). Las formas en que las escribe el juzgado están en
# `llano_ia.VARIANTES_FIJAS`, con las mismas claves.
LLANO_FIJAS = {
    "Estése a lo dispuesto": "sigue valiendo lo que ya se había ordenado",
    "Estése al señalamiento de autos": "se mantiene la audiencia que ya estaba fijada",
}


def llano_fija(clausulas):
    """La explicación de una resolución que solo trae frases de sentido fijo: «El juzgado dice que …»."""
    return "El juzgado dice que " + " y que ".join(clausulas) + "."

EXPLICACION_ANOTADA_TITULO = "Anotado"
EXPLICACION_ANOTADA_CUERPO = (
    "Todavía no podemos explicarte este movimiento. Tu pedido quedó contado: "
    "nos sirve para saber cuántas personas necesitan esta explicación."
)


# Botones de Telegram. Son un atajo de los comandos escritos, no un reemplazo:
# el `callback_data` produce exactamente el mismo comando que escribirlo.
BOTON_VER = "Ver la resolución"
BOTON_VER_DETALLE = "Ver el detalle"
# Un botón viejo: "Sí" o "No" de una pregunta que ya no es la abierta.
BOT_BOTON_VIEJO = ("Ese botón es de una pregunta que ya no está abierta. "
                   "Con /ayuda o ? ves qué podés hacer.")
# El botón de la última pregunta, tocado cuando ya venció: dice el comando para
# repetirla. Una confirmación de alta vale `politicas.MINUTOS_CONFIRMACION_ALTA`.
BOT_PREGUNTA_VENCIDA = "Esta pregunta venció. Mandá {comando} de nuevo."
# El botón dice lo que hace, porque el «Sí» da de alta y su texto es lo que se
# guarda como opt-in. El verbo del expediente es seguir: un botón no usa
# «avisar» como verbo (`test_ningun_boton_usa_avisar_como_verbo`).
BOTON_RECONOZCO = "Sí, seguí este expediente"
BOTON_NO_SEGURO = "No estoy seguro"
# Ante cualquier texto en el reconocimiento, señalar los botones: el enlace al
# Poder Judicial va la primera vez, que es cuando la persona duda.
BOT_RECONOCES_TOCA_UN_BOTON = f"Tocá «{BOTON_RECONOZCO}» o «{BOTON_NO_SEGURO}»."

BOTON_MENOS = "Menos avisos"
# «Dejar de avisarme» sonaría a silenciar, que es /menos: esto saca el
# expediente de la lista y deja de consultarlo.
BOTON_BAJA = "Dejar de seguir"

# --- Consulta con abogado --------------------------------------
# Es medición de interés, no un servicio: no hay abogados del otro lado y el texto
# lo dice. La única promesa es avisar si alguna vez se arma. `/consulta` anota
# en el acto, y cada punto tiene su test: no promete un servicio, no cuenta
# nuestras métricas, dice que derivamos y no atendemos.
BOT_CONSULTA_ANOTADA_TITULO = "Registrado"

# Dice que el servicio no existe, para que nadie se quede esperando que un
# abogado lo llame, y la regla es del núcleo, no de la pantalla. Primero la
# respuesta corta, después lo que no hay, y al final lo que sí existe hoy: quien
# pidió ayuda no puede quedar peor que antes. La derivación vive aparte porque
# /consulta sin expedientes la contesta igual.
BOT_CONSULTA_DERIVACION = """\
Por ahora, podés acudir a la Defensoría Pública o a los consultorios jurídicos
gratuitos."""
BOT_CONSULTA_ANOTADA_CUERPO = """\
No brindamos asesoramiento legal. A futuro nos gustaría armar una
red de abogados para derivar consultas gratuitas, y te avisaremos si lo
concretamos.

""" + BOT_CONSULTA_DERIVACION

BOT_CONSULTA_ANOTADA = (
    f"{BOT_CONSULTA_ANOTADA_TITULO}.\n\n{BOT_CONSULTA_ANOTADA_CUERPO}")

BOT_SEGUIR_HECHO = "Listo, seguimos mirando «{alias}»."
BOT_SEGUIR_SIN_REFERENCIA = """\
No sabemos cuál querés seguir. Con /expedientes los ves."""



# ---------------------------------------------------------------------------
# Alta web
# ---------------------------------------------------------------------------
# El canal de entrada por correo.

# La otra puerta: quien no puede o no quiere dar su dirección tiene que saber que
# está Telegram.
ALTA_TELEGRAM_TITULO = "¿Preferís Telegram?"
ALTA_TELEGRAM_BOTON = "Abrir expe en Telegram"
# La página de acción pregunta por dónde se quiere recibir el aviso, con los dos
# medios iguales («canal» es vocabulario nuestro). Con un solo medio prendido no
# pregunta. El título es `TITULO_ALTA` o `EDICTOS_WEB_TITULO`.
ALTA_LINEA = "Te avisamos cada vez que se mueva. ¿Por dónde querés los avisos?"
ALTA_OPCION_TELEGRAM = "Por Telegram"
ALTA_BOTON_ABRIR_TELEGRAM = "Abrir Telegram"   # La acción, debajo de la elección
ALTA_PREGUNTA_MEDIOS = "¿Por dónde querés los avisos?"
ALTA_OPCION_CORREO = "Por correo"
# Telegram abre la página del bot con un botón «Iniciar» («Start» en inglés) que nadie le explicaba a la persona: cada
# línea debajo de un botón que abre Telegram dice ese paso.
TOCA_INICIAR = "tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés)"
ALTA_AYUDA_TELEGRAM = f"Se abre Telegram. {TOCA_INICIAR[0].upper()}{TOCA_INICIAR[1:]} y seguimos ahí."
# La línea dice las dos cosas en el orden en que pasan, y la ventana sale de la misma constante que la búsqueda.
EDICTOS_ALTA_LINEA_RP = (f"Buscamos en los edictos {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} y te avisamos si "
                         "tu nombre aparece en uno nuevo.")
EDICTOS_ALTA_LINEA = EDICTOS_ALTA_LINEA_RP + " ¿Por dónde querés los avisos?"
# Con `ALTA_RESULTADO_PRIMERO` prendido el paso 1 es el formulario de búsqueda y
# no ofrece nada para elegir, así que la línea no dice «Elegí cómo:».
ALTA_LINEA_RP = "Te avisamos cuando se mueva."
# El bot pregunta primero qué hacer con los edictos y después pide el nombre.
EDICTOS_ALTA_AYUDA_MEDIOS = f"Con Telegram, {TOCA_INICIAR} y te pedimos el nombre ahí. Con correo, lo completás acá."
EDICTOS_ALTA_AYUDA_TELEGRAM = (f"Se abre Telegram. {TOCA_INICIAR[0].upper()}{TOCA_INICIAR[1:]} y te pedimos tu nombre "
                               "como figura en la cédula.")
# El único botón de la página de edictos cuando el único medio es Telegram; con los dos medios, «Por Telegram».
EDICTOS_ALTA_BOTON_TELEGRAM = "Empezar por Telegram"
# Al final de la confirmación de un alta por correo, y solo ahí.
# La confirmación del alta ofrece la pregunta frecuente de cómo instalarlo.
ALTA_INSTALAR_LINEA = "Si querés tenerlo a mano, instalá expe en tu celular:"
ALTA_INSTALAR_ANDROID = "Android"
ALTA_INSTALAR_IPHONE = "iPhone"

# La portada muestra el sistema que anda: «versión Beta» y no «próximamente»,
# que diría que todavía no hay nada. El título lleva la marca adelante, sin el
# sufijo « · expe» que `base.html` pega en las demás páginas, y es también
# `og:title` y el `name` del `WebSite` de schema.org. La descripción (meta,
# `og:description`, `og:image:alt`, JSON-LD) solo repite lo que la portada afirma.
TITULO_PORTADA = "expe: Seguí tus expedientes judiciales y edictos"
# `llms.txt`: lo que lee un asistente de IA sobre expe. Cada frase dice lo mismo que una respuesta de las preguntas
# frecuentes, más corto; si una cambia, la otra también.
LLMS_QUE_HACE = ("expe avisa cuando se mueve un expediente judicial que la persona sigue, por su número (IUE), y explica "
                 "en castellano llano qué pasó. Los datos salen de la consulta pública del Poder Judicial."
                 + (" También busca, a pedido de la persona, su nombre en los edictos que publica el Poder Judicial."
                    if politicas.EDICTOS_ACTIVO else ""))
LLMS_PARA_QUIEN = ("Es para cualquier persona con un juicio en Uruguay, con o sin abogado, y para quien la "
                   "ayuda. Es gratuito, independiente y sin fines de lucro.")
LLMS_QUE_NO = (
    "No da asesoramiento legal ni reemplaza a un abogado.",
    "No busca expedientes por el nombre de las partes: un expediente se sigue por su número (IUE).",
    "Sus avisos no son notificaciones judiciales: las notificaciones llegan por las vías que dispone el juzgado.",
    "No tiene relación con el Poder Judicial ni con el Estado.",
)
PORTADA_DESCRIPCION = ("Seguí tus expedientes judiciales y los edictos del Poder Judicial de Uruguay, explicados sin jerga. "
                       "Proyecto abierto, independiente y sin fines de lucro.")
# La bajada, el párrafo de la portada; la `meta description` y Open Graph salen
# de `PORTADA_DESCRIPCION`, que es otra constante. Trae «seguimiento de edictos», que
# `test_seguir_no_lleva_un_nombre_como_objeto` prohíbe en todo texto de usuario:
# la excepción es esta constante, y un test exige que sea la única. Lleva el
# punto final adentro.
PORTADA_BAJADA = ("Seguimiento de edictos y expedientes judiciales para "
                  "gente de a pie de todo Uruguay.")
# La página de la cuenta, el índice de quien entra por correo: solo el alias que
# la persona eligió, sin IUE ni carátula (R1).
TITULO_CUENTA = "Tus expedientes"
CUENTA_INTRO = "Tocá uno para ver cómo está."
CUENTA_VACIA = "Todavía no seguís ningún expediente con esta cuenta."
# La salida de la cuenta vacía: qué dato hace falta, y el botón al alta con el mismo texto que la puerta de la portada (sale
# con el mismo interruptor que esa puerta).
CUENTA_VACIA_COMO = "Para seguir uno necesitás su número, por ejemplo 1-12345/2025."
# Lo mismo que el bot ofrece con /menos, /mas y /alias, en la página de la cuenta: quien entra por correo no tiene otro lugar.
# El estado nombra lo que MENOS avisa desde la tabla de niveles, igual que el recibo.
CUENTA_NIVEL_ESTADO_MAS = "Te avisamos de todos los movimientos."
CUENTA_NIVEL_ESTADO_MENOS = "Te avisamos solo {avisa}."
CUENTA_BOTON_MENOS = "Menos avisos"
CUENTA_BOTON_MAS = "Más avisos"
CUENTA_ALIAS_ETIQUETA = "Nombre del expediente"
CUENTA_ALIAS_BOTON = "Cambiar el nombre"
CUENTA_ALIAS_HECHO = "Listo, ahora se llama «{alias}»."
CUENTA_AUDIENCIAS_TITULO = "Audiencias"
# La línea del pie de cada correo de aviso, a la página de la cuenta. En
# Telegram el índice es `/expedientes`.
CUENTA_PIE = "Tus expedientes: {enlace}"
# El ancla dice al correo qué rótulo lleva el enlace (`sender/html_correo._texto_del_enlace`); la página la ignora.
ANCLA_MENOS_AVISOS = "#menos"
CORREO_MENOS_AVISOS = "Menos avisos: {enlace}" + ANCLA_MENOS_AVISOS
CUENTA_VENCIDA_TITULO = "Este enlace ya no sirve"
CUENTA_VENCIDA = ("Este enlace venció. Abrí el enlace de cualquiera de tus avisos para seguir mirando tus "
                  "expedientes.")
# Lo que se suma al enlace de cuenta vencido. El botón es `LINK_VENCIDO_BOTON`, el mismo del expediente.
CUENTA_VENCIDA_NUEVO = ("Si no tenés ningún aviso a mano, te mandamos un enlace nuevo a la dirección donde recibís los "
                        "avisos.")
CUENTA_VENCIDA_TELEGRAM = "Si usás Telegram, escribile /expedientes al bot."
CUENTA_NUEVO_TOPE_TITULO = "Ya te mandamos varios enlaces hoy"
# La descripción de cada página indexable, una por página. La de la portada es
# la bajada.
FAQS_DESCRIPCION = ("Qué hace expe, qué no puede hacer y cómo se cuidan tus "
                    "datos, contado en castellano llano.")
SITIO_LOGO = "/static/icono-512.png"

# Tres páginas públicas que contestan lo que la gente busca. «¿Por qué importa?»
# de `/edictos` sale de la misma constante que la FAQ (CGP, artículo 127.1). La
# fecha de revisión se escribe a mano: una generada diría «hoy» siempre. Cada
# página es título, descripción, respuesta en el primer párrafo, secciones,
# fuentes oficiales y fecha.
PAGINA_REVISADA_EL = "Última revisión de este texto: 23 de octubre de 2026."
PAGINA_FUENTES_TITULO = "Fuentes oficiales"
FUENTE_PODER_JUDICIAL = ("Sitio del Poder Judicial", "https://www.poderjudicial.gub.uy")
FUENTE_CGP_127 = ("Código General del Proceso, artículo 127",
                  "https://www.impo.com.uy/bases/codigo-general-proceso/15982-1988/127")
FUENTE_CONSULTA_PJ = ("Consulta de expedientes del Poder Judicial", PJ_BUSCADOR)
FUENTE_EDICTOS_PJ = ("Edictos del Poder Judicial",
                     "https://edictos.poderjudicial.gub.uy")

PAGINA_VER_TITULO = "Cómo ver un expediente judicial en Uruguay"
PAGINA_VER_SECCION_NUMERO = "¿Cómo saber el número de expediente?"
# La descripción contesta con las palabras de la búsqueda.
PAGINA_VER_DESCRIPCION = ("Para ver un expediente judicial en Uruguay alcanza con "
                          "su número (IUE): dónde figura, cómo consultarlo gratis "
                          "en la web del Poder Judicial y qué muestra.")
PAGINA_VER_RESPUESTA = ("Para ver un expediente judicial en Uruguay necesitás "
                        "su número de expediente, que se llama IUE. Lo escribís "
                        "en la consulta pública del Poder Judicial y te muestra "
                        "sus movimientos.")
PAGINA_VER_SECCIONES = (
    # Las dos secciones del número, juntas y con el título de la búsqueda; dónde figura la IUE, con las palabras de
    # la pregunta frecuente «¿Dónde encuentro el número de expediente (IUE)?».
    (PAGINA_VER_SECCION_NUMERO,
     "La IUE es el número que identifica a un expediente, con un código, un "
     f"número y un año, por ejemplo {EJEMPLO_IUE}. Está en la citación que "
     "recibiste o en cualquier escrito del juicio. Si tenés abogado o "
     "defensor, también se lo podés pedir."),
    ("¿Cómo lo consulto?",
     "Entrá a la consulta pública del Poder Judicial. Escribí el número de "
     "expediente (IUE) en el formulario. Aparece la lista de movimientos."),
    ("Lo que la consulta no hace",
     "La consulta muestra cómo está el expediente hoy. No te avisa cuando algo "
     "cambia."),
    ("¿Qué agrega expe?",
     "expe mira el expediente por vos y avisa cuando se mueve, y explica "
     "en castellano llano qué pasó. Usamos los datos de la misma consulta "
     "pública."
     + (" El acceso todavía no está abierto." if not politicas.BOT_PUBLICO else "")),
)
PAGINA_VER_FUENTES = (FUENTE_CONSULTA_PJ, FUENTE_PODER_JUDICIAL)

PAGINA_EDICTOS_TITULO = "Qué es un edicto judicial y cómo buscar el tuyo"
# La primera oración es la aprobada, no la de la propuesta.
PAGINA_EDICTOS_DESCRIPCION = ("Un edicto judicial es un aviso que publica el "
                              "juzgado cuando no logra ubicar a una persona. "
                              "Dónde se publican en Uruguay y cómo buscar si hay "
                              "uno con tu nombre.")
PAGINA_EDICTOS_RESPUESTA = ("Un edicto es un aviso oficial que publica un "
                            "juzgado. Sirve para hacer público un trámite o "
                            "para citar a una persona cuyo domicilio no se "
                            "conoce. El Poder Judicial los publica en internet "
                            "y cualquiera puede leerlos.")
PAGINA_EDICTOS_SECCIONES = (
    ("¿Por qué importa?",
     "Casi nadie lee los edictos, pero tienen efectos legales. "
     + EDICTO_CITADO_FRASE + "."),
    ("¿Dónde se publican?",
     "El Poder Judicial tiene un sitio de edictos donde se pueden buscar las "
     "publicaciones. Es público y no hace falta registrarse."),
    ("¿Cómo busca expe?",
     (
         f"Le das a expe tu nombre y tus apellidos, y buscamos en las publicaciones "
         f"{de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)}. Si aparece, te avisamos y "
         f"te mostramos el edicto."
         if politicas.EDICTOS_ACTIVO else
         "Estamos preparando la búsqueda de edictos por nombre. Todavía no está "
         "disponible.")),
    ("El límite que nos pusimos",
     "Es para buscar tu nombre, o el de un familiar que falleció. No armamos "
     "ninguna lista de nombres. Guardamos las publicaciones de edictos "
     f"{meses_en_palabras(politicas.MESES_ARCHIVO_EDICTOS)}, como las publica el Poder Judicial, "
     "y solo buscamos en ellas el nombre que vos nos pedís.\n\n"
     "Hay una excepción: si una conexión llega a los límites de la búsqueda, guardamos cifrado lo que escribió. "
     "Está explicado en la " + enlace("página de privacidad", "https://expe.com.uy/privacidad") + "."),
)
PAGINA_EDICTOS_FUENTES = (FUENTE_EDICTOS_PJ, FUENTE_CGP_127)

PAGINA_SOBRE_TITULO = "Sobre expe: por qué existe y de dónde salen los datos"
PAGINA_SOBRE_DESCRIPCION = ("expe es un proyecto independiente y sin fines de "
                            "lucro, hecho en Uruguay. De dónde salen sus datos "
                            "y qué pasa con su código.")
# Lo de edictos va con
# `EDICTOS_ACTIVO`, como en `LLMS_QUE_HACE`: la página no ofrece lo que el bot no
# hace. La fuente de los edictos es `consulta_edictos.URL`, del Poder Judicial.
PAGINA_SOBRE_RESPUESTA = (("expe es un proyecto independiente y sin fines de "
                           "lucro, hecho en Uruguay. Avisa cuando se mueve un "
                           "expediente judicial y explica qué pasó en castellano "
                           "llano. También busca si aparece tu nombre en un "
                           "edicto y te avisa si sale uno nuevo. Los datos salen "
                           "de la consulta pública del Poder Judicial y de las "
                           "publicaciones de edictos que hace el Poder Judicial.")
                          if politicas.EDICTOS_ACTIVO else
                          ("expe es un proyecto independiente y sin fines de "
                           "lucro, hecho en Uruguay. Avisa cuando se mueve un "
                           "expediente judicial y explica qué pasó en castellano "
                           "llano. Los datos salen de la consulta pública del "
                           "Poder Judicial."))
PAGINA_SOBRE_SECCIONES = (
    ("¿Por qué existe?",
     "expe nació de una experiencia concreta: la de no poder enterarse de qué "
     "estaba pasando en un expediente propio."),
    ("¿De dónde salen los datos?",
     "Salen de la consulta pública del Poder Judicial, la que puede usar "
     "cualquiera con el número de expediente. No tenemos acceso a nada más. "
     "Los edictos salen del sitio de edictos del Poder Judicial, que también "
     "es público."),
    ("¿Qué no guardamos?",
     "Lo que guardamos y lo que no está explicado en la " + enlace("página de privacidad", "https://expe.com.uy/privacidad") + "."),
    ("El código", _CODIGO["pagina"]),
)
PAGINA_SOBRE_FUENTES = (FUENTE_CONSULTA_PJ,)

# La página /privacidad: cada plazo sale de su constante, y un test lo compara
# con su origen. El responsable de la base es una persona física, y su nombre y
# domicilio no se publican: la página dice que se entregan a pedido de la
# justicia, y un test lo fija. Cada sección es (título, bloques); un bloque es un
# párrafo (str) o una lista (tuple de str).
FUENTE_LEY_18331_ART_14 = ("Ley 18.331, artículo 14: derecho de acceso", "https://www.impo.com.uy/bases/leyes/18331-2008/14")
FUENTE_LEY_18331_ART_15 = ("Ley 18.331, artículo 15: rectificación, actualización, inclusión o supresión", "https://www.impo.com.uy/bases/leyes/18331-2008/15")
PRIVACIDAD_ENLACE = "Privacidad"
# El enlace al repositorio del pie de la portada: sale solo con `politicas.CODIGO_URL`.
CODIGO_ENLACE = "Código libre (licencia EUPL)"
PAGINA_PRIVACIDAD_TITULO = "Privacidad: qué datos guarda expe y cómo los borrás"
PAGINA_PRIVACIDAD_DESCRIPCION = ("Qué datos guarda expe, para qué, con quién se comparten, cuánto tiempo quedan y cómo los borrás.")
PAGINA_PRIVACIDAD_RESPUESTA = ("expe te avisa cuando se mueve un expediente judicial que seguís. Para eso guarda algunos datos. Acá se cuenta cuáles, para qué, "
                               "con quién se comparten, cuánto tiempo quedan y cómo los borrás.")
# El aviso de cambios, el mismo en privacidad y en términos.
CAMBIOS_DE_ESTA_PAGINA = ("Si en algún momento cambiamos algo de esta información, lo actualizaremos en esta página y te "
                          "avisaremos por el mismo canal donde recibís los avisos antes de que el cambio empiece a regir.")
# Con la llave del resumen prendida la página suma `LLANO_IA_PRIVACIDAD`, y la fecha es la de esa frase.
PRIVACIDAD_ACTUALIZADA = ("Última actualización: 28 de noviembre de 2026." if politicas.LLANO_IA_ACTIVO
                          else "Última actualización: 26 de noviembre de 2026.")
_PRIVACIDAD_CONTACTO = (f"Para cualquier tema de tus datos personales, escribinos a {direcciones.HOLA.direccion}." if _HAY_HOLA
                        else "Para cualquier tema de tus datos personales, usá el formulario de Contacto de esta web.")
_PRIVACIDAD_CORREO_GOOGLE = ((f"ImprovMX y Google, solo si escribís a {direcciones.HOLA.direccion}: ImprovMX reenvía el correo a la casilla del equipo.",)
                             if _HAY_HOLA else ())
_DIAS_HABILES_EN_PALABRAS = {5: "cinco"}[politicas.DIAS_HABILES_RESPUESTA_DATOS]
# Con la llave prendida, /privacidad y /faqs dicen que el texto de la resolución va a un proveedor de IA
# cuando la persona aprieta el botón; apagada no hay botón, y la frase no se publica (una página que ofrece lo que el
# sistema no hace engaña). No afirma nada de lo que guarda el proveedor: «no se guarda» es de expe.
LLANO_IA_PRIVACIDAD = (f"Anthropic, un proveedor de inteligencia artificial, solo si en una resolución apretás "
                       f"«{EXPLICACION_BOTON_IA}»: le mandamos el texto de esa resolución para que la explique. "
                       "No guardamos ni el texto ni la explicación.")
_LLANO_IA_CON_QUIEN = (LLANO_IA_PRIVACIDAD,) if politicas.LLANO_IA_ACTIVO else ()
PAGINA_PRIVACIDAD_SECCIONES = (
    ("Quién es responsable de tus datos",
     ("expe es un proyecto independiente y sin fines de lucro, de una persona física. La identidad y el domicilio de esa persona (no los tuyos) se entregan si la justicia los pide. "
      + _PRIVACIDAD_CONTACTO,)),
    ("Qué guardamos y para qué",
     ("Para poder avisarte:",
      ("Tu forma de contacto: en Telegram, el número interno de tu chat, que Telegram nos da cuando tocás «Iniciar» (Telegram no nos da tu número de teléfono); "
       "si te anotás por correo, tu dirección.",
       "Los números de expediente que seguís y el nombre corto que les pusiste.",
       "Qué avisos querés recibir, cuándo te anotaste y el texto que aceptaste al anotarte.",
       "Un registro de los avisos enviados: cuál, cuándo y si llegó."),
      "De cada expediente guardamos el número, la oficina donde está, su estado, y la fecha y el tipo de cada movimiento. Son los mismos para todas las personas que lo siguen.",
      "Solo si lo pedís:",
      ("Si pedís que vigilemos un nombre en los edictos, ese nombre, para avisarte.",
       "Si abrís una resolución que cita una audiencia, su día y su hora hasta que pase, y los recordatorios que pidas."),
      "Para cuidar el servicio:",
      (f"Cuántas consultas hiciste en las últimas horas, para frenar abusos. Se borra solo a las {politicas.HORAS_RETENCION_TOPES} horas.",
       f"De toda búsqueda en la web, la dirección de red desde la que se hizo, por {politicas.HORAS_REGISTRO_BUSQUEDAS} horas y sin el nombre buscado (salvo unos minutos, si seguís por Telegram)."))),
    ("Qué no guardamos",
     (("El nombre de las partes ni la carátula del expediente. Para que confirmes que es tu expediente te mostramos "
       "la carátula, sin guardarla.",
       "El texto de las resoluciones: cuando abrís un enlace lo traemos del Poder Judicial en ese momento y no queda escrito en ningún lado.",
       "Lo que escribís en el formulario de contacto: no se guarda en nuestra base, llega por correo.",
       "Tu número de teléfono ni tu cédula.",
       "No usamos cookies de seguimiento, publicidad ni herramientas de medición de terceros.",
       "No armamos listas ni perfiles con los nombres que aparecen en los edictos."),
      f"Una sola excepción: si una conexión choca con los límites de búsqueda, guardamos cifrado lo que buscó, por {politicas.ATAQUES_DIAS_DE_VIDA} días y para frenar abusos.")),
    ("Datos de otras personas que pasan por expe",
     (f"Para poder buscar un nombre en los edictos guardamos las publicaciones de edictos que difunde el Poder Judicial, durante {meses_en_palabras(politicas.MESES_ARCHIVO_EDICTOS)}. "
      "Son públicas y traen nombres de personas que no usan expe. Las usamos solo para encontrar el nombre que alguien pidió buscar, "
      "y no se pueden recorrer ni consultar por fuera de esa búsqueda.",)),
    ("Con quién se comparten",
     ("No vendemos ni cedemos tus datos. Para funcionar usamos estos servicios, que reciben solo lo necesario:",
      ("Telegram, por donde llegan los avisos. Telegram ve los mensajes, igual que cualquier conversación en su aplicación.",
       "Amazon Web Services, donde está nuestro servidor, en São Paulo (Brasil).",
       *_PRIVACIDAD_CORREO_GOOGLE, *_LLANO_IA_CON_QUIEN),)),
    ("Cuánto tiempo quedan",
     (("Mientras sigas usando expe.",
       f"Si un expediente no tiene movimientos durante {politicas.MESES_INACTIVIDAD} meses, te preguntamos si querés seguirlo. Si no contestás en {politicas.DIAS_HASTA_BAJA} días, te lo preguntamos otra vez, y si tampoco contestás esa en {politicas.DIAS_HASTA_BAJA} días, dejás de recibir "
       "avisos de ese expediente: queda en tu cuenta como inactivo hasta que lo borres.",
       "Si mandás /borrar_todo en el bot, se borra en el acto todo lo tuyo: tu cuenta, los expedientes que seguías, los nombres que nos diste y el registro de avisos.",
       f"Las copias de seguridad del servidor guardan la base completa durante {politicas.DIAS_COPIAS_SEGURIDAD} días. Lo que borrás desaparece de ellas cuando vence ese plazo.",
       f"Los registros del servidor guardan el número de expediente y se borran a los {politicas.DIAS_REGISTROS_SERVIDOR} días.",
       "Los datos de cada expediente (número, movimientos) quedan aunque borres tu cuenta, porque no están unidos a vos y pueden ser de otra persona que lo sigue."),)),
    ("Tus derechos y cómo usarlos",
     (DERECHOS_LEY_DATOS,
      ("Borrar todo: mandá /borrar_todo en el bot. Es inmediato.",
       "Dejar de seguir un expediente: tocá el enlace de baja de cualquier aviso.",
       f"Saber qué tenemos tuyo, o cualquier otro pedido: escribinos. Te contestamos dentro de los {_DIAS_HABILES_EN_PALABRAS} días hábiles que fija la ley (artículos 14 y 15)."),
      DERECHOS_RECLAMO_URCDP)),
    ("Cómo cuidamos tus datos",
     (("Las páginas que abrís desde un aviso solo las puede ver quien tiene ese enlace exacto, y están marcadas para que los buscadores no las muestren.",
       "Los avisos no llevan el nombre de las partes, y lo que se ve sin abrirlos (el asunto del correo y la primera línea) no dice qué expediente es. Adentro llevan el nombre corto que vos elegiste o, si no elegiste ninguno, uno que pone expe («Expediente 1»), el número de expediente y el juzgado.",
       "La conexión con expe va cifrada."),
      "Cuidá los enlaces de los avisos: si se los reenviás a alguien, esa persona puede abrir la página.")),
    ("Si esto cambia",
     (CAMBIOS_DE_ESTA_PAGINA,)),
)
PAGINA_PRIVACIDAD_FUENTES = (FUENTE_LEY_18331_ART_14, FUENTE_LEY_18331_ART_15)
# Al final de /privacidad, el enlace a los términos de uso.
PRIVACIDAD_VER_TERMINOS = "Cómo se usa expe y qué no hace está en los " + enlace("términos de uso", "https://expe.com.uy/terminos") + "."
# Auxiliares de armado: no son textos que nadie emita (`test_no_hay_textos_que_nadie_use`).
del _PRIVACIDAD_CONTACTO, _PRIVACIDAD_CORREO_GOOGLE, _DIAS_HABILES_EN_PALABRAS, _LLANO_IA_CON_QUIEN

# La página /terminos: el texto aprobado, tal cual.
# Cada sección es (título, bloques). Un bloque es un párrafo (str, que puede llevar
# un enlace) o una lista (tuple); cada ítem de la lista es un str o un par
# (parte en negrita, resto). La sección del código sale solo con
# `politicas.CODIGO_URL`, como los otros textos sobre el código, y el correo de
# contacto es `direcciones.HOLA`, el mismo de /privacidad.
TERMINOS_ENLACE = "Términos de uso"
PAGINA_TERMINOS_TITULO = "Términos de uso"
PAGINA_TERMINOS_DESCRIPCION = "Qué podés esperar de expe, qué no hace, cómo se usa bien y qué no está permitido."
TERMINOS_ACTUALIZADA = "Última actualización: 26 de noviembre de 2026."
_TERMINOS_ESCRIBINOS = (f"escribinos a {direcciones.HOLA.direccion}" if _HAY_HOLA
                        else "escribinos desde el formulario de Contacto de esta web")
PAGINA_TERMINOS_RESPUESTA = ("Estos términos dicen qué podés esperar de expe y qué esperamos de vos. Usar expe es aceptarlos. "
                             f"Si algo no se entiende, {_TERMINOS_ESCRIBINOS}.")


# El cambio de redacción: (lo que decía, lo que va a decir). `None` es que el párrafo se saca. Las dos versiones de
# /terminos y la página que las compara se arman de acá, para que lo anunciado y lo que después rige no puedan diferir.
_TERMINOS_FALLA = (("expe puede fallar.", " Puede no avisarte de un movimiento, avisarte tarde o explicarlo mal. Cuando algo "
                    "importante esté en juego, mirá también tu expediente por otros medios."),
                   ("expe puede fallar.", " Puede no avisarte de un movimiento, avisarte tarde o explicarlo mal."))
_TERMINOS_SEGUI = ("Seguí expedientes que te importan: los tuyos o los de alguien a quien estás ayudando.", None)
_TERMINOS_BUSQUEDA = (("La búsqueda de edictos es para tu nombre", " o para el de alguien que te pidió que lo busques. No la "
                       "uses para buscar a otras personas. Tiene topes a propósito, para que no sirva para eso."),
                      ("La búsqueda de edictos.", " Es para tu nombre o el de quien te lo pidió."))
_TERMINOS_HOMONIMOS = ("Un nombre no identifica a una persona con certeza: puede haber otra persona con tu mismo nombre. Si te "
                       "aparece un edicto, fijate en el expediente si de verdad es tuyo.", None)


def _secciones_terminos(url_codigo, nuevos=False):
    v = 1 if nuevos else 0
    codigo = ((("El código y los textos",
                ("El código de expe es software libre bajo la licencia EUPL v1.2, y los textos se pueden reutilizar "
                 "bajo CC BY 4.0. Los detalles están en el " + enlace("repositorio", url_codigo) + ".",)),)
              if url_codigo else ())
    return (
        ("Qué es expe",
         ("expe es un servicio gratuito que te avisa cuando se mueve un expediente judicial que seguís en Uruguay, y te "
          "explica en palabras simples qué pasó. También puede avisarte si aparece un edicto con tu nombre. Es un proyecto "
          "independiente y sin fines de lucro. No tiene relación con el Poder Judicial.",)),
        ("Qué hace expe y qué no",
         ((("expe lee lo mismo que publica el Poder Judicial",
            " en su consulta pública, y te avisa cuando aparece algo nuevo. Si el Poder Judicial tarda en cargar un "
            "movimiento, nosotros también nos enteramos tarde."),
           ("Un aviso de expe no es una notificación judicial.",
            " No reemplaza las notificaciones del juzgado ni cambia los plazos. Los plazos corren según lo que dice la "
            "ley, no según cuándo te llegó nuestro aviso."),
           ("expe no da asesoramiento legal.",
            " Las explicaciones son para ayudarte a entender qué pasó, no para decirte qué hacer. Para decidir algo "
            "sobre tu caso, consultá con un abogado o con la Defensoría."),
           _TERMINOS_FALLA[v],
           ("Solo vemos lo que el listado público muestra.",
            " Hay actuaciones que no aparecen ahí, y un mismo juicio puede tener expedientes separados que no están "
            "conectados entre sí.")),)),
        ("Cómo se usa bien",
         (tuple(p for p in (
             _TERMINOS_SEGUI[v], _TERMINOS_BUSQUEDA[v], _TERMINOS_HOMONIMOS[v],
             "Los enlaces de los avisos abren la información de tu expediente. Si se los reenviás a alguien, esa persona "
             "puede verla.") if p),)),
        ("Qué no está permitido",
         (("Usar programas o scripts para consultar expe de forma automática.",
           "Intentar saltear los topes, entrar a datos de otras cuentas o atacar el servicio.",
           "Usar expe para vigilar o perseguir a una persona."),
          "Si vemos un uso así, podemos frenar las consultas de esa conexión o cerrar la cuenta. Lo que guardamos "
          "cuando detectamos un ataque está explicado en " + enlace("Privacidad", "https://expe.com.uy/privacidad") + ".")),
        ("Gratis y sin publicidad",
         ("expe no cobra, no muestra publicidad y no vende datos.",)),
        ("Disponibilidad",
         ("expe depende de que la consulta pública del Poder Judicial funcione. Cuando el Poder Judicial no responde o "
          "está en mantenimiento, expe no puede consultar. Podemos cambiar cómo funciona expe o dejar de ofrecerlo. Si "
          "expe se apaga, les avisamos antes a todas las cuentas y les explicamos cómo borrar sus datos.",)),
        ("Responsabilidad",
         ("expe se ofrece gratis y tal como está. Hacemos lo posible para que los avisos lleguen a tiempo y digan lo "
          "correcto, pero no lo podemos garantizar. En la medida en que la ley lo permite, expe no responde por daños "
          "que vengan de un aviso que no llegó, llegó tarde o se entendió mal.",)),
        ("Tus datos",
         ("Qué guardamos, para qué y cómo lo borrás está en " + enlace("Privacidad", "https://expe.com.uy/privacidad") + ". Podés borrar todo en "
          "cualquier momento con /borrar_todo en el bot.",)),
        *codigo,
        ("Si estos términos cambian",
         (CAMBIOS_DE_ESTA_PAGINA,)),
        ("Ley aplicable",
         ("Estos términos se rigen por la ley de Uruguay.",)),
        ("Contacto",
         ((direcciones.HOLA.direccion if _HAY_HOLA else "El formulario de Contacto de esta web."),)),
    )


PAGINA_TERMINOS_SECCIONES = _secciones_terminos(politicas.CODIGO_URL)
# La versión que rige `politicas.DIAS_DE_AVISO_DE_TERMINOS` días después de mandado el aviso, y no antes.
PAGINA_TERMINOS_SECCIONES_NUEVAS = _secciones_terminos(politicas.CODIGO_URL, nuevos=True)
TERMINOS_ACTUALIZADA_NUEVA = "Última actualización: {fecha}."
# El aviso a las cuentas activas.
TERMINOS_AVISO_CAMBIO = ("Vamos a cambiar la redacción de los términos de uso. Rige desde el {fecha}. Podés ver el cambio "
                         "en {enlace}.")
TERMINOS_AVISO_CAMBIO_ROTULO = "esta página"
TERMINOS_CAMBIOS_URL = "https://expe.com.uy/terminos/cambios"
# El correo del aviso de cambio de términos. No resume el cambio: un resumen de un
# texto legal es otro texto legal.
TERMINOS_CORREO_ASUNTO = "Cambios en los términos de uso de expe"
TERMINOS_CORREO_NO_ES_DEL_EXPEDIENTE = "Este correo es sobre los términos de uso de expe, no sobre tu expediente."
TERMINOS_CORREO_CAMBIO = "Vamos a cambiar la redacción de los términos de uso. Rige desde el {fecha}."
# Texto legal: no se le cambia una palabra sin revisarlo. Va después de la línea de la fecha. Afirma que
# el cambio no toca qué datos se guardan y que se puede pedir que se borren: si eso deja de ser cierto, este texto no sale.
TERMINOS_CORREO_LEGAL = ("No tenés que hacer nada: si seguís usando expe, seguís recibiendo los avisos como hasta ahora. El "
                         "cambio no cuesta plata ni cambia qué datos guardamos. Si no estás de acuerdo, podés dejar de usar "
                         "expe y pedir que borremos tus datos. expe no es el Poder Judicial: este cambio no toca tu "
                         "expediente ni reemplaza las notificaciones del juzgado.")
TERMINOS_CORREO_DONDE_VERLO = "Lo que cambia, con el texto de antes y el de ahora, está acá:"
TERMINOS_CORREO_NO_PEDIMOS = "Nunca te vamos a pedir contraseñas, tu cédula ni pagos."
TERMINOS_CORREO_DUDAS = "¿Dudas? Escribinos a {direccion}"
TERMINOS_CORREO_BOTON = "Ver qué cambia en los términos"
TERMINOS_CAMBIOS_TITULO = "Cambios en los términos de uso"
TERMINOS_CAMBIOS_RIGE = "Rige desde el {fecha}."
TERMINOS_CAMBIOS_ANTES = "Antes:"
TERMINOS_CAMBIOS_DESPUES = "Después:"
TERMINOS_CAMBIOS_SE_SACA = "Se saca."


def _cambios_de_terminos():
    def plano(p):
        return TERMINOS_CAMBIOS_SE_SACA if p is None else p if isinstance(p, str) else "".join(p)

    cambios = (("Si expe puede fallar", _TERMINOS_FALLA), ("Qué expedientes seguir", _TERMINOS_SEGUI),
               ("La búsqueda de edictos", _TERMINOS_BUSQUEDA), ("Los nombres repetidos", _TERMINOS_HOMONIMOS))
    return tuple((titulo, (((TERMINOS_CAMBIOS_ANTES, " " + plano(antes)), (TERMINOS_CAMBIOS_DESPUES, " " + plano(despues))),))
                 for titulo, (antes, despues) in cambios)


TERMINOS_CAMBIOS_SECCIONES = _cambios_de_terminos()
# Auxiliar de armado: no es un texto que nadie emita.
del _TERMINOS_ESCRIBINOS
# Va solo con el bot público: afirma que expe funciona por Telegram.
PORTADA_POR_AHORA = ("Por ahora, expe funciona por Telegram. El aviso por "
                     "correo está en preparación.")
# Con el alta por correo prendida (`ALTA_WEB_ACTIVA`) la portada dice esto en su lugar.
PORTADA_POR_AHORA_CON_CORREO = "Te avisamos por Telegram o por correo, como prefieras."
# El título de los puntos es un `<h2>` bajo el `<h1>` del isologo.
PORTADA_PORQUE = "¿Por qué expe?"
# Los puntos de la portada: rótulo en negrita y una frase. Los meses salen de la
# constante del archivo de edictos. El aviso es «automático» porque el worker
# corre en `politicas.DIAS_WORKER`. Son cuatro: los canales y la accesibilidad
# están en el paso 2 de «Cómo funciona», y la privacidad en `PORTADA_PRIVACIDAD`
# debajo de los botones (`PRIVACIDAD_FRASE` sigue en la pregunta frecuente); un
# punto para cada uno los repetiría. `con_correo` queda por la firma: los dos
# son iguales.
def _portada_puntos(con_correo):
    return (
        ("Te avisamos solos",
         f"Miramos por vos si se mueve tu expediente y si aparece en un edicto el nombre que nos pidas, en las "
         f"publicaciones de los últimos {politicas.MESES_ARCHIVO_PRODUCCION} meses."),
        ("Cero jerga técnica",
         "Explicamos el recorrido de los expedientes y los términos de las oficinas judiciales en un lenguaje "
         "directo y sin vueltas."),
        ("Audiencias y calendario",
         "Cuando abrís una resolución que cita una audiencia con día y hora, te ofrecemos agregarla a tu calendario "
         "y, si lo pedís, recordártela."),
        (_CODIGO["punto_titulo"], _CODIGO["punto"]),
    )


PORTADA_PUNTOS = _portada_puntos(False)
PORTADA_PUNTOS_CON_CORREO = _portada_puntos(True)
ANCLA_FAQ_INSTALAR = "instalar"
ANCLA_FAQ_ANDROID = "android"
ANCLA_FAQ_IPHONE = "iphone"
# «Android» e «iPhone» van en el párrafo de su aparato dentro de la respuesta,
# para que el enlace de la portada deje a la vista lo que se fue a buscar
# (`parrafos_con_anclas`).
ANCLAS_EN_PARRAFO = {PREGUNTA_INSTALAR: (("En Android:", ANCLA_FAQ_ANDROID), ("En iPhone:", ANCLA_FAQ_IPHONE))}
# En lugar del botón al bot mientras no es público, sin enlace.
PORTADA_PROXIMAMENTE = "Próximamente"

# Las dos puertas de la portada, cada una detrás de los mismos interruptores que
# gobiernan sus rutas: la de expedientes con algún medio de alta (`ALTA_WEB_ACTIVA`
# o el bot público), y la de edictos además con `EDICTOS_ACTIVO`. Son enlaces y no
# formularios: cada puerta lleva a su página. Los textos de los botones son
# propios de la portada; `EDICTOS_WEB_TITULO` sigue siendo el título de
# `/edictos/alta`. No dicen «tu nombre», porque puede ser de otra persona.
# El de edictos es el mismo arriba y en el cierre: con dos rótulos distintos se
# leen como dos cosas distintas. Es «Buscar», que responde a la pregunta del
# título de su página.
PORTADA_PUERTA_EXPEDIENTES = "Seguir un expediente"
PORTADA_PUERTA_EDICTOS = "Buscar un edicto"

# La portada: cada texto vive acá y la plantilla solo los pone.
# La portada parte la entrada en tres pesos para que la promesa del producto, el
# descargo de que no somos el PJ y el resto no se lean como la misma cosa. Dice
# que avisamos solos, que es el producto entero, y no «en un lenguaje llano»: el
# decreto se muestra tal cual (R3 no existe). El tope va en la pregunta frecuente
# y no en la portada (`test_el_tope_esta_en_la_pregunta_frecuente_y_no_en_la_portada`).
PORTADA_ETIQUETA = "Sin costo alguno"
PORTADA_TITULAR = "Enterate cuando se mueve tu expediente."
PORTADA_BAJADA_EXTRA = "Te explicamos las palabras raras."
# Sin la segunda mitad, la página que después muestra la carátula y la resolución se lee como si la contradijera
# («¿de dónde salen?»). Cierto por R1 y R2: la carátula se trae en vivo y el decreto no se persiste.
PORTADA_PRIVACIDAD = ("No guardamos los nombres de las partes ni el texto de las resoluciones: los traemos del Poder "
                      "Judicial en el momento en que los mirás.")
PORTADA_NAV_COMO = "Cómo funciona"
# La barra de la portada, en todas las páginas web. «Contacto» va a `/contacto`;
# la casilla que se publica es la de `direcciones.py`.
BARRA_SOBRE = "Sobre expe"
BARRA_CONTACTO = "Contacto"
BARRA_MENU = "Menú"  # El nombre del botón ☰ del celular
PREGUNTA_CONTACTO = "¿Quiénes están detrás de expe y cómo me puedo comunicar?"
ANCLA_CONTACTO = "quienes-estan-detras-de-expe-y-como-me-puedo-comunicar"  # = `ancla_faq(PREGUNTA_CONTACTO)`; un test lo cruza
# El formulario de contacto (`/contacto`).
CONTACTO_TITULO = "Contacto"
# Invita, dice que también se pide lo de los datos propios y en qué plazo se contesta, y dice lo que
# no podemos hacer. «Lo leemos» en presente (`test_el_futuro_va_en_sintetico`).
CONTACTO_LINEA_INVITA = ("¿Encontraste un error, algo que no se entiende o tenés una idea para mejorar expe? Contanos. "
                         "Te contestamos por correo.")
CONTACTO_LINEA_TUS_DATOS = ("También podés pedirnos acá lo que quieras sobre tus datos, por ejemplo que los borremos. "
                            "Si es sobre tus datos, te contestamos dentro de cinco días hábiles.")
CONTACTO_LINEA_SIN_ASESORAMIENTO = "Lo que no podemos es aconsejarte sobre tu juicio: para eso hace falta un abogado."
CONTACTO_NOMBRE = "Nombre y apellido"
CONTACTO_CORREO = "Correo electrónico"
CONTACTO_CELULAR = "Celular (opcional)"
CONTACTO_CELULAR_PARA = "Si preferís que te llamemos."
CONTACTO_COMENTARIO = "Tu mensaje"
CONTACTO_SUMA = "Para saber que sos una persona: ¿cuánto es {a} + {b}?"
CONTACTO_BOTON = "Enviar"
CONTACTO_GRACIAS_TITULO = "Gracias por escribirnos"
CONTACTO_GRACIAS = "Recibimos tu mensaje. Te contestamos al correo que nos dejaste."
CONTACTO_E_NOMBRE = "Escribí tu nombre y apellido."
CONTACTO_E_NOMBRE_LARGO = "Escribí un nombre más corto."
CONTACTO_E_CORREO_LARGO = "Escribí una dirección de correo más corta."
CONTACTO_E_CELULAR = "Ese celular no parece correcto. Escribí solo números, espacios, guiones y el signo +."
CONTACTO_E_COMENTARIO = "Escribí tu comentario."
CONTACTO_E_COMENTARIO_LARGO = "Escribí un comentario más corto, o mandalo en dos partes."
CONTACTO_E_SUMA_FALTA = "Escribí el resultado de la suma."
CONTACTO_E_SUMA_MAL = "La suma no da eso. Probá con esta otra."
CONTACTO_E_SUMA_VENCIDA = "Pasó mucho tiempo desde que abriste esta página. Probá con esta suma."
CONTACTO_E_SUMA_INVALIDA = "No pudimos comprobar la suma. Probá con esta otra."
CONTACTO_FRENADA = "No pudimos tomar el mensaje. Revisá los datos y volvé a mandarlo."
CONTACTO_PT_ESPERA = "Preparando el envío…"
CONTACTO_PT_ERROR = "No pudimos preparar el envío. Probá de nuevo."
CONTACTO_PT_SIN_SOPORTE = "Este navegador no puede preparar el envío. Probá con otro."
CONTACTO_PT_SIN_JS_PREVIO = """\
Para mandar el mensaje hace falta que el navegador permita JavaScript: antes de enviar hace un cálculo corto.

Permitilo en la configuración del navegador."""
CONTACTO_PT_SIN_JS = CONTACTO_PT_SIN_JS_PREVIO + " Después volvé a mandar el mensaje."
CONTACTO_PT_VENCIDA = "Pasó mucho tiempo desde que abriste esta página. Volvé a mandar el mensaje."
CONTACTO_PT_INVALIDA = "No pudimos preparar el envío. Volvé a mandar el mensaje."
CONTACTO_TOPE_TITULO = "Ahora no podemos recibir mensajes"
CONTACTO_TOPE_IP = "Ya recibimos mensajes desde esta conexión hoy. Probá de nuevo mañana."
CONTACTO_TOPE_DIA = "Hoy recibimos muchos mensajes y no podemos tomar más. Probá de nuevo mañana."
CONTACTO_NO_SALIO_TITULO = "No pudimos enviar tu mensaje"
CONTACTO_NO_SALIO = "Algo falló de nuestro lado y el mensaje no salió. Probá de nuevo en unos minutos."
# El correo que le llega al equipo: asunto fijo y el cuerpo con los campos y la
# fecha. Nada de esto se guarda ni va a un log.
CONTACTO_ASUNTO = "Mensaje desde el formulario de contacto de expe"
CONTACTO_CUERPO = """\
{nombre} ({correo}) escribió desde el formulario de contacto de expe el {fecha}.

Celular: {celular}

{comentario}"""
CONTACTO_SIN_CELULAR = "no lo dejó"
# Las páginas públicas, dentro de las preguntas donde corresponden: pregunta ->
# endpoint de `paginas_publicas`, en una línea al final de la respuesta.
FAQ_MAS_DETALLE = {
    "¿Dónde encuentro el número de expediente (IUE)?": "como_ver_un_expediente",
    "¿Qué es un edicto judicial y por qué me sirve buscarlo?": "edictos_info",
}
FAQ_MAS_DETALLE_ROTULO = "Más detalle en:"
PORTADA_NAV_ARIA = "Principal"
PORTADA_INICIO_ARIA = "expe, inicio"
SALTAR_AL_CONTENIDO = "Saltar al contenido"
PORTADA_EJEMPLO_ROTULO = "Ejemplo de aviso"
PORTADA_EJEMPLO_ALT = "Ejemplo de cómo llega un aviso de expe en Telegram."
PORTADA_EJEMPLO_ALIAS = "Juicio de la casa"
PORTADA_EJEMPLO_DECRETO = "El 28/10 el juzgado dictó una resolución."
PORTADA_EJEMPLO_BOTON = "Ver la resolución"
PORTADA_EJEMPLO_HORA = "09:41"
PORTADA_COMO_TITULO = "Cómo funciona"
PORTADA_CIERRE_TITULO = "Dejá de entrar todos los días a ver si pasó algo."
PORTADA_PIE_TEXTO = _CODIGO["pie"]


def portada_pasos(con_correo):
    """Los tres pasos de «Cómo funciona». El correo se nombra solo con el interruptor que lo prende."""
    medios = "Telegram, correo electrónico, vía web" if con_correo else "Telegram, vía web"
    # La accesibilidad se nombra como objetivo («se construye siguiendo las pautas»), nunca como cumplida. Va
    # en este paso, que es el de los canales, y no en un punto de «¿Por qué expe?», que lo repetiría.
    return (
        ("Decinos qué seguir", "El número de tu expediente, o tu nombre si querés saber si salió un edicto."),
        ("Elegí por dónde", f"{medios} o instalalo en tu celular. La web se construye siguiendo pautas de "
                            "accesibilidad (WCAG 2.2 nivel AA)."),
        ("Te avisamos", "Cuando hay un movimiento, te llega un aviso con lo que pasó y las palabras explicadas."),
    )


def portada_ejemplo_aviso():
    """Las líneas del ejemplo, armadas con el cuerpo real del aviso (`cuerpo_movimiento`) y datos inventados enteros (R5):
    el alias entre comillas, sin corchetes. Si el aviso cambia, la portada cambia con él. Sin el renglón del número y el
    juzgado: sumarlo cambia la maqueta del teléfono, y eso se aprueba mirándola, no leyendo."""
    cuerpo = CUERPO_MOVIMIENTO.format(alias=PORTADA_EJEMPLO_ALIAS, ubicacion="", lista=PORTADA_EJEMPLO_DECRETO,
                                      limite="", cta="", link="", expediente="")
    return tuple(linea.strip() for linea in cuerpo.split("\n") if linea.strip())

# El enlace de la cabecera de la portada, a la página que explica los límites:
# es lo que alguien quiere leer antes de dar sus datos.
ALTA_PREGUNTAS_FRECUENTES = "Preguntas frecuentes"
# Abrir todas: con el acordeón, el buscador del navegador no encuentra el texto
# plegado en varios navegadores; abiertas, lo encuentra en cualquiera.
FAQ_ABRIR_TODAS = "Abrir todas las respuestas"
FAQ_PLEGAR_TODAS = "Cerrar todas"

# El 429, para toda la web. No habla de «este link»: el mismo mensaje sale en el
# alta, donde no hay ninguno.
DEMASIADOS_PEDIDOS_TITULO = "Esperá un momento"
DEMASIADOS_PEDIDOS = """\
Recibimos muchos pedidos seguidos desde tu conexión. Esperá unos minutos y
volvé a intentar."""
# El tope por enlace no es el de la conexión: dice qué hacer, esperar y volver
# al mismo enlace, que sigue sirviendo.
DEMASIADAS_APERTURAS = """\
Abriste este enlace muchas veces en los últimos minutos. Esperá unos minutos y
volvé a abrirlo: sigue sirviendo."""

VOLVER_A_LA_PORTADA = "Volver al inicio"
ALTA_CAMPO_EMAIL = "Tu dirección de correo"
# Sin la sigla en el rótulo (quien llega por primera vez no sabe qué es); la sigla va en la ayuda, que es donde sirve
# para reconocerla en el papel.
ALTA_CAMPO_IUE = "Número de expediente"
# Lo mismo que dice el bot al pedir el número (`BOT_PEDIR_IUE`), y la salida para quien no tiene ningún papel: el
# abogado o el juzgado.
ALTA_AYUDA_IUE = (f"Está en la citación o en el escrito, con este formato: {EJEMPLO_IUE}. A veces el número figura como «IUE». "
                  "Si no lo tenés, te lo da tu abogado o el juzgado.")
# No dice "buscar": la búsqueda va después del mail verificado, y un botón que
# promete buscar hace que el "no lo encontramos" se lea como una falla nuestra.
# Debajo, un texto dice qué manda y para qué.
ALTA_BOTON_PEDIR = "Enviar"
# Debajo del botón: por qué pedimos confirmar antes de buscar, y qué pasa
# después. Sin cadencia: un aviso por día es el tope de la base, no cada cuánto
# miramos.
ALTA_DESPUES_DEL_BOTON = """\
Te enviaremos un correo para verificar tu dirección, con un enlace para buscar
el expediente y poder seguirlo.

Después te llega un aviso por día como mucho, y solo los días que se mueva.
Cada aviso trae un enlace para dejar de recibirlos."""

# El error del correo dice qué falta (`web.alta.error_del_correo` elige cuál).
ALTA_EMAIL_VACIO = ("Falta la dirección de correo. Escribila entera: tu nombre de usuario, una @ (arroba) y el "
                    "servicio, como gmail.com.")
ALTA_EMAIL_CON_ESPACIO = "La dirección de correo tiene un espacio. Sacalo: la dirección va toda junta."
ALTA_EMAIL_SIN_ARROBA = ("A la dirección de correo le falta la @ (arroba). Va entre tu nombre de usuario y el "
                         "servicio, como en …@gmail.com.")
ALTA_EMAIL_VARIAS_ARROBAS = "La dirección de correo tiene más de una @ (arroba). Tiene que tener una sola."
ALTA_EMAIL_SIN_USUARIO = "Falta lo que va antes de la @ (arroba): tu nombre de usuario."
ALTA_EMAIL_SIN_SERVICIO = ("Falta lo que va después de la @ (arroba): el servicio de correo, como gmail.com o "
                           "hotmail.com.")
ALTA_EMAIL_SERVICIO_INCOMPLETO = ("Lo que va después de la @ (arroba) está incompleto. Tiene que terminar como "
                                  "gmail.com o adinet.com.uy, con el punto y lo que sigue.")
ALTA_EMAIL_INVALIDO = ("La dirección de correo tiene un signo que una dirección no lleva, como una coma, un punto y "
                       "coma, dos puntos, un paréntesis o comillas. Sacalo y probá de nuevo.")

# Los pasos en la web: la misma sustancia que en el bot, con un botón en vez de
# una palabra escrita. La pregunta y el fragmento son los del núcleo
# (`sesion.info_encontrado`, `BOT_RECONOCES`). En la web van después del mail
# verificado, para que nadie pueda recorrer números del PJ con nuestro servidor;
# en el bot el canal ya está probado con el primer mensaje. El título afirma y la
# pregunta va abajo, junto a los botones. Es un texto propio y no `BOT_ENCONTRADO_TITULO`, que también afirma.
ALTA_RECONOCER_TITULO = "Encontramos un expediente"
# El otro botón de la pantalla. El «Sí» da de alta con `ALTA_CONFIRMAR_BOTON`, cuyo
# texto queda guardado como opt-in y es el mismo en las dos pantallas que dan de alta.
ALTA_BOTON_NO_SEGURO = "No estoy seguro"

# PASO 2: no lo reconoce. Dice lo mismo que `BOT_NO_RECONOCE` y termina
# distinto: acá se vuelve al formulario.
ALTA_NO_RECONOCE_TITULO = "Mejor asegurate antes de seguirlo"
ALTA_NO_RECONOCE = """\
En el sistema del Poder Judicial podés ver la carátula completa de ese
expediente y confirmar si es el tuyo.

Si es el tuyo, seguí desde acá. Si te equivocaste de número, cargá otro y te
mandamos un correo nuevo."""
# Vuelve al formulario para cargar otro número; el alta desde esta pantalla usa el
# mismo `ALTA_CONFIRMAR_BOTON` que la otra.
ALTA_BOTON_OTRO_NUMERO = "Buscar otro expediente"

# La confirmación: sin repetir el hallazgo ni el botón del PJ, que van donde la
# persona todavía duda. Queda el número, para que sepa qué está confirmando.
ALTA_CONFIRMAR_TITULO = "Confirmá tu aviso"
ALTA_CONFIRMAR_EXPEDIENTE = "Número de expediente"
ALTA_CONFIRMAR_DESTINO = (
    "Te vamos a avisar a {email} cada vez que este expediente tenga novedades.")
# `ALTA_CONFIRMAR_BOTON` se guarda LITERAL como opt-in (`web/alta.py`): si se
# cambia, lo que registramos que la persona aceptó cambia con él.
ALTA_CONFIRMAR_BOTON = "Sí, avisame de este expediente"
ALTA_CONFIRMAR_DESPUES = "Al confirmar te mandaremos un correo para verificar que la dirección es tuya."
# En el paso 1, abajo de los dos botones: donde la persona todavía no sabe si
# el expediente es el suyo.
# El nombre del expediente, en el mismo formulario del «sí». Opcional: vacío, va el automático.
ALTA_ALIAS_ETIQUETA = "¿Cómo lo querés llamar? (opcional)"
ALTA_ALIAS_AYUDA = "Por ejemplo, «El de la casa». Es el nombre que llevan los avisos. Si lo dejás vacío, le ponemos «Expediente» y un número."
# Arriba de los días del expediente en la página a la que lleva el enlace del correo: lo que expe muestra de él.
ALTA_DIAS_TITULO = "Lo último que pasó"

# El tope en la web, sin el número de nadie: para decir «seguís 2 de 3» habría
# que buscar al usuario por su dirección, y esta pantalla la puede disparar
# cualquiera con la dirección de otro. Sería un oráculo de qué direcciones están
# registradas.
ALTA_TOPE_TITULO = "Ya estás siguiendo el máximo"
ALTA_TOPE = f"""\
Con este correo ya seguís {politicas.TOPE_EXPEDIENTES} expedientes, que es el máximo. Para sumar otro,
dejá de seguir uno con el enlace que viene en cualquiera de los avisos que te
mandamos."""

# Cuando algo falla, se dice: un error honesto deja volver a intentar, y una
# promesa falsa deja a la persona esperando avisos de una suscripción que no existe.
ALTA_FALLO_TITULO = "No pudimos darte de alta"
# Con `hola@` verificada (`direcciones.publicable(HOLA)`) la nombra; sin ella,
# solo dice que vuelva a intentar. Es una función para probar los dos caminos.
def _alta_fallo(hay_hola):
    if hay_hola:
        return ("Hubo un problema y el expediente no quedó dado de alta. Probá de nuevo en unos\n"
                f"minutos y, si te vuelve a pasar, escribinos a {direcciones.HOLA.direccion}.")
    return "Hubo un problema y el expediente no quedó dado de alta. Volvé a intentar en unos minutos."


ALTA_FALLO = _alta_fallo(_HAY_HOLA)

# El mail que no salió no se anuncia como enviado: del lado de la persona,
# esperar uno que nunca llega es indistinguible de uno en spam. El pendiente se
# borra acá, al revés que en `ALTA_FALLO`: el link no llegó a ninguna parte, y una
# fila viva le bloquearía reintentar hasta que venza, por un fallo nuestro.
ALTA_NO_SALIO_TITULO = "No pudimos mandarte el correo"
ALTA_NO_SALIO = """\
El pedido no quedó registrado y no te llegará el correo. Es un problema
técnico de nuestro lado.

Probá de nuevo en unos minutos. También podés usar expe por Telegram."""

# El botón de la página del correo que no salió, en el alta de un expediente: manda otra vez el mismo pedido, con el
# número y la dirección que ya se escribieron.
ALTA_NO_SALIO_REINTENTAR = "Probar de nuevo"

ALTA_PEDIDA_TITULO = "Revisá tu correo"
# La dirección a la vista y la salida: quien la tipeó mal se entera acá y no al
# vencer el enlace. Cargarla de nuevo funciona, porque el pendiente bloquea la
# dirección que se escribió, no la correcta.
ALTA_PEDIDA = f"""\
Te mandamos un correo a {{email}} para confirmar que la dirección es tuya.
Todavía no empezamos a buscar el expediente: lo haremos recién cuando
entres al enlace que te enviamos.

El enlace sirve por {politicas.HORAS_VERIFICACION_ALTA} horas. Si no te llega en unos minutos, fijate en la
carpeta de spam. Si ves que la dirección de correo está mal escrita, volvé a
cargarla desde el principio y te mandamos uno nuevo."""

ALTA_YA_PEDIDA_TITULO = "Ya te mandamos un correo de confirmación"
# El plazo es el que el sistema aplica (de `politicas.py`): el pendiente bloquea
# la dirección hasta que vence su enlace.
ALTA_YA_PEDIDA = f"""\
Ya hay un pedido pendiente de confirmación para esa dirección. Por favor,
revisá tu correo (incluyendo la carpeta de spam) y entrá desde el enlace que te
mandamos.

Si no te llegó, podrás pedir uno nuevo recién cuando ese enlace venza,
{politicas.HORAS_VERIFICACION_ALTA} horas después de haberlo solicitado."""

# --- El mail de verificación ------------------------------------------------
# El alta de edictos por web, detrás de `ALTA_WEB_ACTIVA` y `EDICTOS_ACTIVO`. La
# salida va en la misma pantalla que el alta: quien se da de alta por web no
# tiene un bot donde preguntar.
ASUNTO_VERIFICACION_EDICTOS = "Confirmá tu dirección para vigilar edictos"
# La misma forma que `CUERPO_VERIFICACION`: quién lo manda, primero (un «alguien
# pidió» con un enlace tiene forma de phishing). Sin el nombre buscado: el correo
# puede llegar a una dirección que escribió otra persona (R8); el nombre va
# detrás del enlace, en la pantalla de confirmar.
CUERPO_VERIFICACION_EDICTOS = """\
Hola, somos expe.

Te ayudamos a buscar tu nombre (o el que escribiste) en los edictos que publica el Poder Judicial y avisamos por correo si aparece alguno.

Confirmá tu dirección acá:
{link}

Si vos no iniciaste la solicitud, ignorá este mensaje.

Muchas gracias,
""" + FIRMA_CORREO_RESTO

EDICTOS_WEB_TITULO = "¿Hay un edicto con tu nombre?"
# Qué es un edicto, en una línea: quien no sabe cuál puerta necesita es quien no
# sabe qué es un edicto. La explicación entera vive en las preguntas frecuentes.
EDICTOS_WEB_BAJADA = """\
Cuando a una persona no la encuentran para notificarla, el juzgado publica un
edicto. Buscamos el nombre que nos digas en esas publicaciones y te avisamos
si aparece."""
EDICTOS_WEB_APELLIDOS = "Apellidos, como figuran en la cédula"
EDICTOS_WEB_NOMBRES = "Nombres, como figuran en la cédula"
# Los apellidos primero (R8): son los que mandan en la coincidencia, como en el bot.
EDICTOS_WEB_BOTON = "Buscar ese nombre"
EDICTOS_WEB_SIN_NOMBRE = """\
Necesitamos los apellidos y los nombres, como figuran en la cédula."""

# Esta pantalla es el alta de `/vigilar`. Una palabra por
# concepto: buscar es la búsqueda de una sola vez, vigilar es lo que queda prendido.
EDICTOS_WEB_CONFIRMAR_TITULO = "¿Vigilamos este nombre?"
# El nombre a la vista antes de guardar nada frena el error de tipeo: la
# búsqueda hacia atrás es una por cuenta (R8). Va en su propia línea con una
# salida para corregirlo; la pregunta va en el título.
EDICTOS_WEB_CONFIRMAR_RESTO = """\
{homonimos}

Si lo vigilamos, te vamos a avisar por correo cada vez que aparezca un edicto con
un nombre que coincida. Cuando quieras podés pedirnos que dejemos, con el
enlace que va en cada aviso."""
# La salida va en cada estado: quien confirma tiene que saber cómo parar.
# El camino de Telegram también, solo para quien recibe los avisos ahí,
# porque la cuenta de correo es otra y su /vigilar no ve este nombre.
EDICTOS_WEB_VIGILAR_PARA_DEJAR = (
    "Para dejar de vigilarlo, volvé a esta página desde el enlace de tu expediente"
    + ("; si los avisos te llegan por Telegram, también podés escribirle /vigilar al bot."
       if politicas.BOT_PUBLICO else "."))
# La confirmación de la cuenta dice por qué canal se avisa (`canal_de_aviso`) y
# una sola forma de dejar de vigilar. El alta por correo sigue con
# `EDICTOS_WEB_CONFIRMAR_RESTO`: ahí todavía no hay cuenta y el canal es el correo.
EDICTOS_WEB_CONFIRMAR_CUENTA_RESTO = """\
{homonimos}

Si lo vigilamos, te vamos a avisar {canal} cada vez que aparezca un edicto con
un nombre que coincida. """ + EDICTOS_WEB_VIGILAR_PARA_DEJAR
EDICTOS_WEB_CONFIRMAR = "{nombre}\n\n" + EDICTOS_WEB_CONFIRMAR_CUENTA_RESTO
CANAL_TELEGRAM = "por Telegram"
CANAL_CORREO = "por correo"
CANAL_SIN_DATO = "por el medio que elegiste al empezar"


def canal_de_aviso(tipos):
    """«por Telegram» o «por correo», según el destino verificado de la cuenta: una cuenta tiene uno solo, porque Telegram y el correo son cuentas separadas. Sin ninguno (no debería pasar) no inventa uno: dice el medio que eligió."""
    tipos = set(tipos or ())
    if "telegram" in tipos:
        return CANAL_TELEGRAM
    if "email" in tipos:
        return CANAL_CORREO
    return CANAL_SIN_DATO
# La segunda salida del paso que frena el error de tipeo: no activa nada, borra
# el pedido pendiente y vuelve a pedir el nombre.
EDICTOS_WEB_CORREGIR = "El nombre está mal escrito: buscar de nuevo"
# El mismo rótulo que en Telegram: una sola constante para los dos canales.
EDICTOS_WEB_CONFIRMAR_BOTON = BOTON_EDICTOS_ACTIVAR
# El tope de nombres en la puerta web usa el texto del bot; lo propio es el título.
EDICTOS_WEB_TOPE_TITULO = "No podemos agregar otro nombre"
# Lo que el alta hace es vigilar el nombre, no buscarlo una vez.
EDICTOS_WEB_LISTO_TITULO = "Listo, lo vigilamos"
EDICTOS_WEB_LISTO = """\
Vigilamos «{nombre}». Cuando terminemos la búsqueda te vamos a escribir a {email}.

Cada aviso lleva un enlace para dejar de vigilarlo."""

# --- Cuando un mensaje falla de nuestro lado ---
# Un mensaje que revienta no puede dejar a la persona sin respuesta. Es general
# porque el bucle que lo manda no sabe qué comando era.
BOT_ALGO_FALLO = "Algo falló de nuestro lado. Probá de nuevo en un rato."

# --- Vigilar un nombre desde el enlace ---
# Quien ya sigue un expediente puede vigilar un nombre desde su enlace sin pasar
# por el correo: el token ya probó el canal. Las preguntas son las del alta web y
# los avisos los del bot; lo propio es cómo termina cada estado, sin «acá».
VIGILAR_NOMBRE_TITULO = "Vigilar un nombre en los edictos"
EDICTOS_WEB_VIGILAR_LISTO_TITULO = "Listo, lo vigilamos"
EDICTOS_WEB_VIGILAR_LISTO = """\
Listo, lo vigilamos: {nombre}.

{busqueda}

{salida}"""
EDICTOS_WEB_VIGILAR_SIN_ARCHIVO = f"""\
Todavía no tenemos las publicaciones {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)}. Te avisamos cuando las tengamos."""
EDICTOS_WEB_VIGILAR_DEMORADO = f"""\
La búsqueda en las publicaciones {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)} puede demorar: ahora mismo hay búsquedas esperando desde hace horas. Tu pedido queda anotado y te avisamos en cuanto la hagamos."""
# La lista de los nombres que vigila muestra el alias y nunca el nombre (R8):
# `nombres_vigilados` no devuelve el nombre, para que ninguna pantalla lo muestre
# por descuido. Los botones son las constantes del bot.
EDICTOS_WEB_LISTA_TITULO = "Los nombres que vigilás en los edictos"
EDICTOS_WEB_LISTA = """\
Te avisamos si alguno de estos nombres aparece en un edicto. Acá los nombramos
por su alias; el nombre completo lo guardamos sin mostrarlo en esta lista."""
# La pregunta del alias es la del bot (`EDICTOS_PREGUNTA_ALIAS`); esto es solo la
# etiqueta del campo.
EDICTOS_WEB_ALIAS = "Nombre corto para los avisos"

# No pasa por la cola de `envios` porque todavía no hay suscripción de la cual
# colgarlo: es una de las dos excepciones acotadas (la otra es el resumen
# diario, `resumen/job.py`).
ASUNTO_VERIFICACION = "Confirmá tu dirección para recibir nuestros avisos"
# Corto, y quién lo manda primero: un «alguien pidió» con un enlace tiene forma
# de phishing. Sin el número de expediente (R1) y sin el nombre buscado (R8). El
# pie de los avisos (`PIE`) no entra: no es un aviso de movimiento.
CUERPO_VERIFICACION = """\
Hola, somos expe.

Confirmá tu dirección acá:
{link}

Si vos no iniciaste la solicitud, ignorá este mensaje.

Muchas gracias,
""" + FIRMA_CORREO_RESTO

VERIFICADA_TITULO = "Listo, ya está"
# «Listo, ya está» con el expediente a un toque: de qué expediente y a qué dirección, el botón lleno a
# `/v/<token>`, y lo demás en texto tenue. No promete cuándo llega el primer aviso (depende del juzgado) ni
# anuncia una cadencia (con test).
VERIFICADA_AVISO = """\
Te vamos a avisar a {email} cada vez que haya un movimiento nuevo en el expediente {iue}."""
# El enlace de confirmación ya usado (doble toque, dos pestañas, volver atrás):
# no dice «venció», se usó; el correo y el número ya no se guardan.
VERIFICADA_YA_HECHO = "Ya quedó hecho: los avisos van al correo que confirmaste."
VERIFICADA_VER_EXPEDIENTE = "Ver cómo está tu expediente"
VERIFICADA_NOTA = f"""\
Podés seguir hasta {politicas.TOPE_EXPEDIENTES} expedientes con un mismo correo. Cada aviso lleva un enlace para dejar de recibirlos."""
VERIFICAR_VENCIDO_TITULO = "Este enlace ya venció"
# Un link vencido no puede ser una pared: se reofrece el mismo expediente en un
# clic. No dice que ya lo mandamos: el correo sale al tocar el botón (`_reofrecer`).
VERIFICAR_VENCIDO = f"""\
Los enlaces de confirmación vencen a las {politicas.HORAS_VERIFICACION_ALTA} horas. Pedí uno nuevo para este
expediente con el botón de abajo."""
VERIFICAR_VENCIDO_BOTON = "Mandame un correo nuevo"

# Usado o vencido no se distinguen (el pedido se borra al confirmar), así que se
# dicen juntos, con lo que es cierto en cada caso. Y cómo saber cuál fue, que la
# página no puede: el asunto de la bienvenida, el mismo de `ASUNTOS`.
VERIFICAR_VENCIDO_SIN_DATOS = f"""\
Este enlace ya se usó o venció, y ya no tenemos guardado el pedido original.
Si ya tocaste «Sí», ya quedó hecho: en tu correo hay uno nuestro con el asunto
«{ASUNTOS[BIENVENIDA]}».

Si no, volvé a cargar el número de expediente acá abajo y te mandamos un
correo nuevo para confirmarlo."""

# Después del clic, lo que puede salir de la búsqueda: el mail ya avisó que no
# habíamos buscado, así que «no lo encontramos» se lee como resultado. Con el
# número, porque un dígito de más se ve en un segundo si está escrito.
ALTA_NO_ENCONTRADO_TITULO = "No encontramos el expediente {iue}"
# El aviso de «no encontramos» es uno solo, arriba del campo: el número que se
# escribió y qué hacer.
# Con las dos causas probables, para que la persona sepa qué hacer con cada una.
ALTA_NO_ENCONTRADO_AVISO = ("No encontramos el expediente {iue}. Puede haber un número mal escrito, o el juzgado "
                            "todavía no lo cargó. Revisá el número; si está bien, probá de nuevo en unos días o buscalo "
                            "en el [sistema del Poder Judicial](https://expedientes.poderjudicial.gub.uy).")
# La pantalla web del resultado; el bot usa `BOT_ENCONTRADO_TITULO`.
WEB_ENCONTRADO_TITULO = "Encontramos el expediente"
WEB_FICHA_NUMERO = "Número de expediente"
WEB_FICHA_JUZGADO = "Juzgado"
WEB_FICHA_SEDE = "Sede"
WEB_FICHA_ULTIMO = "Último movimiento"
# Dentro del formulario del correo (con Telegram no hay correo que confirmar): cómo va a saber que es el suyo. La pantalla del enlace del correo muestra la
# carátula entera (`alta_reconocer.html`), y sin el «sí» de ahí no se sigue nada.
ALTA_RP_RECONOCER_DESPUES = ("Cuando confirmes tu correo te mostramos el nombre del juicio, para que reconozcas "
                             "que es el tuyo.")
ALTA_RESERVA_TITULO = "Ese expediente no se puede seguir"
# El camino está en la misma pantalla, con el formulario abajo y la dirección
# puesta. Reintentar sobre el mismo enlace sigue rechazado: una casilla
# verificada serviría para consultar número tras número, que es lo que poner la
# consulta detrás del correo cierra. El camino es otro pedido, con otro correo.
ALTA_BUSCAR_OTRO = """\
Para buscar otro expediente, ingresalo acá abajo y te enviamos un correo nuevo."""
# Cuál número no apareció: un dígito de más se ve en un segundo si está escrito.
ALTA_NUMERO_BUSCADO = "Buscamos el expediente {iue}."
ALTA_OTRO_NUMERO = """\
Cargá de nuevo el número de expediente. Te mandaremos otro correo para
confirmar."""
ALTA_CONSULTAS_TOPE_TITULO = "Ahora no podemos buscar el expediente"
ALTA_CONSULTAS_TOPE = """\
En este momento no podemos buscar expedientes porque estamos recibiendo muchas
consultas juntas. Por favor, probá de nuevo en un rato, desde el mismo enlace
del correo."""

# «Resultado primero» en el alta de edictos: busca un nombre.
ALTA_RP_BOTON_BUSCAR = "Buscar"
# «Resultado primero» en el alta de expedientes. Dice lo que la persona vino a hacer: «Buscar» se leía como otra cosa
# («yo quería que me avisen, no buscar»). El correo se pide en la pantalla siguiente.
ALTA_RP_BOTON_SEGUIR = "Seguir este expediente"
# Lo que se anuncia mientras se consulta al PJ, y los títulos de pestaña que
# distinguen el resultado del error, para que el lector de pantalla oiga la diferencia.
ALTA_RP_BUSCANDO = "Buscando el expediente. Puede tardar unos segundos."
TITULO_CORREGIR = "Hay que corregir algo"
EDICTOS_RP_TITULO_HAY = "Encontramos al menos un edicto con este nombre"
EDICTOS_RP_TITULO_NINGUNO = "No encontramos ese nombre en los edictos"
EDICTOS_RP_TITULO_INCOMPLETO = "Resultado incompleto de la búsqueda de edictos"
ALTA_RP_AVISAME_TITULO = "¿Te avisamos cuando se mueva?"
ALTA_RP_AVISAME_BOTON = "Avisarme"
# Sin el correo no se escribe lo que se buscó (test); la dirección IP sí, en el
# registro corto (`politicas.HORAS_REGISTRO_BUSQUEDAS`). Es lo primero que se
# pregunta quien escribe un número antes de dar su dirección.
# El mismo dato que antes, dicho como lo que es (una medida de seguridad) y no como una sospecha sobre quien busca.
ALTA_RP_NADA_GUARDADO = (f"Por seguridad guardamos desde dónde se hizo la búsqueda (la dirección IP) y la hora, durante "
                         f"{politicas.HORAS_REGISTRO_BUSQUEDAS} horas. Si no dejás tu correo, no guardamos lo que "
                         f"buscaste. Más en las preguntas frecuentes.")
# La excepción de Telegram, aparte: sale solo en los dos resultados, adentro de lo de Telegram, para que quien
# eligió el correo no lea nada de Telegram.
ALTA_RP_TELEGRAM_GUARDA = "Si seguís por Telegram, guardamos unos minutos lo que buscaste."
ALTA_RP_TOPE_TITULO = "Ahora no podemos buscar"
# No dice «en un rato» (los topes duran el día) ni que no se guardó nada: al
# llegar a un límite el registro guarda la IP y lo que se escribió. No distingue
# qué tope fue.
ALTA_RP_TOPE = """\
Llegaste al límite de búsquedas por nombre, o hay muchas búsquedas en este momento. Probá más tarde, o mañana.

Cuando se llega a un límite guardamos tu dirección IP y lo que escribiste. Más en las preguntas frecuentes."""
# La búsqueda de un expediente no guarda lo que se escribió: solo la dirección IP del registro corto.
ALTA_RP_TOPE_EXPEDIENTE = (f"Llegaste al límite de búsquedas de expedientes, o hay muchas búsquedas en este momento. Probá más tarde, o mañana.\n\n"
                           f"Guardamos tu dirección IP durante {politicas.HORAS_REGISTRO_BUSQUEDAS} horas, pero no el número que escribiste. "
                           f"Más en las preguntas frecuentes.")
ALTA_RP_PJ_SIN_RESPUESTA = """\
En este momento no logramos comunicarnos con el sistema del Poder Judicial. Probá de nuevo en unos minutos. No se guardó
nada de lo que buscaste."""

# «Resultado primero» en el alta de edictos. Nada dice «tu nombre»: puede ser el
# de otra persona.
EDICTOS_RP_INCOMPLETO = ("Todavía no leímos todas las publicaciones {de_la_ventana}, así que este resultado puede estar "
                         "incompleto.")
EDICTOS_RP_AVISAME_TITULO = "¿Te avisamos si aparece más adelante?"
# El aviso del homónimo va solo cuando hay coincidencia, en una línea; sin
# coincidencia, el nombre va como lo escribió la persona.
EDICTOS_RP_HOMONIMOS_UNA_LINEA = "Puede ser otra persona con el mismo nombre: buscamos por nombre, no por cédula."
# Con un solo apellido, la segunda oración del recuadro: «buscamos por nombre» ya lo dijo la línea de arriba.
EDICTOS_RP_UN_APELLIDO = "Con un solo apellido pueden aparecer muchas."
EDICTOS_RP_BUSCAMOS_NOMBRE = "Buscamos «{nombre}»."  # El nombre, como lo escribió la persona (si hay coincidencia o la ventana está incompleta)
EDICTOS_RP_NINGUNO_CUERPO = "Buscamos «{nombre}» en los edictos {de_la_ventana} y no apareció."
EDICTOS_RP_NINGUNO_AYUDA = "Puede figurar escrito de otra forma o con otro apellido, por ejemplo el de casada. Podés buscar también con ese."
# Sin cuenta, la búsqueda por nombre dice solo «hay» o «no hay»: el detalle lo da
# el bot, por el canal verificado y con los límites de R8.
EDICTOS_RP_HAY = "Encontramos al menos un edicto con este nombre {en_la_ventana}."
EDICTOS_RP_PROBLEMA = """\
No pudimos buscar en este momento. Probá de nuevo en un rato. No se guardó nada de lo que buscaste."""

# La prueba de trabajo de la búsqueda por nombre (`prueba_de_trabajo.py`).
# Ninguno afirma que esto impide nada: es un cálculo corto del navegador.
EDICTOS_PT_ESPERA = "Preparando la búsqueda…"
EDICTOS_PT_ERROR = "No pudimos preparar la búsqueda. Probá de nuevo."
EDICTOS_PT_SIN_SOPORTE = "Este navegador no puede preparar la búsqueda. Probá con otro."
# No dice «no se guardó nada»: con varias pruebas mal preparadas en una hora la
# conexión queda marcada y se guarda lo que escribió.
EDICTOS_PT_SIN_JS_PREVIO = """\
Para buscar por nombre hace falta que el navegador permita JavaScript: antes de buscar hace un cálculo corto.

Permitilo en la configuración del navegador."""
EDICTOS_PT_SIN_JS = EDICTOS_PT_SIN_JS_PREVIO + """ Después volvé a mandar la búsqueda.

Si lo intentás muchas veces seguidas sin permitirlo, guardamos tu dirección IP y lo que escribiste."""
EDICTOS_PT_VENCIDA = """\
Pasó mucho tiempo desde que abriste esta página. Volvé a mandar la búsqueda."""
EDICTOS_PT_INVALIDA = """\
No pudimos preparar la búsqueda. Volvé a mandarla."""

# ---------------------------------------------------------------------------------------------------------------------
# Los textos del alta con «resultado primero». Con `ALTA_RESULTADO_PRIMERO` prendido la persona YA VIO el expediente (o el
# nombre) cuando deja el correo, así que no se le puede decir «todavía no buscamos». Estas variantes `_RP` salen SOLO con la
# llave prendida (`web/alta.py` elige por `_t`). El correo de edictos sigue SIN el nombre buscado (R8).
# ---------------------------------------------------------------------------------------------------------------------
# Dos frases: a dónde se mandó y qué hacer. Los plazos, el spam y la dirección mal escrita no van acá.
ALTA_PEDIDA_RP = """\
Te mandamos un correo a {email}.

Tocá el enlace del correo para confirmar tu dirección."""
ALTA_PEDIDA_EDICTOS_RP = ALTA_PEDIDA_RP
# La línea chica debajo de las dos frases: qué hacer si el correo no llega. No ofrece reenviar a la misma dirección,
# porque el pendiente la bloquea hasta que vence el enlace (`ALTA_YA_PEDIDA`); empezar de nuevo con otra dirección sí
# funciona. Sin horas, igual que las dos frases.
ALTA_PEDIDA_NO_LLEGA = "¿No te llegó? Fijate en la carpeta de spam. Si la dirección está mal escrita:"
ALTA_PEDIDA_OTRA_DIRECCION = "Empezar de nuevo con otra dirección"
CUERPO_VERIFICACION_RP = CUERPO_VERIFICACION  # El mismo correo, con o sin el resultado primero
# El correo de edictos en la misma forma, sin el nombre buscado (R8).
CUERPO_VERIFICACION_EDICTOS_RP = CUERPO_VERIFICACION_EDICTOS  # Ídem
ALTA_RECONOCER_TITULO_RP = "¿Es tu expediente?"
EDICTOS_WEB_LISTO_TITULO_RP = "Listo, lo vigilamos"
EDICTOS_WEB_LISTO_RP = """\
Vigilamos «{nombre}». Hasta hoy no apareció. Te escribimos si aparece uno.

Cada aviso lleva un enlace para dejar de vigilarlo."""
# El mismo «listo» sin las publicaciones de la ventana enteras: ahí no se sabe si apareció.
EDICTOS_WEB_LISTO_SIN_ARCHIVO_RP = ("Vigilamos «{nombre}».\n\n" + f"Todavía no tenemos las publicaciones {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)}. "
                                  "Cuando las tengamos, te escribimos a {email}.\n\nCada aviso lleva un enlace para dejar de vigilarlo.")
# «PRIMERO EL DETALLE»: con un edicto encontrado, confirmar la dirección manda el edicto y NO vigila nada;
# recién en ese correo y en la página del edicto va la pregunta de si quiere avisos, y sin el «sí» no se vigila. Sin el nombre
# buscado en ningún correo (R8).
EDICTOS_DETALLE_PASO_TITULO = "¿Te mandamos el edicto que encontramos?"
EDICTOS_DETALLE_PASO_BOTON = "Mandarme el edicto"
EDICTOS_DETALLE_ASUNTO = "Confirmá tu dirección y te mandamos el edicto"
CUERPO_VERIFICACION_EDICTOS_DETALLE = """\
Hola, somos expe.

Confirmá tu dirección y te mandamos el edicto que encontramos:
{link}

Si vos no iniciaste la solicitud, ignorá este mensaje.

Muchas gracias,
""" + FIRMA_CORREO_RESTO
EDICTOS_DETALLE_CONFIRMAR_TITULO = "Confirmá y te mandamos el edicto"
EDICTOS_DETALLE_CONFIRMAR_RESTO = """\
{homonimos}

Te mandamos por correo el edicto que encontramos. Con esto no vigilamos el nombre: en ese correo podés pedirlo."""
EDICTOS_DETALLE_CONFIRMAR_BOTON = "Mandame el edicto"
EDICTOS_DETALLE_LISTO_TITULO = "Listo, confirmaste tu dirección"
EDICTOS_DETALLE_LISTO = "En unos minutos te llega un correo a {email} con el edicto que encontramos."
EDICTOS_DETALLE_SIN_ARCHIVO = (f"Todavía no tenemos las publicaciones {de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)}. "
                               "Cuando las tengamos, te escribimos a {email}.")
EDICTOS_DETALLE_DEMORADO = ("La búsqueda puede demorar: hay otras esperando desde hace horas. "
                            "Cuando la terminemos, te escribimos a {email}.")
EDICTOS_DETALLE_YA_HECHO = "Ya quedó hecho: el edicto va al correo que confirmaste."
EDICTOS_DETALLE_YA_VIGILADO_TITULO = "Ese nombre ya lo vigilamos"
EDICTOS_DETALLE_YA_VIGILADO = "Te avisamos por correo a {email} cada vez que aparezca un edicto con ese nombre."
EDICTOS_DETALLE_SIN_CUPO_TITULO = "Ahora no podemos buscar ese nombre"
EDICTOS_DETALLE_SIN_CUPO = "Ya hiciste las búsquedas que se pueden por ahora. Podés buscar de nuevo desde el {fecha}."
# La pregunta que va con el edicto ya a la vista, en el correo y en la página.
EDICTOS_OTRO_PREGUNTA = "¿Querés que te avisemos si aparece otro edicto con este nombre?"
EDICTOS_OTRO_BOTON = "Sí, avisame"
EDICTOS_OTRO_LISTO = ("Con tu sí, te avisamos por correo cada vez que aparezca un edicto con ese nombre. "
                      "Cada aviso lleva un enlace para dejar de vigilarlo.")
# La salida cuando solo se buscó: no hay avisos que apagar, hay un nombre guardado que se puede borrar.
EDICTOS_CORREO_BORRAR_NOMBRE = "Borrar el nombre que buscaste:"
CORREO_ENLACE_BORRAR_NOMBRE = "Borrar el nombre que buscaste"
EDICTOS_BORRAR_BUSCADO_TITULO = "¿Borramos el nombre que buscaste?"
EDICTOS_BORRAR_BUSCADO = """\
Si lo borramos, ya no podrás abrir los edictos que te mandamos. Si necesitás guardar alguno, abrilo y descargalo antes."""
EDICTOS_BORRAR_BUSCADO_BOTON = "Sí, borrarlo"
EDICTOS_BORRADO_BUSCADO_TITULO = "Listo, lo borramos"
EDICTOS_BORRADO_BUSCADO = "Borramos el nombre que buscaste."

# Debajo de «Avisarme»: qué pasa después, antes de la línea de privacidad.
ALTA_RP_CORREO_CONFIRMA = "Te mandamos un correo para confirmar la dirección."

ALTA_PJ_SIN_RESPUESTA = """\
En este momento no logramos comunicarnos con el sistema del Poder Judicial. Por favor, volvé a probar en unos minutos,
desde el mismo enlace del correo."""

# Contra programas ingenuos en el alta. Se dice y no se descarta en silencio:
# quien llenó rápido de verdad, o a quien el navegador le completó el campo
# escondido, tiene que saber que el pedido no salió.
ALTA_FRENADA = """\
No pudimos tomar el pedido. Revisá los datos y volvé a mandarlo."""
ALTA_TRAMPA_ETIQUETA = "Dejá este campo vacío"

# Los topes globales de mails por hora, sin el número: es nuestro.
ALTA_MAILS_TOPE_TITULO = "Ahora no podemos mandarte el correo"
ALTA_MAILS_TOPE = """\
Estamos recibiendo muchos pedidos juntos. Probá de nuevo en un rato."""
RENOVACION_TOPE_GLOBAL_TITULO = "Ahora no podemos mandarte un enlace nuevo"
RENOVACION_TOPE_GLOBAL = """\
Estamos recibiendo muchos pedidos juntos. Probá de nuevo en un rato con este
mismo enlace."""


# ---------------------------------------------------------------------------
# La vista por día
# ---------------------------------------------------------------------------
# El campo `tipo` del PJ dice por dónde pasó el expediente, no qué pasó. Un día
# con siete movimientos es un día de tránsito interno, no siete novedades.

# «Resolución del juzgado» y no «el juez decretó»: el web service dice que hubo
# un movimiento de tipo `Decreto`, no quién lo firmó.
DIA_RESOLVIO = "Resolución del juzgado."
# En la página, por fecha y después el número, con plural si hay dos el mismo
# día. Una sola palabra, «resolución», en todo lo que ve la persona.
DIA_RESOLVIO_PAGINA_FECHA = "Resolución del {fecha} · nº {numeros}"
DIA_RESOLVIO_PAGINA_FECHA_VARIOS = "Resoluciones del {fecha} · nº {numeros}"
DIA_RESOLVIO_PAGINA_FECHA_SIN_NUMERO = "Resolución del {fecha}"

# La audiencia que un decreto convoca. La fecha es la del decreto, no la de
# la consulta de audiencias del Poder Judicial. Sobre cómo cita el juzgado no se dice nada; se cierra con
# `AUDIENCIA_MAS_INFO`.
# La fecha va con el día de la semana y el año (`fechas.larga`): es el día en que la persona tiene que estar ahí.
# Los nombres son texto que la persona lee, así que están acá, pero la tabla es una sola y vive en `fechas.py`.
MESES = fechas.MESES
DIAS_DE_LA_SEMANA = fechas.DIAS_DE_LA_SEMANA
AUDIENCIA_ANIO_INFERIDO = " (la resolución no indica el año; tomamos el próximo {dia_mes})"
AUDIENCIA_MAS_INFO = "Para más información, consultá con tu abogado o en el juzgado."
AUDIENCIA_CON_HORA = ("Esta resolución convoca a una audiencia el {fecha} a las {hora}{inferido}. Verificá la fecha y la hora en la resolución. "
                      + AUDIENCIA_MAS_INFO)
AUDIENCIA_SIN_HORA = "Esta resolución convoca a una audiencia el {fecha}{inferido}. No pudimos leer la hora: fijate en el texto de arriba, y si no figura, consultá en el juzgado."
# Una resolución que prorroga la audiencia ya tomada la reemplaza, y se dice con
# las dos fechas y la de la resolución.
AUDIENCIA_PASADA_CON_HORA = ("La audiencia del {anterior} se pasó al {fecha} a las {hora}{inferido}, según la resolución del {resolucion_fecha}. "
                             "Verificá la fecha y la hora en la resolución. " + AUDIENCIA_MAS_INFO)
AUDIENCIA_PASADA_SIN_HORA = ("La audiencia del {anterior} se pasó al {fecha}{inferido}, según la resolución del {resolucion_fecha}. "
                             "No pudimos leer la hora: fijate en el texto de arriba, y si no figura, consultá en el juzgado.")
# El recordatorio (`sender/recordatorios.py`, por el canal del aviso) lleva la
# fecha de la resolución que la citó, que es lo que la persona verifica, y el
# enlace. Nunca la IUE, la carátula ni el texto.
# El aviso de audiencia: la primera línea con el alias y sin el número (R1: es lo que se ve en
# la pantalla bloqueada), el número en la segunda, día y hora, el juzgado con su dirección y el teléfono. El mapa, agendar
# y la resolución son tres botones en Telegram y tres enlaces en el correo. Con una semana de anticipación la primera línea
# lleva el día. Ninguna frase de más: ni de dónde sale el dato ni qué llevar ni si es en la sede.
AUDIENCIA_AVISO_PRIMERA = {"semana": "Tenés una audiencia el {dia} por «{alias}»",
                           "dia": "Mañana tenés una audiencia por «{alias}»",
                           "hora": "Hoy tenés una audiencia por «{alias}»"}
AUDIENCIA_AVISO_EXPEDIENTE = "Expediente Nº {iue}"
AUDIENCIA_AVISO_CUANDO_HORA = "{dia}, {hora} hs"
AUDIENCIA_AVISO_CUANDO_SIN_HORA = "{dia}"
AUDIENCIA_AVISO_TEL = "Tel. {numeros}"
AUDIENCIA_AVISO_MAPA = "Ver en el mapa"
AUDIENCIA_AVISO_AGENDAR = "Agendar"
AUDIENCIA_AVISO_MAS_INFO = "Más información"
AUDIENCIA_AVISO_ENLACE_CORREO = "{rotulo}: {enlace}"
# El asunto dice cuándo es, sin el expediente (R1). Sin hora leída, sin «a las»; sin hora no hay recordatorio de
# una hora antes, y si lo hubiera, «hoy» sigue siendo cierto.
AUDIENCIA_RECORDATORIO_ASUNTO = {"semana": "Audiencia en una semana", "dia": "Audiencia mañana", "hora": "Audiencia hoy"}
AUDIENCIA_RECORDATORIO_ASUNTO_A_LAS = " a las {hora}"


def audiencia_recordatorio_asunto(antes, hora):
    """El asunto del recordatorio: `antes` es «semana», «dia» u «hora»; `hora`, un `time` o None. La de una semana
    antes no lleva la hora."""
    asunto = AUDIENCIA_RECORDATORIO_ASUNTO[antes]
    if hora is not None and antes != "semana":
        asunto += AUDIENCIA_RECORDATORIO_ASUNTO_A_LAS.format(hora=hora.strftime("%H:%M"))
    return asunto
AUDIENCIA_CALENDARIO = "Agregá la audiencia a tu calendario"
# El `.ics` solo se descarga y Google Calendar web no lo toma. Tres botones iguales en una fila bajo `AUDIENCIA_CALENDARIO`,
# cortos para que entren en una fila: a la vista solo el servicio; el nombre
# accesible lleva delante `AUDIENCIA_CALENDARIO_AGREGAR_A` y, en los dos que abren otra pestaña, `AUDIENCIA_PESTANA_NUEVA`,
# ocultos a la vista, para que quien no ve sepa qué hace cada uno (y el rótulo visible quede dentro del nombre, WCAG 2.5.3).
AUDIENCIA_CALENDARIO_AGREGAR_A = "Agregar a "
AUDIENCIA_CALENDARIO_GOOGLE = "Google Calendar"
AUDIENCIA_CALENDARIO_OUTLOOK = "Outlook"
AUDIENCIA_CALENDARIO_ICS = "Otros"
AUDIENCIA_CALENDARIO_ICS_LECTOR = " calendarios (se descarga el evento)"
AUDIENCIA_CALENDARIO_ICS_NOTA = "Con «Otros» se descarga el evento; abrilo para agregarlo."
AUDIENCIA_PESTANA_NUEVA = "(se abre en otra pestaña)"
# El recordatorio se explica con su título y su leyenda, el botón no repite el título, y con avisos guardados la caja dice
# cuáles en vez de mostrar el formulario vacío.
AUDIENCIA_AVISOS_TITULO = "Te avisamos antes de la audiencia"
AUDIENCIA_AVISOS_EXPLICA = "Te mandamos un mensaje {canal} antes de la audiencia. Elegí cuándo:"
AUDIENCIA_AVISOS_GUARDAR = "Guardar los avisos"
AUDIENCIA_ANTES = {"semana": "Una semana antes", "dia": "Un día antes", "hora": "Una hora antes"}
# La confirmación dice solo que el aviso quedó registrado: «Listo», qué avisos quedaron y, si alguno de los elegidos no
# llega a tiempo, cuál. Sin más párrafo.
AUDIENCIA_RECORDATORIOS_LISTOS_TITULO = "Listo"
AUDIENCIA_RECORDATORIOS_LISTOS = "Te vamos a avisar {cuales} de la audiencia."
AUDIENCIA_RECORDATORIOS_TARDE_UNO = "El de {cuales} ya no llega a tiempo."
AUDIENCIA_RECORDATORIOS_TARDE_VARIOS = "Los de {cuales} ya no llegan a tiempo."
AUDIENCIA_RECORDATORIOS_ERROR_TITULO = "Los avisos de la audiencia"
AUDIENCIA_RECORDATORIOS_NINGUNO = "No marcaste ningún aviso. Volvé a la resolución para elegir."
AUDIENCIA_RECORDATORIOS_VENCIDOS = "Ya pasó el momento de los avisos que elegiste, así que no te los podemos mandar. Volvé a la resolución y mirá la fecha."
AUDIENCIAS_VACIO = ("Todavía no encontramos ninguna audiencia en tus expedientes. Las buscamos en las resoluciones que se abren, cuando dicen el día y la hora. "
                    "Si no abriste una resolución, puede haber una audiencia que no encontramos: confirmalo en la consulta del Poder Judicial o en el juzgado.")
AUDIENCIAS_TITULO = "Audiencias que encontramos:"
AUDIENCIAS_HORA_SIN_LEER = "hora sin leer"
# Con el número, para que la persona sepa por qué expediente preguntar.
AUDIENCIAS_LINEA = "{alias} ({iue}): {fecha}{hora} (según la resolución del {resolucion})"
AUDIENCIAS_ANIO_INFERIDO = ", año inferido"
AUDIENCIAS_PIE = "Verificá siempre en la resolución. Se borran cuando pasa la fecha. " + AUDIENCIA_MAS_INFO


def _antes_en_frase(claves):
    """«una semana antes y un día antes», en el orden de `AUDIENCIA_ANTES` y no en el que llegaron."""
    rotulos = [r[0].lower() + r[1:] for k, r in AUDIENCIA_ANTES.items() if k in set(claves)]
    return rotulos[0] if len(rotulos) == 1 else ", ".join(rotulos[:-1]) + " y " + rotulos[-1]


def audiencia_avisos_listos(pedidos, tarde=()):
    """Lo que dice la caja (y la pantalla de «Listo») con avisos guardados: cuáles quedaron y, si `tarde`, cuáles de los
    elegidos no llegan a tiempo. `pedidos` vacío no es un caso de esta frase: la ruta da el error que corresponde."""
    linea = AUDIENCIA_RECORDATORIOS_LISTOS.format(cuales=_antes_en_frase(pedidos))
    tarde = [k for k in tarde if k in AUDIENCIA_ANTES]
    if tarde:
        tarde_txt = AUDIENCIA_RECORDATORIOS_TARDE_UNO if len(tarde) == 1 else AUDIENCIA_RECORDATORIOS_TARDE_VARIOS
        linea += " " + tarde_txt.format(cuales=_antes_en_frase(tarde))
    return linea


def audiencia_frase(aud):
    """La frase de la audiencia que un decreto convoca. `aud` trae fecha, hora y anio_inferido; nunca IUE ni texto."""
    f = aud["fecha"]
    inferido = AUDIENCIA_ANIO_INFERIDO.format(dia_mes=fechas.dia_de_mes(f)) if aud["anio_inferido"] else ""
    ant = aud.get("fecha_anterior")
    if ant is not None:
        # La prórroga: la fecha vieja, la nueva y la resolución que la pasó. La vieja va sin año: es la que se deja.
        datos = dict(anterior=fechas.dia_de_mes(ant), fecha=fechas.larga(f), inferido=inferido,
                     resolucion_fecha=fechas.corta(aud["decreto_fecha"]))
        if aud["hora"] is None:
            return AUDIENCIA_PASADA_SIN_HORA.format(**datos)
        return AUDIENCIA_PASADA_CON_HORA.format(hora=aud["hora"].strftime("%H:%M"), **datos)
    if aud["hora"] is None:
        return AUDIENCIA_SIN_HORA.format(fecha=fechas.larga(f), inferido=inferido)
    return AUDIENCIA_CON_HORA.format(fecha=fechas.larga(f), hora=aud["hora"].strftime("%H:%M"), inferido=inferido)


# La línea del aviso de movimiento cuando una resolución del aviso cita a una audiencia. Sale de la fecha y la hora
# que `audiencia_decreto.extraer` leyó en memoria; nunca lleva una letra del texto de la resolución (R2). Sin la audiencia
# leída, el aviso sale igual sin la línea.
AVISO_AUDIENCIA_CON_HORA = "Esta resolución cita a una audiencia el {fecha} a las {hora}. Verificá la fecha en la resolución."
AVISO_AUDIENCIA_SIN_HORA = "Esta resolución cita a una audiencia el {fecha}. Verificá la fecha en la resolución."


def aviso_audiencia(aud):
    """La línea de una audiencia en el aviso. `aud` trae fecha y hora (de `audiencias_db.de_las_resoluciones`)."""
    fecha = fechas.larga(aud["fecha"])
    if aud["hora"] is None:
        return AVISO_AUDIENCIA_SIN_HORA.format(fecha=fecha)
    return AVISO_AUDIENCIA_CON_HORA.format(fecha=fecha, hora=aud["hora"].strftime("%H:%M"))


# Si después de la resolución que citó hubo otra en el expediente, el recordatorio lo dice primero, en el párrafo que sigue a
# la primera línea (la de la pantalla de bloqueo sigue diciendo cuándo es). No sabemos qué dice la otra (R2: el texto no
# se guarda), así que no afirma que cambió nada: dice que puede haber cambiado y manda a leerla. Una prórroga que sí
# leímos ya borró los recordatorios pendientes (`audiencias_db.guardar`); esto cubre lo que no leímos.
AUDIENCIA_RECORDATORIO_OTRA = ("Atención: después de la resolución que citó a esta audiencia hubo otra, del {fecha}. "
                               "Puede haber cambiado la fecha o suspendido la audiencia: leela antes de ir.")
AUDIENCIA_RECORDATORIO_OTRAS = ("Atención: después de la resolución que citó a esta audiencia hubo {n} más; la última es del {fecha}. "
                                "Pueden haber cambiado la fecha o suspendido la audiencia: leelas antes de ir.")


def audiencia_recordatorio_otra(despues):
    """El aviso de que hubo resoluciones después de la que citó. `despues` es (cuántas, la fecha de la última), o None."""
    if not despues or not despues[0]:
        return None
    n, ultima = despues
    if n == 1:
        return AUDIENCIA_RECORDATORIO_OTRA.format(fecha=fechas.corta(ultima))
    return AUDIENCIA_RECORDATORIO_OTRAS.format(n=n, fecha=fechas.corta(ultima))


def _telefonos_del_aviso(telefonos):
    """«1907, int. 8761 y 8762»: los internos de una misma central juntos; un teléfono sin central, como viene."""
    partes, internos = [], {}
    for t in telefonos or ():
        if t.get("tel") and t.get("interno"):
            if t["central"] not in internos:
                internos[t["central"]] = []
                partes.append(t["central"])
            internos[t["central"]].append(t["interno"])
        elif t.get("tel"):
            partes.append(t["central"])
        else:
            partes.append(t["texto"])
    salida = []
    for p in dict.fromkeys(partes):
        ints = internos.get(p)
        if ints:
            lista = ints[0] if len(ints) == 1 else ", ".join(ints[:-1]) + " y " + ints[-1]
            p = f"{p}, int. {lista}"
        salida.append(p)
    return "; ".join(salida)


def audiencia_recordatorio(antes, alias, aud, iue="", juzgado=None, mapa=None, agendar=None, mas_info=None, correo=False):
    """El aviso de una audiencia: `antes` es «semana», «dia» u «hora»; `aud` trae fecha, hora y, si hubo resoluciones
    después de la que citó, `despues`. `juzgado` es el nombre con la dirección y los teléfonos, ya armado, o None.
    En Telegram (`correo` falso) el mapa, agendar y la resolución son botones (`botones_audiencia`) y el texto no los lleva;
    en el correo van como enlaces al final. La primera línea lleva el alias y nunca el número."""
    fecha = aud["fecha"]
    dia = fechas.dia_de_mes(fecha)
    nombre_dia = f"{fechas.DIAS_DE_LA_SEMANA[fecha.weekday()]} {dia}"
    primera = AUDIENCIA_AVISO_PRIMERA[antes].format(dia=nombre_dia, alias=alias)
    if aud["hora"] is None:
        cuando = AUDIENCIA_AVISO_CUANDO_SIN_HORA.format(dia=nombre_dia[0].upper() + nombre_dia[1:])
    else:
        cuando = AUDIENCIA_AVISO_CUANDO_HORA.format(dia=nombre_dia[0].upper() + nombre_dia[1:], hora=aud["hora"].strftime("%H:%M"))
    lineas = [primera]
    if iue:
        lineas.append(AUDIENCIA_AVISO_EXPEDIENTE.format(iue=iue))
    lineas.append(cuando)
    if juzgado:
        lineas.append(juzgado["linea"])
        if juzgado["telefonos"]:
            lineas.append(AUDIENCIA_AVISO_TEL.format(numeros=juzgado["telefonos"]))
    texto = "\n".join(lineas)
    otra = audiencia_recordatorio_otra(aud.get("despues"))
    if otra:
        texto = f"{texto}\n\n{otra}"
    if correo:
        enlaces = [(AUDIENCIA_AVISO_MAPA, mapa), (AUDIENCIA_AVISO_AGENDAR, agendar), (AUDIENCIA_AVISO_MAS_INFO, mas_info)]
        texto += "".join(f"\n\n{AUDIENCIA_AVISO_ENLACE_CORREO.format(rotulo=r, enlace=e)}" for r, e in enlaces if e)
    return texto


def botones_audiencia(mapa, agendar, mas_info):
    """Los botones del aviso de Telegram, uno por fila: el mapa (si hay dirección), agendar y la resolución."""
    pares = [(AUDIENCIA_AVISO_MAPA, mapa), (AUDIENCIA_AVISO_AGENDAR, agendar), (AUDIENCIA_AVISO_MAS_INFO, mas_info)]
    return [[{"text": t, "url": u}] for t, u in pares if u]


def audiencias_lista(filas):
    """El cuerpo de `/audiencias`: una línea por audiencia con alias, número, fecha, hora y el decreto que la citó. Sin carátula."""
    if not filas:
        return AUDIENCIAS_VACIO
    return AUDIENCIAS_TITULO + "\n" + "\n".join(VINETA + l for l in audiencias_lineas(filas)) + "\n\n" + AUDIENCIAS_PIE


def audiencias_lineas(filas):
    """Una línea por audiencia, sin viñeta: la usan `/audiencias` y la página de la cuenta, que la pone en una lista."""
    lineas = []
    for a in filas:
        hora = f" a las {a['hora'].strftime('%H:%M')}" if a["hora"] else f" ({AUDIENCIAS_HORA_SIN_LEER})"
        lineas.append(AUDIENCIAS_LINEA.format(
            alias=a["alias"], iue=a["iue"], fecha=fechas.larga(a["fecha"]), hora=hora,
            resolucion=fechas.corta(a["decreto_fecha"])) + (AUDIENCIAS_ANIO_INFERIDO if a["anio_inferido"] else ""))
    return lineas


# La frase en llano de cada fórmula frecuente, en la caja debajo del texto de la resolución. Las variantes con que la
# escribe el juzgado están en `formulas_llano.VARIANTES`, con las mismas claves. Ninguna dice qué hacer ni afirma un
# efecto procesal.
FORMULAS_LLANO = {
    "Téngase por presentada la demanda":
        "Una de las partes inició el juicio y el juzgado lo recibió para tramitarlo.",
    "Confiérese traslado por el término legal":
        "El juzgado le pasa lo que se presentó a la otra parte para que lo conteste. El plazo es el que fija la ley "
        "para ese escrito.",
    "Agréguese y téngase presente":
        "Lo que se presentó quedó agregado al expediente. Todavía no se decidió nada sobre eso.",
    "Estése a lo dispuesto":
        "El juzgado se remite a lo que ya resolvió antes sobre lo mismo. No hay una decisión nueva.",
    "Vista al Ministerio Público":
        "El juzgado le pasa el expediente al fiscal para que dé su opinión antes de resolver.",
    "Pasen los autos a despacho":
        "El expediente pasa al juez para que lo mire y resuelva. Todavía no hay una decisión.",
    "Líbrese oficio":
        "El juzgado manda una comunicación formal a otra oficina o institución, por ejemplo para pedir un dato.",
    "Emplácese al demandado":
        "El juzgado ordena llamar a quien fue demandado para que se presente al juicio dentro de un plazo.",
    "Cúmplase lo dispuesto":
        "El juzgado ordena cumplir algo que ya estaba resuelto.",
    "Por recibidos los autos":
        "El expediente llegó a esta oficina y quedó registrado.",
    "Archívese":
        "El juzgado ordena guardar el expediente en el archivo.",
}
# El encabezado de esa caja, para quien salta por encabezados, y la línea que separa nuestra explicación del texto del
# juzgado: ante cualquier duda vale el texto de la resolución.
FORMULAS_LLANO_ENCABEZADO = "Qué quieren decir algunas frases de esta resolución"
FORMULAS_LLANO_NOTA = "Es una explicación general de cada frase. Si algo no coincide, vale lo que dice la resolución."
# En el aviso se cuenta y en la página no: en el aviso los textos no van, así que
# el número es lo único que dice que hay más de uno.
DIA_RESOLVIO_VECES = "{veces} resoluciones del juzgado."
_VECES = {2: "Dos", 3: "Tres", 4: "Cuatro", 5: "Cinco"}


def dia_resolvio(n):
    """El título de un día con `n` decretos, para el aviso."""
    if n <= 1:
        return DIA_RESOLVIO
    return DIA_RESOLVIO_VECES.format(veces=_VECES.get(n, n))

# El título no jerarquiza ni cuenta oficinas, y va sin detalle: el ruteo no dice
# qué pasó en ellas, y el recorrido de abajo ya dice por dónde pasó.
DIA_TRAMITE = "El expediente estuvo en trámite."

# Un tipo que no está en el diccionario también se toca: no queda sin
# respuesta, y no se inventa una.
OFICINA_SIN_EXPLICACION = "Todavía no tenemos la explicación de esta oficina."

# ---------------------------------------------------------------------------
# Los títulos de las pestañas
# ---------------------------------------------------------------------------
# Los títulos de las pestañas (WCAG 2.4.2): al cargar una página, lo primero que
# anuncia un lector de pantalla es el título, y con uno solo para todas nadie
# sabría si el enlace venció o si el alta quedó hecha. El título describe la
# pantalla, nunca el caso (R1: se ve en la pestaña y en el historial): ni el
# alias, ni el número, ni la sede, ni una fecha, con test. El de edictos no dice
# «edicto» (R8). `TITULO_SITIO` sale de `NOMBRE`, como el «De:» de los correos.
TITULO_SITIO = NOMBRE
TITULO_DETALLE = "Movimientos del expediente"
# La vista de todo lo registrado (`/v/<token>/actual`): sin un título propio se ve igual que la página del aviso, y
# quien tocó «Ver el expediente completo» cree que no pasó nada. Va en la pestaña y arriba de la ficha.
TITULO_TODO_EL_EXPEDIENTE = "Todo el expediente"
TITULO_DECRETOS = "Resoluciones del expediente"
TITULO_UN_DECRETO = "Una resolución"
TITULO_EDICTO = "Lo que encontramos"
# El mismo texto que el título de la página, de una sola constante.
TITULO_QUE_ES = QUE_ES_TITULO
TITULO_ALTA = "Seguir un expediente"
TITULO_ALTA_RECONOCER = "Encontramos un expediente"
TITULO_ALTA_CONFIRMAR = "Confirmar el expediente"
TITULO_ALTA_NO_RECONOCE = "No encontramos el expediente"


# Los emojis: una marca de estructura y nada más. El tono es sobrio porque esto
# le habla a alguien sobre su juicio. Un emoji puede ir solo al principio de un
# mensaje automático que tiene que distinguirse de la conversación, nunca adentro
# de una oración ni para tono o alarma. Lo permitido se declara acá, con su uso;
# cualquier otro pone un test en rojo. Sin ⚠️: el mismo mensaje sale cuando no se
# encontró nada, y en la pantalla bloqueada llamaría la atención de quien esté al lado.
EMOJIS_PERMITIDOS = {
    "🔎": "la marca del aviso de fin de búsqueda de edictos",
}

# No son emojis de tono: son el dibujo que el teléfono muestra en su propio menú.
# «Tocá ⬆ Compartir» nombra el botón tal como se ve en Safari; se declara aparte
# para no abrirle la puerta a un tono en `EMOJIS_PERMITIDOS`.
SIMBOLOS_DE_MENU = {
    "⬆": "el botón Compartir de Safari en iPhone, citado en las instrucciones de instalar",
}

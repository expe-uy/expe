"""
Números que salen del diseño del proyecto y que usa más de un proceso.

Viven acá y no repartidos para que no diverjan: si el worker y el job de
inactividad tienen cada uno su "8 meses", en algún momento van a ser dos
números distintos y nadie se va a enterar.
"""

import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

# El día es el del usuario, no el del server. Si el proceso corre
# en São Paulo o en UTC, el corte diario sigue siendo el de Montevideo.
TZ = ZoneInfo("America/Montevideo")

# El token de vista dura 30 días, reusable y renovable.
TOKEN_VISTA_DIAS = 30

# El rebote blando reintenta tres veces con espera creciente, y al
# cuarto fallo queda fallido definitivo.
ESPERAS_REINTENTO = (timedelta(hours=1), timedelta(hours=6), timedelta(hours=24))
MAX_INTENTOS = len(ESPERAS_REINTENTO) + 1
# Cuánto puede llegar tarde un recordatorio de audiencia antes de que ya no se
# mande: «mañana» dicho dos días después es peor que nada. Lo que pasa de su vida
# se borra y se cuenta (`RECORDATORIOS_AUDIENCIA_VENCIDOS`), con alerta en el
# resumen. El de «una hora antes» vive una pasada del sender. Estimados, sin datos de uso.
VIDA_RECORDATORIO_AUDIENCIA = {"semana": timedelta(hours=12), "dia": timedelta(hours=6), "hora": timedelta(minutes=25)}

# Un envío que dispara una página pública es vector de abuso, así
# que las renovaciones de link tienen tope por suscripción y por día. El tope
# real lo impone un trigger de la base, con este mismo número.
MAX_RENOVACIONES_DIA = 3

# Borrar todo desde el correo. El enlace que confirma vence: es lo único
# irreversible del producto, y un día alcanza para abrir la casilla.
HORAS_ENLACE_BORRAR = 24
# Cuántos correos de confirmación por persona por día. Quien pide borrar tiene
# el enlace de baja, que es una credencial, así que esto no frena a un tercero:
# frena llenarle la casilla a la propia persona con un botón.
MAX_PEDIDOS_BORRAR_DIA = 3

# La página muestra un puñado de días por carga, con todos sus decretos. El tope
# es por días mostrados, y la página lo dice.
DIAS_POR_PAGINA = 10

# El link de confirmación del alta vale 48 horas.
HORAS_VERIFICACION_ALTA = 48

# Después de vencer, la fila sobrevive un rato para reofrecer el mismo expediente
# en un clic. `altas_pendientes` guarda direcciones de gente que todavía no es
# usuaria de nada, así que verificación más gracia es el techo, no un plazo cómodo.
HORAS_GRACIA_ALTA = 24
# Cuándo se borra lo que guardó un alta pendiente si nadie entró al enlace. Los
# textos dicen este número.
HORAS_ALTA_PENDIENTE = HORAS_VERIFICACION_ALTA + HORAS_GRACIA_ALTA

# Una confirmación pendiente vence: alcanza para contestar y no para olvidarse de
# que quedó armada.
MINUTOS_CONFIRMACION = 10
# Las confirmaciones de alta valen un día: se pueden deshacer, y quien contesta
# horas después sigue queriendo lo mismo. Las que destruyen algo (BORRAR TODO, la
# baja) y los pasos en que se escribe siguen en `MINUTOS_CONFIRMACION`: una
# palabra suelta horas después no puede tomarse como respuesta (`pregunta_vigente`).
MINUTOS_CONFIRMACION_ALTA = 24 * 60
# El código de un solo uso del «Iniciar» de Telegram: vence a los 15 minutos.
MINUTOS_CODIGO_INICIO = 15
# Techo de códigos vivos a la vez: quien toca el botón muchas veces no puede llenar la tabla; pasado el techo el botón lleva al enlace común.
TOPE_CODIGOS_INICIO = 500


def _inicio_con_codigo_activo(entorno=os.environ):
    """`EXPE_INICIO_CON_CODIGO=1` prende el «Seguir por Telegram» con código. Apagado hasta que esté aprobado el texto de privacidad que lo cuenta."""
    valor = entorno.get("EXPE_INICIO_CON_CODIGO", "")
    if valor == "":
        return False
    if valor != "1":
        raise RuntimeError("EXPE_INICIO_CON_CODIGO solo acepta 1")
    return True


INICIO_CON_CODIGO = _inicio_con_codigo_activo()
# A la primera respuesta que no contesta, se deja de preguntar y se dice cómo
# volver a empezar. En los pasos que piden un nombre cualquier palabra es la
# respuesta: de ahí se sale con un comando con barra.
INTENTOS_PREGUNTA = 1

# Telegram acepta alrededor de 1 mensaje por segundo por chat; el sender lo
# respeta con `destinos.ultimo_msg_at` (dos avisos seguidos al mismo chat).
SEGUNDOS_ENTRE_MENSAJES = {"telegram": 1.0}
# Cuántos días después del aviso empieza a regir un cambio de términos.
DIAS_DE_AVISO_DE_TERMINOS = 7

# Un parpadeo de red no se come un mensaje que sale: del lado de la persona, un
# aviso que no llegó es indistinguible de que no haya novedades. Se reintenta lo
# que es de red (Telegram no contestó) y lo de `CODIGOS_TRANSITORIOS_TELEGRAM`. Tres
# intentos: un corte de más de quince segundos no es un parpadeo, y el envío
# tiene su propia cola con reintentos espaciados.
REINTENTOS_RED_TELEGRAM = 3

# Los códigos de Telegram que se reintentan. Un 5xx es tan transitorio como un
# corte de red, y el 429 trae cuánto esperar. El 409 no está y no se agrega nunca:
# significa que otro proceso con el mismo token se está comiendo los mensajes, y
# reintentar sería turnarse los updates con él sin que nadie lo note.
CODIGOS_TRANSITORIOS_TELEGRAM = (429, 500, 502, 503, 504)

# El techo de la espera que pide Telegram con `retry_after`: se espera lo que
# dice (menos es pedirle otro 429), pero un número absurdo dejaría al bot dormido.
SEGUNDOS_MAX_ESPERA_TELEGRAM = 60

# Cuándo un día de reintentos deja de ser normal. Lo habitual es menos de uno
# por día, así que veinte es Telegram degradado o algo nuestro pidiendo de más.
# Se remide cuando haya volumen.
REINTENTOS_TRANSITORIOS_ALERTA_DIA = 20

# Cuánto se espera antes de reintentar cuando no hay `retry_after`: un corte
# de red o un 5xx sin número.
SEGUNDOS_TRAS_CORTE_DE_RED = 5

# Cuántos días con actividad muestra ULTIMOS: días con movimiento, no de
# calendario, que son unas tres o cuatro semanas. Es «qué pasó últimamente»; el
# historial está en la página y las resoluciones en DECRETOS.
DIAS_ULTIMOS = 10

# Cuántas resoluciones lista DECRETOS. La página las lista todas, y cuando el bot
# recorta, lo dice. El mismo número corta la lista y sale en el aviso.
DECRETOS_EN_EL_BOT = 50

# Con qué nivel arranca una suscripción nueva. MAS por la asimetría: quien recibe
# de más se molesta y lo dice, quien recibe de menos no se entera de lo que se
# perdió. Con la vista por día son unos cinco avisos por mes.
NIVEL_INICIAL = "MAS"

# Qué proporción de consultas sin datos, sobre las chequeadas,
# dispara alerta en el resumen. Un expediente en reserva o desaparecido es
# normal y aislado; que un tercio del padrón vuelva sin datos el mismo día no
# es normal, es que cambió algo del lado del PJ.
UMBRAL_SIN_DATOS = 0.30

# Sin movimientos durante esto, el aviso de inactividad, y la baja efectiva
# `DIAS_HASTA_BAJA` después. Es largo a propósito: un expediente puede estar
# quieto esperando una pericia o un informe, y en enero hay feria; un plazo corto
# da de baja causas vivas. Mantener un expediente quieto cuesta dos consultas por día hábil.
# No se deja de seguir al primer aviso: si nadie contesta, `DIAS_HASTA_BAJA` después sale un
# segundo, y la baja llega `DIAS_HASTA_BAJA` después del segundo. Los dos avisos dicen la misma fecha.
MESES_INACTIVIDAD = 8
DIAS_HASTA_BAJA = 30
AVISOS_ANTES_DE_LA_BAJA = 2

# Cada cuánto se pregunta si sigue la vigilancia de un nombre en los edictos. Sin respuesta, se vuelve a preguntar a los `DIAS_HASTA_BAJA`, y sin
# respuesta a las dos se borra el nombre. Solo se manda entre las horas de abajo (hora de Uruguay).
MESES_CONFIRMAR_NOMBRE = 12
HORAS_DE_PREGUNTAR = range(9, 20)

# Qué días corre el worker, para que el resumen sepa si un día sin corrida es
# esperable. El timer dispara cada hora entre las 8 y las 19, de lunes a viernes
# (la semana del Poder Judicial; `date.weekday`, lunes=0). No es un calendario:
# no hay feriados (ver `worker/chequeo.py`).
DIAS_WORKER = (0, 1, 2, 3, 4)  # lunes a viernes
# Una corrida más, el sábado a las 09:00: el Poder Judicial carga con retardo, y
# lo del viernes después de las 19:00 no se vería hasta el lunes. `DIAS_WORKER`
# sigue siendo la semana del PJ (la usa la franja de edictos);
# `DIAS_CON_CORRIDA_WORKER` es lo que esperan el resumen y el vigía.
SABADO = 5
HORA_CORRIDA_SABADO = 9
DIAS_CON_CORRIDA_WORKER = DIAS_WORKER + (SABADO,)

# Cada cuánto se vuelve a consultar un expediente sano. No es un ajuste de
# rendimiento y no se baja a una hora sin decidirlo: con la franja de 8 a 19, seis
# consultas diarias alcanzan, y es lo que se le declara a División Tecnología
# («cada dos horas»); bajarlo es cambiar lo que dijimos que hacemos. El timer
# dispara cada hora (`HORAS_ENTRE_DISPAROS_WORKER`) y cada expediente entra en una
# de cada dos corridas. Tiene que coincidir con el timer de systemd.
HORAS_ENTRE_CHEQUEOS = 2

# Cada cuánto dispara el timer del worker (`OnCalendar` en systemd): lo que dura
# una corrida como máximo, y de ahí sale la capacidad del resumen.
HORAS_ENTRE_DISPAROS_WORKER = 1

# El respaldo de la base: las instantáneas de Lightsail corren a las 05:00 de
# Montevideo y el resumen sale a las 08:00, así que con 24 se avisa ese mismo día.
HORAS_SIN_RESPALDO_ALERTA = 24

# El horario de atención al público de las oficinas judiciales, para /juzgado:
# Circular 54/2026 de la Suprema Corte (13:00 a 18:00), con la vigencia que dice
# la Circular 030/2026, y los días de la guía de oficinas del PJ. En la forma
# corta «L a V, 13 a 18», que es abreviatura de uso corriente y no del foro
# (`tests/test_claridad.py`). El formato vive en una función porque son dos
# horarios y un solo patrón.
def _linea_horario(desde, hasta):
    return f"L a V, {desde} a {hasta}"


HORARIO_ATENCION_PUBLICO = _linea_horario(13, 18)

# La alerta de circulares nuevas: un pedido por semana al listado público de la
# Suprema Corte, colgado del resumen (un timer más es una cosa más que puede
# morirse en silencio). El lunes, que es cuando se mira con la semana por delante.
DIA_CIRCULARES = 0
# Más corto que el del worker: el resumen tiene que salir todos los días.
SEGUNDOS_ESPERA_CIRCULARES = 10
# Fuente del horario: Circular 54/2026 de la Suprema Corte; vigencia según la
# Circular 030/2026; guía de oficinas del PJ (poderjudicial.gub.uy/guia-de-oficinas).
HORARIO_VERIFICADO_EL = date(2026, 10, 24)
# La vigencia llega hasta donde llega lo verificado: la Circular 030/2026 dice
# «hasta el comienzo del horario de verano», y las Resoluciones 868/91 y 188/93
# lo fijan «a partir del segundo lunes de diciembre», que es el 8 como muy
# temprano: vence el día anterior. El resumen avisa desde `DIAS_AVISO_HORARIO`
# antes, y vencido el horario deja de mostrarse.
HORARIO_VIGENTE_HASTA = date(2026, 12, 7)
DIAS_AVISO_HORARIO = 15

# Los juzgados que se atienden en la OFGECEN: los de paz departamental de la
# capital y los de conciliación de Montevideo no tienen oficina propia, y sus
# trámites se hacen en la Oficina de Gestión Centralizada. El horario es el de la
# oficina (su ficha en la guía de oficinas), sin horario por turno. Vence con el
# general: el cambio al horario de verano mueve todo junto.
OFGECEN_NOMBRE = "Oficina de Gestión Centralizada (OFGECEN)"
OFGECEN_HORARIO = _linea_horario(9, 18)
# Los turnos que la ficha de la OFGECEN lista en alguno de sus dos horarios. Los
# de la tabla que no están acá no tienen horario en la ficha: de ellos no decimos
# hora y mandamos al teléfono, que es el lado seguro.
OFGECEN_TURNOS_PAZ = (2, 3, 4, 6, 7, 8, 9, 11, 12, 14, 17, 18, 20, 21,
                      24, 25, 27, 31, 33, 36, 38)
OFGECEN_TURNOS_CONCILIACION = (1, 2, 3, 4)

# Desde esta fecha «consultas al PJ» cuenta pedidos reales (cada POST) y no
# expedientes chequeados. El resumen lo aclara durante `DIAS_AVISO_CAMBIO_METRICA`
# días desde la fecha, para que el salto no se lea como un problema.
PEDIDOS_PJ_DESDE = date(2026, 9, 14)
# Desde esta fecha las métricas del worker se miden por corrida, con la misma
# aclaración: el número más bajo no es una mejora.
METRICAS_POR_CORRIDA_DESDE = date(2026, 9, 14)
DIAS_AVISO_CAMBIO_METRICA = 30

# El margen que absorbe el jitter del timer. La consulta del worker pide
# `ultimo_chequeo_at < now - HORAS_ENTRE_CHEQUEOS`, que es estricta: si la corrida
# anterior arrancó un segundo más tarde que esta, la resta da de menos y el
# expediente se saltea. Cinco minutos alcanzan (el jitter es de segundos) y no
# acercan las consultas: el piso lo pone el timer.
MINUTOS_MARGEN_CHEQUEO = 5

# El tope de expedientes activos por usuario. La autoridad es el trigger
# `suscripciones_tope` de `db/schema.sql`, con el mismo número; acá existe para que
# el bot avise antes de intentarlo y los textos digan lo que la base aplica. Si
# divergen, el bot promete un cupo que la base rechaza.
TOPE_EXPEDIENTES = 3

# Cuánto puede medir el alias de un expediente: lo comparten el parser, que
# recorta, y los textos, que lo anuncian.
MAX_ALIAS = 30

# Las dos ventanas de edictos son la misma (R8). Las leen la tanda
# (`tanda_edictos.py`) y el archivo (`archivo_edictos.inicio_ventana`). El archivo
# no tiene un costo que empuje el número: con el precomputado, una búsqueda sobre
# el archivo entero tarda poco. Lo que acota el daño de un
# nombre ajeno no es la ventana sino el cupo de búsquedas por persona
# (`TRAMOS_BUSQUEDAS_EDICTOS`), el tope global del día y el canal verificado (R8). Se mide en días corridos y móvil, y los
# textos la dicen desde esta constante (`textos.meses_en_palabras`).
MESES_ARCHIVO_PRODUCCION = 12
# La ventana de la búsqueda por nombre deriva de la del archivo
# (`test_la_ventana_de_nombre_es_la_del_archivo`).
MESES_NOMBRE_PRODUCCION = MESES_ARCHIVO_PRODUCCION


# La ventana reducida, solo para la prueba del flow: `EDICTOS_MESES_PRUEBA` la baja
# en meses, para que los textos sigan al valor. El proceso no arranca si la base
# no es de prueba (R6) o si el valor no es un número de meses menor que el de
# producción. La ventana no baja de un mes.
def _meses_prueba(entorno=os.environ):
    valor = entorno.get("EDICTOS_MESES_PRUEBA")
    if not valor:
        return None
    import bases
    if not bases.es_base_de_prueba(entorno.get("DATABASE_URL", "")):
        raise RuntimeError("EDICTOS_MESES_PRUEBA solo se acepta con una base de "
                           "prueba (su nombre termina en _test, _integracion o _prueba)")
    try:
        meses = int(valor)
    except ValueError:
        raise RuntimeError("EDICTOS_MESES_PRUEBA tiene que ser un número de meses") from None
    if not 1 <= meses < MESES_NOMBRE_PRODUCCION:
        raise RuntimeError(f"EDICTOS_MESES_PRUEBA va de 1 a {MESES_NOMBRE_PRODUCCION - 1}")
    return meses


# La ventana de prueba baja las dos: un archivo largo con una búsqueda corta deja
# el banco bajando publicaciones que ninguna prueba mira.
_MESES_PRUEBA = _meses_prueba()
MESES_ARCHIVO_EDICTOS = _MESES_PRUEBA or MESES_ARCHIVO_PRODUCCION
MESES_NOMBRE_EDICTOS = _MESES_PRUEBA or MESES_NOMBRE_PRODUCCION
DIAS_ARCHIVO_EDICTOS = MESES_ARCHIVO_EDICTOS * 365 // 12
DIAS_NOMBRE_EDICTOS = MESES_NOMBRE_EDICTOS * 365 // 12

# Si la ventana está fijada. Con False, el archivo y la tanda no corren y el
# seguimiento no se puede prender: las preguntas frecuentes anunciarían un número
# que nadie decidió.
VENTANA_EDICTOS_FIJADA = True

# El archivo de publicaciones de edictos (R8; `archivo_edictos.py`). Si la bajada
# no corrió unos días, recupera hasta estos sin necesitar el llenado.
DIAS_PONERSE_AL_DIA_EDICTOS = 10
# El aviso a mitad de camino: pasado el plazo de arriba, la bajada ya no se pone
# al día sola y hay que volver al llenado a mano. Se deriva para que siga al plazo.
DIAS_ATRASO_ARCHIVO_ALERTA = DIAS_PONERSE_AL_DIA_EDICTOS // 2

# Cuándo un rastreo pendiente está trabado. La tanda corre una vez por día, pegada
# a la bajada de las 20:00, así que el techo normal es menos de 24 horas; a las
# 48 ya hubo dos corridas. Mientras está pendiente, la persona espera un aviso
# que le prometimos, y en edictos el silencio pesa más.
HORAS_RASTREO_TRABADO = 48
# El llenado inicial, partido: con la ventana completa son centenares de pedidos
# al PJ, y en una corrida sería lo más parecido a un barrido. Se hace de a esta
# cantidad por noche, fuera del horario judicial, con pausas y cada corrida anotada.
MAX_PUBLICACIONES_LLENADO_POR_NOCHE = 25
# Cuántas veces se reintenta un día que no se pudo leer. Pasado esto queda como
# hueco, contado en el resumen todos los días que siga dentro de la ventana.
INTENTOS_DIA_EDICTOS = 5
# La pausa entre pedidos al Poder Judicial de la bajada y el llenado, la misma de
# las pruebas.
SEGUNDOS_PAUSA_EDICTOS = 3
# El llenado no corre adentro de esta franja, de lunes a viernes: es la misma del
# worker, la del sistema del Poder Judicial en uso.
FRANJA_JUDICIAL_HORAS = (8, 19)
# El candado de Postgres que comparten la bajada, la rotación y la tanda.
CANDADO_EDICTOS = 8152001

# El candado del adaptador de Telegram: un segundo proceso con el mismo token se
# reparte los mensajes hasta que Telegram mata a uno (409); con esto no arranca.
# Distinto del de edictos, porque son dos candados. Los límites, en `candado.py`.
CANDADO_TELEGRAM = 8152002

# Si el seguimiento de edictos existe. Apagado, la FAQ no lo nombra: una página
# que ofrece algo que el sistema no hace engaña a alguien con un juicio.
# `bot/sesion.py` no deja arrancar un proceso con esto prendido si falta el
# seguimiento.
def _prendido(entorno=os.environ):
    """Si el seguimiento de edictos está prendido, y desde cuándo.

    Dos puertas, y ninguna se abre sola. `EDICTOS_ACTIVO_PRUEBA=1` es la del banco
    y exige una base de prueba (R6). `EDICTOS_ACTIVO_PRODUCCION=AAAA-MM-DD` es la
    de producción, y la condición es la fecha en que se prendió: una fecha no se
    escribe por accidente, y el resumen diario la dice todos los días.

    Prender publica `FAQ_CON_EDICTOS` en `/faqs` y deja el comando al alcance de
    cualquiera que le escriba al bot.
    """
    prueba = entorno.get("EDICTOS_ACTIVO_PRUEBA")
    produccion = entorno.get("EDICTOS_ACTIVO_PRODUCCION")
    if prueba and produccion:
        raise RuntimeError("EDICTOS_ACTIVO_PRUEBA y EDICTOS_ACTIVO_PRODUCCION "
                           "juntas: no se sabe cuál manda")
    if produccion:
        try:
            desde = date.fromisoformat(produccion)
        except ValueError:
            raise RuntimeError("EDICTOS_ACTIVO_PRODUCCION es la fecha en que se "
                               "prendió, en AAAA-MM-DD") from None
        if desde > datetime.now(TZ).date():
            raise RuntimeError("EDICTOS_ACTIVO_PRODUCCION tiene una fecha futura")
        return True, desde
    if not prueba:
        return False, None
    import bases
    dsn = entorno.get("DATABASE_URL", "")
    if not bases.es_base_de_prueba(dsn):
        raise RuntimeError("EDICTOS_ACTIVO_PRUEBA solo se acepta con una base de "
                           "prueba (su nombre termina en _test, _integracion o _prueba)")
    if prueba != "1":
        raise RuntimeError("EDICTOS_ACTIVO_PRUEBA solo acepta 1")
    return True, None


EDICTOS_ACTIVO, EDICTOS_PRENDIDO_EL = _prendido()

# R8: la mitigación contra buscar el nombre de otra persona. Los cambios de nombre
# los lee el comando y el tope de rastreos la tanda (`tanda_edictos.py`). Los
# cambios se cuentan con su fecha y sin el nombre: quien usa el servicio bien
# necesita a lo sumo corregir un error de tipeo, y el tercer nombre en la
# ventana ya son tres personas buscadas.
MAX_CAMBIOS_NOMBRE_EDICTOS = 2
DIAS_VENTANA_CAMBIOS_NOMBRE = 90

# Edictos sin límites, solo en el banco: para probar variaciones de nombre hace
# falta buscar varias veces. `EDICTOS_SIN_LIMITES_PRUEBA=1` apaga los tres límites
# de R8 y no arranca fuera de una base de prueba.
def _limites_edictos(entorno=os.environ):
    valor = entorno.get("EDICTOS_SIN_LIMITES_PRUEBA")
    if not valor:
        return True
    import bases
    if not bases.es_base_de_prueba(entorno.get("DATABASE_URL", "")):
        raise RuntimeError("EDICTOS_SIN_LIMITES_PRUEBA solo se acepta con una base de "
                           "prueba (su nombre termina en _test, _integracion o _prueba)")
    if valor != "1":
        raise RuntimeError("EDICTOS_SIN_LIMITES_PRUEBA solo acepta 1")
    return False


LIMITES_EDICTOS = _limites_edictos()


# Lo que el banco de pruebas tiene distinto de producción, en un solo lugar: los
# dos corren el mismo commit, y un test falla si aparece una variable `*_PRUEBA`
# que no esté acá. El texto es lo que el bot de prueba dice en el log, en /ayuda y
# en /start; None es una variable que no cambia el comportamiento.
DIFERENCIAS_PRUEBA = {
    "EDICTOS_ACTIVO_PRUEBA": None,
    "ALTA_WEB_ACTIVA_PRUEBA": ("la web es puerta de entrada: la portada ofrece "
                               "sus dos puertas y el alta por web atiende"),
    # Hoy vale lo mismo que producción: no anuncia ninguna diferencia.
    "ALTA_RESULTADO_PRIMERO_PRUEBA": None,
    "BOT_PUBLICO_PRUEBA": ("el bot se anuncia: la portada ofrece sus dos botones y las "
                           "páginas de acción ofrecen «Por Telegram»"),
    "BOT_USUARIO_PRUEBA": "la web enlaza al bot de prueba y no al de producción",
    "EDICTOS_MESES_PRUEBA": ("las dos ventanas de edictos son de {meses}: el "
                             "archivo y la búsqueda por nombre"),
    "EDICTOS_SIN_LIMITES_PRUEBA": ("la búsqueda hacia atrás se puede repetir, el "
                                   "nombre se cambia sin tope y el tope diario de "
                                   "búsquedas no corre"),
}


def diferencias_prueba(entorno=os.environ):
    """Lo que este proceso tiene distinto de producción, en palabras."""
    def meses(valor):
        return f"{valor} mes" if str(valor) == "1" else f"{valor} meses"
    return [texto.format(meses=meses(entorno[var])) for var, texto in DIFERENCIAS_PRUEBA.items()
            if texto and entorno.get(var)]


# Tope global de búsquedas hacia atrás por día, sumando todas las cuentas. No frena a nadie en particular:
# hace visible un abuso repartido en muchas cuentas (R8), y alerta en el resumen.
# No es un límite de capacidad (una búsqueda tarda poco): si se
# mueve, se mueve por el argumento de R8, nunca porque sobre CPU.
MAX_RASTREOS_EDICTOS_DIA = 20
# Un aviso antes de llegar, para subir el tope antes de que alguien espere: el
# resumen de las 08:00 cuenta lo de ayer. Es lo que sostiene el aviso a la persona
# (`EDICTOS_AVISO_TOPE`). Sale de una fracción, para que el umbral siga al tope.
FRACCION_AVISO_RASTREOS = 0.75
RASTREOS_EDICTOS_AVISO = int(MAX_RASTREOS_EDICTOS_DIA * FRACCION_AVISO_RASTREOS)

# El tope de fallas de la búsqueda al pedirla. La corre un timer cada minuto, así
# que una falla que se repite se reintentaría todo el día sin que nadie lo vea.
# Pasadas estas, el rastreo queda para la tanda de la noche y el resumen lo
# alerta: una falla pasajera no llega a cinco en un día.
MAX_FALLAS_RASTREOS_DIA = 5

# Cuántas publicaciones se leen a la vez. El tiempo de una búsqueda hacia atrás
# es casi todo abrir el PDF y extraer el texto. El servidor se comporta como si
# tuviera un solo núcleo (CPU por créditos) y con dos procesos gana poco a costa
# del doble de memoria, así que el default es 1; el banco, con núcleos de verdad,
# lo sube por entorno. No guarda nada: cada proceso devuelve dónde coincidió, no
# el texto. Sigue sin haber índice (R8).
def _procesos_edictos(entorno=os.environ):
    try:
        return max(1, int(entorno.get("EDICTOS_PROCESOS", "1")))
    except ValueError:
        return 1


PROCESOS_EDICTOS = _procesos_edictos()

# Cuántas entradas pueden quedar sin corte de firma antes de alertar. Lo normal
# es una fracción mínima; un 2 % es que cambió la forma de las firmas. Importa doble:
# esas entradas no muestran su texto y su búsqueda mira también la firma, así que
# el nombre de quien despacha vuelve a coincidir.
POR_CIENTO_SIN_CORTE_FIRMA_ALERTA = 2

# Con varios resultados: hasta 10, del más nuevo al más viejo, con el total y la
# sugerencia de sumar el segundo apellido.
MAX_RESULTADOS_EDICTOS = 10

# La distancia de la zona «mencionado» de la búsqueda de edictos (las tres
# zonas están en `edictos`): fuera de la carátula y del tramo nombrado, un nombre
# coincide si sus partes quedan a menos de estas palabras entre sí, en cualquier
# orden, así no junta el apellido de una persona con el nombre de otra. Es un
# techo exclusivo: con 10, nueve palabras en el medio valen.
PALABRAS_ENTRE_PARTES_EDICTOS = 10


# Los motivos exentos del tope de un mensaje por día. Manda esta lista: el `where`
# del índice parcial de `db/schema.sql` y el `on conflict` de `worker.repositorio.encolar_envio`
# (que también usa la inactividad) tienen que decir lo mismo, o Postgres no encuentra el índice y el encolado revienta.
MOTIVOS_EXENTOS_TOPE_DIARIO = ("renovacion", "bienvenida", "borrar",
                               "edictos_ya_estabas")
# La misma lista escrita como SQL, para el `where motivo not in …` de cada
# `on conflict` contra ese índice: nadie la copia a mano.
MOTIVOS_EXENTOS_SQL = "(" + ", ".join(repr(m) for m in MOTIVOS_EXENTOS_TOPE_DIARIO) + ")"

# El movimiento que vemos después de que ya salió el aviso del día pasa al lote
# del día siguiente, y ese aviso corrido sale a esta hora de Montevideo, no a la medianoche. La usa la barrera de
# `sender.repositorio._LISTOS`; los avisos que no son corridos no esperan.
HORA_AVISO_CORRIDO = 8

# El corrido trae lo del día anterior visto
# después del `enviado_at` de aquel aviso MENOS este margen. Sin él, un movimiento visto mientras ese aviso se mandaba
# (después de armar su lista y antes de quedar `enviado`) no entraba en ninguno de los dos. La transacción del worker que
# le pone el `visto_at` no espera a la red, pero un intento del sender entre armar y `enviado` puede tardar: en Telegram,
# cuatro pedidos de `TIMEOUT_HTTP` (60 s) con tres esperas de 5 s son 255 s, y un 429 suma hasta 60 s más.
# Seis minutos cubren eso. Lo que cae en el margen y ya había salido en aquel aviso se repite en el corrido:
# «al menos una vez», solo cuando hay corrido. Cerrarlo sin margen pide cortar por la hora de `reclamar`, que es
# una columna nueva (migración).
MINUTOS_MARGEN_CORRIDO = 6

# Los edictos por IUE no tienen tope propio: la fuente es `suscripciones` con
# `edictos_avisar`, así que el tope es el de expedientes.

# El techo de búsquedas hacia atrás baja con la edad de la cuenta: el cupo es más
# grande cuando una persona legítima arma sus cosas (su nombre, el de un familiar,
# un apellido mal escrito) y más chico en el largo plazo, que es donde viviría
# quien barre. En el peor caso son 33 búsquedas el primer año y 24 en régimen.
# La ventana es de 30 días en todos los tramos: así ninguna búsqueda vuelve a
# entrar en la cuenta después de haber salido, y la fecha de liberación cae
# siempre dentro del mes. La edad se cuenta desde la primera búsqueda
# (`min(hecha_at)`), no desde el alta: quien se registra y vuelve dos meses
# después no tiene que llegar al tercer tramo sin haber usado nada.
# Cada tramo es (hasta qué edad en días, techo, días de ventana); el último vale
# de ahí en adelante.
TRAMOS_BUSQUEDAS_EDICTOS = ((30, 6, 30), (60, 4, 30), (90, 3, 30), (None, 2, 30))

# El tramo fija el promedio y el día fija la ráfaga: sin este tope, el techo del
# primer tramo se gastaría en una tarde.
MAX_BUSQUEDAS_EDICTOS_DIA = 2

# Cuántos nombres se pueden vigilar a la vez. Es una cantidad simultánea, que
# baja sola cuando la persona deja de vigilar uno; el tramo de arriba es un cupo
# que se consume y se recupera. Por eso es una constante propia aunque hoy
# coincida con el último tramo: mover la curva de ritmo no tiene que cambiar
# cuántos nombres se vigilan. El texto lo dice en palabras desde acá
# (`textos.nombres_en_palabras`).
MAX_NOMBRES_VIGILADOS = 2

# Cuántas veces se puede pedir de nuevo el enlace de un resultado. Acota cuántos
# mensajes salen al canal verificado: tres alcanza para perder el enlace, perderlo
# otra vez y cambiar de teléfono, y no para un bucle. No es un límite de R8: el
# resultado ya se entregó, y no toca la búsqueda.
MAX_REENVIOS_ENLACE_EDICTOS = 3
# Las preguntas de la página del resultado por hora (R8, extensión). Cada una son
# pedidos al Poder Judicial (la consulta por IUE o la Ventanilla) y no hay caché,
# porque la respuesta no se guarda. Se cuenta lo que la persona ve, un botón: dos
# preguntas por pantalla, así que quien pregunta una sola cosa gasta la mitad.
# Contadas en postgres y por hora fija, para que valgan igual con dos procesos de
# la web y el texto pueda decir desde qué hora se vuelve a preguntar.
MAX_PREGUNTAS_EDICTO_HORA = 12
# El PDF del edicto, el único que la persona pide a propósito. Frena un bucle, no
# a una persona: bajarlo, perderlo y abrirlo en otro aparato no pasa de cinco o
# seis. Por día calendario, así que "desde mañana" es cierto.
MAX_PDF_EDICTO_DIA = 20
# La pausa entre pedidos de la página del resultado (la consulta por IUE y su
# PDF). Más corta que la de la bajada (`SEGUNDOS_PAUSA_EDICTOS`): acá hay una
# persona esperando la página, y son dos o tres pedidos, no un barrido. No es
# cero: son sistemas del PJ que no están pensados para esto.
SEGUNDOS_PAUSA_PAGINA_EDICTO = 1
# Cuánto espera la página del edicto lo que trae del poder judicial antes de
# darlo por perdido y decir que no pudimos consultar. Es el mismo número que el
# servidor: gunicorn corta un pedido a los 60 s (`--timeout`) y nginx deja de
# esperarlo a los 60 s (`proxy_read_timeout`), así que pasado eso la respuesta ya
# no puede llegar. Esperar menos cortaría consultas que iban a volver —con el
# Poder Judicial lento, cuatro pedidos por edicto de hasta 8 s cada uno— y la
# apertura ya estaría gastada.
SEGUNDOS_ESPERA_PAGINA_EDICTO = 60

# La página del edicto se arma en segundo plano: `/e/<token>` contesta enseguida
# y la lectura de las publicaciones del aviso corre en un hilo; la página pregunta
# cada `SEGUNDOS_ENTRE_SONDEOS_EDICTO` hasta `SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO`. El
# peor caso en producción queda por debajo del máximo. El resultado
# vive en memoria `SEGUNDOS_VIDA_BUSQUEDA_EDICTO`, para que el último sondeo lo
# encuentre, y se descarta: no se guarda nada de lo encontrado (R2, R8).
SEGUNDOS_ENTRE_SONDEOS_EDICTO = 3
SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO = 180
SEGUNDOS_VIDA_BUSQUEDA_EDICTO = 300

# Cuánto consulta un pedido de la página antes de devolver lo que tiene: un
# resultado con varios edictos son cuatro pedidos por edicto y no entran en el
# plazo de arriba. La página muestra lo que llegó y pide lo que falta. Menor que
# el plazo, para que la respuesta llegue con margen.
SEGUNDOS_PRESUPUESTO_PJ = 40

# El precálculo por edicto de lo que dice el poder judicial.
# `/e/<token>/pj` nunca espera al poder judicial: lo contesta de la tabla
# `edictos_pj` y, si no está, arranca la consulta en segundo plano y la página
# sondea. La consulta tiene un tope total —conexión y lectura juntas— porque el
# `timeout` de `requests` es por operación de socket y un servidor que gotea
# bytes lo estira sin límite; se reintenta una vez tras una pausa. El sano
# contesta en menos de un segundo, así que 10 s deja un
# margen de diez veces.
SEGUNDOS_TOPE_CONSULTA_PJ = 10
SEGUNDOS_ANTES_DEL_REINTENTO_PJ = 5
# Una consulta que quedó «consultando» más tiempo que esto se dio por muerta
# (el proceso se reinició): puede volver a arrancarse. Mayor que los dos
# intentos y la pausa juntos.
SEGUNDOS_CONSULTA_PJ_ABANDONADA = 60
# Una pregunta que terminó en error se puede volver a pedir desde la página
# pasado este tiempo: sin esto un tropiezo del Poder Judicial a las diez de la
# mañana dejaría «no pudimos consultar» hasta la noche.
SEGUNDOS_ESPERA_REINTENTO_PJ = 60
# El reintento de la corrida nocturna (la tanda de las 20:00): hasta tres veces
# por edicto y pregunta, contando las que hizo la página.
MAX_INTENTOS_PJ = 3
# Cuánto se guarda lo precalculado. Es un dato del edicto y no de una persona,
# pero el juzgado y los medios cambian: pasado esto se vuelve a preguntar.
DIAS_VIGENCIA_PJ = 7
# El sondeo de la página (cada `SEGUNDOS_ENTRE_SONDEOS_EDICTO`, hasta 30 s)
# tiene su propio tope: contarlo entre las continuaciones agotaría las 360 por
# hora del token con unas pocas aperturas lentas.
SEGUNDOS_MAXIMO_SONDEO_PJ = 30


# Una lectura que pide la persona (ULTIMOS, DECRETOS) consulta al PJ en vivo
# antes de contestar. Un botón que se puede tocar veinte veces sería polling: si
# el expediente se consultó hace menos que esto, la lectura contesta con lo
# guardado y dice cuándo lo miramos. El PJ no publica cada cinco minutos.
MINUTOS_ENTRE_LECTURAS = 10

# Consultas al PJ que inicia una persona, por hora: el alta web verificada, un
# número de expediente en el bot y las lecturas en vivo; el worker va aparte. Son
# números para enterarse, no para proteger: el resumen diario dice el pico de cada
# día, y si nadie llega ni cerca, se bajan.
MAX_CONSULTAS_PJ_HORA = 300
# Por cuenta, solo para el número de expediente en el bot: es lo único que
# frena a una sola cuenta recorriendo números, porque el tope de 3 frena
# altas y no consultas. Diez cubre a quien sigue hasta tres expedientes y
# tipea mal varias veces.
MAX_CONSULTAS_IUE_USUARIO_HORA = 10
# Los mails que dispara la web sin cuenta de por medio, por hora y para todo el
# sistema: la verificación del alta y el link nuevo. Son los que un programa puede
# usar para bombardear casillas ajenas y quemar la reputación del dominio en SES,
# que deja sin avisos a todos. Para enterarse: el resumen dice el pico del día.
MAX_MAILS_VERIFICACION_HORA = 150
MAX_MAILS_RENOVACION_HORA = 30
# Cuánto tarda como mínimo una persona en llenar el formulario del alta. Un
# programa ingenuo lo manda en el acto. La hora viaja en el formulario y se
# puede falsificar: frena a los ingenuos, no a uno escrito para esto.
SEGUNDOS_MINIMOS_FORMULARIO = 2

# Los techos que el resumen mide todos los días: cuántos expedientes chequea el
# worker y cuántos envíos despacha el sender por corrida. Son configuración, no
# física: subirlos no cuesta nada hasta el techo por tiempo.
MAX_EXPEDIENTES_POR_CORRIDA = 400

# El worker lee el texto de cada resolución nueva (en memoria, R2) para decir en el aviso si cita a una audiencia.
# Lee DESPUÉS de encolar el aviso, así que no lo frena; el tope de espera y el de resoluciones por expediente acotan cuánto
# se demora la corrida, no el aviso. Pasado el tope de resoluciones, las demás salen sin la línea.
SEGUNDOS_DECRETO_DEL_AVISO = 10
MAX_DECRETOS_DEL_AVISO = 3
MAX_ENVIOS_POR_CORRIDA = 50
# Desde qué fracción de un techo avisa el resumen: deja margen para actuar
# antes de tocarlo.
FRACCION_AVISO_CAPACIDAD = 0.7
# Un mensaje del bot que tarda más que esto en procesarse. El bot atiende de a
# uno, así que uno lento hace esperar a todos los que vienen detrás.
SEGUNDOS_MENSAJE_LENTO = 5
# Lo mínimo que tiene que quedar en el servidor. Estos sí se mueven con plata.
MB_RAM_DISPONIBLE_MINIMA = 80
FRACCION_DISCO_LIBRE_MINIMA = 0.2
# Cuánto se guardan los contadores por hora. El resumen de la mañana lee el día
# anterior entero, así que menos de un día y medio lo dejaría ciego.
HORAS_RETENCION_TOPES = 72
# El correo de confirmación del alta se puede volver a pedir: cuántas veces por día y por dirección, y cada cuánto.
MAX_REENVIOS_VERIFICACION_DIA = 3
MINUTOS_ENTRE_REENVIOS = 5

# `direcciones.py`: cada cuánto se vuelve a probar que una dirección de
# contacto llega, y con cuánta anticipación avisa el resumen. NO es hasta
# cuándo anda: un reenvío se puede caer mañana. Pasados estos días sin volver
# a probarla, `hola@` deja de publicarse en `/faqs`.
DIAS_VALIDEZ_VERIFICACION_DIRECCION = 90
DIAS_AVISO_VERIFICACION_DIRECCION = 15

# `recursos.py`: hasta cuándo vale un recurso del directorio de asesoramiento
# jurídico gratuito. Son dos números porque son dos bloques: un refresco que
# confirma la dirección y no mira los nombres deja la oficina fresca y las
# personas vencidas. El contacto dura 180 días: una defensoría no se muda seguido.
DIAS_VIGENCIA_CONTACTO_RECURSO = 180

# Las personas, 90 días, que es un número para medir: los defensores rotan y no
# hay medición de cuánto, y 90 deja ver el primer diff. Cae además donde cortan
# los períodos lectivos de los consultorios. No se alarga: el vencimiento es lo
# único que evita servir un nombre viejo como fresco.
DIAS_VIGENCIA_PERSONAS_RECURSO = 90

# Cuánto antes avisa el resumen, y avisa todos los días desde ahí, como
# `calendario.DIAS_DE_AVISO`: lo que se cae al vencer es un bloque que la persona usa.
DIAS_AVISO_VIGENCIA_RECURSO = 15

# Cuánto se espera al PJ en una consulta que dispara una persona: las lecturas, el
# número de expediente en el bot y la búsqueda del alta web. Los 30 segundos del
# cliente son para el worker; acá hay alguien mirando el teléfono, y el bot
# atiende de a un mensaje, así que todos los que escriben esperan detrás. Vencido
# el plazo se contesta con lo guardado, nunca con un error.
SEGUNDOS_ESPERA_LECTURA = 8

# El corte automático del bot (`disyuntor.py`): con el PJ fallando, el bot deja de
# consultarlo un rato y contesta con lo que tiene. Se abre con dos fallas
# seguidas: el PJ contesta en menos de un segundo, así que dos consultas que
# llegan al plazo de 8 s son el PJ sin contestar. Una sola cortaría el servicio por
# una consulta lenta aislada; una tercera es una espera más sin agregar certeza.
FALLAS_PJ_PARA_CORTAR = 2
# Las dos fallas tienen que estar cerca en el tiempo: separadas por horas, sin
# consultas en el medio, no dicen que el PJ esté caído ahora.
SEGUNDOS_VENTANA_FALLAS_PJ = 120
# Cuánto dura el corte. Corto, porque mientras dura nadie consulta: pasado,
# la consulta siguiente vuelve a probar, y si falla con la anterior en la
# ventana se vuelve a cortar.
SEGUNDOS_CORTE_PJ = 60
# Desde cuántos cortes en un día el resumen alerta. Uno es un episodio; tres
# es que el PJ se cae seguido, y eso hay que saberlo aunque nadie reclame. El
# número de cortes sale en el resumen siempre, llegue o no a este.
CORTES_PJ_ALERTA_DIA = 3
# Cuántos envíos por correo puede rechazar SES en un día antes de alertar. Chico
# a propósito: con pocos usuarios, cinco fallas ya son un patrón. Sin medir.
SES_FALLAS_API_ALERTA_DIA = 5


# A partir de cuántas horas sin consultar un expediente activo el resumen lo
# destaca. De un viernes 19:00 a un lunes 08:00 hay 61 horas, así que 72 deja
# pasar el fin de semana y marca lo peor: el timer que no disparó, el proceso que
# murió, el expediente que quedó atrás en el backoff. No detecta un atraso de
# carga del PJ; detecta lo que del lado de la persona no se ve de ninguna manera.
HORAS_SIN_CONSULTAR_ALERTA = 72
# Pasado este tiempo sin una consulta buena, la página del expediente lo avisa arriba; antes, la hora va al pie.
HORAS_SIN_CONSULTAR_PARA_AVISAR = 24


# El vigía: que un proceso caído avise en minutos. Consulta /salud cada cinco
# minutos y avisa al segundo fallo seguido: uno solo puede ser un reinicio, y
# avisar por un reinicio enseña a no leer.
FALLOS_SALUD_PARA_ALERTAR = 2
# El bot vivo y mudo: sin ningún `getUpdates` contestado en este lapso, el vigía avisa. El long polling contesta
# como mucho cada 50 segundos; diez minutos dejan pasar un despliegue o un corte corto de Telegram.
MINUTOS_SIN_GETUPDATES = 10
# Cada cuánto, como mucho, el bot anota en la base que Telegram le contestó.
SEGUNDOS_ENTRE_LATIDOS_BOT = 60

# Cuándo una fuente del poder judicial se da por caída: tres intentos seguidos que
# abarquen al menos diez minutos. Uno suelto puede ser un tropiezo, y tres en una
# ráfaga de segundos no dicen que el servicio siga caído.
FALLAS_PJ_PARA_AVISAR = 3
MINUTOS_PJ_PARA_AVISAR = 10
# Mientras una fuente está caída se prueba cada 20 minutos (a lo sumo una prueba
# por fuente), y una caída que pasa de 24 horas se recuerda una vez por día.
MINUTOS_REINTENTO_PJ = 20
HORAS_RECORDATORIO_PJ = 24
# El registro de episodios se poda solo, como los logs.
DIAS_EPISODIOS_PJ = 30
# Lo que espera a /salud. Es localhost, así que tarda milisegundos; diez
# segundos cubren un worker de gunicorn ocupado sin confundirlo con uno muerto.
SEGUNDOS_ESPERA_VIGIA = 10
# Una unit que falla en cada corrida (el worker) avisa una vez en este
# lapso y no una por corrida: el ruido se deja de leer.
HORAS_ENTRE_AVISOS_CAIDA = 6

# El enlace «Tus expedientes» del pie de cada correo dura por lo menos una semana: al armar el correo, un token de
# cuenta al que le quedan 7 días o menos no se reusa, se emite uno nuevo.
DIAS_MINIMOS_ENLACE_CUENTA = 7
# El enlace de «Tus expedientes» es personal y se guarda en favoritos: no vence en la práctica (diez
# años); se anula a mano con «Generar un enlace nuevo».
DIAS_ENLACE_CUENTA = 3650


# El alta por web como puerta de entrada. Prendida: la web ofrece el correo, y las
# preguntas frecuentes publican la versión de los dos canales (`textos._CON_CORREO`).
# Apagarla es una decisión de producto: se vuelve al `return False` de abajo, y
# queda el rastro en el repo.
# La puerta de prueba, `ALTA_WEB_ACTIVA_PRUEBA=1`, deja mirar en el banco lo que
# cuelga de esto y exige una base de prueba: el alta escribe en `altas_pendientes` (R6).
def _alta_web_prendida(entorno=os.environ):
    """Si la web es puerta de entrada: sí. La variable de prueba sigue exigiendo una base de prueba."""
    prueba = entorno.get("ALTA_WEB_ACTIVA_PRUEBA")
    if not prueba:
        return True
    if prueba != "1":
        raise RuntimeError("ALTA_WEB_ACTIVA_PRUEBA solo acepta 1")
    import bases
    if not bases.es_base_de_prueba(entorno.get("DATABASE_URL", "")):
        raise RuntimeError("ALTA_WEB_ACTIVA_PRUEBA solo se acepta con una base de "
                           "prueba (su nombre termina en _test, _integracion o _prueba)")
    return True


ALTA_WEB_ACTIVA = _alta_web_prendida()

# El alta por la web muestra el resultado antes de pedir el correo, para
# expedientes y edictos. Prendido en producción; apagarlo es cambiar esta
# constante, no el entorno. Con la constante en True, la puerta de prueba
# (`ALTA_RESULTADO_PRIMERO_PRUEBA=1`, que exige una base de prueba) no cambia
# nada: queda para mirarlo en el banco el día que producción lo apague.
ALTA_RESULTADO_PRIMERO_EN_PRODUCCION = True


def _alta_resultado_primero(entorno=os.environ):
    """Si el alta por web muestra el resultado primero: `ALTA_RESULTADO_PRIMERO_EN_PRODUCCION`, o True con la variable de prueba (y una base de prueba)."""
    prueba = entorno.get("ALTA_RESULTADO_PRIMERO_PRUEBA")
    if not prueba:
        return ALTA_RESULTADO_PRIMERO_EN_PRODUCCION
    if prueba != "1":
        raise RuntimeError("ALTA_RESULTADO_PRIMERO_PRUEBA solo acepta 1")
    import bases
    if not bases.es_base_de_prueba(entorno.get("DATABASE_URL", "")):
        raise RuntimeError("ALTA_RESULTADO_PRIMERO_PRUEBA solo se acepta con una base de "
                           "prueba (su nombre termina en _test, _integracion o _prueba)")
    return True


ALTA_RESULTADO_PRIMERO = _alta_resultado_primero()


# El código se publica en un repositorio aparte, y hasta que exista ningún texto lo
# da por publicado. `EXPE_CODIGO_PUBLICADO=1` lo prende, con la dirección del
# repositorio en `EXPE_CODIGO_URL`; sin ella no arranca, para no publicar un enlace roto.
def _codigo_publicado(entorno=os.environ):
    """La dirección del repositorio público, o None mientras el código no está publicado."""
    valor = entorno.get("EXPE_CODIGO_PUBLICADO", "")
    if not valor:
        return None
    if valor != "1":
        raise RuntimeError("EXPE_CODIGO_PUBLICADO solo acepta 1")
    url = entorno.get("EXPE_CODIGO_URL", "")
    if not url.startswith("https://"):
        raise RuntimeError("EXPE_CODIGO_PUBLICADO=1 pide EXPE_CODIGO_URL con la dirección https del repositorio")
    return url


CODIGO_URL = _codigo_publicado()

# Consultas al poder judicial sin cuenta, por hora y para todo el sistema.
# Estimados y chicos a propósito: el resumen dice el pico de cada día, y es más
# fácil subirlos con un número que bajarlos después de un abuso. El cupo es propio
# y no se resta de `MAX_CONSULTAS_PJ_HORA`: quien no dejó un correo no puede dejar
# sin consulta al bot. Son dos cupos para que quien cosecha nombres de edictos no
# deje sin búsqueda a quien busca su expediente; el de expediente es más alto
# porque no muestra carátula ni nombres (R1).
MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA = 200
MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA = 20
# Y un tope por IP, en la base para que valga igual con dos procesos y sobreviva
# un reinicio. Se guarda una huella de la IP con el día adentro, y se borra con los
# demás contadores. Diez por hora: detrás de una IP puede haber una
# familia, una oficina, un estudio o una red de celular que la comparte, y cada uno
# busca lo suyo. El tope global de arriba y el del Poder Judicial no cambian.
MAX_CONSULTAS_SIN_CUENTA_IP_HORA = 10
# Toda búsqueda por nombre que devuelve resultados en el request tiene un tope
# global por día que no depende de la cuenta ni de la IP, además de los de R8: los
# de arriba se evaden con más conexiones y este no. Cien por día es una cosecha de
# cien nombres como mucho. Estimado, sin datos de uso.
MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA = 100
# Llegar a ese número avisa (un aviso crítico por día) y no corta: el corte es este
# fusible, el triple. Así una cosecha no deja sin búsqueda a todos sin que nadie
# se entere. Estimado.
MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA = 300
# Por conexión: 3 nombres por día por IP o por bloque /64 de IPv6. Quien busca el
# nombre de un familiar busca uno, a veces dos; tres es el margen de una oficina chica.
MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_IP_DIA = 3

# El registro de ataques a la búsqueda por nombre, excepción a R8. Una conexión
# (IP, o bloque /64) queda marcada cuando choca contra un tope de la búsqueda sin
# cuenta o manda pruebas de trabajo inválidas de forma repetida; desde entonces y
# por `ATAQUES_MARCA_HORAS` se guarda cada pedido suyo. Quien no choca, no deja nada.
ATAQUES_MARCA_HORAS = 24
ATAQUES_PRUEBAS_INVALIDAS_UMBRAL = 5  # Estimado: pruebas inválidas o reusadas de una misma conexión dentro de ATAQUES_PRUEBAS_VENTANA_MINUTOS
ATAQUES_PRUEBAS_VENTANA_MINUTOS = 60
ATAQUES_DIAS_DE_VIDA = 90  # Se borra en mantenimiento, salvo las filas marcadas «denuncia»
# Tres plazos que afirma /privacidad y viven fuera de python, cada uno con el test
# que los compara con su origen.
DIAS_COPIAS_SEGURIDAD = 15  # `despliegue/podar_respaldos.sh`
DIAS_REGISTROS_SERVIDOR = 30  # `despliegue/journald/expe.conf` (`MaxRetentionSec=30day`)
DIAS_HABILES_RESPUESTA_DATOS = 5  # Ley 18.331, arts. 14 (acceso) y 15 (rectificación y supresión): «cinco días hábiles», leído en IMPO 

# El conteo de fórmulas y palabras del lenguaje judicial, sin nombres y sin guardar el caso.
# Del texto de una fórmula no se guarda nada, en ninguna fuente: solo huella y conteo.
LENGUAJE_TOP = 50  # Cuántas palabras y cuántas fórmulas salen en el reporte semanal por fuente


def _lenguaje_activo(entorno=os.environ):
    """El interruptor del conteo del lenguaje: apagado por defecto, `LENGUAJE_ACTIVO=1` lo
    prende. Es de producción, así que no exige una base de prueba. Apagado, ninguna de las
    tres fuentes (edictos, movimientos, decretos) cuenta nada."""
    valor = entorno.get("LENGUAJE_ACTIVO")
    if not valor:
        return False
    if valor != "1":
        raise RuntimeError("LENGUAJE_ACTIVO solo acepta 1")
    return True


LENGUAJE_ACTIVO = _lenguaje_activo()


# El resumen en lenguaje llano (`llano_ia`), que manda el texto de una resolución a la
# API de Anthropic cuando la persona aprieta «¿Querés que te lo expliquemos?». Apagado por defecto; `EXPE_LLANO_IA=1`
# lo prende, en el banco o en producción, sin pedir el Poder Judicial inventado. La clave
# (`ANTHROPIC_API_KEY`, en producción de `/etc/expe/env`) la exige la web al arrancar (`llano_ia.exigir_clave`) y no
# esta función: este módulo lo importan el worker y el sender, y una clave que falta no puede frenar un aviso.
def _llano_ia_activo(entorno=os.environ):
    """Si el resumen en lenguaje llano está prendido: `EXPE_LLANO_IA=1`. Cualquier otro valor no arranca."""
    valor = entorno.get("EXPE_LLANO_IA", "")
    if valor == "":
        return False
    if valor != "1":
        raise RuntimeError("EXPE_LLANO_IA solo acepta 1")
    return True


LLANO_IA_ACTIVO = _llano_ia_activo()
# Lo que se sella tiene techo, para que una conexión marcada no pueda llenar la tabla.
ATAQUES_MAX_BYTES_SOBRE = 8192
ATAQUES_MAX_FILAS_MARCA = 200  # Pedidos guardados por conexión (o subred) dentro de su ventana de marca
# El tope global del día no mira a quién lo gasta: agotado, cada conexión honesta
# choca contra él, y marcarlas guardaría nombres de gente que no atacó nada.
# Apagado; prenderlo es cambiar este valor.
ATAQUES_MARCA_POR_TOPE_GLOBAL = False
# Lo mismo para el cupo por hora: choca contra él quien llega cuando el sistema ya
# gastó la hora, no quien abusa. Apagado. El tope por IP del día sí marca.
ATAQUES_MARCA_POR_CUPO_HORA = False

# La pregunta de /faqs que nombra la tesis «El derecho a comprender» y a su autora. Apagada hasta que se le avise a la
# autora: es nombrarla en una página pública. Prenderla es cambiar este valor.
TESIS_EN_FAQ = False
ATAQUES_CLAVE_PUBLICA = os.environ.get("ATAQUES_CLAVE_PUBLICA_ARCHIVO", "/etc/expe/ataques.pub")

# El registro corto: la IP de toda búsqueda sin cuenta, sin el nombre, 48 horas, y
# 90 días si salta una alerta.
HORAS_REGISTRO_BUSQUEDAS = 48
# La alerta del día: más de este número de búsquedas por nombre sin cuenta. Sin
# datos de uso: se ajusta con lo que se vea.
MODO_REGISTRO_BUSQUEDAS_DIA = 30
# Una subred (/24 en IPv4, /48 en IPv6) se marca al pasar este número de búsquedas
# en el día. Bastante más alto que el tope por conexión, porque una red de celular
# o una oficina comparten subred con mucha gente honesta. Solo registra, no corta.
# Estimado.
MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA = 40
# La dificultad de la prueba de trabajo de la búsqueda por nombre sin cuenta
# (`prueba_de_trabajo.py`): cada bit duplica el trabajo, y 15 bits son unos 33.000
# intentos, poco tiempo en un Android de gama baja emulado.
# Subirlo encarece a quien recorre nombres y a quien busca el suyo. Falta medirlo
# en un teléfono real.
PRUEBA_TRABAJO_BITS = 15
# Cuánto vive un desafío: escribir un nombre y mandar, con margen para una pestaña
# abierta un rato.
PRUEBA_TRABAJO_VENCE_SEGUNDOS = 1800

# El formulario de contacto (`web/contacto.py`): cada mensaje es un correo a la
# dirección fija de `direcciones.py`. Por conexión y por día, una persona no pasa
# de uno o dos; tres deja margen para un error. Estimado.
MAX_CONTACTOS_IP_DIA = 3
# En total por día, contra un programa repartido en muchas IP. Pasado, la página
# dice que no puede recibir mensajes y da la dirección de contacto. Estimado.
MAX_CONTACTOS_DIA = 30
# Cuánto vive la ficha de la suma: lo que tarda alguien en escribir un mensaje, con margen para una pestaña abierta un rato.
SUMA_VENCE_SEGUNDOS = 3600
# Largo máximo de cada campo, en caracteres. El comentario es el único largo:
# puede traer el relato de un caso.
CONTACTO_LARGO_NOMBRE = 120
CONTACTO_LARGO_CORREO = 254
CONTACTO_LARGO_CELULAR = 40
CONTACTO_LARGO_COMENTARIO = 3000

# El techo de los PDF de edictos, muy por encima de lo que publica la fuente:
# lo que los pasa es una fuente degradada o hostil, y
# se trata como una publicación no leída (se reintenta, con el log de la clase).
MAX_BYTES_PDF_EDICTO = 32 * 1024 * 1024
MAX_PAGINAS_PDF_EDICTO = 2000
# El techo de memoria virtual del proceso que extrae el texto, en Linux
# (`RLIMIT_AS`): una bomba de descompresión termina en `MemoryError`, que quien lee
# atrapa, y no en un SIGKILL sobre el worker. 2 GiB es el doble de lo que esas
# bombas necesitan. Sin medir en el servidor: en macOS `RLIMIT_AS` no se aplica.
MAX_MEMORIA_EXTRACCION_PDF = 2 * 1024 * 1024 * 1024
# Cuánto puede tardar el hijo antes de darlo por colgado.
SEGUNDOS_MAX_EXTRACCION_PDF = 300

# El bot público. Prendido: la portada ofrece Telegram, y con `ALTA_WEB_ACTIVA` apagada es la única puerta
# (`PORTADA_POR_AHORA`). Un solo interruptor para los dos lugares que lo enlazan (la portada y «¿Tengo que crear una
# cuenta?»), para que la página no ofrezca por un lado lo que niega por el otro. Dejar de anunciarlo es volver al
# `return False` de abajo. La puerta de prueba, `BOT_PUBLICO_PRUEBA=1`, sigue exigiendo una base de prueba.
def _bot_publico(entorno=os.environ):
    """Si el bot se anuncia: sí. La variable de prueba sigue exigiendo una base de prueba."""
    prueba = entorno.get("BOT_PUBLICO_PRUEBA")
    if not prueba:
        return True
    if prueba != "1":
        raise RuntimeError("BOT_PUBLICO_PRUEBA solo acepta 1")
    import bases
    if not bases.es_base_de_prueba(entorno.get("DATABASE_URL", "")):
        raise RuntimeError("BOT_PUBLICO_PRUEBA solo se acepta con una base de "
                           "prueba (su nombre termina en _test, _integracion o _prueba)")
    return True


BOT_PUBLICO = _bot_publico()


# El usuario del bot al que enlaza la web. En el banco, `BOT_USUARIO_PRUEBA` pone
# el del bot de prueba, para que el botón no abra el de producción. Exige una base
# de prueba y un usuario de Telegram bien formado, porque termina en una dirección.
BOT_USUARIO_PRODUCCION = "ExpeUYbot"


def _bot_usuario(entorno=os.environ):
    """El usuario de Telegram del bot al que enlaza la web. En el banco, con la variable de prueba."""
    prueba = entorno.get("BOT_USUARIO_PRUEBA")
    if not prueba:
        return BOT_USUARIO_PRODUCCION
    import re
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,30}bot", prueba):
        raise RuntimeError("BOT_USUARIO_PRUEBA tiene que ser un usuario de Telegram (letras, números y guion bajo, y terminar en bot)")
    import bases
    if not bases.es_base_de_prueba(entorno.get("DATABASE_URL", "")):
        raise RuntimeError("BOT_USUARIO_PRUEBA solo se acepta con una base de "
                           "prueba (su nombre termina en _test, _integracion o _prueba)")
    return prueba


BOT_USUARIO = _bot_usuario()


# Las puertas que llevan al bot con un `start`. Lista cerrada; cualquier otro valor
# se cuenta como `otro` y no rompe nada.
ORIGENES_START = ("portada", "expediente", "edictos")
# `expediente` y `edictos` son las dos páginas de acción (`/alta`,
# `/edictos/alta`) que ofrecen «Por Telegram». Son el nombre de una puerta, nunca
# un dato de nadie (R8): `start=edictos` hace lo de `/edictos` y
# `start=expediente` deja al bot pidiendo el número.


# La clave de indexnow. Es pública por diseño: el protocolo la pide servida en
# `/<clave>.txt` para que el buscador compruebe que el sitio es de quien avisa.
INDEXNOW_CLAVE = "7db36d38a434bc82d5ecde405667c2c4"


"""
Contadores diarios agregados.

Una fila por día y por clave, con un número. **No guardan de quién, ni de qué
expediente, ni texto libre de nadie.** Sirven para revisar plazos y umbrales
con datos en vez de con intuición, y para la conversación con los consultorios
de Facultad.

Están en la raíz y no adentro de un proceso porque los escriben varios
procesos: el worker, el sender, la web y el barrido. Duplicar las claves sería
tener un nombre distinto por proceso para lo mismo en cuanto alguien toque uno.
"""
from datetime import timedelta

import politicas

# Altas web
ALTAS_PEDIDAS = "altas_pedidas"
ALTAS_CONFIRMADAS = "altas_confirmadas"
ALTAS_VENCIDAS = "altas_vencidas"
# Movimientos nuevos que vio el alta de un expediente que otra persona ya
# seguía. Se guardan por el camino del worker (`chequeo.incorporar`) y se le
# avisan a quien ya lo seguía, no a quien se da de alta.
ALTA_MOVIMIENTOS_NUEVOS = "alta_movimientos_nuevos"
# Ese camino falló. El alta se hizo igual, sin guardar lo nuevo: queda
# para el worker, que lo avisa en su corrida (también a quien se acaba de dar de
# alta, que ya lo vio). Es el modo degradado, y el resumen lo alerta.
ALTA_NOVEDADES_FALLIDAS = "alta_novedades_fallidas"

# Bajas, separadas por camino: dicen cosas distintas. Por comando es alguien
# que está usando el bot; por link es alguien que llegó desde un aviso.
BAJAS_COMANDO = "bajas_comando"
BAJAS_LINK = "bajas_link"
# Borrar todo desde el correo: cuántos pidieron el correo que confirma y
# cuántos confirmaron. Van separados: un pedido sin confirmación es alguien que
# se arrepintió, o un correo que no llegó, y el cociente dice cuál pesa más.
BORRAR_PEDIDOS = "borrar_pedidos"
BORRADOS_CORREO = "borrados_correo"
# Tercera clase de baja: la automática por inactividad. Va aparte porque no la
# pidió nadie, y mezclarla con las otras dos haría creer que la gente se está
# yendo cuando en realidad estamos limpiando expedientes quietos.
BAJAS_INACTIVIDAD = "bajas_inactividad"

# Interés en consultar con un abogado. Es medición, no servicio.
CONSULTAS_PEDIDAS = "consultas_pedidas"

# La cobertura del glosario: cuántos decretos se abrieron con su texto, en
# cuántos el glosario resaltó al menos un término y cuántos términos resaltó en
# total. Agregado por día: NINGUNA palabra y ningún dato de qué decreto fue (R2).
# No se registran los términos que no conocemos.
# CUENTA APERTURAS, no decretos distintos: abrir la misma página dos veces cuenta
# dos, porque saber cuál se abrió es guardar qué decreto fue. Y solo cuentan los
# decretos cuyo texto llegó: uno reservado o que el Poder Judicial no contestó no
# tiene texto que cubrir, y contarlo bajaría la cobertura sin que el glosario
# tenga nada que ver.
GLOSARIO_DECRETOS_ABIERTOS = "glosario_decretos_abiertos"
GLOSARIO_DECRETOS_CON_TERMINOS = "glosario_decretos_con_terminos"
GLOSARIO_TERMINOS = "glosario_terminos"

# Contra la automatización: consultas al PJ que inició una persona,
# y cuántas quedaron afuera por cada tope. Agregados, sin de quién ni de qué
# expediente.
CONSULTAS_DE_PERSONAS = "consultas_de_personas"
# Consultas de una persona (número en el bot, búsqueda del alta) que trajeron
# movimientos con una fecha que no leemos. En pantalla la línea se omite; acá
# se cuenta, porque es el WS devolviendo algo que no entendemos.
CONSULTAS_CON_FECHAS_ILEGIBLES = "consultas_con_fechas_ilegibles"
TOPE_CONSULTAS_GLOBAL = "tope_consultas_global"
TOPE_CONSULTAS_USUARIO = "tope_consultas_usuario"
# Las consultas SIN CUENTA del alta por web («resultado primero»), y las que quedaron afuera por el tope de la IP o por
# el cupo propio. Agregados por día: ni el número buscado, ni la IP, ni el resultado.
CONSULTAS_SIN_CUENTA = "consultas_sin_cuenta"
TOPE_SIN_CUENTA_IP = "tope_sin_cuenta_ip"
TOPE_SIN_CUENTA = "tope_sin_cuenta"
# El tope global por día de la búsqueda por nombre sin cuenta (no depende de la cuenta ni de la IP). Agregado: ni nombre ni IP.
TOPE_BUSQUEDA_NOMBRE_DIA = "tope_busqueda_nombre_dia"
# El tope diario por conexión (IP o bloque /64) de la búsqueda por nombre, y las veces que el día llegó al número de AVISO del tope global (una
# por día como mucho: el aviso crítico sale una sola vez). Agregados: ni nombre ni IP.
TOPE_BUSQUEDA_NOMBRE_IP_DIA = "tope_busqueda_nombre_ip_dia"
BUSQUEDA_NOMBRE_TECHO_AVISADO = "busqueda_nombre_techo_avisado"
ATAQUE_REGISTRADO = "ataque_registrado"  # Un pedido de una conexión marcada, guardado
ATAQUE_CONEXION_MARCADA = "ataque_conexion_marcada"  # Una conexión pasó a marcada
ATAQUE_SIN_CLAVE = "ataque_sin_clave"  # Había que registrar y no hay clave pública: NO se guardó nada
ATAQUE_NO_GRABADO = "ataque_no_grabado"  # Había que registrar y la inserción FALLÓ (o el tope de filas la cortó)
ATAQUE_SUBRED_MARCADA = "ataque_subred_marcada"  # Una subred pasó el umbral del día y quedó marcada
REGISTRO_NO_GRABADO = "registro_no_grabado"  # la IP de una búsqueda NO se pudo guardar (migración sin aplicar, sin permisos, base caída)
REGISTRO_ALERTA_NO_GRABADA = "registro_alerta_no_grabada"  # saltó una alerta y las filas no pasaron a 90 días
EDICTOS_IUES_FALLIDOS = "edictos_iues_fallidos"  # el camino de edictos por expediente levantó y la tanda siguió sin él
REGISTRO_ALERTA = "registro_alerta"  # Saltó una alerta y las filas de las últimas 48 horas pasaron a 90 días
# Las búsquedas por nombre que llegaron SIN una prueba de trabajo válida (sin JavaScript, vencida, inválida o repetida). Agregado: nada de lo buscado.
PRUEBA_TRABAJO_RECHAZADA = "prueba_trabajo_rechazada"
# Los mails de la web con tope global, y las altas que frenaron el campo trampa
# o el tiempo mínimo del formulario.
TOPE_MAILS_VERIFICACION = "tope_mails_verificacion"
TOPE_MAILS_RENOVACION = "tope_mails_renovacion"
# Las altas frenadas, por filtro: un contador por filtro separa un programa de
# una persona rápida o de un autocompletado, que es lo que decide si se afloja
# el tiempo mínimo.
ALTAS_FRENADAS_TRAMPA = "altas_frenadas_trampa"
ALTAS_FRENADAS_SIN_HORA = "altas_frenadas_sin_hora"
ALTAS_FRENADAS_RAPIDO = "altas_frenadas_rapido"

# El formulario de contacto: los enviados y los rechazos, uno por filtro. Solo la clave y el día: nada de lo escrito, ni la
# IP, ni la huella. El motivo de la suma es el que devuelve `suma_firmada.verificar`, de una lista cerrada. No cuenta los
# errores de los campos ni el límite por hora en memoria.
CONTACTO_ENVIADOS = "contacto_enviados"
CONTACTO_FRENADO_TRAMPA = "contacto_frenado_trampa"
CONTACTO_FRENADO_SIN_HORA = "contacto_frenado_sin_hora"
CONTACTO_FRENADO_RAPIDO = "contacto_frenado_rapido"
PREFIJO_CONTACTO_FRENADO_SUMA = "contacto_frenado_suma:"
CONTACTO_FRENADO_PRUEBA = "contacto_frenado_prueba_trabajo"
CONTACTO_FRENADO_TOPE_IP = "contacto_frenado_tope_conexion"
CONTACTO_FRENADO_TOPE_DIA = "contacto_frenado_tope_dia"


def contacto_frenado_suma(motivo):
    import suma_firmada
    if motivo not in (suma_firmada.FALTA, suma_firmada.INVALIDA, suma_firmada.VENCIDA,
                      suma_firmada.USADA, suma_firmada.INCORRECTA):
        raise ValueError(f"motivo de la suma desconocido: {motivo!r}")
    return f"{PREFIJO_CONTACTO_FRENADO_SUMA}{motivo}"


# Capacidad: cuánto tardan las corridas del worker, cuántas
# corridas del sender dejaron cola, y el mensaje más lento del bot. Sin de
# quién ni de qué expediente.
WORKER_MS = "worker_ms"
# Corridas del worker que dejaron expedientes para la siguiente por el tope.
WORKER_CORRIDAS_INCOMPLETAS = "worker_corridas_incompletas"
SENDER_CORRIDAS_CON_COLA = "sender_corridas_con_cola"
# Los envíos por CORREO que SES no aceptó en el momento, de las tres colas del sender (avisos, edictos y recordatorios de
# audiencia; un error de la API: credenciales, cuota, red,
# rechazo). No son rebotes —esos llegan después por SNS— y el resumen cuenta el envío como fallido o a reintentar,
# pero sin separar el canal ni avisar. Una cuenta de SES que deja de mandar es mudez total, así que se cuenta aparte.
SES_FALLAS_API = "ses_fallas_api"
# Los rebotes permanentes y las quejas que SES avisó por SNS después de aceptar el correo (`web/ses.py`), una por
# dirección. Solo el número: ninguna dirección.
SES_REBOTES_SNS = "ses_rebotes_sns"
SES_QUEJAS_SNS = "ses_quejas_sns"
# Un decreto que convoca con fecha y SIN hora. Un juez no cita sin hora, así que es un error de tipeo del
# Poder Judicial y es una alarma: el resumen la muestra cuando es mayor que 0. Nunca la IUE ni el texto.
AUDIENCIA_SIN_HORA = "audiencia_sin_hora"
# Los recordatorios de audiencia que la persona pidió. Salieron, o se les pasó la hora y se borraron sin mandar (alerta en el resumen). Agregados: ninguna IUE ni alias.
RECORDATORIOS_AUDIENCIA_ENVIADOS = "recordatorios_audiencia_enviados"
RECORDATORIOS_AUDIENCIA_VENCIDOS = "recordatorios_audiencia_vencidos"
# Los envíos que pide la persona y que se intentan en el acto. «En el acto»
# son los que salieron; «a la cola», los que no se pudieron despachar ahí (otro
# canal, el correo sin configurar, el sender ya lo tomó) o volvieron por un fallo
# blando. Los fallidos y los descartados ya los cuenta el resumen por `envios`.
ENVIOS_EN_EL_ACTO = "envios_en_el_acto"
ENVIOS_EN_EL_ACTO_A_LA_COLA = "envios_en_el_acto_a_la_cola"
BOT_MENSAJE_MS_MAXIMO = "bot_mensaje_ms_maximo"
# La espera REAL de la persona: desde que escribió (la fecha que pone Telegram)
# hasta que el bot empezó a atenderla. Incluye la fila, que el mensaje más
# lento no ve. Telegram da la fecha en segundos enteros: puede sobrar hasta uno.
BOT_ESPERA_MS_MAXIMO = "bot_espera_ms_maximo"
# Cuántas veces se abrió el corte automático de las consultas al PJ.
BOT_CORTES_PJ = "bot_cortes_pj"
# La hora (segundos desde 1970) del último `getUpdates` que Telegram contestó. Es una marca y no un conteo: se lee con
# `ultimo`, y es lo que mira el vigía para saber que el bot sigue recibiendo.
BOT_ULTIMO_GETUPDATES = "bot_ultimo_getupdates"
# La API de Anthropic, para el vigía. Marcas y no conteos (se leen con `ultimo`): la hora (segundos desde 1970)
# de la última respuesta buena, y de la última falla de cuenta por tipo (`llano_ia.CREDITO`, `CLAVE`, `LIMITE`). Nada
# del pedido ni de qué expediente (R2).
LLANO_API_ULTIMO_OK = "llano_api_ultimo_ok"
PREFIJO_LLANO_API_FALLA = "llano_api_ultima_falla:"


def llano_api_falla(cuenta):
    return f"{PREFIJO_LLANO_API_FALLA}{cuenta}"

# Mensajes que telegram rechazó por el formato, y salieron sin marcas
# Todo va como HTML con lo que viene de datos escapado, así que no
# debería pasar: si pasa, algo armó HTML roto, y la persona recibió el texto sin
# negritas en vez de nada.
TELEGRAM_SIN_FORMATO = "telegram_sin_formato"

# Reintentos por corte de red al escribirle a telegram. No
# es un error: el mensaje salió. Lo que dice es que la red estuvo
# intermitente, y ese número sube ANTES de que alguien se quede sin un aviso,
# que es lo único que lo hace valer. Cero es el caso normal.
TELEGRAM_REINTENTOS_RED = "telegram_reintentos_red"

# Reintentos por una respuesta transitoria de telegram, una clave por código
# Los reintentos esconden las fallas: un bucle que aguanta no deja rastro. Así que se cuentan,
# y el resumen los dice aunque estén en cero.
# Por código y no en un solo número: «hubo 30 reintentos» no distingue una tarde
# mala de Telegram —sus 5xx— de algo nuestro que empezó a pedir de más —un 429
# sostenido—, y son dos cosas que se arreglan en lados distintos.
PREFIJO_TELEGRAM_TRANSITORIOS = "telegram_reintentos_transitorios:"


# Cuánta gente pide que le expliquemos un movimiento. R3
# decide el resumen con IA cuando sepamos el volumen real de pedidos, y este es
# ese número: se mide desde el primer día sin generar ninguna explicación.
# Por pantalla y no en un solo número, aunque hoy haya una sola: si mañana el
# botón va también al bot o a la ficha, el número de hoy sigue significando lo
# mismo. Lo que NUNCA lleva es el expediente (R2).
# Lo que este número no es: gente. Cuenta pedidos, así que una persona que
# aprieta cinco veces son cinco. Lo acota el límite general de la web por token,
# y no se guarda quién apretó a propósito, así que no hay forma de deduplicar
# sin construir justo el dato que no se guarda: quién pidió qué.
PREFIJO_EXPLICACION_PEDIDA = "explicacion_pedida:"


def explicacion_pedida(pantalla):
    return f"{PREFIJO_EXPLICACION_PEDIDA}{pantalla}"


# El resumen en lenguaje llano, por día y por cómo terminó cada pedido: `ok`, `no_se_entiende`, `sin_pedido`
# (no había parte resolutiva que mandar), `descartado` (la verificación lo frenó) y `fallo` (la API no contestó). La
# suma es la de pedidos; `descartado` es la de descartes. El estado sale de la lista cerrada de `llano_ia`, nunca del
# texto: ni la resolución, ni el resumen, ni el motivo del descarte, ni de qué expediente (R2). `ok` es el resumen
# entero; `parcial`, el que dejó puntos sin explicar, y cuántos se suman aparte en `LLANO_PUNTOS_SIN_EXPLICAR` (sin el
# prefijo, para que la suma de los estados siga siendo la de pedidos).
PREFIJO_LLANO_IA = "llano_ia:"
LLANO_PARCIAL = "parcial"
LLANO_PUNTOS_SIN_EXPLICAR = "llano_puntos_sin_explicar"


def _estados_llano_ia():
    import llano_ia
    return (llano_ia.OK, llano_ia.NO_ENTENDIBLE, llano_ia.SIN_PEDIDO, llano_ia.DESCARTADO, llano_ia.FALLO, LLANO_PARCIAL)


def llano_ia_resultado(estado):
    if estado not in _estados_llano_ia():
        raise ValueError(f"estado de llano_ia desconocido: {estado!r}")
    return f"{PREFIJO_LLANO_IA}{estado}"


# «¿Se entendió?» debajo del resumen. Un contador por versión del prompt y por respuesta,
# sin texto, resolución, expediente ni persona (R2). La versión sale de `llano_ia.VERSION_PROMPT` (hasta el primer
# espacio: «b959-8») y la respuesta de la lista cerrada `ENTENDIO_RESPUESTAS`; ninguna sale de lo que mande el navegador.
PREFIJO_LLANO_ENTENDIO = "llano_entendio:"
ENTENDIO_RESPUESTAS = ("si", "no")


def llano_entendio(respuesta):
    import llano_ia
    if respuesta not in ENTENDIO_RESPUESTAS:
        raise ValueError(f"respuesta de «¿Se entendió?» desconocida: {respuesta!r}")
    return f"{PREFIJO_LLANO_ENTENDIO}{llano_ia.VERSION_PROMPT.split()[0]}:{respuesta}"


# Por qué puerta entró alguien al bot. El `start` del enlace de Telegram
# es el nombre de la puerta —la portada—, no un dato de nadie. Va como agregado
# del día por origen, sin ninguna fila por persona. Un origen que no es de la
# lista cerrada (`politicas.ORIGENES_START`) se cuenta como `otro`: la clave
# nunca sale de lo que escribió alguien, así que no hay claves arbitrarias.
PREFIJO_ENTRADA_ORIGEN = "entrada_origen:"
ORIGEN_OTRO = "otro"


def entrada_origen(origen):
    return f"{PREFIJO_ENTRADA_ORIGEN}{origen}"


def telegram_reintento_transitorio(codigo):
    """La clave del contador de un código concreto. Sin el código no se puede
    saber de quién es el problema, que es todo el punto de contarlos."""
    return f"{PREFIJO_TELEGRAM_TRANSITORIOS}{codigo}"

# Salud del worker contra el WS del PJ.
#
# CORRIDAS_WORKER es la que distingue "corrió y no encontró nada" de "no
# corrió". Sin ella son la misma fila de ceros en el resumen, y las dos cosas
# son opuestas: la primera es un día tranquilo y la segunda es que el timer no
# disparó y nadie se enteró. Se cuenta al empezar la corrida, no
# al terminarla: una corrida que arranca y se cae igual arrancó, y taparlo
# haría que un worker que revienta se vea como un worker que no estaba
# programado.
CORRIDAS_WORKER = "corridas_worker"
# Solo el worker, sin las lecturas que pide una persona (bot y página): los
# segundos por expediente del resumen se dividen por `WORKER_MS`, que es solo
# del worker.
EXPEDIENTES_CHEQUEADOS = "expedientes_chequeados"
# Las consultas al PJ que hace una lectura pedida por una persona.
LECTURAS_PJ = "lecturas_pj"
# Los pedidos al PJ de verdad, contados donde se hacen: el worker, las
# lecturas, el número en el bot, la búsqueda del alta y el texto de cada
# decreto, con las variantes del número incluidas. Es la línea "consultas al PJ"
# del resumen: EXPEDIENTES_CHEQUEADOS deja afuera todo eso.
PEDIDOS_PJ = "pedidos_pj"
# Cada cuántas horas rechequeó el worker ese día (`politicas.HORAS_ENTRE_CHEQUEOS`).
WORKER_HORAS = "worker_horas"
FALLOS_WS = "fallos_ws"
# Consultas que volvieron sin datos: reserva, desaparición, o un estado que no
# conocemos. Sin ella, que el PJ cambie una cadena
# apaga los avisos y no se ve en ningún lado.
# Solo la escribe el worker: la proporción del resumen es por corrida.
SIN_DATOS = "sin_datos"
ESTADOS_DESCONOCIDOS = "estados_desconocidos"

# La brecha entre lo que el ws devuelve y lo que guardamos, en dos claves. Las
# dos son el MÁXIMO del día de lo que tuvo el padrón en una corrida del worker,
# así que crecen con el PJ y no con la cadencia.
# REPETIDOS: el mismo tipo, decreto y sede DOS VECES el mismo día. Se guardan
# las dos, y esto las cuenta.
MOVIMIENTOS_REPETIDOS_MAX = "movimientos_repetidos_max"
# SIN FECHA: la fecha no se pudo leer. No se guardan ni se avisan.
MOVIMIENTOS_SIN_FECHA_MAX = "movimientos_sin_fecha_max"

# Movimientos con el campo `vencimiento` no vacío. Viene vacío en todo lo
# medido, y de ahí sale que "el sistema no dice de quién es un plazo". Si
# empieza a llegar, cambia el producto.
# Máximo por corrida, por lo mismo que la brecha.
CON_VENCIMIENTO_MAX = "con_vencimiento_max"
# Días hábiles en los que no se movió NINGÚN expediente del padrón. Es la
# señal de que puede haber una feria extraordinaria que el calendario no tiene
# (`anomalia.py`). Mientras esté marcada, la página no muestra el número de
# días hábiles.
ANOMALIA_CALENDARIO = "anomalia_calendario"
DESAPARICIONES = "desapariciones"

# El archivo de edictos (R8): cada día es uno de tres, según lo que
# contestó el Poder Judicial. Solo el tercero es un hueco.
EDICTOS_LEIDAS = "edictos_leidas"
EDICTOS_SIN_PUBLICACION = "edictos_sin_publicacion"
EDICTOS_NO_LEIDAS = "edictos_no_leidas"
# Los dos controles, que no deciden nada: un salto de número entre dos leídas, y
# el calendario (hay publicación en días de feria).
EDICTOS_PUBLICACIONES_PERDIDAS = "edictos_publicaciones_perdidas"
EDICTOS_HABIL_SIN_PUBLICACION = "edictos_habil_sin_publicacion"
EDICTOS_INHABIL_CON_PUBLICACION = "edictos_inhabil_con_publicacion"
# Imágenes con forma de título de grupo que no son de ningún tipo conocido, en
# las publicaciones que se bajaron: ese grupo sale sin tipo.
EDICTOS_TITULOS_DESCONOCIDOS = "edictos_titulos_desconocidos"
# Cuántas entradas tienen corte de firma y cuántas no, por publicación bajada
# Importa por dos cosas: la
# página no muestra el texto de una entrada sin corte, y la BÚSQUEDA
# de esas entradas mira también la firma, o sea que el nombre de quien despacha
# el edicto vuelve a coincidir. Si la proporción se mueve, cambió la forma de
# las firmas y hay que mirarla.
EDICTOS_ENTRADAS = "edictos_entradas"
EDICTOS_SIN_CORTE_FIRMA = "edictos_sin_corte_firma"
# LA TANDA. Los rastreos postergados se cuentan por motivo, separados: el tope
# global (R8) es lo único que hace visible un abuso repartido en
# cuentas, y no se puede mezclar con un archivo que todavía no está completo.
EDICTOS_RASTREOS_HECHOS = "edictos_rastreos_hechos"
EDICTOS_RASTREOS_POR_TOPE = "edictos_rastreos_por_tope"
EDICTOS_RASTREOS_SIN_ARCHIVO = "edictos_rastreos_sin_archivo"
EDICTOS_SEGUIMIENTOS_SIN_DESTINO = "edictos_seguimientos_sin_destino"
# Cuántos avisos de demora salieron: a cuántas personas
# les dijimos que todavía no pudimos buscar. Va aparte de "esperando el archivo",
# que es cuántas esperan: una espera sin aviso y una espera avisada son dos
# hechos distintos, y un solo contador para los dos no los separa.
EDICTOS_AVISOS_DEMORA = "edictos_avisos_demora"
# Las búsquedas al pedirlas que fallaron: el timer de cada
# minuto las cuenta, y con `politicas.MAX_FALLAS_RASTREOS_DIA` deja de intentar
# hasta el día siguiente. Una falla ahí es un rastreo que no se resolvió con el
# archivo completo, o una excepción: nunca un rastreo postergado por el tope.
EDICTOS_RASTREOS_FALLIDOS = "edictos_rastreos_fallidos"
# Un derivado que está en el archivo y no se pudo leer.
# **Se alerta desde el primero**: un error que solo se loguea en cada búsqueda
# no lo levanta ningún instrumento, y la búsqueda por nombre puede devolver casi
# nada durante días sin que nada lo diga. Va APARTE de `EDICTOS_NO_LEIDAS`, que es el día
# que el Poder Judicial no nos dio: ése es un hueco de la fuente y éste es un
# archivo inconsistente nuestro, y un solo contador para los dos no los separa.
EDICTOS_LECTURA_FALLIDA = "edictos_lectura_fallida"
# Cuántas palabras del vocabulario y cuántas fórmulas se contaron en el día (sumas, sin nada del caso).
LENGUAJE_PALABRAS = "lenguaje_palabras"
LENGUAJE_FORMULAS = "lenguaje_formulas"
# El camino por IUE, aparte del de nombre: el de nombre espera el tope del día y
# este no tiene tope, así que un contador para los dos no los separa. Y sin la
# cuenta, un día sin avisos y un día en que el camino no corrió dan cero los dos.
EDICTOS_IUE_RASTREOS = "edictos_iue_rastreos"
EDICTOS_IUE_AVISOS = "edictos_iue_avisos"
# Cuántos esperan que el archivo cubra los doce meses: su búsqueda hacia atrás
# no se hizo, y el aviso que la marcaría como hecha tampoco salió.
EDICTOS_IUE_SIN_ARCHIVO = "edictos_iue_sin_archivo"
# Apariciones nuevas de un edicto que ya avisamos. Se suman a
# su aviso y NO mandan ningún mensaje, así que sin contarlas «el edicto siguió
# publicándose» y «no pasó nada» se leen igual. Con un edicto activo son
# unas nueve: si el número es cero muchos días con avisos del día anterior, lo
# que dejó de funcionar es el reparto por huella.
EDICTOS_IUE_APARICIONES = "edictos_iue_apariciones"
# La línea guardada no era la entrada esperada. La página
# cae a la lectura por página, que es la de siempre, así que la persona ve lo
# mismo y más lento: **nada falla, y por eso hay que contarlo**. Lo que
# significa es que el `.pre` se regeneró y las líneas guardadas quedaron viejas,
# que es la única forma en que esto puede pasar. Si sube, hay que correr el
# relleno; si sube para todos, el archivo se regeneró entero.
EDICTOS_LINEA_VIEJA = "edictos_linea_vieja"
# Y la otra mitad: cuántas publicaciones se mostraron leyendo la línea. Sin este
# número, «ninguna línea vieja» y «ninguna línea guardada» se leen igual, y el
# segundo es el de los avisos que no tienen la línea guardada.
EDICTOS_LINEA_USADA = "edictos_linea_usada"
# Que la tanda corrió, y que la bajada de la noche falló antes.
# Sin la primera, un día sin tanda y un día sin coincidencias se leen igual.
EDICTOS_TANDAS_CORRIDAS = "edictos_tandas_corridas"
EDICTOS_BAJADAS_FALLIDAS = "edictos_bajadas_fallidas"
RESERVAS = "reservas"
# La marca de hasta dónde se leyó el listado de circulares.
# Es un estado y no un contador, y vive acá para no agregar una tabla y una
# migración por un entero: el listado no trae fecha, así que sin esta marca no
# hay forma de saber cuáles ya se reportaron. Es un número de circular, que es
# público: no dice nada de nadie.
CIRCULARES_MARCA = "circulares_marca"

# Motivo de aviso -> clave del contador. Se cuentan separados a propósito: son
# causas distintas del mismo silencio, y mezclarlas taparía justo la pregunta
# abierta de si el WS distingue una de otra.
POR_ESTADO = {"desaparicion": DESAPARICIONES, "reserva": RESERVAS}


def maximo(conn, fecha, clave, valor):
    """Se queda con el mayor valor del día, en vez de sumar."""
    conn.execute(
        """
        insert into metricas_diarias (fecha, clave, valor) values (%s, %s, %s)
        on conflict (fecha, clave) do update
           set valor = greatest(metricas_diarias.valor, excluded.valor)
        """,
        (fecha, clave, valor),
    )


def glosario_cobertura(conn, fecha, resaltados):
    """Cuenta la cobertura del glosario de los decretos cuyo texto se mostró.

    `resaltados` trae, por decreto, CUÁNTOS términos distintos resaltó el glosario:
    números y nada más (R2). Una lista vacía no escribe nada, y los ceros tampoco:
    el resumen lee lo que falta como cero. UNA sola definición para la página del
    expediente y la de una resolución.
    """
    if not resaltados:
        return
    contar(conn, fecha, GLOSARIO_DECRETOS_ABIERTOS, len(resaltados))
    con_terminos = sum(1 for n in resaltados if n)
    if con_terminos:
        contar(conn, fecha, GLOSARIO_DECRETOS_CON_TERMINOS, con_terminos)
        contar(conn, fecha, GLOSARIO_TERMINOS, sum(resaltados))


def contar(conn, fecha, clave, cuanto=1):
    conn.execute(
        """
        insert into metricas_diarias (fecha, clave, valor) values (%s, %s, %s)
        on conflict (fecha, clave) do update
           set valor = metricas_diarias.valor + excluded.valor
        """,
        (fecha, clave, cuanto),
    )


# El día en que salió el aviso del cambio de términos (`scripts/avisar_cierre.py --cambio-de-terminos`); el valor
# es a cuántas cuentas llegó. La clave nombra este cambio: el próximo lleva la suya.
TERMINOS_AVISADOS = "terminos_avisados_b1100"


def terminos_rigen_desde(conn):
    """Desde qué día rige el cambio de términos, o None si el aviso no salió: sin aviso no rige."""
    fila = conn.execute("select min(fecha) from metricas_diarias where clave = %s", (TERMINOS_AVISADOS,)).fetchone()
    if not fila or not fila[0]:
        return None
    return fila[0] + timedelta(days=politicas.DIAS_DE_AVISO_DE_TERMINOS)


def ultimo(conn, clave):
    """El valor más alto que esa clave tuvo en cualquier día, o 0.

    Para las claves que llevan un estado y no un conteo del día: lo que
    interesa es el máximo histórico, no el de ayer.
    """
    cur = conn.execute(
        "select coalesce(max(valor), 0) from metricas_diarias where clave = %s",
        (clave,))
    return cur.fetchone()[0]


def del_dia(conn, fecha):
    """Todas las claves de un día, como dict. Las que no se registraron no
    aparecen: el que lee decide si eso es cero o es que no pasó nada."""
    cur = conn.execute(
        "select clave, valor from metricas_diarias where fecha = %s", (fecha,)
    )
    return {clave: valor for clave, valor in cur.fetchall()}

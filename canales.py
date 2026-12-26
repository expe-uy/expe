"""Qué puede hacer una persona por cada canal: una fila por función, con el comando del bot y la página de la web que la
cumplen, o la razón por la que un canal no la tiene.

Cada función se construye y se prueba en un canal, y nada comparaba los canales entre sí: así la página de la cuenta
existió sin ninguna entrada, y quien recibía avisos por correo no podía pedir menos. `tests/test_canales.py` falla si una
función no tiene entrada para los dos canales, si un comando o una página citados no existen, o si el bot atiende un
comando o la web sirve una página que esta tabla no nombra.

Telegram se nombra con el comando que atiende el bot (`bot.comandos`); el correo, con el nombre de la página de la web
(el `endpoint` de Flask), porque quien entra por correo hace todo desde páginas. Lo que empieza con `A_PROPOSITO` es una
diferencia elegida, con su motivo.
"""

A_PROPOSITO = "a propósito: "

FUNCIONES = {
    "seguir un expediente": {"telegram": "IUE", "correo": "alta.formulario"},
    "ver la lista de expedientes": {"telegram": "LISTA", "correo": "cuenta"},
    "abrir un expediente": {"telegram": "VER_EXPEDIENTE", "correo": "vista"},
    "ponerle nombre a un expediente": {"telegram": "ALIAS", "correo": "cuenta_alias"},
    "menos avisos": {"telegram": "MENOS", "correo": "cuenta_nivel"},
    "más avisos": {"telegram": "MAS", "correo": "cuenta_nivel"},
    "ir a la cuenta desde el menú de un aviso": {"telegram": "LISTA", "correo": "vista_cuenta"},
    "ver las audiencias": {"telegram": "AUDIENCIAS", "correo": "cuenta"},
    "ver las resoluciones": {"telegram": "DECRETOS", "correo": "decretos"},
    "ver los últimos movimientos": {"telegram": "ULTIMOS", "correo": "vista_actual"},
    "ver el juzgado": {"telegram": "JUZGADO", "correo": "vista"},
    "dejar de seguir un expediente": {"telegram": "BAJA", "correo": "baja"},
    "volver a seguir un expediente recién dado de baja": {"telegram": A_PROPOSITO + "en Telegram basta enviarle el número al bot", "correo": "baja_volver"},
    "dejar de seguir desde «Tus expedientes»": {"telegram": "BAJA", "correo": "cuenta_baja"},
    "volver a seguir desde «Tus expedientes»": {"telegram": "ALTA", "correo": "cuenta_volver"},
    "recibir el enlace de «Tus expedientes»": {"telegram": "LISTA", "correo": "mis_expedientes"},
    "pedir el enlace de «Tus expedientes» por correo": {"telegram": A_PROPOSITO + "en Telegram /expedientes ya lo da", "correo": "mis_expedientes_pedir"},
    "enlace nuevo de «Tus expedientes»": {"telegram": A_PROPOSITO + " el enlace de la cuenta es solo de la web", "correo": "cuenta_enlace_renovado"},
    "ver los nombres que buscás en «Tus edictos»": {"telegram": "BUSCAR", "correo": "cuenta_edictos"},
    "ponerle nombre corto a un nombre buscado desde «Tus edictos»": {"telegram": "VER_NOMBRE", "correo": "cuenta_edicto_alias"},
    "dejar de buscar desde «Tus edictos»": {"telegram": "BORRAR_NOMBRE", "correo": "cuenta_edicto_baja"},
    "la configuración de la cuenta": {"telegram": A_PROPOSITO + "en Telegram no hay cuenta aparte: el enlace es solo de la web", "correo": "cuenta_configuracion"},
    "borrar todo desde la cuenta": {"telegram": "BORRAR", "correo": "cuenta_borrar"},
    "volver a seguir un expediente": {"telegram": "SEGUIR", "correo": "seguir"},
    "borrar todo": {"telegram": "BORRAR", "correo": "borrar_pedir"},
    "buscar edictos con un nombre": {"telegram": "BUSCAR_EDICTOS", "correo": "alta.edictos_formulario"},
    "buscar un nombre": {"telegram": "BUSCAR", "correo": "vigilar_nombre"},
    "dejar de buscar un nombre": {"telegram": "BORRAR_NOMBRE", "correo": "vigilar_nombre_apagar"},
    "las preguntas frecuentes": {"telegram": "QUE_ES", "correo": "faqs"},
    "la privacidad": {"telegram": "PRIVACIDAD", "correo": "privacidad"},
    "los términos de uso": {"telegram": "TERMINOS", "correo": "terminos"},
    "el asesoramiento gratuito": {"telegram": A_PROPOSITO + "el bot nombra la Defensoría y los consultorios; el enlace a la "
                                                            "página por un canal espera la decisión de los avisos",
                                  "correo": "ayuda_gratuita"},
    "escribirnos": {"telegram": A_PROPOSITO + "el chat no es un canal de consultas; la ayuda nombra la página de contacto",
                    "correo": "contacto.formulario"},
    "anotarse a la red de abogados": {"telegram": "CONSULTA",
                                      "correo": A_PROPOSITO + "mide interés por un servicio que no existe (sección 11); no hace falta para seguir un expediente"},
    "la lista de comandos": {"telegram": "AYUDA", "correo": A_PROPOSITO + "la web se recorre con su menú"},
}

# Lo que el bot atiende y no es una función propia: pasos de otra o puertas que llevan a una.
COMANDOS_DE_PASO = {
    "SI": "contesta una pregunta abierta",
    "NO": "contesta una pregunta abierta",
    "ALTA": "lleva a «seguir un expediente»",
    "EDICTOS": "pregunta entre buscar una vez y seguir buscando un nombre",
    "EDICTOS_EXPEDIENTE": "botón de chats anteriores que lleva a la lista",
    "VER_NOMBRE": "la ficha de un nombre buscado, parte de «buscar un nombre»",
}

# Lo que la web sirve y no es una función: pasos, recursos y páginas sin cuenta.
PAGINAS_DE_PASO = {
    "alta.buscar", "alta.buscar_primero", "alta.telegram_con_codigo_edictos", "alta.telegram_con_codigo_expediente", "alta.edictos_buscar_primero", "alta.edictos_corregir", "alta.edictos_pedir",
    "alta.edictos_verificar", "alta.edictos_verificar_confirmar", "alta.edictos_verificar_detalle", "alta.edictos_verificar_detalle_confirmar", "alta.no_seguro", "alta.otro_numero", "alta.pedir",
    "alta.reenviar", "alta.verificar", "alta.verificar_confirmar", "audiencia_ics", "audiencia_recordar", "baja_confirmar", "borrar",
    "borrar_confirmar", "borrar_no", "como_ver_un_expediente", "cuenta_enlace_nuevo", "nombre_confirmado", "nombre_confirmar", "contacto.enviar", "edicto", "edicto_apagar", "edicto_apagar_confirmar", "edicto_erroneo", "edicto_erroneo_confirmar", "edicto_vigilar", "edicto_vigilar_confirmar",
    "edicto_buscar", "edicto_de_la_historia", "edicto_enlace_nuevo", "edicto_explicacion", "edicto_pdf", "edicto_pj", "edicto_seguir", "entendio",
    "edictos_info", "explicacion", "faqs_con_vuelta", "favicon", "indexnow_clave", "llms_txt", "manifest", "portada", "que_es_vieja",
    "que_es_vieja_con_vuelta", "renovar", "robots", "salud", "service_worker", "ses.eventos", "sitemap", "sobre_expe",
    "estatico", "licencia", "static", "terminos_cambios", "un_decreto", "vigilar_nombre_activar", "vigilar_nombre_confirmar",
}

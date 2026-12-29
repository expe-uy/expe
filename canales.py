"""Qué puede hacer una persona por cada canal: una fila por función, con el comando del bot y la página de la web, o la razón por
la que un canal no la tiene (empieza con `A_PROPOSITO`).
`tests/test_canales.py` falla si una función no tiene entrada en los dos canales, si se cita algo que no existe o si hay un
comando o una página que la tabla no nombra.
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
    "dejar de seguir un expediente": {"telegram": "BAJA", "correo": "baja"},
    "volver a seguir un expediente recién dado de baja": {"telegram": A_PROPOSITO + "en Telegram basta enviarle el número al bot", "correo": "baja_volver"},
    "dejar de seguir desde «Tus expedientes»": {"telegram": "BAJA", "correo": "cuenta_baja"},
    "seguir otro expediente desde la cuenta": {"telegram": "ALTA", "correo": "cuenta_agregar"},
    "buscar otro nombre desde la cuenta": {"telegram": "BUSCAR", "correo": "cuenta_agregar_nombre"},
    "pasar una búsqueda de una vez a todos los días": {"telegram": "VER_NOMBRE", "correo": "cuenta_edicto_avisar"},
    "volver a seguir desde «Tus expedientes»": {"telegram": "ALTA", "correo": "cuenta_volver"},
    "recibir el enlace de «Tus expedientes»": {"telegram": "LISTA", "correo": "mis_expedientes"},
    "pedir el enlace de «Tus expedientes» por correo": {"telegram": A_PROPOSITO + "en Telegram /expedientes ya lo da", "correo": "mis_expedientes_pedir"},
    "ver los nombres que buscás en «Tus edictos»": {"telegram": "BUSCAR", "correo": "cuenta_edictos"},
    "ponerle un alias a un nombre buscado desde «Tus edictos»": {"telegram": "VER_NOMBRE", "correo": "cuenta_edicto_alias"},
    "dejar de buscar desde «Tus edictos»": {"telegram": "BORRAR_NOMBRE", "correo": "cuenta_edicto_baja"},
    "la configuración de la cuenta": {"telegram": A_PROPOSITO + "en Telegram no hay cuenta aparte: el enlace es solo de la web", "correo": "cuenta_configuracion"},
    "compartir los expedientes para que otra persona mire": {"telegram": A_PROPOSITO + "se hace en la Configuración de la web",
                                                             "correo": "cuenta_compartir"},
    "mirar un expediente compartido": {"telegram": A_PROPOSITO + "el enlace para compartir se abre en la web",
                                       "correo": "compartido_expediente"},
    "mirar las resoluciones compartidas": {"telegram": A_PROPOSITO + "el enlace para compartir se abre en la web",
                                           "correo": "compartido_decretos"},
    "mirar una resolución compartida": {"telegram": A_PROPOSITO + "el enlace para compartir se abre en la web",
                                        "correo": "compartido_resolucion"},
    "explicar una resolución compartida": {"telegram": A_PROPOSITO + "el enlace para compartir se abre en la web",
                                           "correo": "compartido_explicar_resolucion"},
    "explicar un edicto compartido": {"telegram": A_PROPOSITO + "el enlace para compartir se abre en la web",
                                      "correo": "compartido_explicar_edicto"},
    "mirar los edictos compartidos": {"telegram": A_PROPOSITO + "el enlace para compartir se abre en la web",
                                      "correo": "compartido_edictos"},
    "dejar de compartir": {"telegram": A_PROPOSITO + "se hace en la Configuración de la web", "correo": "cuenta_dejar_de_compartir"},
    "borrar todo desde la cuenta": {"telegram": "BORRAR", "correo": "cuenta_borrar"},
    "volver a seguir un expediente": {"telegram": "SEGUIR", "correo": "seguir"},
    "borrar todo": {"telegram": "BORRAR", "correo": "borrar_pedir"},
    "buscar edictos con un nombre": {"telegram": "BUSCAR_EDICTOS", "correo": "alta.edictos_formulario"},
    "buscar un nombre": {"telegram": "BUSCAR", "correo": "cuenta_agregar_nombre"},
    "dejar de buscar un nombre": {"telegram": "BORRAR_NOMBRE", "correo": "cuenta_edicto_baja"},
    "las preguntas frecuentes": {"telegram": "QUE_ES", "correo": "faqs"},
    "sacar el edicto de otra persona": {"telegram": A_PROPOSITO + "se hace en la página del edicto, que se abre desde el aviso",
                                        "correo": "edicto_no_es"},
    "precisar el nombre que se busca": {"telegram": A_PROPOSITO + "se hace en la página del edicto, que se abre desde el aviso",
                                        "correo": "edicto_precisar"},
    "la privacidad": {"telegram": "PRIVACIDAD", "correo": "privacidad"},
    "entrar a la cuenta": {"telegram": "CUENTA", "correo": "vista_cuenta"},
    "los términos de uso": {"telegram": "TERMINOS", "correo": "terminos"},
    "el asesoramiento gratuito": {"telegram": A_PROPOSITO + "el bot nombra la Defensoría y los consultorios; el enlace a la "
                                                            "página por un canal espera la decisión de los avisos",
                                  "correo": "ayuda_gratuita"},
    "escribirnos": {"telegram": A_PROPOSITO + "el chat no es un canal de consultas; la ayuda nombra la página de contacto",
                    "correo": "contacto.formulario"},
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
    "alta.buscar_primero", "alta.telegram_con_codigo_edictos", "alta.telegram_con_codigo_expediente", "alta.edictos_buscar_primero", "alta.edictos_pedir",
    "alta.edictos_verificar", "alta.edictos_verificar_confirmar", "alta.edictos_verificar_detalle", "alta.edictos_verificar_detalle_confirmar", "alta.pedir",
    "alta.reenviar", "alta.verificar", "alta.verificar_confirmar", "audiencia_ics", "audiencia_recordar", "baja_confirmar", "borrar",
    "borrar_confirmar", "borrar_no", "como_ver_un_expediente", "cuenta_enlace_nuevo", "nombre_confirmado", "nombre_confirmar", "contacto.enviar", "edicto", "edicto_apagar", "edicto_apagar_confirmar", "edicto_vigilar", "edicto_vigilar_confirmar",
    "edicto_buscar", "edicto_de_la_historia", "edicto_enlace_nuevo", "edicto_entendio", "edicto_explicacion", "edicto_pdf", "edicto_pj", "edicto_seguir", "entendio",
    "edictos_info", "explicacion", "faqs_con_vuelta", "favicon", "indexnow_clave", "llms_txt", "manifest", "portada", "que_es_vieja",
    "que_es_vieja_con_vuelta", "renovar", "robots", "salud", "service_worker", "ses.eventos", "sitemap", "sobre_expe",
    "estatico", "instalar", "licencia", "static", "terminos_cambios", "un_decreto",
}

"""B528 (bandeja 26/10/2026 11:35 a 11:48; el responsable: «todos esos textos ponelos como aprobados»): los 89 textos
que estaban «PENDIENTE DE REVISIÓN» quedan aprobados, 72 tal cual y 16 con la propuesta literal de la tabla
de la parte 3 del informe de diseño, más los cuatro con texto o visto bueno del responsable (10, 34, 39 y 61).

Las dos condiciones de la fila se midieron y están acá: el vencimiento real de los enlaces (25) y que el
reenvío NO sale en el acto (50)."""
import pathlib
import re
import subprocess
import sys

import politicas
import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent
FUENTE = (RAIZ / "textos.py").read_text(encoding="utf-8")
APROBADO = "aprobado por el responsable, 26/10/2026 (B528)"
DE_RESPONSABLE = "texto del responsable, 26/10/2026 (B528)"

# Los 89 de la tabla (el 15, `FICHA_MOVIMIENTOS`, se sacó; el 16 son dos constantes).
LOS_89 = """MOV_DESPUES_TITULO VER_DECRETO_CORTO RECORRIDO_LECTOR RECORRIDO_LECTOR_UNA BOT_PASO_POR DIA_ESTUVO_EN
FICHA_CONSULTADO_HOY FICHA_CONSULTADO CUERPO_MOVIMIENTO CUERPO_DESAPARICION CUERPO_EDICTOS_YA_ESTABAS JUZGADO_MAS_INFO
ESTADO_ROTULO ESTADO_PASO FICHA_EDICTO_HOY FICHA_EDICTOS_HOY LINK_INVALIDO PJ_VERIFICAR VER_DIAS_POSTERIORES
EDICTO_SEGUIR_EXPLICA EDICTOS_AVISO_NUEVO_NOMBRE EDICTOS_AVISO_DEMORA EDICTOS_AVISO_DIAS_SIN_LEER
EDICTOS_APAGAR_SIN_NOMBRE_TITULO EDICTOS_ENLACE_VENCIDO EDICTOS_ENLACE_VENCIDO_BOTON EDICTOS_AVISO_REENVIO
EDICTOS_ENLACE_EN_CAMINO_TITULO EDICTOS_ENLACE_INVALIDO EDICTOS_PAGINA_ESPERA EDICTOS_PAGINA_BUSQUEDA_SIN_RESPUESTA
EDICTOS_PAGINA_LIMITE EDICTOS_PAGINA_ZONA_NOMBRADO EDICTOS_PAGINA_SALVEDAD_IUE EDICTOS_FIN_ENCONTRADO_IUE
EDICTOS_FIN_ENCONTRADOS_IUE EDICTOS_AVISO_NUEVO_IUE EDICTOS_FIN_SIN_COINCIDENCIAS_IUE
EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS_IUE EDICTOS_PAGINA_LIMITE_PDF EDICTOS_PREGUNTA_APELLIDOS EDICTOS_HOMONIMOS
EDICTOS_HOMONIMOS_UN_APELLIDO EDICTOS_CONFIRMAR EDICTOS_BUSQUEDA_HACIA_ATRAS BUSCAR_EDICTOS_CONFIRMAR
BUSCAR_EDICTOS_PEDIDA_SIN_ARCHIVO BUSCAR_EDICTOS_PEDIDA_DEMORADA BUSCAR_EDICTOS_VOLVER_A_VER EDICTOS_REENVIADO
EDICTOS_UN_SOLO_APELLIDO EDICTOS_PARA_DEJAR EDICTOS_ACTIVADO EDICTOS_ACTIVADO_SIN_ARCHIVO EDICTOS_ACTIVADO_DEMORADO
EDICTOS_ACTIVADO_SOLO_NUEVAS EDICTOS_LISTA BOTON_EDICTOS_BORRAR_NOMBRE EDICTOS_YA_VIGILADO BOTON_EDICTOS_ALIAS
EDICTOS_PREGUNTA_ALIAS_NUEVO EDICTOS_ALIAS_CAMBIADO BOTON_EXPEDIENTE_BAJA DIA_EDICTO_TITULO DIA_EDICTO_DETALLE_UNA
DIA_EDICTO_PAGINA BOT_ULTIMOS_LISTA_TITULO PRESENTACION JUZGADO_SE_ATIENDE_EN
JUZGADO_HORARIO_DE_LA_OFICINA BOT_ALTA_HECHA BOT_ALTA_EDICTOS BOT_ALTA_AVISOS BOT_ALTA_ULTIMOS
BOT_DECRETOS_TOPE BOT_ULTIMOS_CTA BOT_PREGUNTA_VENCIDA PORTADA_PUERTA_EXPEDIENTES
ASUNTO_VERIFICACION_EDICTOS EDICTOS_WEB_CONFIRMAR_TITULO EDICTOS_WEB_TOPE_TITULO BOT_ALGO_FALLO
EDICTOS_WEB_LISTA_TITULO EDICTOS_WEB_ALIAS ASUNTO_VERIFICACION""".split()


def _comentarios_con(frase):
    return [l for l in FUENTE.splitlines() if l.lstrip().startswith("#") and frase in l]


def test_las_unicas_marcas_que_quedan_son_las_del_abogado():
    marcas = _comentarios_con("PENDIENTE DE REVISIÓN")
    assert len(marcas) == 3, marcas
    for l in marcas:
        assert "ABOGADO" in l or "no es texto del CSV" in l or "La otra marca" in l, l


def test_la_lista_de_pendientes_del_repo_da_cero():
    r = subprocess.run([sys.executable, "scripts/textos_pendientes.py"], capture_output=True, text=True, cwd=RAIZ)
    assert r.returncode == 0, r.stderr
    assert "<!-- 0 constantes en" in r.stdout


def test_los_dieciseis_cambios_son_los_literales_de_la_tabla():
    # B934 (bandeja 26/11/2026 14:50) reemplaza el literal de la tabla: «abrilo de nuevo desde el mensaje» asustaba a
    # quien lo acababa de abrir de ahí, y «si diste de baja» era falso (la baja deja el token vivo).
    assert textos.LINK_INVALIDO == (
        "Puede ser que la dirección haya quedado cortada, o que hayas borrado tus datos:\n"
        "al borrarlos, sus enlaces dejan de funcionar. Lo que seguís hoy está en el\n"
        "último aviso que te mandamos; en Telegram, también con /expedientes. Si la\n"
        "dirección quedó cortada, probá de nuevo copiándola entera.")
    # B644 (chat de decisiones, 03/11/2026, criterio del responsable): el orden de la frase de la tabla pasa a «cada vez que se mueva, por el mismo medio que este aviso».
    assert textos.EDICTO_SEGUIR_EXPLICA == ("Si lo seguís, te avisamos cada vez que se mueva, "
                                            "por el mismo medio que este aviso.")
    assert textos.EDICTOS_AVISO_DEMORA == ("Todavía no pudimos buscar hacia atrás: faltan cargar publicaciones del Poder\n"
                                           "Judicial. Tu pedido queda en espera y te avisamos por acá cuando podamos.\n"
                                           "Mientras tanto, miramos cada publicación nueva.")
    assert textos.EDICTOS_AVISO_DIAS_SIN_LEER == ("Hubo días cuya publicación no pudimos leer. Lo volvemos a intentar y, si\n"
                                                  "aparece algo, te avisamos por acá.")
    assert textos.EDICTOS_APAGAR_SIN_NOMBRE_TITULO == "Este aviso no viene de un nombre vigilado"
    assert textos.EDICTOS_AVISO_REENVIO == "Acá va de nuevo el enlace con lo que encontramos."
    assert textos.EDICTOS_PAGINA_LIMITE.startswith("Por hoy ya le preguntamos varias veces al Poder Judicial por este edicto. A\n"
                                                   "partir de las {hora} podés volver a preguntar.")
    assert textos.BUSCAR_EDICTOS_PEDIDA_DEMORADA == ("Listo, anotamos tu búsqueda. Hay otras esperando antes, así que puede demorar.\n\n"
                                                     "Te escribimos por acá cuando termine, encontremos algo o no.")
    assert textos.EDICTOS_LISTA == "Los nombres que vigilás"
    assert textos.ASUNTO_VERIFICACION_EDICTOS == "Confirmá tu dirección para vigilar edictos"  # B651 (el responsable, 10/11/2026)
    assert textos.EDICTOS_WEB_ALIAS == "Nombre corto para los avisos"
    assert textos.ASUNTO_VERIFICACION == "Confirmá tu dirección para recibir nuestros avisos"  # B651 (el responsable, 10/11/2026)
    # y la ficha sin el conteo (15)
    ficha = (RAIZ / "web" / "plantillas" / "_ficha.html").read_text(encoding="utf-8")
    assert "FICHA_MOVIMIENTOS" not in ficha and "ficha__movimientos" not in ficha


def test_el_vencimiento_de_los_enlaces_sale_de_la_constante_y_hoy_es_30():
    """Condición del 25: «30 días» solo si el vencimiento real es 30. Lo es, y el número no se escribe."""
    assert politicas.TOKEN_VISTA_DIAS == 30
    assert textos.EDICTOS_ENLACE_VENCIDO == ("Los enlaces de los resultados duran 30 días. Si lo necesitás, te mandamos "
                                             "uno nuevo con el botón de abajo.")
    assert '{politicas.TOKEN_VISTA_DIAS}' in FUENTE.split("EDICTOS_ENLACE_VENCIDO = ")[1].split("\n")[1]


def test_el_reenvio_no_promete_un_minuto_porque_lo_despacha_el_sender():
    """Condición del 50: «Puede tardar un minuto» solo si el reenvío sale en el acto. No sale: la fila vuelve a
    la cola y la despacha `expe-sender.timer` cada 15 minutos; en el bot nada llama a `despachar_ahora`."""
    assert textos.EDICTOS_REENVIADO == "Listo, te mandamos el enlace de nuevo por acá."
    assert "minuto" not in textos.EDICTOS_REENVIADO
    sesion = (RAIZ / "bot" / "sesion.py").read_text(encoding="utf-8")
    assert "despachar_ahora" not in sesion
    timer = (RAIZ / "despliegue" / "systemd" / "expe-sender.timer").read_text(encoding="utf-8")
    assert "OnCalendar=*-*-* *:00/15:00" in timer


def test_los_cuatro_textos_de_responsable_son_literales():
    # B752 (B902, situación 7) le suma la fecha, «ni que el juicio haya terminado», la reserva como causa, las
    # audiencias que conocíamos y cuándo preguntar. B901 le suma el renglón del número y el juzgado
    # debajo del alias. Las oraciones del responsable quedan todas, en el mismo orden.
    assert textos.CUERPO_DESAPARICION == (
        "Un expediente que seguís dejó de aparecer en la consulta pública del Poder\nJudicial el {fecha}.\n\n"
        "Lo seguís como «{alias}».\n{expediente}\n\n"
        "No quiere decir que el juicio haya terminado. Lo más común es que haya pasado\n"
        "a otro sistema del Poder Judicial que todavía no podemos consultar, o bien es\n"
        "una falla técnica. También puede haber pasado a ser reservado.\n\n"
        "No lo damos de baja: lo seguimos consultando, y si vuelve a aparecer y se\n"
        "mueve te avisamos como siempre. Si querés saber qué pasó, en el juzgado o a\n"
        "través de un abogado te lo pueden decir.\n\n"
        "{audiencias}\n\n"
        "Mientras no lo podamos ver, no podemos avisarte de una audiencia ni de una resolución.\n\n"
        "Lo último que registramos:\n{link}")
    assert textos.EDICTOS_PAGINA_SALVEDAD_IUE == (
        "Apareció un edicto de un expediente que seguís.\n\n"
        "Consultá cuanto antes. La publicación de un edicto puede valer como\nnotificación oficial, aunque no te hayas enterado.")
    assert textos.EDICTOS_AVISO_RASTREO_SIN_COINCIDENCIAS_IUE == (
        'Buscamos en las publicaciones del Poder Judicial {ventana} y no apareció\nninguno de «{alias}».\n\n'
        "Leemos solo la publicación del Poder Judicial: un edicto también sale en el\n"
        "Diario Oficial y a veces en algún diario de la zona.")
    assert textos.EDICTOS_PREGUNTA_ALIAS_NUEVO == (
        'Ahora lo llamamos «{alias}». ¿Cómo querés que lo llamemos en los avisos? Elegí algo corto que solo vos '
        "entiendas, porque el aviso se ve en la pantalla bloqueada de tu celular.")


def test_ninguna_pregunta_del_alias_de_edictos_aconseja_mas_que_la_oracion_de_responsable():
    """Decisión del responsable (26/10/2026): sin «mamá», sin «yo» como ejemplo y sin «que no diga de quién es»; solo la
    oración del consejo y los límites técnicos que ya existen. La mejora 10 del informe (el ejemplo «mamá») no entra."""
    preguntas = {n: v for n, v in vars(textos).items()
                 if n.startswith("EDICTOS") and "ALIAS" in n and isinstance(v, str)}
    assert {"EDICTOS_PREGUNTA_ALIAS", "EDICTOS_PREGUNTA_ALIAS_NUEVO", "EDICTOS_WEB_ALIAS"} <= set(preguntas)
    for nombre, valor in preguntas.items():
        assert "mamá" not in valor and '"yo"' not in valor and "que no diga de quién es" not in valor, nombre
        assert "por ejemplo" not in valor.lower(), nombre
    for nombre in ("EDICTOS_PREGUNTA_ALIAS", "EDICTOS_PREGUNTA_ALIAS_NUEVO"):
        assert textos.EDICTOS_ALIAS_CONSEJO in getattr(textos, nombre), nombre
    # la web usa la misma pregunta como ayuda del campo
    plantilla = (RAIZ / "web" / "plantillas" / "vigilar_nombre_confirmar.html").read_text(encoding="utf-8")
    assert "EDICTOS_PREGUNTA_ALIAS" in plantilla and "EDICTOS_WEB_ALIAS" in plantilla

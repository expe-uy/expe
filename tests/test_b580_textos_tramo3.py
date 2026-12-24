"""B580 tramo 3: la FAQ, el punto de portada y el aviso del bot que ofrecen las audiencias. Dicen lo que hay y nada más."""
import textos



# B592 parte 1 (revisión de textos del 30/10/2026 23:50): los textos dicen lo que hace el código. LOS DOS SE ESCRIBEN ACÁ, literales, y no se leen de `textos` (14.3).
# Reemplazan al literal del responsable de las 15:40 en lo que ese literal prometía de más («Sí» a «¿Me avisan?», recordatorio sin «si lo pedís», «a tiempo»).
FAQ_LITERAL = (
    "Cuando abrís una resolución del expediente que seguís y esa resolución cita una audiencia con día y hora, te ofrecemos agregarla a tu calendario. "
    "También podés pedir que te la recordemos una semana, un día o una hora antes.\n\n"
    "El aviso de un movimiento no la trae: está en la resolución. Si pediste que te la recordemos, el recordatorio sí trae el día, la hora y el juzgado.\n\n"
    "La fecha sale de la propia resolución, no de la consulta de audiencias del Poder Judicial. En Telegram, las que encontramos las ves con /audiencias; por correo, en «Tus expedientes», el enlace al pie de cada correo.")


def test_la_ausencia_de_audiencias_no_tranquiliza_sin_base():
    """La audiencia se detecta SOLO al abrir una resolución: «no tenemos audiencias» se leía como «no hay»."""
    assert "Si no abriste una resolución, puede haber una audiencia que no encontramos" in textos.AUDIENCIAS_VACIO
    assert textos.AUDIENCIAS_VACIO.startswith("Todavía no encontramos ninguna audiencia")
    assert textos.AUDIENCIAS_TITULO == "Audiencias que encontramos:" and "ver las audiencias que encontramos" in textos.BOT_COMANDOS


def test_el_recordatorio_listo_no_promete_un_aviso_de_cambio_de_fecha_que_no_existe():
    assert "avisamos" not in textos.AUDIENCIA_RECORDATORIOS_LISTOS
    # B924 («Todo este párrafo no tiene sentido. Solo hay que avisar que quedó registrado el aviso»):
    # sale «abrila y volvé a pedir el recordatorio»; queda una línea con los avisos que quedaron.
    assert textos.audiencia_avisos_listos(["dia", "semana"]) == "Te vamos a avisar una semana antes y un día antes de la audiencia."
    assert "resolución" not in textos.AUDIENCIA_RECORDATORIOS_LISTOS


def test_la_frase_sin_hora_no_manda_a_abrir_la_resolucion_desde_la_propia_resolucion():
    assert "abrí la resolución" not in textos.AUDIENCIA_HORA_SIN_LEER
    assert "fijate en el texto de arriba" in textos.AUDIENCIA_HORA_SIN_LEER


def test_el_bot_vuelve_al_enlace_de_antes_sin_el_parentesis_de_la_audiencia():
    assert textos.BOT_DECRETOS_CTA == "Para leer el contenido de la resolución, entrá acá:"
    assert textos.BOT_DECRETOS_CTA_VARIOS == "Para leer el contenido de las resoluciones, entrá acá:"

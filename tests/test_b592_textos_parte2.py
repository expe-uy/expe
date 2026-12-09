"""B592, parte 2 (31/10/2026): los textos de la búsqueda por nombre y de la pregunta de la dirección IP dicen lo que hace el registro de B587.

Revisión `revision-20261030.md`, gravedad alta y media. Cada test ata una afirmación corregida al código o al texto vecino; no repite la comparación con el CSV (`test_faqs.py`)."""
import pathlib
import re

import politicas
import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent
H = politicas.HORAS_REGISTRO_BUSQUEDAS


def _plano(t):
    return " ".join(t.split())


def test_ningun_texto_de_la_busqueda_dice_que_no_se_guardo_nada():
    # El registro corto guarda la dirección IP de toda búsqueda (B587): «no se guardó nada» ya es falso.
    for nombre in ("ALTA_RP_NADA_GUARDADO", "ALTA_RP_TOPE", "ALTA_RP_TOPE_EXPEDIENTE", "EDICTOS_PT_SIN_JS", "EDICTOS_PT_SIN_JS_PREVIO"):
        assert not re.search(r"no se guard[óo] nada|no guardamos nada", _plano(getattr(textos, nombre)), re.I), nombre


def test_la_frase_de_antes_del_correo_dice_que_la_ip_se_guarda_y_cuanto():
    t = _plano(textos.ALTA_RP_NADA_GUARDADO)
    assert "no guardamos lo que buscaste" in t
    # B935: el mismo dato, dicho como medida de seguridad
    assert f"guardamos desde dónde se hizo la búsqueda (la dirección IP) y la hora, durante {H} horas" in t


def test_el_tope_no_dice_en_un_rato_y_avisa_que_se_guarda_lo_escrito():
    t = _plano(textos.ALTA_RP_TOPE)
    assert "en un rato" not in t and "Probá más tarde, o mañana" in t
    assert "guardamos tu dirección IP y lo que escribiste" in t


def test_el_tope_de_la_busqueda_de_expediente_no_dice_que_se_guarda_el_numero():
    t = _plano(textos.ALTA_RP_TOPE_EXPEDIENTE)
    assert f"Guardamos tu dirección IP durante {H} horas, pero no el número que escribiste" in t and "en un rato" not in t
    codigo = (RAIZ / "web" / "alta.py").read_text(encoding="utf-8")
    bloque = codigo[codigo.index("topes.mirar_consulta_sin_cuenta(conn, huella, topes.EXPEDIENTE"):][:700]
    assert "textos.ALTA_RP_TOPE_EXPEDIENTE" in bloque, "el tope del expediente usa su propio texto"


def test_sin_javascript_el_aviso_previo_no_manda_a_reenviar_y_el_del_servidor_avisa_de_la_marca():
    assert "volvé a mandar" not in _plano(textos.EDICTOS_PT_SIN_JS_PREVIO).lower()
    t = _plano(textos.EDICTOS_PT_SIN_JS)
    assert "Después volvé a mandar la búsqueda" in t
    assert "Si lo intentás muchas veces seguidas sin permitirlo, guardamos tu dirección IP y lo que escribiste" in t
    html = (RAIZ / "web" / "plantillas" / "alta_edictos.html").read_text(encoding="utf-8")
    assert "<noscript><p class=\"tenue\">{{ textos.EDICTOS_PT_SIN_JS_PREVIO|parrafos }}" in html


def test_la_pregunta_de_la_ip_esta_en_tus_datos_y_sobrevive_sin_edictos():
    grupo = next(g for g, p, _ in textos._FAQ if p == textos.PREGUNTA_ATAQUES)
    assert grupo == "Tus datos"
    sin = dict(textos.FAQ_SIN_EDICTOS)
    assert textos.PREGUNTA_ATAQUES in sin, "con edictos apagados el registro de la búsqueda de expediente sigue, y la pregunta también"
    assert "edicto" not in _plano(sin[textos.PREGUNTA_ATAQUES]).lower()


def test_la_respuesta_de_la_ip_dice_lo_que_hace_el_codigo():
    r = _plano(dict(textos._CON_EDICTOS_PLANA)[textos.PREGUNTA_ATAQUES])
    assert "aunque sea una sola vez" in r, "una sola vez marca (ataques.py), no hace falta insistir"
    assert "búsqueda que el navegador no preparó bien" in r, "las pruebas inválidas también marcan"
    assert "lo comparten todas las personas que usan tu misma conexión" in r
    assert "aunque tu búsqueda haya sido normal" in r, "la alerta por volumen alcanza a quien no hizo nada"
    assert f"{politicas.HORAS_REGISTRO_BUSQUEDAS} horas" in r and f"{politicas.ATAQUES_DIAS_DE_VIDA} días" in r


def test_la_faq_de_datos_nombra_lo_que_se_guarda_de_las_audiencias_y_de_las_busquedas():
    r = _plano(dict(textos.FAQ)["¿Hay personas leyendo mi expediente o guardando mis datos?"])
    assert "guardamos su día y su hora hasta que pase" in r and f"solo tu dirección IP durante {politicas.HORAS_REGISTRO_BUSQUEDAS} horas" in r  # B636 (el responsable, 03/11): las 48 horas, de la constante


def test_las_preguntas_del_nombre_cuentan_la_excepcion():
    r = _plano(dict(textos._CON_EDICTOS_PLANA)["¿Qué hacen con el nombre que ingreso para buscar edictos?"])
    assert "Hay una excepción" in r and "guardamos cifrado lo que escribió" in r
    assert "guardamos cifrado lo que escribió" in _plano(" ".join(t for _, t in textos.PAGINA_EDICTOS_SECCIONES))


def test_la_otra_parte_se_entera_habla_de_avisos():
    r = _plano(dict(textos._CON_EDICTOS_PLANA)["¿La otra parte, los abogados o el juzgado se enteran de que estoy siguiendo el expediente?"])
    assert "los avisos no muestran los nombres" in r
    # B901: el número va en el cuerpo, y la respuesta ya no dice que no.
    assert "ni el número de expediente" not in r and "no en el asunto ni en la primera línea" in r

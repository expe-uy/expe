"""Los enlaces de los correos y lo que oye quien usa un lector de pantalla. Todo inventado."""
import re
from pathlib import Path

import textos
from sender import html_correo

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLAS, ESTATICOS = RAIZ / "web" / "plantillas", RAIZ / "web" / "static"
MAPA = "https://www.google.com/maps/search/?api=1&query=Calle+Inventada+123"


def _leer(p):
    return p.read_text(encoding="utf-8")


def _visible(html):
    return re.sub(r"<[^>]+>", " ", html.split("<body", 1)[1])


def test_el_recordatorio_lleva_botones_y_ninguna_direccion_entera():
    texto = ("Tenés una audiencia el martes 3 de noviembre por «mi juicio»\nNúmero de expediente: 1-12345/2025\n"
             "Juzgado Letrado de Ejemplo de 2º Turno · Calle Inventada 123, Villa Inventada\nTel. 1907\n\n"
             f"Ver en el mapa: {MAPA}\n\nAgendar: https://ej.uy/v/tok/audiencia/u.ics\n\nMás información: https://ej.uy/v/tok/decretos")
    html = html_correo.a_html(texto, "Tenés una audiencia")
    assert re.findall(r'class="(x-boton(?:-2)?)-a"[^>]*>([^<]+)<', html) == [
        ("x-boton", "Más información"), ("x-boton-2", "Ver en el mapa"), ("x-boton-2", "Agendar")]
    assert "google.com" not in _visible(html), "la dirección larga no se lee"
    assert "«mi juicio»<br>Número de expediente" in html and "Villa Inventada<br>Tel. 1907" in html
    assert 'src="https://ej.uy/static/correo-logo.png"' in html


def test_el_asesoramiento_gratuito_es_un_enlace_con_nombre():
    html = html_correo.a_html(f"No lo encontramos.\n\n{textos.DEFENSORIA_CORREO}", "Un aviso")
    assert f'href="{textos.AYUDA_GRATUITA_URL}"' in html and ">Dónde atienden y cómo contactarlos</a>" in html
    assert textos.AYUDA_GRATUITA_URL not in _visible(html)


def test_menos_avisos_abre_la_tarjeta_de_ese_expediente():
    _, cuerpo = textos.armar(textos.BIENVENIDA, "https://ej.uy/b/x", enlace_cuenta="https://ej.uy/m/t", suscripcion=7,
                             alias="mi juicio", link="https://ej.uy/v/t")
    assert "https://ej.uy/m/t#menos-7\n" in cuerpo
    assert f">{textos.CUENTA_BOTON_MENOS}</a>" in html_correo.a_html(cuerpo, textos.ASUNTOS[textos.BIENVENIDA])
    assert 'id="menos-{{ e.id }}"' in _leer(PLANTILLAS / "_tarjeta_expediente.html")


def test_un_correo_sin_enlaces_tambien_lleva_el_logo():
    assert 'src="https://expe.com.uy/static/correo-logo.png"' in html_correo.a_html("Dejamos de buscarlo.", "Un aviso")


def test_el_cuerpo_del_edicto_no_es_zona_viva_y_el_aviso_va_aparte():
    """Con `aria-live` o `aria-busy` en el cuerpo, VoiceOver en Safari saltea el edicto al abrir una definición o la explicación."""
    html = _leer(PLANTILLAS / "edicto.html")
    assert '<div id="edicto-cuerpo">' in html and 'role="status" id="edicto-aviso"' in html
    js = _leer(ESTATICOS / "edicto.js")
    assert "cuerpo.setAttribute" not in js and "anunciar(" in js


def test_ningun_campo_vacio_se_anuncia_como_error():
    for p in PLANTILLAS.glob("*.html"):
        assert not re.search(r"<(?:input|select|textarea)\b[^>]*\srequired\b", _leer(p)), p.name


def test_el_dibujo_de_los_desplegables_no_se_lee():
    assert not re.findall(r'content: "[▸▾]";', _leer(ESTATICOS / "base.css"))


def test_el_enlace_vencido_y_el_correo_enviado_tienen_salida():
    assert '{% if vencido %}{% include "_volver.html" %}' in _leer(PLANTILLAS / "confirmar.html")
    # Adentro, la salida es la barra de abajo; afuera, «Volver».
    mensaje = _leer(PLANTILLAS / "mensaje.html")
    assert "{{ abajo.barra(" in mensaje and '{% else %}{% include "_volver.html" %}{% endif %}' in mensaje
    app = _leer(RAIZ / "web" / "app.py")
    assert len(re.findall(r'"confirmar\.html", titulo=textos\.\w+VENCID\w+,', app)) == app.count("vencido=True")

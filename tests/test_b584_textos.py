"""B584 (30/10/2026): seis correcciones de la revisión de textos, decididas por el chat en modo sin el responsable («decidido por mí, revisalo»).

Todas SACAN una afirmación que no podemos sostener o arreglan una instrucción colgada: los textos dicen menos, no más. Las frases están escritas acá (14.3)."""
import re

import direcciones
import politicas
import textos
from tests.test_alta import montar  # noqa: F401  (fixture)


def _cadenas(valor):
    """Todas las cadenas de un texto, entre tuplas, listas y diccionarios (las FAQ son tuplas de tuplas)."""
    if isinstance(valor, str):
        yield valor
    elif isinstance(valor, dict):
        for v in valor.values():
            yield from _cadenas(v)
    elif isinstance(valor, (tuple, list)):
        for v in valor:
            yield from _cadenas(v)


def _de_usuario():
    for nombre in dir(textos):
        if nombre.isupper():
            for c in _cadenas(getattr(textos, nombre)):
                yield nombre, c


# --- (1) la cadencia ---------------------------------------------------------------------------------

def test_ningun_texto_de_usuario_dice_todos_los_dias_sobre_la_cadencia():
    """El worker corre de lunes a viernes (`politicas.DIAS_WORKER`, `expe-worker.timer`): «todos los días» sobre cuándo revisamos es falso. Mira TODAS las
    cadenas, las FAQ incluidas, y falla si «todos los días» queda a menos de 60 caracteres de un verbo de revisar."""
    malos = []
    for nombre, t in _de_usuario():
        for m in re.finditer(r"todos los d[ií]as", t, re.I):
            cerca = t[max(0, m.start() - 60):m.end() + 60]
            if re.search(r"revis|consult|miramos|chequ|verific|monitor", cerca, re.I):
                malos.append(nombre)
    assert not malos, malos


def test_la_pregunta_de_frecuencia_dice_de_lunes_a_viernes():
    cadenas = list(_cadenas(textos.FAQ))
    i = cadenas.index("¿Con qué frecuencia revisan si mi expediente se movió?")
    respuesta = " ".join(cadenas[i + 1].split())
    assert "varias veces al día, de lunes a viernes, y una vez el sábado a la mañana." in respuesta
    assert politicas.HORA_CORRIDA_SABADO < 12 and politicas.SABADO == 5, "«el sábado a la mañana» sale de la constante (B606)"
    assert "todos los días" not in respuesta


# --- (2), (3) y (4): los puntos de la portada ---------------------------------------------------------

def test_el_primer_punto_dice_monitoreo_automatico_y_no_constante():
    # B928: en llano («Miramos por vos»), sin «monitoreo»; y sigue sin prometer «constante».
    for puntos in (textos.PORTADA_PUNTOS, textos.PORTADA_PUNTOS_CON_CORREO):
        assert puntos[0][1].startswith("Miramos por vos si se mueve tu expediente")
        assert "constante" not in puntos[0][1] and "onitoreo" not in puntos[0][1]


def test_la_portada_no_atribuye_la_accesibilidad_a_agesic_y_no_afirma_que_se_cumple():
    # B977: la frase pasó del punto «Multicanal y accesible» al paso 2 de «Cómo funciona».
    for con_correo in (False, True):
        frase = dict(textos.portada_pasos(con_correo))["Elegí por dónde"]
        assert "AGESIC" not in frase and "pide al Estado" not in frase
        assert "se construye siguiendo pautas de accesibilidad (WCAG 2.2 nivel AA)." in frase
        assert not re.search(r"cumple|cumplimos|certific", frase, re.I)
    assert not [n for n, t in _de_usuario() if "AGESIC pide" in t]


def _portada(montar, monkeypatch, web, bot):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", web)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", bot)
    cliente, *_ = montar()
    r = cliente.get("/")
    assert r.status_code == 200
    return " ".join(re.sub(r"<[^>]+>", " ", r.get_data(as_text=True)).split())


def test_con_el_bot_y_sin_el_correo_la_portada_no_nombra_el_correo_como_canal(montar, monkeypatch):
    plano = _portada(montar, monkeypatch, web=False, bot=True)
    assert "El aviso por correo está en preparación" in plano
    assert "Telegram, vía web o instalalo en tu celular" in plano   # B977: el paso 2, sin el punto que lo repetía
    assert "correo electrónico" not in plano, "dice las dos cosas a la vez: que el correo está en preparación y que es un canal"


def test_con_las_dos_llaves_la_portada_dice_los_dos_canales(montar, monkeypatch):
    plano = _portada(montar, monkeypatch, web=True, bot=True)
    assert "Telegram, correo electrónico, vía web o instalalo en tu celular" in plano
    assert "El aviso por correo está en preparación" not in plano


def test_sin_ninguna_llave_la_portada_tampoco_nombra_el_correo(montar, monkeypatch):
    assert "correo electrónico" not in _portada(montar, monkeypatch, web=False, bot=False)


# --- (5) ALTA_FALLO ------------------------------------------------------------------------------------

def test_el_fallo_del_alta_nombra_la_direccion_solo_si_esta_verificada():
    con = " ".join(textos._alta_fallo(True).split())
    sin = " ".join(textos._alta_fallo(False).split())
    assert f"escribinos a {direcciones.HOLA.direccion}." in con
    assert "escribinos" not in sin and sin.endswith("Volvé a intentar en unos minutos.")
    assert "escribinos." not in con, "«escribinos» a secas es la instrucción colgada que se saca"


def test_el_fallo_del_alta_de_hoy_coincide_con_la_verificacion_de_la_direccion():
    assert textos.ALTA_FALLO == textos._alta_fallo(direcciones.publicable(direcciones.HOLA))


# --- (6) una palabra por concepto -----------------------------------------------------------------------

def test_el_listo_de_edictos_dice_vigilamos_en_las_dos_versiones():
    assert textos.EDICTOS_WEB_LISTO_TITULO == "Listo, lo vigilamos" == textos.EDICTOS_WEB_LISTO_TITULO_RP

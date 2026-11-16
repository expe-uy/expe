"""LOS CINCO CASOS DE CALIBRACIÓN DE B316, CLASIFICADOS POR EL RESPONSABLE.

El 07/10/2026 abrió los cinco decretos de la primera medición y los clasificó:
172/2026 y 445/2026 **convocan con fecha y hora**, y 232/2026, 1167/2026 y
1078/2026 **solo mencionan**. **Son el test de aceptación del detector**: tiene
que acertar los cinco antes de medir los 33, y hasta que la tabla coincida con
sus páginas el extractor no se construye.

LOS TEXTOS SON INVENTADOS Y COPIAN LA FORMA, NO EL CONTENIDO (R2, R5): el texto
de un decreto no se persiste, así que lo que entra al repo es la forma medida en
el servidor —qué verbo, a cuántas palabras de «audiencia», con qué fecha y con
qué hora— con nombres, números y materias inventados enteros.

LO QUE ESTOS CINCO NO CUBREN, y se dice (14.8): ninguno es `SIN_FECHA`, porque
ninguno de los cinco difiere la fecha. Esa clase la ejercita el sexto caso, que
es inventado entero y no calibra nada: es la rama, no la medición.
"""
import pytest

from scripts import audiencias as a

# --- las formas medidas el 07/10/2026 en el servidor, con datos inventados ---

# 172/2026: cítase a 6 palabras de «audiencia», «día N de MES de N» a 3 y
# «a las N horas» a 9. Veinticinco palabras.
CITA_CON_HORA_ENTERA = (
    "Vistos. Cítase a las partes a la audiencia para el día 17 de marzo de "
    "2099 a las 10 horas. Notifíquese.")

# 445/2026: igual, con la hora en COMA y la fecha sin año. Veinticuatro palabras.
CITA_CON_HORA_EN_COMA = (
    "Vistos y con citación de las partes de la próxima audiencia para el día "
    "14 de abril a las 14,30 horas. Notifíquese.")

# 232/2026: «la audiencia» sin ningún verbo de señalamiento. Veinticinco palabras.
MENCIONA_SIN_VERBO = (
    "Vistos. Agréguese al expediente, y téngase presente sin perjuicio de lo "
    "que resulte de la audiencia ya celebrada. Notifíquese.")

# 1167/2026: la palabra adentro de una frase sin verbo. Cuarenta y una palabras.
MENCIONA_EN_UNA_FRASE = (
    "Vistos. Por recibido el informe presentado, del que se dará cuenta, y "
    "con lo que se expuso en la audiencia en relación a los puntos "
    "controvertidos por las partes, agréguese y téngase presente a sus "
    "efectos legales. Notifíquese a domicilio.")

# 1078/2026: `prorrógase` a 166 palabras de «audiencia» y la fecha a 139. El
# relleno es texto de trámite inventado, y lo único que importa es la DISTANCIA.
_RELLENO = ("y téngase presente lo solicitado a sus efectos, agregándose el "
            "escrito presentado por la parte, ") * 12
PRORROGA_LEJOS = (
    "Vistos. Por recibido el oficio, agréguese y téngase presente en lo que "
    "corresponda conforme a lo que surge de la audiencia celebrada, " + _RELLENO
    + "visto el vencimiento del plazo el 03/02/2099, prorrógase el término "
      "por treinta días. Notifíquese.")

# No calibra: ejercita la rama que los cinco no tocan.
CONVOCA_DIFERIDA = (
    "Vistos. Convócase a las partes a la audiencia preliminar, cuya fecha se "
    "señalará oportunamente. Notifíquese.")


@pytest.mark.parametrize("nombre, texto, esperada", [
    ("172/2026", CITA_CON_HORA_ENTERA, a.CON_FECHA_Y_HORA),
    ("445/2026", CITA_CON_HORA_EN_COMA, a.CON_FECHA_Y_HORA),
    ("232/2026", MENCIONA_SIN_VERBO, a.MENCIONA),
    ("1167/2026", MENCIONA_EN_UNA_FRASE, a.MENCIONA),
    ("1078/2026", PRORROGA_LEJOS, a.MENCIONA),
])
def test_el_detector_acierta_los_cinco_casos_que_clasifico_el_responsable(
        nombre, texto, esperada):
    r = a.clasificar(texto)
    assert r["clase"] == esperada, (
        f"{nombre}: el responsable lo clasificó «{esperada}» y salió "
        f"«{r['clase']}» (verbos={r['verbos']}, fechas={r['fechas']}, "
        f"horas={r['horas']})")


def test_las_dos_formas_de_hora_que_el_patron_viejo_no_veia():
    """172 escribe «a las 10 horas» y 445 «a las 14,30 horas».

    El patrón viejo buscaba «a la hora» y `HH:MM`, así que **no veía ninguna de
    las dos** y las contaba como «sin hora». Es el falso negativo que dio vuelta
    la medición (14.3): el instrumento no encontraba y se concluyó sobre la
    fuente.
    """
    assert a.clasificar(CITA_CON_HORA_ENTERA)["horas"], "la hora entera"
    assert a.clasificar(CITA_CON_HORA_EN_COMA)["horas"], "los minutos con coma"


def test_el_verbo_lejos_de_audiencia_no_convoca():
    """La propiedad que separa 1078 de 172: `prorrógase` está a 166 palabras.

    Sin la proximidad, los tres MENCIONA con un verbo en cualquier parte del
    decreto volverían a contar como audiencias, que es la mitad del error de la
    primera medición.
    """
    assert a.clasificar(PRORROGA_LEJOS)["clase"] == a.MENCIONA
    assert not a.clasificar(PRORROGA_LEJOS)["verbos"], "a 166 palabras no cuenta"
    # Y LA DIRECCIÓN CONTRARIA: el mismo verbo, pegado, sí convoca.
    cerca = ("Vistos. Prorrógase la audiencia para el día 20 de mayo de 2099 "
             "a la hora 9.00. Notifíquese.")
    assert a.clasificar(cerca)["clase"] == a.CON_FECHA_Y_HORA


def test_convoca_y_difiere_la_fecha_es_su_propia_clase():
    assert a.clasificar(CONVOCA_DIFERIDA)["clase"] == a.SIN_FECHA


def test_un_decreto_que_no_nombra_audiencia_no_entra_en_ninguna_clase():
    """`NO_NOMBRA` NO es una de las cuatro: queda fuera de la clasificación.

    Mezclarlo en `MENCIONA` infla esa clase y borra la pregunta que importa
    —cuántos hablan de una audiencia sin convocarla—, que es la mitad del error
    de la primera medición (14.5: un contador para dos hechos distintos).
    """
    r = a.clasificar("Vistos. Téngase presente. Notifíquese.")
    assert r["clase"] == a.NO_NOMBRA and not r["nombra"]
    assert a.NO_NOMBRA not in a.AVISABLES


def test_quince_y_treinta_ya_no_es_una_hora():
    """Punto 5 del responsable: se mantenía solo si 172 o 445 la usaran, y
    **ninguno lo hace** —445 escribe la coma—. En los 33 de la primera medición
    marcó una vez y era una enumeración."""
    assert "15 y 30" not in str(a.HORAS)
    enumeracion = ("Vistos. Cítase a la audiencia para el día 3 de junio de "
                   "2099, con los artículos 15 y 30 del Código a la vista.")
    assert not a.clasificar(enumeracion)["horas"]

"""B402: contar las fórmulas y las palabras del lenguaje judicial, SIN nombres y sin guardar el caso (spec `docs/specs/B402-lenguaje-judicial-spec.md`, punto 3).

Datos sintéticos (R5): `ZARBULO QUENFI` es un apellido inventado; las IUE y cédulas son inventadas.
"""
from tests.taller_marca import solo_en_el_taller
import pathlib
import subprocess
import sys
from datetime import date

import lenguaje

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_un_apellido_inventado_no_entra_como_palabra():
    palabras, _ = lenguaje.contar("ZARBULO QUENFI presentó escrito")
    assert palabras["presento"] == 1 and palabras["escrito"] == 1
    assert "zarbulo" not in palabras and "quenfi" not in palabras
    assert set(palabras) <= lenguaje.VOCABULARIO, "SOLO palabras del vocabulario cerrado"


def test_una_oracion_con_un_nombre_no_deja_formula():
    """Un solo token desconocido descarta la oración ENTERA: no se marca, no se guarda."""
    _, formulas = lenguaje.contar("Cítese a ZARBULO QUENFI por el plazo de 10 días")
    assert formulas == {}


def test_los_huecos_se_marcan_y_la_formula_es_la_misma():
    a = "Se fija audiencia para el 12/03/2026 en el expediente 1-12345/2025."
    b = "Se fija audiencia para el 30/11/2027 en el expediente 999-99999/2099."
    fa, fb = lenguaje.contar(a)[1], lenguaje.contar(b)[1]
    assert fa and fa == fb, "dos oraciones con distinta IUE y fecha dan la misma huella"
    assert list(fa.values()) == ["se fija audiencia para el <fecha> en el expediente <iue>"]


def test_cada_marcador_tapa_lo_suyo():
    marcar = lenguaje.marcar
    assert marcar("expediente 1-12345/2025 y 999 - 99999 / 2099") == "expediente <iue> y <iue>"
    assert marcar("cedula 1.234.567-8 inventada") == "cedula <cedula> inventada"
    assert marcar("el 12/03/2026 y el 5 de marzo de 2026 y el 7 de setiembre de 2025") == "el <fecha> y el <fecha> y el <fecha>"
    assert marcar("por $ 1.500 y u$s 200 y ui 3,5") == "por <monto> y <monto> y <monto>"
    assert marcar("plazo de 10 dias") == "plazo de <n> dias"
    assert marcar("juzgado de la sede inventada", sedes=("sede inventada",)) == "juzgado de la <sede>"


def test_la_iue_no_queda_como_numeros_sueltos():
    """El orden importa: la IUE se tapa ANTES que los números sueltos; si no, quedaría «<n>-<n>/<n>» y la fórmula dependería de cómo se escribió."""
    assert "<n>" not in lenguaje.marcar("expediente 1-12345/2025")


def test_las_oraciones_cortan_por_punto_punto_y_coma_dos_puntos_y_salto_pero_no_dentro_de_una_iue_o_fecha():
    texto = "Visto: lo solicitado en el expediente 1-12345/2025. Téngase presente el escrito; traslado por diez días.\nAgréguese lo presentado el 12/03/2026 al expediente"
    assert lenguaje.oraciones(texto) == [
        "lo solicitado en el expediente 1-12345/2025", "tengase presente el escrito", "traslado por diez dias",
        "agreguese lo presentado el 12/03/2026 al expediente"]


def test_una_oracion_de_menos_de_cuatro_tokens_se_descarta():
    assert lenguaje.oraciones("Vista la solicitud. Traslado.") == []


def test_la_huella_es_estable_y_de_32_caracteres():
    h = lenguaje.huella("se fija audiencia para el <fecha>")
    assert h == lenguaje.huella("se fija audiencia para el <fecha>") and len(h) == 32 and h != lenguaje.huella("se fija audiencia")


def test_un_nombre_que_tambien_es_palabra_pasa_la_barrera_b_y_queda_para_el_umbral():
    """Rosa y Paz están en el vocabulario porque son palabras: la barrera (b) no los frena. La que los frena es el umbral de 5 fuentes distintas, que es de `registrar`."""
    if "paz" in lenguaje.VOCABULARIO:
        assert lenguaje.contar("el juez de paz resuelve el asunto")[1], "una oración con un nombre-palabra es una fórmula candidata"


def test_semana_es_el_lunes_de_la_semana_iso():
    assert lenguaje.semana(date(2026, 11, 4)) == date(2026, 11, 2)      # miércoles
    assert lenguaje.semana(date(2026, 11, 2)) == date(2026, 11, 2)      # lunes
    assert lenguaje.semana(date(2026, 11, 8)) == date(2026, 11, 2)      # domingo


def test_contar_no_tiene_estado_y_dos_corridas_dan_lo_mismo():
    t = "Se fija audiencia para el 12/03/2026 en el expediente 1-12345/2025. Traslado por diez días."
    assert lenguaje.contar(t) == lenguaje.contar(t)


@solo_en_el_taller
def test_el_vocabulario_sale_del_script(tmp_path):
    """El vocabulario es una lista blanca REGENERABLE: si se cambia un texto de usuario hay que volver a correr el script. Regenerar en un directorio temporal da el mismo archivo."""
    salida = tmp_path / "vocabulario.txt"
    r = subprocess.run([sys.executable, str(RAIZ / "scripts" / "lenguaje_vocabulario.py"), "--salida", str(salida)], cwd=RAIZ, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-400:]
    palabras = lambda p: {l for l in p.read_text(encoding="utf-8").split("\n") if l and not l.startswith("#")}
    # Las palabras que dejan de usarse en la web se quedan: con menos vocabulario se reconocen menos fórmulas de las resoluciones.
    assert palabras(salida) <= palabras(lenguaje.ARCHIVO_VOCABULARIO), \
        "el vocabulario quedó viejo: correr `.venv/bin/python scripts/lenguaje_vocabulario.py`"


def test_el_vocabulario_son_solo_palabras_en_minuscula_sin_tildes_ni_digitos():
    import re
    mal = [p for p in lenguaje.VOCABULARIO if not re.fullmatch(r"[a-z]+", p)]
    assert not mal, mal[:5]


def test_ningun_nombre_corriente_esta_en_el_vocabulario():
    """El verificador de B402 encontró "maria silva rodriguez" pasando como fórmula: los ejemplos de los textos de usuario traen nombres y entraban a la lista blanca."""
    from scripts import lenguaje_vocabulario
    fuera = lenguaje_vocabulario.excluidas()
    assert {"maria", "silva", "rodriguez", "fernanda", "paulo"} <= fuera
    assert not (lenguaje.VOCABULARIO & fuera), sorted(lenguaje.VOCABULARIO & fuera)
    assert lenguaje.contar("Se cita a Maria Silva Rodriguez para comparecer ante el juzgado")[1] == {}

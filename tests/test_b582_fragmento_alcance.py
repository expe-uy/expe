"""B582 y B901: la carátula se muestra SOLO en la pantalla «¿Es tu expediente?».

B582 (29/10/2026) mostraba los primeros 15 caracteres; B901 (bandeja 24/11/2026 23:00, A, sobre lo pedido a las
09:25) muestra la carátula entera. Lo que no cambia es el alcance: detrás del token o del canal verificado y después de
probarlo, traída en vivo y sin guardarla (21:00), y NUNCA en un aviso, un asunto, una vista previa ni la página de
resultado de quien busca sin haber dejado un correo. Datos inventados (R5)."""
import pathlib
import re

import textos
from bot import sesion

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CARATULA = "INVENTADA, ANA C/ OTRO INVENTADO, LUIS - DIVORCIO"
DATOS = {"sede": "Jdo.Ldo. Ejemplo 2ºT", "caratula": CARATULA, "movimientos_ws": 1}


def test_B901_la_pantalla_de_reconocimiento_muestra_la_caratula_entera_y_dice_que_es():
    salida = sesion.info_encontrado(DATOS, "03/09/2026")
    assert textos.ENCONTRADO_CARATULA.format(caratula=CARATULA) in salida.splitlines()
    assert "…" not in salida


def test_B901_una_caratula_larga_no_se_recorta():
    """Por el borde real (`datos_del_expediente`), con lo esperado escrito acá y no sacado de la función (14.3)."""
    larga = "INVENTADA, ANA C/ OTRO INVENTADO, LUIS Y OTROS - DAÑOS Y PERJUICIOS - COBRO DE PESOS"
    datos = sesion.datos_del_expediente(lambda iue: {"estado": "DATOS DEL EXPEDIENTE", "caratula": larga,
                                                     "movimientos": []}, "1-12345/2025")
    assert datos["caratula"] == larga
    assert textos.ENCONTRADO_CARATULA.format(caratula=larga) in sesion.info_encontrado(datos, "03/09/2026")


def test_B901_sin_caratula_la_linea_no_sale_ni_deja_hueco():
    salida = sesion.info_encontrado(dict(DATOS, caratula=""), "03/09/2026")
    assert "carátula" not in salida and "«»" not in salida and "\n\n\n" not in salida


def test_B901_la_caratula_se_limpia_del_html_del_web_service():
    assert sesion._caratula("INVENTADA, ANA<br>C/ OTRO  INVENTADO") == "INVENTADA, ANA C/ OTRO INVENTADO"
    assert sesion._caratula(None) == ""


# El resultado de quien busca sin haber dejado un correo lo arma `web/alta.py` (`alta_resultado.html`), y su test de R1 sobre la
# pantalla real es `tests/test_alta_resultado_primero.py::test_el_resultado_muestra_juzgado_y_ultimo_movimiento_sin_caratula_ni_fragmento`.


def test_ningun_otro_texto_tiene_donde_poner_la_caratula():
    """Un texto solo puede llevar la carátula si tiene el hueco `{caratula}`; hay uno solo."""
    con_hueco = [n for n in dir(textos) if n.isupper() and isinstance(getattr(textos, n), str) and "{caratula}" in getattr(textos, n)]
    assert con_hueco == ["ENCONTRADO_CARATULA"], con_hueco


def test_ninguna_plantilla_escribe_la_caratula():
    """Las páginas del alta reciben el bloque ya armado (`info`); ninguna lo arma ni lo nombra como variable. (La ficha de
    la página del expediente, `_ficha.html`, la trae en vivo detrás del token desde antes: es otro lugar y otra regla.)"""
    for p in sorted((RAIZ / "web" / "plantillas").glob("alta*.html")):
        if p.name == "alta_resultado.html":
            continue  # lleva la carátula con los nombres tapados (`textos.caratula_tapada`); la fija test_alta_resultado_primero
        for expresion in re.findall(r"\{\{[^}]*\}\}", p.read_text(encoding="utf-8")):
            assert "caratula" not in expresion and "fragmento" not in expresion, (p.name, expresion)


def test_la_caratula_del_reconocimiento_solo_la_arma_el_nucleo_y_se_define_en_textos():
    """Ningún otro módulo de producción arma el texto de la carátula del reconocimiento: si uno lo hiciera, tendría que
    entrar acá con su motivo."""
    patron = re.compile(r"ENCONTRADO_CARATULA")
    usan = set()
    for p in list(RAIZ.rglob("*.py")) + list((RAIZ / "web" / "plantillas").glob("*.html")):
        rel = p.relative_to(RAIZ).as_posix()
        if rel.startswith(("tests/", "scripts/", "local/", ".venv/", "informes/", "docs/", "db/")) or "/.venv/" in rel:
            continue
        if patron.search(p.read_text(encoding="utf-8")):
            usan.add(rel)
    assert usan == {"textos.py", "bot/sesion.py"}, usan

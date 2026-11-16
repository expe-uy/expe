"""B582 (29/10/2026, decisión del responsable): el fragmento de la carátula —15 caracteres— se muestra SOLO en la pantalla «¿Es tu expediente?».

Es la única excepción de R1, y esta es la regla que la mantiene única: el fragmento aparece detrás del token o del canal verificado y después de probarlo, y
NUNCA en un aviso, un asunto, una vista previa ni la página de resultado de quien busca sin haber dejado un correo. Datos inventados (R5)."""
import pathlib
import re

import textos
from bot import sesion

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FRAGMENTO = "INVENTADA, ANA "          # exactamente LARGO_FRAGMENTO caracteres
DATOS = {"sede": "Jdo.Ldo. Ejemplo 2ºT", "fragmento": FRAGMENTO, "movimientos_ws": 1}


def test_el_largo_del_fragmento_es_15():
    """El responsable, 29/10/2026: «Que sean 15 caracteres en vez de 10»."""
    assert textos.LARGO_FRAGMENTO == 15
    assert len(FRAGMENTO) == textos.LARGO_FRAGMENTO


def test_la_pantalla_de_reconocimiento_muestra_el_fragmento_y_dice_que_esta_cortado():
    salida = sesion.info_encontrado(DATOS, "03/09/2026")
    assert FRAGMENTO in salida
    assert "Mostramos solo el principio de la carátula (el nombre del juicio)." in salida


# El resultado de quien busca sin haber dejado un correo lo arma `web/alta.py` (`alta_resultado.html`), y su test de R1 sobre la
# pantalla real es `tests/test_alta_resultado_primero.py::test_el_resultado_muestra_juzgado_y_ultimo_movimiento_sin_caratula_ni_fragmento`.


def test_ningun_otro_texto_tiene_donde_poner_un_fragmento():
    """Un texto solo puede llevar el fragmento si tiene el hueco `{fragmento}`; hay uno solo."""
    con_hueco = [n for n in dir(textos) if n.isupper() and isinstance(getattr(textos, n), str) and "{fragmento}" in getattr(textos, n)]
    assert con_hueco == ["ENCONTRADO_FRAGMENTO"], con_hueco


def test_ninguna_plantilla_escribe_el_fragmento():
    """Las páginas reciben el bloque ya armado (`info`); ninguna lo arma ni lo nombra como variable."""
    for p in sorted((RAIZ / "web" / "plantillas").glob("*.html")):
        for expresion in re.findall(r"\{\{[^}]*\}\}", p.read_text(encoding="utf-8")):
            assert "fragmento" not in expresion, (p.name, expresion)


def test_el_fragmento_solo_lo_arma_y_lo_usa_el_nucleo_y_se_define_en_textos():
    """Ningún otro módulo de producción lee ni arma el fragmento: si uno lo hiciera, tendría que entrar acá con su motivo."""
    patron = re.compile(r"LARGO_FRAGMENTO|ENCONTRADO_FRAGMENTO|ENCONTRADO_POR_QUE_CORTADO|_fragmento\(|[\"']fragmento[\"']")
    usan = set()
    for p in list(RAIZ.rglob("*.py")) + list((RAIZ / "web" / "plantillas").glob("*.html")):
        rel = p.relative_to(RAIZ).as_posix()
        if rel.startswith(("tests/", "scripts/", "local/", ".venv/", "informes/", "docs/", "db/")) or "/.venv/" in rel:
            continue
        if patron.search(p.read_text(encoding="utf-8")):
            usan.add(rel)
    assert usan == {"textos.py", "bot/sesion.py"}, usan

"""B429: un solo componente para los botones de acción y otro para la línea de
las fuentes (bandeja `62ed2d8`, 14.4). La portada queda afuera: sus botones
tienen medida propia decidida por el responsable (20/09/2026)."""
import pathlib
import re

PLANTILLAS = pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas"
EXENTAS = {"portada.html", "base.html"}


def _plantillas():
    return [p for p in sorted(PLANTILLAS.glob("*.html")) if p.name not in EXENTAS]


def _sin_comentarios(texto):
    return re.sub(r"\{#.*?#\}", "", texto, flags=re.S)


def test_todo_boton_de_accion_lleva_boton_accion():
    sueltos = []
    for p in _plantillas():
        for m in re.finditer(r"<button\b[^>]*>|<a\b[^>]*class=\"[^\"]*\bboton\b[^\"]*\"[^>]*>",
                             _sin_comentarios(p.read_text(encoding="utf-8")), re.S):
            # B653: las TARJETAS DE ELECCIÓN («Telegram», «Correo») son botones que eligen, con su propia forma (`.tarjeta`), no botones de acción
            if "boton-accion" not in m.group(0) and "class=\"tarjeta " not in m.group(0):
                sueltos.append((p.name, m.group(0)[:80]))
    assert not sueltos, sueltos


def test_los_enlaces_a_las_fuentes_usan_el_componente_comun():
    cuerpo = (PLANTILLAS / "_edicto_cuerpo.html").read_text(encoding="utf-8")
    cuerpo = _sin_comentarios(cuerpo)
    assert 'class="fuentes">{{ textos.EDICTOS_VER_FUENTES_ANTES }}' in cuerpo
    # B644: con UNO y con VARIOS expedientes la línea de las fuentes es la MISMA macro (antes, con varios, cada uno llevaba el enlace viejo).
    assert "{{ fuentes_pj(todas[0]) }}" in cuerpo and "{{ fuentes_pj(iue) }}" in cuerpo and cuerpo.count("{{ fuentes_pj(") == 2
    assert "EDICTOS_PJ_EXPEDIENTE" not in cuerpo and not hasattr(__import__("textos"), "EDICTOS_PJ_EXPEDIENTE")
    assert "seguir-edicto__titulo\">{{ textos.EDICTOS_VER_FUENTES" not in cuerpo

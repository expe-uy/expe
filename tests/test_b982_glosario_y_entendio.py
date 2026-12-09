"""B982 (el responsable 30/11/2026 09:36), puntos (2) y (3).

(2) Opción A: cada término del glosario lleva una explicación «en una línea», y el prompt del resumen con IA y el control
las leen de ahí; ninguna explicación de palabra de juzgado queda escrita a mano en `llano_ia.py`, salvo «personal» en
«notifíquese personalmente», que no entra al glosario (ficha 1, sin validar por el abogado).
(3) «¿Se entendió?»: Sí y No debajo del resumen, «Gracias por responder.» igual para las dos, un contador por versión del
prompt y respuesta en `metricas_diarias`, sin texto, resolución, expediente ni persona (R2).
Los textos son inventados enteros (R5)."""
import _base_css
import re
from pathlib import Path

import pytest

import llano_ia
import metricas
import textos
from tests.test_b959_llano_ia import CORTA, RESUMEN, Modelo, con_modelo  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, montar  # noqa: F401  (fixture)
from web import glosario

RAIZ = Path(__file__).resolve().parent.parent
LINEAS = {
    "traslado": "se le manda a la otra parte lo que se presentó para que conteste",
    "vista": "se le manda a una parte lo que se presentó para que opine",
    "emplácese": "el juzgado llama a alguien para que se presente en el juicio",
    "emplazamiento": "el juzgado llama a alguien para que se presente en el juicio",
    "al despacho": "el expediente va al juez para que decida el próximo paso",
    "autos": "el expediente",
    "vista personal": "el juzgado avisa que hay algo nuevo en el expediente para que esa parte lo lea",
}
SEGUNDA_PERSONA = re.compile(r"\b(vos|tu|tus|te|ustedes|usted)\b", re.I)


# --- (2) la línea del glosario -----------------------------------------------------------------------------------

@pytest.mark.parametrize("termino, linea", LINEAS.items())
def test_cada_termino_lleva_la_linea_que_aprobo_el_responsable(termino, linea):
    assert glosario.linea(termino) == linea


@pytest.mark.parametrize("linea", sorted(set(LINEAS.values())))
def test_la_linea_no_trae_plazos_numeros_ni_segunda_persona(linea):
    # Si la trajera, el modelo la usaría y `verificar` descartaría el resumen.
    assert not re.search(r"\d|plazo|d[ií]as|horas", linea, re.I) and not SEGUNDA_PERSONA.search(linea)


def test_un_termino_sin_linea_no_entra_al_prompt():
    with pytest.raises(KeyError):
        glosario.linea("intervención jurisdiccional")
    with pytest.raises(KeyError):
        glosario.linea("no es un término")


def test_el_prompt_lleva_la_linea_del_glosario(monkeypatch):
    assert "«traslado» es que se le manda a la otra parte lo que se presentó para que conteste" in llano_ia.PROMPT
    # Si la línea del glosario cambia, el prompt cambia con ella: una sola fuente.
    cambiada = tuple(glosario.Termino(t.frase, t.definicion, t.patron, "OTRA LÍNEA" if t.frase == "vista" else t.linea)
                     for t in glosario.TERMINOS)
    monkeypatch.setattr(glosario, "TERMINOS", cambiada)
    assert "«vista» es que OTRA LÍNEA" in llano_ia._palabras_de_juzgado()


def test_ninguna_explicacion_de_juzgado_escrita_a_mano_en_llano_ia():
    """Las frases que explicaban a mano en el prompt de b959-7 no pueden volver a estar escritas en `llano_ia.py`."""
    codigo = (RAIZ / "llano_ia.py").read_text(encoding="utf-8")
    codigo = " ".join(codigo.split())
    for linea in LINEAS.values():
        assert linea not in codigo, linea
    for viejo in ("el expediente va al juez para que decida", "se le manda a la otra parte para que conteste",
                  "se le manda para que opine", "llamar a alguien para que se presente"):
        assert viejo not in codigo, viejo
    # La única explicación propia es «personal», dicha como tal.
    assert codigo.count("se le hace saber a esa parte en persona") == 1
    assert llano_ia.PERSONAL_SIN_GLOSARIO == "se le hace saber a esa parte en persona"
    assert "«notifíquese personalmente» es que se le hace saber a esa parte en persona" in llano_ia.PROMPT


def test_personal_suelto_no_entra_al_glosario():
    assert "personal" not in [t.frase for t in glosario.TERMINOS]


def test_la_regla_de_oraciones_cortas_va_en_el_prompt_nuevo():
    assert ("Oraciones cortas: cada una de 30 palabras o menos. Si una idea necesita más, partila en dos."
            in llano_ia.PROMPT)
    assert llano_ia.VERSION_PROMPT.startswith("b959-13 ")


# --- (3) «¿Se entendió?» ------------------------------------------------------------------------------------------

def _plano(html):
    return " ".join(html.split())


def test_los_textos_son_los_que_aprobo_el_responsable():
    assert (textos.LLANO_ENTENDIO_PREGUNTA, textos.LLANO_ENTENDIO_SI, textos.LLANO_ENTENDIO_NO,
            textos.LLANO_ENTENDIO_GRACIAS) == ("¿Se entendió?", "Sí", "No", "Gracias por responder.")


def test_la_clave_lleva_la_version_y_la_respuesta_y_nada_mas():
    assert metricas.llano_entendio("si") == "llano_entendio:b959-13:si"
    assert metricas.llano_entendio("no") == "llano_entendio:b959-13:no"
    for mala in ("", "tal vez", "SI", "si:otra", None):
        with pytest.raises(ValueError):
            metricas.llano_entendio(mala)


def test_con_resumen_la_caja_pregunta_con_si_y_no(montar, con_modelo):
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    assert RESUMEN in html and 'action="/v/tok/entendio"' in html
    assert textos.LLANO_ENTENDIO_PREGUNTA in html
    assert re.search(r'<button type="submit" name="respuesta" value="si"[^>]*>Sí</button>', html)
    assert re.search(r'<button type="submit" name="respuesta" value="no"[^>]*>No</button>', html)
    # Sin resumen no hay nada que preguntar si se entendió.
    assert llano_ia.OK == "ok"


def test_sin_resumen_no_pregunta(montar, con_modelo):
    con_modelo(Modelo(llano_ia.NO_SE_ENTIENDE))
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    html = cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True)
    assert textos.LLANO_ENTENDIO_PREGUNTA not in html and "/entendio" not in html


@pytest.mark.parametrize("respuesta", ["si", "no"])
def test_responder_cuenta_una_vez_y_dice_gracias_igual(montar, con_modelo, monkeypatch, respuesta):
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    contadas = []
    monkeypatch.setattr(metricas, "contar", lambda conn, fecha, clave, cuanto=1: contadas.append((clave, cuanto)))
    r = cliente.post("/v/tok/entendio", data={"respuesta": respuesta})
    # B998: 204 sin cuerpo, el navegador no cambia de página; el mensaje lo pone `llano.js` en el mismo lugar.
    assert r.status_code == 204 and r.get_data() == b""
    assert contadas == [(f"llano_entendio:b959-13:{respuesta}", 1)]


def test_el_formulario_trae_el_mensaje_en_la_region_viva_y_el_script_es_propio(montar, con_modelo):
    """B998: sin scripts en línea; el texto sale de `textos` por `data-gracias`; la región está vacía y oculta."""
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    html = cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True)
    assert f'data-gracias="{textos.LLANO_ENTENDIO_GRACIAS}"' in html
    assert re.search(r'<p class="llano__gracias" role="status" aria-live="polite"[^>]*hidden></p>', html)
    assert re.search(r'<script src="/static/llano\.js\?v=[0-9a-f]{10}" defer></script>', html)
    assert not re.search(r"<script(?![^>]*\bsrc=)", html) and "fetch(" not in html
    js = (Path(__file__).resolve().parent.parent / "web" / "static" / "llano.js").read_text(encoding="utf-8")
    # B1223: el único pedido del archivo es el de la explicación; la respuesta a «¿Se entendió?» sigue siendo el POST normal.
    assert js.count("fetch(") == 1 and "XMLHttpRequest" not in js and "data-gracias" in js


def test_responder_no_guarda_texto_resolucion_ni_expediente(montar, con_modelo, monkeypatch):
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    contadas = []
    monkeypatch.setattr(metricas, "contar", lambda conn, fecha, clave, cuanto=1: contadas.append(clave))
    cliente.post("/v/tok/entendio", data={"respuesta": "si", "numero": "3031/2026", "texto": RESUMEN})
    assert contadas == ["llano_entendio:b959-13:si"]
    assert not any(c in contadas[0] for c in ("3031", "2026", RESUMEN, "tok"))


def test_una_respuesta_fuera_de_la_lista_no_cuenta_nada(montar, con_modelo, monkeypatch):
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    contadas = []
    monkeypatch.setattr(metricas, "contar", lambda conn, fecha, clave, cuanto=1: contadas.append(clave))
    for mala in ("", "quizás", "si:x", "llano_ia:ok"):
        cliente.post("/v/tok/entendio", data={"respuesta": mala})
    assert contadas == []


def test_con_la_llave_apagada_no_cuenta(montar, monkeypatch):
    monkeypatch.setattr(llano_ia, "habilitado", lambda entorno=None: False)
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    contadas = []
    monkeypatch.setattr(metricas, "contar", lambda conn, fecha, clave, cuanto=1: contadas.append(clave))
    cliente.post("/v/tok/entendio", data={"respuesta": "si"})
    assert contadas == []


def test_el_atributo_hidden_gana_dentro_del_formulario_de_entendio():
    """B998: la captura a 360 px mostró Sí y No a la vista después de responder (un `display` de botón pisaba `hidden`)."""
    base = _base_css.leer((RAIZ / "web" / "plantillas" / "base.html"))
    assert re.search(r"\.llano__entendio \[hidden\]\s*\{\s*display:\s*none;?\s*\}", base)

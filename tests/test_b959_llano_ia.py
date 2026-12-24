"""B959 (el responsable 28/11/2026 18:31: 1C, 2A, 3A): la resolución en llano con un modelo, bajo demanda; desde B967 con la
llave de `politicas`, en el banco o en producción. Sin red: el modelo es un doble con la firma de `llano_ia.ClienteAnthropic.pedir`
(devuelve texto, tokens de entrada, tokens de salida y razón de parada, o lanza)."""
import logging

import pytest

import llano_ia
import textos
from tests.test_web import DECRETOS, fila, montar  # noqa: F401  (fixture)

# Inventada entera (R5), con las fórmulas de la captura del responsable de B958.
CORTA = ("Montevideo, 3 de noviembre de 2099. Téngase presente lo informado con vista personal a las partes. "
         "Desglósase las fs. 103 y 104 y agréguense al expediente que corresponde.")
RESUMEN = ("El juzgado toma nota de lo que se le informó y deja que las partes lo vean en persona. Además, sacó las "
           "hojas 103 y 104, que estaban en este expediente por error, y las pasó al expediente que corresponde.")
RELATO = "En la audiencia la compareciente relató con detalle su situación de salud y la de su familia. " * 20


class Modelo:
    """El doble: anota qué se le mandó y contesta lo que se le diga."""

    def __init__(self, respuesta=RESUMEN, lanza=None, parada="end_turn"):
        self.respuesta, self.lanza, self.parada, self.pedidos = respuesta, lanza, parada, []

    def pedir(self, prompt):
        self.pedidos.append(prompt)
        if self.lanza:
            raise self.lanza
        return self.respuesta, 300, 80, self.parada


# --- la separación con reglas (condiciones 2, 3 y 9) ---------------------------

def test_una_resolucion_corta_va_entera():
    assert llano_ia.parte_resolutiva(CORTA) == CORTA


def test_una_linea_no_se_le_pide_a_nadie():
    m = Modelo()
    assert llano_ia.explicar("Agréguese. Cúmplase.", m).estado == llano_ia.SIN_PEDIDO
    assert m.pedidos == []


def test_una_larga_se_corta_en_la_marca_y_el_relato_no_sale():
    m = Modelo("El juzgado pide un informe a la parte.")
    texto = RELATO + "RESUELVO: Pídase un informe a la parte actora."
    r = llano_ia.explicar(texto, m)
    assert r.estado == llano_ia.OK
    assert "salud" not in m.pedidos[0] and "RESUELVO: Pídase un informe" in m.pedidos[0]


def test_una_larga_sin_marca_no_tiene_resumen():
    m = Modelo()
    assert llano_ia.explicar(RELATO, m).estado == llano_ia.SIN_PEDIDO and m.pedidos == []


# --- la verificación (condiciones 8 y 9) -------------------------------------

@pytest.mark.parametrize("salida, motivo", [
    ("El juzgado le da a la parte 10 días para contestar.", "numero que el texto no dice"),
    ("El juzgado le da a la otra parte un plazo para contestar.", "fecha o plazo que el texto no dice"),
    ("El juzgado fija la audiencia para marzo.", "fecha o plazo que el texto no dice"),
    ("El juzgado toma nota de lo que informó Rodríguez.", "nombre que el texto no dice"),
    ("No puedo resumir esto: necesitaría el texto completo de la resolución.", "habla del pedido"),
    ("El texto proporcionado es muy corto.", "habla del pedido"),
    ("", "vacia"),
])
def test_lo_que_inventa_o_habla_del_pedido_se_descarta(salida, motivo):
    assert llano_ia.verificar(salida, CORTA) == motivo


def test_los_dos_ejemplos_del_responsable_pasan():
    """Si la verificación descartara los ejemplos que el responsable aprobó, descartaría todo lo bueno."""
    assert llano_ia.verificar(RESUMEN, CORTA) == ""
    original = ("Por presentado el nuevo patrocinio letrado, téngase por revocado el anterior, notifíquese al "
                "profesional cesante en su domicilio. Téngase por constituido el nuevo domicilio electrónico para "
                "las notificaciones, que sustituye al anterior.")
    ejemplo = ("El juzgado acepta el cambio de abogado: el nuevo reemplaza al anterior, y al anterior se le avisa en "
               "su domicilio. También anota el nuevo domicilio electrónico para las notificaciones, que reemplaza al "
               "que había.")
    assert llano_ia.verificar(ejemplo, original) == ""


def test_lo_desproporcionado_se_descarta():
    assert llano_ia.verificar("El juzgado toma nota. " * 30, CORTA) == "mas largo que el original"


def test_no_se_entiende_no_es_un_resumen():
    assert llano_ia.explicar(CORTA, Modelo(llano_ia.NO_SE_ENTIENDE)).estado == llano_ia.NO_ENTENDIBLE


def test_si_el_modelo_falla_no_lanza_y_el_log_no_lleva_texto(caplog):
    caplog.set_level(logging.INFO)
    r = llano_ia.explicar(CORTA, Modelo(lanza=RuntimeError(CORTA)))
    assert r.estado == llano_ia.FALLO and r.motivo == "RuntimeError"
    assert "103" not in caplog.text and "informado" not in caplog.text


def test_un_descarte_no_loguea_la_salida(caplog):
    caplog.set_level(logging.INFO)
    llano_ia.explicar(CORTA, Modelo("El juzgado le da 10 días a Rodríguez."))
    assert "Rodríguez" not in caplog.text and "10 días" not in caplog.text


# --- B961: la segunda vuelta de las muestras (el responsable 28/11/2026 19:25) -----------

def test_una_respuesta_cortada_en_el_tope_se_descarta_aunque_se_lea_completa(caplog):
    """La 19 de B959: «El juzgado toma nota del domicilio que se informó.» se lee entera y le falta el emplazamiento
    por cedulón. Ninguna verificación del texto la agarra; la agarra la razón de parada."""
    caplog.set_level(logging.INFO)
    original = "Téngase presente el domicilio denunciado. Reitérese el emplazamiento en el nuevo domicilio, por cedulón."
    cortada = "El juzgado toma nota del domicilio que se informó."
    assert llano_ia.verificar(cortada, original) == "", "el caso tiene que ser uno que la verificación deja pasar"
    r = llano_ia.explicar(original, Modelo(cortada, parada="max_tokens"))
    assert r.estado == llano_ia.DESCARTADO and r.motivo == llano_ia.CORTADA and r.texto == ""
    assert "domicilio" not in caplog.text
    assert llano_ia.explicar(original, Modelo(cortada)).estado == llano_ia.OK, "el mismo texto entero sí se muestra"


@pytest.mark.parametrize("original, resumen", [
    # La 5: «diez días» del texto, en letras o en cifras, y «término» dicho «plazo».
    ("Vista al Ministerio Público por el término de diez días.",
     "El juzgado le manda el expediente al Ministerio Público para que opine, y le da un plazo de diez días."),
    ("Vista al Ministerio Público por el término de diez días.",
     "El juzgado le manda el expediente al Ministerio Público para que opine, y le da un plazo de 10 días."),
    # La 9: noventa días.
    ("Emplácese a la parte demandada para que comparezca a estar a derecho en el término de noventa días, bajo "
     "apercibimiento de designársele defensor de oficio. Publíquense edictos.",
     "El juzgado llama a la parte demandada a presentarse en el juicio en un plazo de 90 días. Si no se presenta, "
     "le nombra un defensor de oficio. Además, ordena publicar edictos."),
    # La 15: cinco días.
    ("Intímase a la parte actora a agregar la copia de su documento de identidad en el término de cinco días, bajo "
     "apercibimiento de tenerla por desistida.",
     "El juzgado le pide a la parte que demandó que agregue la copia de su documento en un plazo de cinco días. Si no "
     "lo hace, el juzgado puede dar por abandonado su reclamo."),
    # La 16: «término legal» sin número, y el resumen tampoco pone número.
    ("Por interpuesto en tiempo y forma el recurso de apelación. Confiérese traslado a la contraparte por el término "
     "legal.",
     "El juzgado acepta la apelación y se la manda a la otra parte para que conteste en el plazo que fija la ley."),
])
def test_un_plazo_que_el_texto_si_dice_pasa(original, resumen):
    assert llano_ia.verificar(resumen, original) == ""


@pytest.mark.parametrize("original, resumen, motivo", [
    # «término legal» sin número: si el resumen le pone uno, lo inventó, en letras o en cifras.
    ("Confiérese traslado a la contraparte por el término legal.",
     "El juzgado le manda el escrito a la otra parte para que conteste en diez días.", "numero que el texto no dice"),
    ("Confiérese traslado a la contraparte por el término legal.",
     "El juzgado le manda el escrito a la otra parte para que conteste en 10 días.", "numero que el texto no dice"),
    # Diez no es noventa.
    ("Vista al Ministerio Público por el término de diez días.",
     "El juzgado le da al Ministerio Público noventa días para opinar.", "numero que el texto no dice"),
    # «hábiles» sigue siendo un plazo que el texto no dice: no es sinónimo de nada.
    ("Vista al Ministerio Público por el término de diez días.",
     "El juzgado le da al Ministerio Público diez días hábiles para opinar.", "fecha o plazo que el texto no dice"),
    # Y un plazo donde el texto no tiene ninguno sigue saliendo.
    ("Agréguese y téngase presente. Pasen los autos a despacho.",
     "El juzgado agrega el escrito y le da un plazo a la otra parte.", "fecha o plazo que el texto no dice"),
])
def test_un_plazo_que_el_texto_no_dice_sigue_descartandose(original, resumen, motivo):
    assert llano_ia.verificar(resumen, original) == motivo


def test_un_numero_en_letras_que_no_es_cantidad_no_descarta():
    """«las dos partes» por «las partes» no inventa nada; si «dos» contara, se perdería la 10 de B959."""
    original = ("Convócase a las partes a audiencia preliminar para el día 12 de marzo de 2099 a la hora 10:30, bajo "
                "los apercibimientos de ley. Notifíquese.")
    resumen = "El juzgado llama a las dos partes a una audiencia el 12 de marzo de 2099 a las 10:30."
    assert llano_ia.verificar(resumen, original) == ""


@pytest.mark.parametrize("letras, cifra", [
    ("treinta y cinco días", "35"), ("ciento veinte días", "120"), ("veinte por ciento", "20"),
    ("dos mil noventa y nueve hojas", "2099"), ("seis días", "6"),
])
def test_los_numeros_en_letras_valen_su_cifra(letras, cifra):
    assert llano_ia._cantidades(llano_ia._normal(letras), todas=False) == {cifra}


def test_el_prompt_pide_traducir_la_jerga_y_ser_breve():
    """B961 (b959-2); sigue en b959-3."""
    p = llano_ia.PROMPT
    assert "pasa a despacho" in p and "apercibimiento" in p and "Traducí" in p and "Breve" in p


# --- B963: la tercera vuelta (el responsable 28/11/2026 21:38, «que lo que no comprenda no trate de inventar») -----

def test_el_prompt_b959_3_pide_tercera_persona_no_queda_clara_y_nada_de_tramites():
    """Lo de b959-3 sigue en b959-4 (B970)."""
    assert llano_ia.VERSION_PROMPT.startswith(("b959-4", "b959-5", "b959-6", "b959-7", "b959-8", "b959-9", "b959-10", "b959-11", "b959-13", "b959-14", "b959-15", "b959-16"))  # B978: b959-5 a b959-7 conservan lo de b959-4
    p = llano_ia.PROMPT
    assert "tercera persona" in p and "nunca le hables a ella" in p and "«ustedes»" in p
    assert "tuteando" not in p and "Escribile a la persona" not in p, "b959-2 pedía hablarle a la persona"
    assert llano_ia.NO_QUEDA_CLARA in p and "no lo adivines" in p
    assert "No expliques cómo se hace un trámite" in p
    # «nada del texto»: NO_SE_ENTIENDE queda para cuando no se entiende nada; si no, se perdía la 6 entera.
    assert f"no se entiende nada del texto, contestá exactamente {llano_ia.NO_SE_ENTIENDE}" in p


def test_el_pedido_lleva_el_prompt_b959_3_y_despues_la_resolucion():
    m = Modelo()
    llano_ia.explicar(CORTA, m)
    assert m.pedidos == [llano_ia.PROMPT + CORTA]
    assert m.pedidos[0].index(llano_ia.NO_QUEDA_CLARA) < m.pedidos[0].index("La resolución:")


@pytest.mark.parametrize("resumen", [
    # La 20 de la segunda vuelta, tal cual.
    "El juzgado frena el juicio por treinta días, a pedido de las partes, para que intenten ponerse de acuerdo "
    "entre ustedes.",
    "El juzgado frena el juicio treinta días para que vos y la otra parte intenten un acuerdo.",
    "El juzgado te da treinta días para intentar un acuerdo.",
    "El juzgado frena el juicio treinta días: si llegás a un acuerdo, tenés que avisar.",
])
def test_un_resumen_en_segunda_persona_se_descarta(resumen):
    original = ("Atento a lo manifestado por las partes, suspéndese el curso de los presentes por el término de "
                "treinta días a fin de que intenten un acuerdo.")
    assert llano_ia.verificar(resumen, original) == "le habla a quien lee"


def test_en_tercera_persona_pasa_y_los_presentes_no_es_segunda_persona():
    original = ("Atento a lo manifestado por las partes, suspéndese el curso de los presentes por el término de "
                "treinta días a fin de que intenten un acuerdo.")
    for resumen in ("El juzgado frena el juicio por treinta días, a pedido de las partes, para que intenten ponerse "
                    "de acuerdo entre ellas.",
                    "El juzgado suspende los presentes por treinta días y les pide a las partes que intenten un acuerdo."):
        assert llano_ia.verificar(resumen, original) == ""


def test_esta_parte_no_queda_clara_pasa_la_verificacion_y_se_muestra():
    """La 6 de la segunda vuelta dio NO_SE_ENTIENDE entera. Con b959-3 se explica lo que se entiende y lo otro se dice
    que no queda claro: eso es un resumen mostrable, no un descarte."""
    original = "Estése a lo dispuesto a fs. 45. Cumplido, archívese."
    resumen = (f"El juzgado ordena archivar el expediente cuando se cumpla lo pedido. Lo que dice sobre la hoja 45: "
               f"{llano_ia.NO_QUEDA_CLARA}.")
    assert llano_ia.verificar(resumen, original) == ""
    r = llano_ia.explicar(original, Modelo(resumen))
    assert r.estado == llano_ia.OK and llano_ia.NO_QUEDA_CLARA in r.texto


NOVENTA = ("Emplácese a la parte demandada para que comparezca a estar a derecho en el término de noventa días, bajo "
           "apercibimiento de designársele defensor de oficio. Publíquense edictos.")


@pytest.mark.parametrize("original, resumen", [
    # La 9 de la segunda vuelta: el cargo con mayúscula no es un nombre (el resumen descartado no quedó guardado, R2;
    # estas son las formas en que el modelo lo escribe).
    (NOVENTA, "El juzgado llama a la parte demandada a presentarse en el juicio en un plazo de 90 días. Si no se "
              "presenta, le nombra un Defensor de Oficio. Además, ordena publicar edictos."),
    (NOVENTA, "El juzgado llama a la parte demandada a presentarse en noventa días; si no lo hace, la representa "
              "alguien de la Defensoría Pública. También ordena publicar edictos."),
    ("Vista al Ministerio Público por el término de diez días.",
     "El juzgado le manda el expediente a la Fiscalía para que opine en diez días."),
    ("Elévense los autos al superior.",
     "El juzgado manda el expediente al Tribunal de Apelaciones para que revise lo decidido."),
    ("Pase a la Oficina Actuaria a sus efectos.",
     "El juzgado le pasa el expediente a la Oficina Actuaria para que siga el trámite."),
])
def test_un_cargo_con_mayuscula_no_es_un_nombre(original, resumen):
    assert llano_ia.verificar(resumen, original) == ""


def test_un_nombre_al_lado_de_un_cargo_sigue_descartandose():
    resumen = "El juzgado llama a la parte demandada; si no viene en noventa días, la representa el Defensor Martínez."
    assert llano_ia.verificar(resumen, NOVENTA) == "nombre que el texto no dice"


# --- la llave (condición 1; desde B967, también en producción) ------------------

@pytest.mark.parametrize("entorno, prendido", [
    ({}, False),
    ({"EXPE_PJ_INVENTADO": "1"}, False),
    ({"EXPE_LLANO_IA": "1"}, True),
    ({"EXPE_LLANO_IA": "1", "EXPE_PJ_INVENTADO": "1"}, True),
])
def test_habilitado_es_la_llave_y_ya_no_pide_el_pj_inventado(entorno, prendido):
    assert llano_ia.habilitado(entorno) is prendido


def test_sin_clave_no_hay_cliente(monkeypatch):
    monkeypatch.setenv("EXPE_LLANO_IA", "1")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert llano_ia.cliente_del_entorno() is None


def test_el_cliente_real_arma_el_pedido_de_la_api():
    """La firma del pedido, contra un doble de la sesión HTTP: modelo, tope, clave en la cabecera y el texto en el
    mensaje; y lo que devuelve sale de `content` y `usage`."""
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"content": [{"type": "thinking", "thinking": "a ver"}, {"type": "text", "text": "El juzgado..."}],
                    "usage": {"input_tokens": 312, "output_tokens": 41}, "stop_reason": "end_turn"}

    class Http:
        def post(self, url, timeout, json, headers):
            self.visto = (url, timeout, json, headers)
            return Resp()

    http = Http()
    c = llano_ia.ClienteAnthropic("clave-de-mentira", sesion=http)
    assert c.pedir("hola") == ("El juzgado...", 312, 41, "end_turn")
    url, tope, cuerpo, cab = http.visto
    assert url == llano_ia.URL_API and tope == llano_ia.TOPE_SEGUNDOS
    # B961: el razonamiento gastaba el tope sin verse; va apagado y el tope es el de la constante. B962: apagado es
    # `between_tools` en este modelo (`disabled` lo rechaza la API); el literal, no la constante, para que no se mueva solo.
    assert cuerpo["thinking"] == {"type": "between_tools"} and cuerpo["max_tokens"] == llano_ia.TOPE_SALIDA
    assert "disabled" not in str(cuerpo)
    assert cuerpo["model"] == llano_ia.MODELO and cuerpo["messages"] == [{"role": "user", "content": "hola"}]
    assert cab["x-api-key"] == "clave-de-mentira"


class _RespError:
    def __init__(self, estado, cuerpo):
        self.status_code, self._cuerpo = estado, cuerpo

    def raise_for_status(self):
        raise AssertionError("con estado de error no se llega acá")

    def json(self):
        if isinstance(self._cuerpo, Exception):
            raise self._cuerpo
        return self._cuerpo


class _HttpFijo:
    def __init__(self, resp):
        self.resp = resp

    def post(self, url, timeout, json, headers):
        return self.resp


def _con_error(cuerpo, estado=400, clave="clave-de-mentira"):
    return llano_ia.ClienteAnthropic(clave, sesion=_HttpFijo(_RespError(estado, cuerpo)))


def _error(tipo, mensaje):
    return {"type": "error", "error": {"type": tipo, "message": mensaje}}


def test_un_error_de_la_api_queda_con_su_tipo_y_su_mensaje(caplog):
    """B962: la segunda vuelta de B961 frenó con «HTTPError» y nada más; lo que decía la API lo tuvo que ir a buscar
    el responsable a mano. Ahora el motivo y el log llevan el estado, el tipo y el mensaje."""
    cuerpo = _error("invalid_request_error", "To turn thinking off on this model, send between_tools instead.")
    with caplog.at_level("WARNING", logger="llano_ia"):
        r = llano_ia.explicar(CORTA, _con_error(cuerpo))
    assert r.estado == llano_ia.FALLO and r.texto == ""
    assert r.motivo == "HTTP 400 invalid_request_error: To turn thinking off on this model, send between_tools instead."
    assert "invalid_request_error" in caplog.text and "between_tools" in caplog.text


def test_el_error_de_la_api_no_lleva_la_clave_ni_el_texto(caplog):
    clave = "sk-ant-de-prueba-123"
    r = llano_ia.explicar(CORTA, _con_error(_error("authentication_error", "invalid x-api-key " + clave), 401, clave))
    assert clave not in r.motivo and "[clave]" in r.motivo and r.motivo.startswith("HTTP 401 authentication_error")
    pedazo = llano_ia.parte_resolutiva(CORTA)[5:60]
    with caplog.at_level("INFO", logger="llano_ia"):
        r = llano_ia.explicar(CORTA, _con_error(_error("invalid_request_error", "bad content: " + pedazo)))
    assert pedazo not in r.motivo and pedazo not in caplog.text and "no se guarda" in r.motivo
    largo = llano_ia.explicar(CORTA, _con_error(_error("overloaded_error", "x" * 5000), 529))
    assert len(largo.motivo) <= len("HTTP 529 overloaded_error: ") + llano_ia.LARGO_ERROR


def test_un_error_sin_cuerpo_legible_queda_con_el_estado():
    r = llano_ia.explicar(CORTA, _con_error(ValueError("no es json"), 502))
    assert r.estado == llano_ia.FALLO and r.motivo == "HTTP 502 error"


# --- la página ------------------------------------------------------------------

@pytest.fixture
def con_modelo(monkeypatch):
    # La llave se prende directo, sin tocar el entorno (la sostiene `test_habilitado_es_la_llave_y_ya_no_pide_el_pj_inventado`).
    def _poner(modelo):
        monkeypatch.setattr(llano_ia, "habilitado", lambda entorno=None: True)
        monkeypatch.setattr(llano_ia, "cliente_del_entorno", lambda: modelo)
        return modelo
    return _poner


def _plano(html):
    return " ".join(html.split())


def test_sin_habilitar_el_boton_sigue_contando(montar, monkeypatch):
    monkeypatch.delenv("EXPE_LLANO_IA", raising=False)
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    html = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert textos.EXPLICACION_BOTON in html and textos.EXPLICACION_BOTON_IA not in html
    r = cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True)
    assert textos.EXPLICACION_ANOTADA_TITULO in r and textos.LLANO_IA_TITULO not in r


def test_abrir_la_pagina_no_llama_al_modelo(montar, con_modelo):
    """Bajo demanda (condición 6): el texto que nadie pidió explicar no sale."""
    m = con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    html = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert m.pedidos == []
    assert textos.EXPLICACION_BOTON_IA in html and textos.LLANO_IA_ESPERANDO in html   # B972: la espera, en la caja
    assert 'name="numero" value="3031/2026"' in html


def test_el_boton_pone_en_llano_arriba_de_la_cita_y_saca_la_caja(montar, con_modelo):
    m = con_modelo(Modelo())
    # Con una fórmula de la caja («Cumplido archívese»): sin ella la caja no aparece nunca y el test no prueba nada.
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA + " Cumplido archívese.")
    antes = _plano(cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True))
    # B972: con la llave prendida la caja de frases no sale ni antes de apretar; la única es «En lenguaje llano».
    # B989: antes de apretar, la caja es el botón solo; el título sale con la respuesta.
    assert textos.FORMULAS_LLANO_ENCABEZADO not in antes and textos.EXPLICACION_BOTON_IA in antes
    assert textos.LLANO_IA_TITULO not in antes
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    assert len(m.pedidos) == 1
    assert html.index(textos.LLANO_IA_TITULO) < html.index(RESUMEN) < html.index('class="resolucion"')
    # B967 (el responsable 22:54): sin la nota «Si algo no coincide con el texto de arriba, vale lo que dice el juzgado».
    assert not hasattr(textos, "LLANO_IA_NOTA") and "vale lo que dice el juzgado" not in html
    assert textos.FORMULAS_LLANO_ENCABEZADO not in html and textos.FORMULAS_LLANO_NOTA not in html
    assert textos.EXPLICACION_BOTON_IA not in html       # ya explicada, no se ofrece otra vez


def test_un_numero_de_otro_expediente_no_se_explica(montar, con_modelo):
    m = con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    r = cliente.post("/v/tok/explicacion", data={"numero": "9999/2026"})
    assert r.status_code == 404 and m.pedidos == []


def test_si_se_descarta_la_pagina_lo_dice_y_no_vuelve_la_caja_de_frases(montar, con_modelo):
    con_modelo(Modelo("El juzgado le da 10 días a la otra parte."))
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    assert textos.LLANO_IA_SIN_RESUMEN in html and "10 días" not in html
    assert 'class="resolucion"' in html and textos.FORMULAS_LLANO_ENCABEZADO not in html   # B972


def test_si_no_se_entiende_lo_dice(montar, con_modelo):
    con_modelo(Modelo(llano_ia.NO_SE_ENTIENDE))
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    assert textos.LLANO_IA_SIN_RESUMEN in html and llano_ia.NO_SE_ENTIENDE not in html


def test_b965_en_lenguaje_llano_sin_decir_que_lo_escribio_un_programa(montar, con_modelo):
    """B965 (el responsable 28/11/2026 22:51): el título es «En lenguaje llano», sin «(lo escribió un programa)», y bajo el botón
    queda solo la espera. Los literales van fijos: si alguien vuelve a poner el aviso, este test lo dice. Desde B972 la
    espera es la animación, sin «Tarda unos segundos.»."""
    assert textos.LLANO_IA_TITULO == "En lenguaje llano"
    assert not hasattr(textos, "EXPLICACION_AVISO_IA")
    con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    antes = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert "Tarda unos segundos" not in antes and 'id="explicacion-aviso"' not in antes
    despues = cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True)
    assert '<h3 class="llano__titulo" id="en-llano-titulo">En lenguaje llano</h3>' in despues
    for pagina in (antes, despues):
        assert "lo escribe un programa" not in pagina.lower()
        assert "lo escribió un programa" not in pagina.lower()

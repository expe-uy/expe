"""B978 (el responsable 29/11/2026 10:10, sobre la tanda B968 con b959-4): el prompt b959-5 y las frases de sentido fijo.

(1) cuando el texto nombra la consecuencia de un apercibimiento, el resumen la dice, y no «puede haber una
consecuencia»; (2) «Estése a lo dispuesto» y «Estese al señalamiento de autos» tienen una versión validada y no pasan
por la IA; (3) DPS sin explicar (hasta B990). Los casos están inventados enteros, con la forma de los de la tanda (R2, R5)."""
import pytest

import llano_ia
import textos
from tests.test_b959_llano_ia import Modelo, _plano, con_modelo  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, montar  # noqa: F401  (fixture)

# --- (1) el apercibimiento con su consecuencia -------------------------------------------------------------

EMPLAZAMIENTO = ("Emplácese a la parte demandada para que comparezca a estar a derecho en el término legal, bajo "
                 "apercibimiento de designársele Defensor de Oficio.")


def test_el_prompt_b959_5_pide_decir_la_consecuencia_que_el_texto_nombra():
    assert llano_ia.VERSION_PROMPT.startswith(("b959-5", "b959-6", "b959-7", "b959-8", "b959-9", "b959-10", "b959-11", "b959-13", "b959-14", "b959-15", "b959-16"))  # b959-6 y b959-7 conservan lo de b959-5
    p = llano_ia.PROMPT
    assert "cuando el texto nombra esa consecuencia, decila" in p
    assert "nunca la cambies por una consecuencia sin nombre" in p
    assert "«bajo apercibimiento de designarse defensor de oficio» es que, si no cumple, el juzgado le nombra" in p
    # La regla vieja queda solo para cuando el texto no dice de qué.
    assert "Solo si dice «bajo apercibimiento» y no dice de qué" in p


def test_el_resumen_que_dice_la_consecuencia_pasa_la_verificacion():
    resumen = ("El juzgado llama a la parte demandada para que se presente en el juicio en el plazo que marca la ley. "
               "Si no se presenta, le nombra un Defensor de Oficio.")
    assert llano_ia.verificar(resumen, EMPLAZAMIENTO) == ""
    r = llano_ia.explicar(EMPLAZAMIENTO, Modelo(resumen))
    assert r.estado == llano_ia.OK and r.texto == resumen


# El responsable 10:47 (bandeja c2a4dc3c): el apercibimiento que no dice de qué se dice con una frase textual, con «va a haber».
APERCIBIMIENTO_VAGO = "Agréguense los recaudos en el plazo de diez días, bajo apercibimiento."
SIN_OBJETO = "El juzgado avisa que, si no se cumple, va a haber una consecuencia, pero el texto no dice cuál."


def test_el_apercibimiento_sin_objeto_se_dice_con_la_frase_del_responsable():
    assert llano_ia.APERCIBIMIENTO_SIN_OBJETO == SIN_OBJETO
    p = llano_ia.PROMPT
    assert f"Solo si dice «bajo apercibimiento» y no dice de qué, decí exactamente: {SIN_OBJETO}" in p
    assert "puede haber una consecuencia" not in p, "la frase vieja no queda en ningún lado del prompt"


def test_el_resumen_con_la_frase_del_responsable_pasa_la_verificacion():
    resumen = "El juzgado pide que se agreguen los papeles que faltan en diez días. " + SIN_OBJETO
    assert llano_ia.verificar(resumen, APERCIBIMIENTO_VAGO) == ""
    r = llano_ia.explicar(APERCIBIMIENTO_VAGO, Modelo(resumen))
    assert r.estado == llano_ia.OK and r.texto == resumen


# --- (2) las frases de sentido fijo --------------------------------------------------------------------------

# (B1265): la misma versión en la caja, el glosario y la frase fija.
ESTESE = ("El juzgado se remite a lo que ya había decidido sobre ese tema. Eso sigue valiendo y no hay una decisión "
          "nueva.")
SENALAMIENTO = "El juzgado dice que se mantiene la audiencia que ya estaba fijada."


def test_las_versiones_validadas():
    assert textos.LLANO_FIJAS["Estése a lo dispuesto"] == ESTESE
    assert textos.LLANO_FIJAS["Estése al señalamiento de autos"] == SENALAMIENTO
    assert textos.llano_fija([ESTESE]) == ESTESE
    assert set(textos.LLANO_FIJAS) == set(llano_ia.VARIANTES_FIJAS), "las mismas claves en los dos lados (14.4)"


@pytest.mark.parametrize("texto, esperado", [
    ("Estése a lo dispuesto.", ESTESE),
    ("Estese a lo ordenado.", ESTESE),
    ("Estése a lo dispuesto a fs. 45.", ESTESE),
    ("Estése a lo resuelto a fojas 12. Notifíquese.", ESTESE),
    ("Estese al señalamiento de autos.", SENALAMIENTO),
    ("ESTÉSE AL SEÑALAMIENTO DE AUTOS.", SENALAMIENTO),
    ("Estése al señalamiento efectuado a fs. 30.", SENALAMIENTO),
    ("Estése a lo dispuesto y al señalamiento de autos.", None),   # «y al» no es la frase: va al modelo
    ("Estése a lo dispuesto. Estese al señalamiento de autos.",
     ESTESE + " " + SENALAMIENTO),
])
def test_una_resolucion_que_solo_trae_frases_fijas_tiene_su_version(texto, esperado):
    assert llano_ia.frase_fija(texto) == esperado


@pytest.mark.parametrize("texto", [
    "Estése a lo dispuesto a fs. 45. Cumplido, archívese.",     # archivar es una decisión más
    "Estese al señalamiento de autos y cítese a la perita.",
    "Agréguese y téngase presente lo manifestado.",              # ninguna frase fija
    "",
    None,
])
def test_lo_que_dice_algo_mas_no_es_una_frase_fija(texto):
    assert llano_ia.frase_fija(texto) is None


def test_la_frase_fija_no_va_al_modelo_y_se_muestra():
    m = Modelo()
    r = llano_ia.explicar("Estese al señalamiento de autos.", m)
    assert m.pedidos == [], "sin pedido y sin costo"
    assert r.estado == llano_ia.OK and r.texto == SENALAMIENTO and r.entrada == r.salida == 0
    # Antes de B978 esto era SIN_PEDIDO (cinco palabras): la persona no veía nada.
    assert llano_ia.parte_resolutiva("Estese al señalamiento de autos.") is None


def test_una_resolucion_con_mas_que_la_frase_va_al_modelo_con_las_versiones_en_el_prompt():
    m = Modelo()
    texto = "Estése a lo dispuesto a fs. 45. Cumplido, archívese el expediente."
    llano_ia.explicar(texto, m)
    assert m.pedidos == [llano_ia.PROMPT + texto]
    # El prompt lee las versiones del mismo lugar que la caja (14.4).
    for frase, version in textos.LLANO_FIJAS.items():
        assert f"«{frase}» se explica así: {version}" in m.pedidos[0]


def test_la_pagina_muestra_la_version_fija(montar, con_modelo):
    m = con_modelo(Modelo())
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto="Estese al señalamiento de autos.")
    html = _plano(cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"}).get_data(as_text=True))
    assert SENALAMIENTO in html and textos.LLANO_IA_SIN_RESUMEN not in html and m.pedidos == []


# --- (3) DPS: sin significado hasta B990 (chat 16:50), que le dio fuente; la prueba vive en test_b990_glosario.py ---


# --- el responsable 15:22 (bandeja 37db772a), sobre la corrida con b959-5: b959-6 ------------------------------------------

# (1) «cuando no se sabe la sigla, se deja la sigla». QRX está inventada y no está en ninguna lista.
SIGLA_INVENTADA = "Solicítese informe al QRX sobre la situación del hogar, en el plazo de diez días."


def test_b959_6_deja_la_sigla_que_no_esta_en_la_lista():
    assert llano_ia.VERSION_PROMPT.startswith(("b959-6", "b959-7", "b959-8", "b959-9", "b959-10", "b959-11", "b959-13", "b959-14", "b959-15", "b959-16"))  # b959-7 conserva lo de b959-6
    assert "QRX" not in dict(llano_ia.SIGLAS) and "QRX" not in llano_ia.SIGLAS_DE_GIROS
    p = llano_ia.PROMPT
    assert ("Una sigla que no está en esa lista se deja como está escrita: no la expliques, no adivines qué quiere "
            "decir y no digas que no queda clara.") in p


def test_el_resumen_que_deja_la_sigla_pasa_la_verificacion():
    resumen = "El juzgado pide un informe al QRX sobre la situación del hogar, en diez días."
    assert llano_ia.verificar(resumen, SIGLA_INVENTADA) == ""
    r = llano_ia.explicar(SIGLA_INVENTADA, Modelo(resumen))
    assert r.estado == llano_ia.OK and r.texto == resumen


# (2) lo que no se entiende se dice con NO_QUEDA_CLARA y nada más (la 15 agregó «ni qué debe hacer alguien»).
def test_b959_6_dice_no_queda_clara_sin_agregar_nada():
    p = llano_ia.PROMPT
    assert (f"anterior: {llano_ia.NO_QUEDA_CLARA}. Decilo así y nada más: no agregues qué otra cosa no dice el "
            "texto.") in p
    assert "impulso procesal" not in p, "no es frase fija: el art. 3 del CGP queda para el abogado"
    assert not any("impulso" in v for vs in llano_ia.VARIANTES_FIJAS.values() for v in vs)

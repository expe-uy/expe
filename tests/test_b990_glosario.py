"""B990 (el responsable 29/11/2026 16:27, «arranquemos con la publicacion por certeza»): el glosario para el abogado se publica
por certeza, sin esperar su respuesta. Las fichas de certeza alta, mixta y media de `decisiones/b990-glosario.md`
(copiado tal cual en `informes/b990/b990-glosario.md`, bandeja 2085e882) entran a `TERMINOS` con el texto exacto y un
comentario arriba con su ficha y su certeza (la forma, en informes/PREGUNTA-B990.md); la 1 y la 31 no. Agregados: DPS sale publicable (chat 16:50)
y «vista personal» (el responsable 16:33)."""
import ast
import pathlib
import re

import pytest

import llano_ia
from web import glosario
from tests.taller_marca import solo_en_el_taller
from tests.test_b1234_glosario_corto import POR_FRASE as CORTAS

RAIZ = pathlib.Path(__file__).resolve().parents[1]
_FICHAS = RAIZ / "informes" / "b990" / "b990-glosario.md"
# Las fichas no se publican: sin ellas se saltean los tests marcados. En el repositorio completo su falta rompe.
FICHAS_MD = _FICHAS.read_text(encoding="utf-8") if (RAIZ / "CLAUDE.md").exists() else ""
NUEVOS = re.compile(r"^# Glosario para el abogado, ficha (\w+), certeza (alta|mixta|media)\.$")


def _fichas():
    """{número: (certeza, texto)} de cada ficha del archivo de la bandeja."""
    salida = {}
    for bloque in re.split(r"^## ", FICHAS_MD, flags=re.M)[1:]:
        cabeza, *resto = bloque.split("\n")
        numero = re.match(r"Ficha (\w+):", cabeza).group(1)
        certeza = re.search(r"^Certeza: ([a-z ]+?)(?:[.;(]|$)", bloque, re.M).group(1).strip()
        parrafos = [linea for linea in resto if linea.strip() and not linea.startswith(("Certeza:", "Recorte:"))]
        salida[numero] = (certeza, parrafos)
    return salida


FICHAS = _fichas()
PUBLICABLES = {n: c for n, (c, _) in FICHAS.items() if c in ("alta", "mixta", "media")}


def _comentados():
    """[(ficha, certeza, frase, definición)] de cada `Termino` de `TERMINOS` con el comentario de B990 justo arriba."""
    fuente = (RAIZ / "web" / "glosario.py").read_text(encoding="utf-8")
    lineas = fuente.splitlines()
    lista = next(n.value for n in ast.parse(fuente).body
                 if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TERMINOS")
    salida = []
    for nodo in lista.elts:
        m = NUEVOS.match(lineas[nodo.lineno - 2].strip())
        if m:
            frase, definicion = (ast.literal_eval(a) for a in nodo.args[:2])
            salida.append((m.group(1), m.group(2), frase, definicion))
    return salida


def _resaltado(texto):
    return [texto[i:f] for i, f, _ in glosario.encontrar(texto)]


@solo_en_el_taller
def test_el_archivo_de_la_bandeja_es_el_que_dice():
    """Si el archivo cambia de forma, lo demás no prueba nada."""
    assert len(FICHAS) == 32 and set(PUBLICABLES) == set(FICHAS) - {"1", "31"}
    assert FICHAS["18"][0] == "alta" and FICHAS["1b"][0] == "media"
    assert all(len(p) == 1 for n, (_, p) in FICHAS.items() if n in PUBLICABLES)


@solo_en_el_taller
def test_cada_ficha_publicable_esta_con_su_texto_exacto_y_su_comentario():
    comentados = _comentados()
    publicados = {(t.frase, t.definicion) for t in glosario.TERMINOS}
    for numero, certeza in PUBLICABLES.items():
        texto = FICHAS[numero][1][0]
        suyos = [c for c in comentados if c[0] == numero]
        assert suyos, f"la ficha {numero} no está en TERMINOS con su comentario"
        for _, cert, frase, definicion in suyos:
            assert cert == certeza, (numero, cert, certeza)
            # B1234: las fichas con números de artículo se publican en la versión corta que aprobó el responsable.
            assert definicion == CORTAS.get(frase, texto), numero
            assert (frase, definicion) in publicados
    # Y nada lleva el comentario sin ser de una ficha publicable.
    assert {c[0] for c in comentados} == set(PUBLICABLES)


@solo_en_el_taller
def test_las_fichas_1_y_31_no_estan():
    frases = {t.frase.lower() for t in glosario.TERMINOS}
    definiciones = {t.definicion for t in glosario.TERMINOS}
    assert not {"personal", "personalmente", "estése al impulso procesal", "estese al impulso procesal"} & frases
    for numero in ("1", "31"):
        assert FICHAS[numero][0] == "no publicar"
        assert not set(FICHAS[numero][1]) & definiciones
    assert _resaltado("notifíquese personalmente al demandado") == ["notifíquese"]
    assert _resaltado("estése al impulso procesal") == []


@pytest.mark.parametrize("texto", ["Fórmese pieza por separado.", "fórmese pieza", "Pasen los autos para sentencia.",
                                   "Remítase al JP de Rocha.", "Remítase al JPR."])
def test_lo_que_no_se_resalta(texto):
    assert _resaltado(texto) == [], texto


def test_autos_se_resalta_fuera_de_autos_para_sentencia():
    assert _resaltado("Agréguese a sus autos.") == ["autos"]
    assert _resaltado("Pasen los autos para sentencia.") == []


@pytest.mark.parametrize("texto, esperado", [
    ("Téngase presente lo informado con vista personal a las partes.", ["Téngase presente", "vista personal"]),
    ("Con vista personal a la defensa.", ["vista personal a la defensa"]),
    ("Confiérese vista al Ministerio Público.", ["vista"]),
])
def test_vista_personal_y_la_frase_larga(texto, esperado):
    assert _resaltado(texto) == esperado


def test_las_palabras_sueltas_siguen_la_regla_estricta():
    """Un término nuevo de una palabra no matchea con mayúscula (los apellidos); las siglas, solo en mayúsculas."""
    for t in glosario.TERMINOS:
        if t.es_frase() or t.patron:
            continue
        if t.frase.isupper():
            assert t.frase in ("ITF", "DPS", "ETEC"), t.frase
            assert not t.regex().search(t.frase.lower())
        else:
            assert t.frase == t.frase.lower(), t.frase
            assert not t.regex().search(t.frase.upper()) and not t.regex().search(t.frase.capitalize())
    assert _resaltado("Declara PERITO GOMEZ, ANA y DEMANDA SOSA") == []


def test_el_decreto_inventado_resalta_los_nuevos():
    texto = ("Agréguese el dictamen del perito del ITF y del DPS. Póngase de manifiesto en la Oficina Actuaria. "
             "Señálase audiencia preliminar.")
    assert _resaltado(texto) == ["perito", "ITF", "DPS", "Oficina Actuaria", "audiencia preliminar"]


# --- DPS en el resumen con IA (chat 16:50) --------------------------------------------------------------------------

DPS = "Pase al DPS a fin de realizar informe social en el domicilio de la actora."


def test_dps_esta_en_las_siglas_y_en_el_prompt():
    assert dict(llano_ia.SIGLAS)["DPS"] == "el Departamento de Pericias Sociales del Instituto Técnico Forense"
    assert "DPS es el Departamento de Pericias Sociales del Instituto Técnico Forense" in llano_ia.PROMPT
    assert llano_ia.VERSION_PROMPT.startswith(("b959-7", "b959-8", "b959-9", "b959-10", "b959-11", "b959-13"))
    # JPR sigue sin fuente: no entra a la lista de siglas con significado.
    assert "JPR" not in dict(llano_ia.SIGLAS)


def test_el_resumen_que_explica_dps_pasa():
    resumen = ("El juzgado manda el expediente al Departamento de Pericias Sociales del Instituto Técnico Forense "
               "para que haga un informe social en la casa de la parte que inició el juicio.")
    assert llano_ia.verificar(resumen, DPS) == ""


def test_una_sigla_inventada_se_deja():
    original = "Pase al QRX a fin de realizar informe social en el domicilio de la actora."
    assert "QRX" not in dict(llano_ia.SIGLAS)
    deja = "El juzgado manda el expediente al QRX para que haga un informe social en la casa de la parte actora."
    assert llano_ia.verificar(deja, original) == ""
    inventa = ("El juzgado manda el expediente al Departamento de Pericias Sociales del Instituto Técnico Forense "
               "para que haga un informe social en la casa de la parte actora.")
    assert llano_ia.verificar(inventa, original) == llano_ia.EXPANDE_SIGLA


def test_b997_poder_solo_sustantivo():
    from web import glosario
    r = [t for t in glosario.TERMINOS if t.frase == "poder"][0].regex()
    assert r.search("Agréguese el poder otorgado")
    assert r.search("con poder notarial")
    assert not r.search("para poder notificar")
    assert not r.search("Poder Judicial")


def test_b997_domicilio_electronico_no_se_resalta():
    from web import glosario
    frases = [t.frase for t in glosario.TERMINOS]
    assert "domicilio electrónico" not in frases
    assert "domicilio constituido" in frases

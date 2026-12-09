"""Un solo formato de fecha (B102, sección 14.4).

Lo que sostiene: que haya UNA definición, que las dos excepciones sean
explícitas, y que una fecha que llega en ISO de una fuente externa no se
imprima en ISO.
"""

import datetime
import pathlib
import re

import fechas

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_una_fecha_se_escribe_dd_mm_aaaa():
    """B326 (07/10/2026) puso dos cifras de año; B653 (el responsable, 11/11/2026: «año completo en las fechas de toda la web: sí») vuelve al año completo. El valor esperado va escrito acá
    y no leído de `fechas.CORTA`, porque comparar contra la constante que se
    verifica no puede fallar (14.3)."""
    assert fechas.corta(datetime.date(2026, 9, 1)) == "01/09/2026"


def test_sin_fecha_no_se_inventa_un_texto():
    """Devolvía "sin registrar", y eso se leía como una falla nuestra."""
    assert fechas.corta(None) is None
    assert fechas.dia_y_mes(None) is None
    assert fechas.con_hora(None) is None


def test_el_dia_y_mes_es_la_excepcion_declarada():
    assert fechas.dia_y_mes(datetime.date(2026, 9, 1)) == "01/09"


def test_con_hora_lleva_la_misma_fecha_adelante():
    momento = datetime.datetime(2026, 9, 1, 8, 5)
    assert fechas.con_hora(momento) == "01/09/2026 08:05"
    assert fechas.con_hora(momento).startswith(fechas.corta(momento))


def test_una_fecha_en_iso_de_la_fuente_se_escribe_a_la_nuestra():
    """EL CASO QUE ABRIÓ B102: la tabla por medio del edicto imprimía el ISO
    del Poder Judicial, porque no pasaba por ningún filtro."""
    assert fechas.de_texto("2026-09-01") == "01/09/2026"


def test_una_fecha_que_no_se_puede_leer_vuelve_tal_cual():
    """Ocultarla deja a la persona sin el dato con el que verifica el edicto en
    un lugar que no somos nosotros. No mentir no es no decir nada (14.3)."""
    assert fechas.de_texto("el 1 de setiembre") == "el 1 de setiembre"
    assert fechas.de_texto("") == ""
    assert fechas.de_texto(None) == ""


def test_lo_que_ya_es_fecha_pasa_igual_por_de_texto():
    assert fechas.de_texto(datetime.date(2026, 9, 1)) == "01/09/2026"


# --- la regla, que es lo que impide que vuelva -----------------------------

FUERA = {".venv", ".git", "tests", "local", "node_modules", "__pycache__",
         # `scripts/` es el prototipo y sus reportes no son de cara a la
         # persona; `db/` y `despliegue/` no tienen pantallas.
         "scripts", "db", "despliegue"}
# `fechas.py` define el formato; `worker/reglas.py` LEE las formas en que
# escribe el Poder Judicial, que es lo contrario y se queda. Las dos van con su
# motivo y no como un filtro que las deje pasar en silencio (14.5).
CON_MOTIVO = {
    "fechas.py": "es la definición",
    "worker/reglas.py": "parsea lo que manda el PJ, no escribe",
    # `AAAA-MM-DD.pdf` es un NOMBRE DE ARCHIVO en disco, no una pantalla: en ISO
    # ordena solo, que es para lo que existe. Nadie lo lee como fecha.
    "archivo_edictos.py": "nombra archivos en disco, no pantallas",
    # `anthropic-version: 2023-06-01` es la versión de la API que va en una cabecera HTTP; nadie la lee como fecha.
    "llano_ia.py": "la versión de la API va en una cabecera, no en una pantalla",
}


def _fuentes():
    for p in sorted(RAIZ.rglob("*.py")):
        if not FUERA & set(p.relative_to(RAIZ).parts):
            yield p
    yield from sorted((RAIZ / "web").rglob("*.html"))


def test_ningun_lugar_escribe_el_formato_a_mano():
    """EL VALOR COMPARTIDO ESCRITO VEINTE VECES (14.4). Hoy coinciden porque
    alguien los tipeó iguales; el día que uno cambie, dos pantallas del mismo
    producto escriben la fecha distinto y nada falla."""
    sueltos = []
    for p in _fuentes():
        rel = str(p.relative_to(RAIZ))
        if rel in CON_MOTIVO:
            continue
        if "%d/%m" in p.read_text(encoding="utf-8"):
            sueltos.append(rel)
    assert not sueltos, (
        "el formato de fecha se escribe en `fechas.py` y no a mano: %s"
        % ", ".join(sueltos))


def test_ninguna_pantalla_imprime_una_fecha_en_iso():
    """La forma que abrió B102. Un `strftime` con guiones, o una fecha ISO
    escrita en un texto de cara a la persona."""
    iso = re.compile(r'%Y-%m-%d|"\d{4}-\d{2}-\d{2}"')
    malos = [str(p.relative_to(RAIZ)) for p in _fuentes()
             if str(p.relative_to(RAIZ)) not in CON_MOTIVO
             and iso.search(p.read_text(encoding="utf-8"))]
    assert not malos, "una fecha de cara a la persona no va en ISO: %s" % malos


def test_la_tabla_por_medio_del_edicto_pasa_por_el_filtro():
    """EL CASO QUE ABRIÓ B102, sostenido donde estaba: las fechas de la tabla
    por medio llegan como texto del Poder Judicial, en ISO, y la plantilla las
    imprimía sin pasar por ningún filtro."""
    html = (RAIZ / "web" / "plantillas" / "_edicto_pj.html").read_text(encoding="utf-8")
    for campo in ("m.primera_fecha", "m.ultima_fecha"):
        assert f"{{{{ {campo} | fecha_de_texto }}}}" in html, campo
    assert f"{{{{ {campo} }}}}" not in html


def test_la_pagina_del_edicto_no_afirma_que_el_pj_publico(  ):
    """B103. Las fechas de arriba son las publicaciones en las que NOSOTROS
    encontramos el nombre; la fila del Poder Judicial de abajo es lo que él
    declara. Coinciden cuando leímos todo y se separan cuando fallamos, así que
    "se publicó N veces" le atribuiría a la fuente lo que es nuestro (14.5)."""
    import textos
    assert textos.EDICTOS_PAGINA_ENCONTRADO.startswith("Lo encontramos")
    assert textos.EDICTOS_PAGINA_ENCONTRADO_UNA.startswith("Lo encontramos")
    for texto in (textos.EDICTOS_PAGINA_ENCONTRADO,
                  textos.EDICTOS_PAGINA_ENCONTRADO_UNA):
        assert "se publicó" not in texto and "se publicaron" not in texto


def test_la_tabla_por_medio_no_muestra_numeros_de_publicacion():
    """B103, decidido por el responsable el 16/09/2026: un número de
    publicación no le dice nada a nadie, y quien vaya al Diario Oficial va con
    la fecha, que es como ese sitio la encuentra. No se dejan por las dudas."""
    html = (RAIZ / "web" / "plantillas" / "_edicto_pj.html").read_text(encoding="utf-8")
    for campo in ("m.primera_numero", "m.ultima_numero"):
        assert "{{ %s }}" % campo not in html, campo



# --- B326: el año en dos cifras, y lo que NO entra --------------------------

def test_el_ano_completo_es_solo_de_administracion():
    """B326. El responsable dejó el resumen diario y los avisos de
    mantenimiento con el año completo, y esa excepción vive en UNA función con
    nombre propio. **Lo que este test impide es que se estire**: usada fuera de
    `resumen/`, una persona vería dos fechas escritas distinto en dos pantallas
    y nada fallaría (14.4)."""
    assert fechas.corta_completa(datetime.date(2026, 9, 1)) == "01/09/2026"
    assert fechas.corta_completa(None) is None
    afuera = []
    for p in _fuentes():
        rel = p.relative_to(RAIZ)
        if rel.parts[0] == "resumen" or rel.name == "fechas.py":
            continue
        if "corta_completa" in p.read_text(encoding="utf-8"):
            afuera.append(str(rel))
    assert not afuera, ("`corta_completa` es solo para `resumen/`: %s" % afuera)


def test_ninguna_fecha_visible_trae_el_ano_en_cuatro_cifras():
    """B326: lo que lee la persona va en dd/mm/aa. **Mira el texto ESCRITO**, que
    es donde una fecha a mano se cuela: lo que sale de `fechas.corta` ya está
    cubierto por la prueba de arriba, y este recorre lo que no pasa por ahí.

    NO ALCANZA UN IDENTIFICADOR: `123/2026` (un decreto) y `999-99999/2099` (una
    IUE) no tienen la forma `dd/mm/aaaa` y no entran. Por eso el patrón exige
    dos cifras, barra, dos cifras, barra y cuatro cifras.

    **Y EL RECORRIDO TIENE QUE HABER LEÍDO ALGO**: se cuentan los textos y las
    plantillas, porque la primera medición de esto dio «cero» recorriendo una
    lista vacía (`textos_de_usuario` vive en `test_textos`, no en `textos`) y
    el cero se leía igual que un resultado limpio (14.3).
    """
    from test_textos import textos_de_usuario
    patron = re.compile(r"\b\d{2}/\d{2}/\d{4}\b")
    malos = []
    textos_leidos = 0
    for nombre, valor in textos_de_usuario():
        textos_leidos += 1
        if patron.search(str(valor)):
            malos.append(f"texto {nombre}")
    plantillas_leidas = 0
    for ruta in sorted((RAIZ / "web" / "plantillas").glob("*.html")):
        crudo = ruta.read_text(encoding="utf-8")
        # Sin lo que no es visible: comentarios de Jinja y de HTML, estilos y
        # scripts. Las decisiones escritas con su fecha viven ahí.
        for pat in (r"\{#.*?#\}", r"<!--.*?-->", r"<style.*?</style>",
                    r"<script.*?</script>"):
            crudo = re.sub(pat, "", crudo, flags=re.S)
        plantillas_leidas += 1
        if patron.search(crudo):
            malos.append(f"plantilla {ruta.name}")
    assert textos_leidos > 500 and plantillas_leidas >= 15, (
        f"el recorrido no leyó lo que dice: {textos_leidos} textos, "
        f"{plantillas_leidas} plantillas")
    assert not malos, "fecha con año de cuatro cifras a mano: %s" % malos

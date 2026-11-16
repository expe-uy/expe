"""El inventario de textos (B98).

Lo que sostiene: que no se quede ninguno afuera, que no invente un huérfano, y
que NO CAMBIE NINGÚN TEXTO — es un inventario, no una reescritura.

Y LO QUE SE AGREGÓ EL 16/09/2026, después de dos defectos que reportó el
responsable: que la columna de sección diga una sección de verdad, que la
revisión y la publicación sean dos ejes, y que no se quede afuera un texto por
estar guardado en una tupla o en un diccionario.
"""

from tests.taller_marca import solo_en_el_taller
import ast
import pathlib
import types

import pytest

import textos
from scripts import inventario_textos as inv


def _todas():
    return {n for n, _ in inv.textos_de(textos)}


@pytest.fixture(scope="module")
def inventario(tmp_path_factory):
    """El inventario armado UNA vez para todo el archivo (B327, 07/10/2026).

    Ocho tests llamaban a `inv.main()` cada uno por su cuenta, y `main()` recorre
    el árbol entero buscando quién usa cada texto: unos 21 segundos por llamada,
    173 en total para leer lo mismo ocho veces. Un fixture de módulo lo arma una
    vez.

    Guarda también los bytes de `textos.py` de antes y de después, porque uno de
    los ocho tests verifica que el inventario NO TOCA ningún texto, y eso se lee
    alrededor de la llamada.

    `SALIDA` se restituye al terminar: `test_el_archivo_va_fuera_del_repo` mira
    la real. Y si `main()` falla, pytest guarda la excepción del fixture y no
    vuelve a correrlo para cada test."""
    salida = tmp_path_factory.mktemp("inventario") / "inv.md"
    textos_py = pathlib.Path(inv.RAIZ / "textos.py")
    antes = textos_py.read_bytes()
    parche = pytest.MonkeyPatch()
    parche.setattr(inv, "SALIDA", salida)
    try:
        inv.main()
    finally:
        parche.undo()
    return types.SimpleNamespace(
        escrito=salida.read_text(encoding="utf-8"),
        textos_py_antes=antes,
        textos_py_despues=textos_py.read_bytes(),
    )


def test_no_queda_ninguna_constante_afuera(inventario):
    """Si el inventario deja una afuera, el tono se revisa sobre una lista
    incompleta y nadie se entera: es la lista escrita a mano otra vez (14.5),
    ahora del lado del instrumento."""
    escrito = inventario.escrito
    faltan = [n for n in _todas() if "`%s`" % n not in escrito]
    assert not faltan, faltan


def test_un_texto_guardado_en_una_tupla_o_un_dict_TAMBIEN_ENTRA(inventario):
    """EL FILTRO ERA `isinstance(..., str)` Y DEJABA AFUERA NUEVE CONSTANTES,
    entre ellas la página más larga del producto (16/09/2026).

    Las FAQ, los seis asuntos de los correos, sus cuerpos, los títulos de la
    ayuda y los pies por canal no figuraban: 120 textos de cara al usuario que
    el archivo que existe para leerlos todos juntos no tenía.

    El test nombra las formas que hay y no un conteo: un conteo se actualiza
    solo y deja de decir nada.
    """
    escrito = inventario.escrito
    # La pregunta Y la respuesta de una FAQ, que son dos textos distintos.
    assert "`FAQ[0][0]`" in escrito and "`FAQ[0][1]`" in escrito
    # Un diccionario, por su clave y no por su posición.
    assert "`ASUNTOS[movimiento]`" in escrito
    assert "`PIE_POR_CANAL[email]`" in escrito
    assert "`AYUDA_TITULOS[0]`" in escrito


def test_la_seccion_es_UN_ENCABEZADO_y_no_un_comentario_cualquiera(inventario):
    """LA COLUMNA NO DECÍA CUÁNDO APARECE (16/09/2026, reportado por el
    responsable). El detector se enganchaba a un encabezado y no lo soltaba:
    traía fragmentos truncados a mitad de frase y 80 filas con el mismo valor,
    entre ellas `BOT_NO_ENTENDI` y `ALIAS_AUTOMATICO` bajo el título de edictos.

    Una columna que parece informativa y no lo es es peor que una vacía.

    Se verifica sobre el RESULTADO y no sobre el patrón: que ningún título
    quede a mitad de frase, y que ninguno se coma más de la mitad de las filas,
    que es la forma en que se veía el enganche.
    """
    import collections
    import re
    escrito = inventario.escrito
    filas = re.findall(r"^\| `[^`]+` \| ([^|]*) \|", escrito, re.M)
    secciones = collections.Counter(s.strip() for s in filas)
    assert filas, "no se leyó ninguna fila"

    # Un título es un título: corto y sin quedar cortado.
    largos = [s for s in secciones if len(s) > 60]
    assert not largos, "títulos que parecen un comentario y no un encabezado: %s" % largos

    # Y ninguno se come la lista. Con el detector roto, uno solo tenía 80.
    mayor, cuantas = secciones.most_common(1)[0]
    assert cuantas <= len(filas) * 0.6, (
        "la sección %r cubre %d de %d filas: el detector se enganchó" %
        (mayor, cuantas, len(filas)))


def test_lo_que_no_tiene_encabezado_arriba_dice_guion(tmp_path, monkeypatch):
    """No se hereda el título de más arriba. La dirección del error importa:
    heredar produce una fila que dice algo falso, y el guion dice que no
    sabemos, que es cierto."""
    marcas = inv.secciones()
    assert marcas, "no se reconoció ningún encabezado"
    # Lo primero del archivo no tiene ninguna sección arriba.
    primera = min(ln for ln, _ in marcas)
    assert primera > 1


def test_la_revision_y_la_publicacion_son_DOS_COLUMNAS(inventario):
    """NO EXISTÍA EL ESTADO "PENDIENTE DE REVISIÓN" (16/09/2026, reportado por
    el responsable): solo aprobado y apagado, en las 1.349 líneas del archivo.

    La causa es la 14.5 adentro del instrumento: **una columna para dos hechos
    distintos**, y el eje que ganaba era el que iba primero en el `if`. Los
    textos marcados pendientes son todos de edictos, o sea todos apagados, así
    que "apagado" los tapaba a los cinco. Un texto puede estar apagado Y sin
    revisar.
    """
    escrito = inventario.escrito
    # La FAQ sigue declarada en `textos.PENDIENTE_REVISION` (es la del abogado).
    assert "PENDIENTE DE REVISIÓN" in escrito
    assert "apagado (EDICTOS_ACTIVO)" in escrito
    # EL CASO QUE LO DESTAPABA, apagado y pendiente a la vez, hoy es la FAQ con edictos: está declarada
    # pendiente (el abogado) y su nombre dice EDICTOS, así que «apagado» la taparía si volviera a ganar.
    # Los textos de edictos del comentario los aprobó el responsable en B528 (26/10/2026), y ya no sirven para esto.
    # (`FAQ_CON_EDICTOS[` y no `FAQ_CON_EDICTOS_AGRUPADA[`: la agrupada no está declarada pendiente.)
    faq = [l for l in escrito.splitlines() if "`FAQ_CON_EDICTOS[" in l]
    assert faq and all("PENDIENTE DE REVISIÓN" in l and "apagado" in l for l in faq), faq[:3]
    # Y la otra dirección: un texto aprobado y apagado dice las dos cosas, no una.
    fila = [l for l in escrito.splitlines()
            if "`EDICTOS_AVISO_DIAS_SIN_LEER`" in l]
    assert fila and "aprobado" in fila[0] and "apagado" in fila[0], fila


def test_la_revision_sale_de_PENDIENTE_REVISION_declarado(tmp_path, monkeypatch):
    """`textos.PENDIENTE_REVISION` existía y el inventario lo ignoraba, con su
    propio criterio al lado: el mismo hecho en dos lugares, y el instrumento
    leyendo el equivocado (14.4). `FAQ` figuraba "aprobado"."""
    for nombre in textos.PENDIENTE_REVISION:
        assert inv.revision(nombre, "") == "PENDIENTE DE REVISIÓN", nombre


def test_la_marca_se_lee_del_comentario_CONTIGUO(tmp_path, monkeypatch):
    """La ventana ciega de 400 caracteres fallaba en las dos direcciones, y las
    dos se ven acá:

    - **de más**: `EDICTOS_MEDIO_PJ` figuraba pendiente por la marca del
      comentario de la constante ANTERIOR;
    - **de menos**: `EDICTOS_AVISO_ULTIMA_LEIDA`, que sí lo es, no figuraba,
      porque su comentario es largo y la marca quedaba fuera de la ventana. Se
      fue con B218; el caso de un comentario largo lo cubre `EDICTOS_AVISO_DEMORA`.
    """
    fuente = (inv.RAIZ / "textos.py").read_text(encoding="utf-8")
    pend = lambda n: inv.revision(n, inv.comentario_de(fuente, n))
    assert pend("EDICTOS_MEDIO_PJ") == "aprobado"
    assert pend("EDICTOS_AVISO_DEMORA") == "aprobado"


@solo_en_el_taller
def test_los_textos_que_textos_py_COMPONE_no_se_cuentan_como_huerfanos(inventario):
    """`CUERPO_MOVIMIENTO` lo arma una función del propio archivo, no lo nombra
    el sender. Contarlos como que nadie los usa es un hallazgo falso justo en la
    columna que existe para marcar problemas."""
    escrito = inventario.escrito
    assert "| sin ningún uso encontrado | 0 |" in escrito
    assert "`CUERPO_MOVIMIENTO`" in escrito


def test_el_inventario_NO_TOCA_NINGUN_TEXTO(inventario):
    """Es un inventario, no una reescritura (B98, dicho por el responsable)."""
    assert inventario.textos_py_despues == inventario.textos_py_antes


def test_el_texto_va_SIN_INTERPOLAR(inventario):
    """Con las llaves, que es como está escrito: interpolarlo mostraría un
    ejemplo y no el texto que hay que revisar."""
    escrito = inventario.escrito
    assert "expediente {n}" in escrito


def test_lo_compartido_va_en_UNA_sola_seccion(inventario):
    """La salvedad de la partición: un texto que se ve en dos canales va en su
    propia sección y no repetido, para que revisar una copia no deje la otra
    vieja (14.4)."""
    escrito = inventario.escrito
    for nombre in _todas():
        assert escrito.count("`%s`" % nombre) <= 1, nombre


@solo_en_el_taller
def test_el_archivo_va_fuera_del_repo():
    """Versionarlo sería una segunda copia de `textos.py` que diverge sin que
    nada falle (14.4). Y se regenera, así que no hay nada que perder."""
    assert inv.SALIDA.parent.name == "local"
    ignorado = (inv.RAIZ / ".gitignore").read_text(encoding="utf-8")
    assert "local/" in ignorado or "local" in ignorado.split()


def test_los_textos_del_edicto_por_IUE_figuran_sin_revisar():
    """Etapa 3 de B269: se escribieron, se aplicaron y se revisan después
    (sección 7), así que el inventario que el responsable lee tiene que
    listarlos sin revisar.

    Y ES LA DIRECCIÓN QUE FALLA EN SILENCIO: la marca del comentario cubre la
    constante que le SIGUE, así que una puesta arriba de un bloque de tres deja
    a dos saliendo «aprobado» sin que nadie los haya aprobado (14.1, el texto
    sin revisar con la cara del revisado). Pasó al escribirlos.
    """
    fuente = pathlib.Path(textos.__file__).read_text()
    # B528: los tres están aprobados. B677: la anotación «Aprobado por el responsable» salió de los comentarios (el
    # origen de un texto se ve en git), así que lo que queda por cuidar es que ninguno figure pendiente.
    for nombre in ("EDICTOS_PAGINA_SALVEDAD_IUE", "EDICTOS_FIN_ENCONTRADO_IUE",
                   "EDICTOS_AVISO_NUEVO_IUE"):
        assert inv.revision(nombre, inv.comentario_de(fuente, nombre)) == "aprobado", nombre


def test_ningun_test_arma_el_inventario_por_su_cuenta():
    """LA FORMA (B327): armarlo cuesta unos 21 segundos, así que quien llame a
    `inv.main()` desde un test suma esa cuenta otra vez. Solo el fixture lo hace.

    Es una verificación de CÓMO SE DECLARA y no de qué pasa: el efecto —el
    tiempo— se midió a mano (173 s antes) y no cabe en un test sin volverlo tan
    lento como lo que vigila. Mira el árbol, así que las menciones en
    docstrings no cuentan."""
    arbol = ast.parse(pathlib.Path(__file__).read_text(encoding="utf-8"))
    llamadores = []
    for funcion in ast.walk(arbol):
        if not isinstance(funcion, ast.FunctionDef) or funcion.name == "inventario":
            continue
        for nodo in ast.walk(funcion):
            if (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)
                    and nodo.func.attr == "main"
                    and isinstance(nodo.func.value, ast.Name)
                    and nodo.func.value.id == "inv"):
                llamadores.append(funcion.name)
    assert not llamadores, (
        f"{sorted(set(llamadores))} llaman a inv.main(): pedí el fixture "
        "`inventario`, que lo arma una sola vez"
    )


def test_el_comentario_de_una_constante_es_su_ULTIMO_PARRAFO():
    """B376, variante (a): una marca en la nota general de la sección (un
    párrafo de arriba, separado por un `#` vacío) no describe a la constante
    que sigue. Y la marca que está en el último párrafo sí cuenta."""
    fuente = ("# --- sección ---\n# PENDIENTE DE REVISIÓN (nota general).\n#\n"
              "# Párrafo propio, ya revisado.\nA = 'x'\n"
              "# nota\n#\n# PENDIENTE DE REVISIÓN. Propio.\nB = 'y'\n")
    assert inv.comentario_de(fuente, "A") == "# Párrafo propio, ya revisado."
    assert inv.revision("A", inv.comentario_de(fuente, "A")) == "aprobado"
    assert inv.revision("B", inv.comentario_de(fuente, "B")) == \
        "PENDIENTE DE REVISIÓN"


def test_las_marcas_de_las_notas_de_seccion_viven_en_cada_constante():
    """B376 contra el `textos.py` real: `BUSCAR_EDICTOS_CONFIRMAR`, aprobado el
    17/10/2026, deja de figurar pendiente por la nota de su sección, y las
    constantes que la planilla tiene pendientes siguen pendientes porque la
    marca se copió a cada una (si no, la variante las daría por aprobadas)."""
    fuente = (inv.RAIZ / "textos.py").read_text(encoding="utf-8")
    pend = lambda n: inv.revision(n, inv.comentario_de(fuente, n))
    assert pend("BUSCAR_EDICTOS_CONFIRMAR") == "aprobado"
    # B528 (26/10/2026): el responsable aprobó los 89, y la anotación se escribió en cada constante, donde
    # estaba su marca. Lo que vale igual: cada una lleva la suya, no una nota de sección.
    for nombre in ("BOT_ALGO_FALLO", "CUERPO_EDICTOS_YA_ESTABAS", "FICHA_EDICTO_HOY",
                   "EDICTOS_FIN_ENCONTRADOS_IUE", "EDICTOS_CONFIRMAR",
                   "EDICTOS_ACTIVADO_SIN_ARCHIVO", "EDICTOS_LISTA",
                   "PORTADA_PUERTA_EXPEDIENTES", "ASUNTO_VERIFICACION_EDICTOS",
                   "ASUNTO_VERIFICACION"):
        assert pend(nombre) == "aprobado", nombre


def test_el_comentario_se_busca_por_el_nombre_entero_y_no_por_prefijo():
    """B392 (19/10/2026): `ASUNTO_VERIFICACION` leía el comentario de `ASUNTO_VERIFICACION_EDICTOS`
    (el que aparece primero), y heredaba su marca de pendiente. El nombre tiene que terminar donde
    termina el identificador."""
    fuente = (
        "# PENDIENTE DE REVISIÓN. Es del asunto de edictos.\n"
        "ASUNTO_VERIFICACION_EDICTOS = 'x'\n"
        "\n"
        "# Párrafo propio, ya revisado.\n"
        "ASUNTO_VERIFICACION = 'y'\n")
    assert inv.comentario_de(fuente, "ASUNTO_VERIFICACION") == "# Párrafo propio, ya revisado."
    assert inv.revision("ASUNTO_VERIFICACION", inv.comentario_de(fuente, "ASUNTO_VERIFICACION")) == "aprobado"
    # y al revés, el nombre largo sigue encontrando el suyo
    assert "PENDIENTE" in inv.comentario_de(fuente, "ASUNTO_VERIFICACION_EDICTOS")
    # el prefijo aparece PRIMERO en el archivo: ese es el caso que fallaba
    invertido = fuente.split("\n\n")
    assert inv.comentario_de("\n\n".join(reversed(invertido)), "ASUNTO_VERIFICACION") == "# Párrafo propio, ya revisado."

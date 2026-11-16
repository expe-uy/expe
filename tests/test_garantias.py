"""Las reglas de la sección 14 que se pueden verificar leyendo el repo.

POR QUÉ ESTE ARCHIVO EXISTE. Se midió cuánto de la sección 14 lo sostiene el
código: de 32 reglas, 12 tenían un test y 6 eran automatizables y no lo
estaban. Estas son esas seis. Cada una es una regla que el documento afirma y
que hasta ahora dependía de que alguien se acordara.

Todas leen el repo como TEXTO, no importan el código. Es a propósito: lo que
verifican es una propiedad del fuente —qué está escrito, dónde y cuántas
veces—, y un import diría si el código corre, no si dice lo que tiene que
decir.
"""

import ast
import pathlib
import json
import re

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def fuentes(patron="*.py"):
    """Los archivos del proyecto, sin tests, sin venv y sin bytecode."""
    for p in sorted(RAIZ.rglob(patron)):
        partes = set(p.parts)
        if partes & {".venv", "__pycache__", "tests", "local", "docs"}:
            continue
        yield p


# ---------------------------------------------------------------------------
# 14.3 · Un caso sin productor pasa el test parametrizado y no existe
# ---------------------------------------------------------------------------
# LA FALLA QUE ESTO AGARRA YA OCURRIÓ. El aviso de desaparición tenía texto,
# tenía motivo en el check, tenía constante, tenía la rama del sender que lo
# arma y tenía un comentario del worker diciendo que era "del sender, no de
# acá". Nadie insertaba nunca una fila con ese motivo: la funcionalidad no
# existía, y dos tests parametrizados sobre los tres motivos pasaban en verde.
#
# `test_textos.test_estan_todos_los_motivos` dice explícitamente que NO
# garantiza esto. Acá se garantiza.

def motivos_del_esquema():
    sql = (RAIZ / "db" / "schema.sql").read_text()
    m = re.search(r"motivo\s+text not null default 'movimiento'\s*"
                  r"check \(motivo in \(([^)]+)\)\)", sql, re.S)
    assert m, "no se encontró el check de `envios.motivo` en el esquema"
    return set(re.findall(r"'([a-z]+)'", m.group(1)))


def motivos_que_alguien_inserta():
    """Los que aparecen en un `insert into envios`, literal o por parámetro."""
    producidos = set()
    for p in fuentes():
        s = p.read_text(encoding="utf-8")
        for ins in re.finditer(r"insert into envios\b(.{0,400})", s, re.S):
            bloque = ins.group(1)
            producidos |= set(re.findall(r"'([a-z]+)'\s*\)", bloque))
            # El worker lo pasa por parámetro, con la constante al lado.
            if "%s, %s, %s, %s" in bloque:
                producidos |= set(re.findall(
                    r'^MOTIVO_[A-Z]+ = "([a-z]+)"', s, re.M))
    return producidos


def test_cada_motivo_de_envios_tiene_quien_lo_inserte():
    declarados = motivos_del_esquema()
    producidos = motivos_que_alguien_inserta()
    huerfanos = declarados - producidos
    assert not huerfanos, (
        f"motivos declarados que nadie inserta: {sorted(huerfanos)}. "
        "Un motivo sin productor es una funcionalidad que no existe, y los "
        "tests parametrizados por motivo la hacen parecer que sí (14.3)")


def test_ningun_motivo_se_inserta_sin_estar_declarado():
    """La otra dirección: un insert con un motivo que el check rechaza falla
    en producción y en ningún test que use dobles."""
    de_mas = motivos_que_alguien_inserta() - motivos_del_esquema()
    assert not de_mas, f"motivos que el check va a rechazar: {sorted(de_mas)}"


# ---------------------------------------------------------------------------
# R5 · Los datos de ejemplo se inventan enteros
# ---------------------------------------------------------------------------
# ERAN TRES COMANDOS DE SHELL COPIADOS EN EL DOCUMENTO, y dependían de que
# alguien se acordara de correrlos antes de cada commit. La regla YA FALLÓ
# TRES VECES: el docstring de `canonizar_iue` con una IUE derivada de una
# real, la IUE real en un docstring de `web/app.py`, y el token del bot en el
# scrollback de una terminal.
#
# Las dos primeras las encontró el escaneo, no la lectura. Acá deja de
# depender de la memoria.
#
# LA DIFERENCIA CON EL ESCANEO DEL DOCUMENTO: aquel mira el diff de lo que se
# va a commitear, esto mira el árbol entero. El del diff sigue haciendo falta
# para los archivos que todavía no están versionados; este agarra lo que ya
# entró.

# CÓMO SE RECONOCE UNA IUE INVENTADA: la definición vive en `scripts/verificar.py`
# y la usa también el escaneo que frena los commits. Eran dos, y no coincidían
# (14/09/2026, sección 14.4).
from scripts.verificar import ANIOS_INVENTADOS, IUES_PERMITIDAS, inventada  # noqa: E402,F401

# El patrón tolera espacios alrededor de los separadores: sin eso,
# "02 - 12345 / 2020" pasa el filtro, y esa es justo la forma en que aparecen
# los ejemplos en los docstrings.
RE_IUE = re.compile(r"[0-9]{1,4} *- *[0-9]{1,6} */ *[0-9]{4}")

# `<id numérico>:<35 caracteres>`. Un token de bot NO tiene versión inventada
# válida: cualquier coincidencia es un hallazgo, incluso truncada, incluso en
# un `.env.example`. Los ejemplos van con la forma sin el contenido
# (`123456:<token>`), que no matchea a propósito.
RE_TOKEN = re.compile(r"[0-9]{6,12}:[A-Za-z0-9_-]{35}")


def archivos_versionados():
    """Todo lo que está en el repo, incluidos los tests y el documento.

    Acá SÍ entran los tests: una IUE real en un test es tan real como en el
    código, y el archivo se comparte igual.
    """
    for patron in ("*.py", "*.md", "*.html", "*.sql", "*.sh", "*.txt"):
        for p in sorted(RAIZ.rglob(patron)):
            partes = set(p.parts)
            if partes & {".venv", "__pycache__", "local", ".git", "docs"}:
                continue
            yield p


def test_ninguna_iue_del_repo_es_de_alguien():
    hallazgos = []
    for p in archivos_versionados():
        for n, linea in enumerate(p.read_text(encoding="utf-8",
                                              errors="ignore").splitlines(), 1):
            for cruda in RE_IUE.findall(linea):
                if not inventada(cruda.replace(" ", "")):
                    hallazgos.append(f"{p.relative_to(RAIZ)}:{n}: {cruda}")
    assert not hallazgos, (
        "IUEs que no son de las inventadas (R5):\n  " + "\n  ".join(hallazgos))


def test_ningun_token_de_bot_en_el_repo():
    hallazgos = [f"{p.relative_to(RAIZ)}"
                 for p in archivos_versionados()
                 if RE_TOKEN.search(p.read_text(encoding="utf-8",
                                                errors="ignore"))]
    assert not hallazgos, f"posibles tokens de bot en: {hallazgos}"


def test_ningun_archivo_de_datos_crudos_versionado():
    """Las respuestas del WS traen la carátula (R6). Los scripts del prototipo
    las escriben a archivo, y esos archivos no van al repo.

    LA EXCEPCIÓN DE `.claude/settings.json` (20/09/2026, B200): es la
    configuración del hook `Stop`, y Claude Code la exige en JSON, así que no
    hay forma de expresarla que no viole esta lista —que es lo que decide si se
    amplía o si se cambia lo que la viola (14.3)—. **Va acotada y no suelta:**
    se exige que sea configuración de hooks y nada más, así que el día que
    alguien le cuelgue datos ahí, esto se pone rojo igual.

    Y LA LISTA SALE DE `scripts/verificar.py` Y NO SE ESCRIBE ACÁ (01/10/2026,
    B42). Eran DOS guardias con DOS listas: el escaneo que frena el commit y
    este test, y al publicar `datos/recursos_legales.json` hubo que ampliar las
    dos. **Dos listas de excepciones del mismo hecho son dos ideas de qué puede
    entrar al repo** (14.4), y la que decide de verdad sería la que corra
    primero. Ahora hay una, con el motivo de cada excepción escrito allá.

    **LO QUE ACOTA LA DEL DIRECTORIO no es esa lista: es
    `tests/test_recursos.py`**, que exige que el archivo publicado no traiga
    ninguna IUE, ningún nombre con forma de carátula y ninguna parte local de
    correo sin revisar.
    """
    import sys
    sys.path.insert(0, str(RAIZ))
    from scripts import verificar
    CONFIGURACION = set(verificar._CONFIGURACION)
    sospechosos = [p.relative_to(RAIZ) for p in RAIZ.rglob("*")
                   if p.suffix in {".json", ".csv", ".log", ".xml", ".env"}
                   and not set(p.parts) & {".venv", "__pycache__", "local",
                                           ".git", "node_modules"}
                   and p.name != ".env.example"
                   and str(p.relative_to(RAIZ)) not in CONFIGURACION]
    assert not sospechosos, f"archivos de datos en el repo: {sospechosos}"

    ajustes = RAIZ / ".claude" / "settings.json"
    if ajustes.exists():
        datos = json.loads(ajustes.read_text(encoding="utf-8"))
        assert set(datos) <= {"hooks"}, (
            "la excepción es para la configuración de hooks: %s" % sorted(datos))


# ---------------------------------------------------------------------------
# 14.7 · Toda dependencia va con versión fija, no con rango
# ---------------------------------------------------------------------------
# El propio `requirements.txt` lo dice en su comentario y nada lo verificaba.
# Una dependencia que se mueve sola hace que la misma versión del código ande
# distinto en dos máquinas, sin que nadie vea un error, y el diagnóstico
# termina siendo "antes funcionaba".

@pytest.mark.parametrize("archivo", ["requirements.txt", "requirements-dev.txt"])
def test_las_dependencias_van_con_version_fija(archivo):
    ruta = RAIZ / archivo
    if not ruta.exists():
        pytest.skip(f"{archivo} no existe")
    sueltas = []
    for n, linea in enumerate(ruta.read_text().splitlines(), 1):
        linea = linea.split("#")[0].strip()
        if not linea or linea.startswith("-"):
            continue
        if "==" not in linea:
            sueltas.append(f"{archivo}:{n}: {linea}")
    assert not sueltas, (
        "dependencias sin versión fija:\n  " + "\n  ".join(sueltas))


# ---------------------------------------------------------------------------
# 14.7 · Lo que la consulta ya trajo, se guarda
# ---------------------------------------------------------------------------
# PASÓ TRES VECES EN UN DÍA, siempre igual: consultamos, usamos una parte y
# descartamos el resto. La sede que el alta mostraba y guardaba como None, los
# movimientos que traía y tiraba, el total que el worker tenía en la mano.
#
# La pregunta al escribir el que llama al WS no es "¿qué necesito ahora?" sino
# "¿qué me está dando que no voy a poder volver a pedir gratis?".
#
# Este test la hace por escrito: cada campo que el WS devuelve está guardado o
# está en la lista de descartados CON SU MOTIVO. El día que el PJ agregue uno,
# esto se pone rojo, que es exactamente cuando hay que decidir.

# Los siete de cabezal y los cinco por movimiento, medidos sobre el XML crudo
# (sección 12). `parsear_iue` extrae una lista fija de nombres, así que
# preguntarle a él sería preguntarle a nuestra propia hipótesis.
CAMPOS_DEL_WS = {
    "estado", "origen", "expediente", "caratula", "abogado_actor",
    "abogado_demandante", "movimientos",
    "fecha", "tipo", "decreto", "sede", "vencimiento",
    # De la otra operación (`consultaDecreto`) y del sobre SOAP.
    "texto_decreto", "faultstring",
}

DESCARTADOS = {
    "caratula": "R1: no se guarda, se trae en vivo",
    # SE MUESTRAN Y NO SE GUARDAN (B84, 16/09/2026). El motivo del descarte no
    # cambió —son nombres de terceros que no son usuarios del sistema— y lo que
    # cambió es que ahora se traen en vivo y se muestran en las lecturas del
    # bot, como el texto del decreto (R2). Lo acota
    # `test_los_abogados_no_llegan_a_ninguna_tabla`, abajo: sin esa aserción,
    # ampliar el motivo sería la puerta abierta (14.3).
    "abogado_actor": ("nombre de un tercero que no es usuario del sistema: se "
                      "trae en vivo y se muestra, nunca se guarda"),
    "abogado_demandante": "ídem, y es el del DEMANDADO pese a su nombre",
    "expediente": "es la IUE, que ya guardamos en su propia columna",
    "movimientos": "es la lista, no un campo: sus cinco están abajo",
    "vencimiento": ("viene vacío en todo lo medido. Se CUENTA y alerta en el "
                    "resumen: si algún día trae contenido, cambia el producto"),
    "texto_decreto": ("R2: no hay tabla de decretos, y su ausencia es una "
                      "decisión consciente. Se trae en vivo al renderizar"),
    "faultstring": "es el error del sobre SOAP, no un dato del expediente",
}


def test_todo_campo_del_ws_esta_guardado_o_descartado_con_motivo():
    esquema = (RAIZ / "db" / "schema.sql").read_text()
    sin_decidir = []
    for campo in sorted(CAMPOS_DEL_WS):
        if campo in DESCARTADOS:
            assert DESCARTADOS[campo].strip(), f"{campo}: descartado sin motivo"
            continue
        if not re.search(rf"^\s+{campo}\b", esquema, re.M):
            sin_decidir.append(campo)
    assert not sin_decidir, (
        f"campos que el WS devuelve y no están ni guardados ni descartados: "
        f"{sin_decidir}. Volver a pedirlos cuesta una consulta al PJ; "
        f"guardarlos cuesta cero (14.7)")


def test_el_parser_no_lee_campos_que_no_declaramos():
    """Si el parser extrae algo que no está en `CAMPOS_DEL_WS`, esta lista
    quedó vieja y el test de arriba está midiendo contra una foto."""
    fuente = (RAIZ / "scripts" / "consulta_expedientes.py").read_text()
    extraidos = set(re.findall(r'texto\(\w+, "(\w+)"\)', fuente))
    de_mas = extraidos - CAMPOS_DEL_WS
    assert not de_mas, (
        f"el parser lee campos que esta lista no declara: {sorted(de_mas)}")


# --- el guardia de la base destructiva (R6) ---------------------------------

def test_el_guardia_lee_el_nombre_real_de_la_base_y_no_la_cadena_parecida():
    """`test_integracion.py` hace `drop schema public cascade`, así que el
    guardia que decide si la base es de prueba es lo único entre ese comando y
    los expedientes reales de la base de desarrollo (R6).

    ESTABA LEYENDO OTRA COSA. Era `dsn.rsplit("/", 1)[1]`, o sea el último
    trozo después de una barra, y con un DSN por socket Unix ese trozo es el
    final del path del socket, no el nombre de la base. La forma
    `postgresql:///expe?host=/var/run/postgresql` es la que usa el servidor de
    producción, así que no es un caso rebuscado: es el caso normal en cuanto
    salís de una Mac.

    El test va en las dos direcciones, y la segunda es la que importa: no
    alcanza con que el guardia RECHACE lo que tiene que rechazar, hay que
    verificar que no APRUEBE una base real cuyo DSN tenga un sufijo seguro en
    otro lado.
    """
    pytest.importorskip("psycopg")
    from tests import test_integracion as ti

    # el nombre sale del dbname, no del path del socket
    assert ti.nombre_de_base(
        "postgresql:///expe_integracion?host=/var/run/postgresql"
    ) == "expe_integracion"
    assert ti.es_base_de_prueba(
        "postgresql:///expe_integracion?host=/var/run/postgresql")

    # LA DIRECCIÓN QUE IMPORTA: base real, sufijo seguro en el path del socket
    assert ti.nombre_de_base(
        "postgresql:///expe?host=/var/run/postgresql_test") == "expe"
    assert not ti.es_base_de_prueba(
        "postgresql:///expe?host=/var/run/postgresql_test"), (
        "el guardia aprobó borrar el esquema de «expe» porque el PATH DEL "
        "SOCKET terminaba en _test")

    # y las formas habituales siguen andando
    assert ti.es_base_de_prueba("postgresql://u@localhost/expe_test")
    assert not ti.es_base_de_prueba("postgresql://u@localhost/expe")
    # un DSN que no nombra base falla cerrado
    assert not ti.es_base_de_prueba("postgresql://u@localhost")


def test_toda_consulta_por_visto_at_excluye_lo_historico():
    """"Nuevo para nosotros" no es "nuevo en el expediente" (sección 12).

    `visto_at` dice cuándo vimos un movimiento, y el alta y la primera corrida
    sellan con esa fecha el historial entero. Una consulta que agrupe o cuente
    por `visto_at` sin excluir `historico` convierte en "nuevos esta semana"
    movimientos de hace años: es el error del resumen semanal de un
    competidor, visto el 14/09/2026. Contar por `fecha`, la que pone el
    juzgado, no tiene el problema.
    """
    consultas = []
    for p in fuentes():
        if p.parts[-2] in ("scripts", "migraciones"):
            continue
        for bloque in re.findall(r'"""(.*?)"""', p.read_text(), re.S):
            if (re.search(r"\bselect\b", bloque)
                    and re.search(r"\bfrom movimientos\b", bloque)
                    and "visto_at" in bloque):
                consultas.append((p.name, bloque))
    # B596 (H11): eran 4 porque `movimientos_del_lote` estaba copiada en `sender/` y en `web/`; ahora hay UNA y quedan 3; B655 sacó `movimientos_del_ultimo_lote` y quedan 2.
    assert len(consultas) >= 2, "el test no encuentra las consultas que tiene que revisar"
    sin_filtro = [nombre for nombre, bloque in consultas if "historico" not in bloque]
    assert not sin_filtro, f"cuentan por visto_at sin excluir lo histórico: {sin_filtro}"


def test_los_abogados_no_llegan_a_ninguna_tabla():
    """B84 los muestra en las lecturas, y eso no puede aflojar el descarte.

    Son nombres de terceros que no son usuarios del sistema: viajan en memoria
    desde la respuesta del web service hasta el mensaje, y no toca ninguna
    tabla, ninguna migración y ningún INSERT. Es la misma disciplina que no
    tener tabla de decretos (R2): lo que no debe salir, no se guarda.
    """
    campos = ("abogado_actor", "abogado_demandante")
    for ruta in [RAIZ / "db" / "schema.sql", *(RAIZ / "db" / "migraciones").rglob("*.py")]:
        texto = ruta.read_text(encoding="utf-8")
        for campo in campos:
            assert campo not in texto, f"{campo} en {ruta.name}"
    # Y el que escribe expedientes no los nombra: si alguna vez alguien los
    # agrega a `actualizar_expediente`, esto se pone rojo antes que el esquema.
    escritura = (RAIZ / "worker" / "repositorio.py").read_text(encoding="utf-8")
    for campo in campos:
        assert campo not in escritura, campo


# ---------------------------------------------------------------------------
# 14.4 · Un límite que cambia de casa sin traer lo que contaba se resetea
# ---------------------------------------------------------------------------
# LA FALLA QUE ESTO AGARRA YA OCURRIÓ, Y NADIE LA VIO EN DIEZ DÍAS. R8 declara
# unas cuentas que son límites —cuántas búsquedas hacia atrás hizo una cuenta,
# cuántas veces cambió el nombre— y cada una vive en su tabla. El 26/09/2026 la
# migración 021 creó `edictos_busquedas` **vacía**, y el 27/09 B284 dejó de leer
# `edictos_rastreos_usados`: el límite se mudó de casa y **lo que la casa vieja
# contaba se quedó allá**, así que la cuenta que ya había usado su búsqueda la
# tuvo de vuelta. Medido en producción el 07/10/2026: 1 fila en la vieja, del
# 21/09, dentro de la ventana de 30 días de todos los tramos, y 0 en la que
# cuenta.
#
# NO FALLÓ NADA, y es la 14.1: un límite reseteado **deja pasar**, que se ve
# igual que un límite que todavía no se alcanzó. Nadie reclama cuando lo dejan
# seguir.
#
# QUÉ GARANTIZA ESTE TEST, que es menos que la forma entera: que **una tabla que
# el proyecto declara como límite tenga un lector**. El día que alguien mude un
# límite y deje la casa vieja sin lectores, esto se pone rojo y obliga a la
# pregunta que nadie se hizo: ¿y lo que había adentro?
#
# LO QUE NO CUBRE, dicho explícito (14.8): no sabe si el traspaso se hizo bien,
# porque eso son datos y no código; y una tabla declarada MUERTA acá pasa sin
# lector a propósito, que es lo que la distingue de un olvido.
#
# LÍMITES VIVOS: tabla -> qué límite cuenta.
LIMITES_CON_LECTOR = {
    "edictos_busquedas": "cuántas búsquedas hacia atrás hizo la cuenta (tabla B)",
    "edictos_cambios_nombre": "cuántas veces cambió el nombre (R8, medida 3)",
}

# LÍMITES MUERTOS, con la fecha en que dejaron de contar y qué los reemplazó. Un
# nombre acá es una decisión escrita, no un hueco: por eso lleva su motivo.
# HOY ESTÁ VACÍO, Y ESO ES UN ESTADO VÁLIDO (16/10/2026). Tenía una sola
# entrada, `edictos_rastreos_usados`, y la migración 026 la descartó de la base:
# una tabla que ya no existe no es un límite muerto, es un límite que se fue.
# Queda el diccionario porque el próximo límite que se mude va a pasar por acá
# entre que deja de contar y que alguien lo borre, que son diez días en este
# caso y no un instante.
LIMITES_MUERTOS = {}


from fuentes import lineas_de_docstring as _lineas_de_docstring


def _lee_la_tabla(tabla):
    """Los archivos de producción que LEEN la tabla: `from` o `join`.

    NO ES «LA NOMBRA», Y LA DIFERENCIA ES EL TEST ENTERO (07/10/2026). La
    primera versión preguntaba si algún archivo nombraba la tabla, y con eso la
    mutación no ponía rojo: `bot/repositorio.py` **escribe** en
    `edictos_busquedas` además de leerla, así que sacarle el `select` dejaba el
    `insert` y el test seguía verde. **Y un escritor sin lector es exactamente
    el estado muerto**: la tabla se llena y nadie la consulta, que es lo que le
    pasó a `edictos_rastreos_usados`. Lo que gatea un límite es el lector.

    Lo que queda afuera son los comentarios y los docstrings, que es lo único
    que distingue un lector de una explicación de por qué no hay ninguno: la
    tabla muerta se nombra en seis comentarios y en un docstring.

    LO QUE NO CUBRE, dicho explícito: un lector armado por concatenación en
    tiempo de ejecución, y un `delete from`, que se saltea a propósito porque
    borrar no es contar.
    """
    patron = re.compile(r"\b(?:from|join)\s+" + re.escape(tabla) + r"\b", re.I)
    salida = set()
    for p in fuentes():
        # EL CATÁLOGO DE MUTACIONES NO ES UN LECTOR: es un archivo cuyo
        # contenido son CITAS de otros archivos, y su ancla para esta misma
        # regla cita el `select` que la mutación rompe. Sin esta línea, la
        # mutación no pone rojo porque el catálogo «lee» la tabla (14.3, el
        # quinto caso: el catálogo cita el ancla, ahora por otra puerta).
        if p.name in ("schema.sql", "mutaciones.py") or "migraciones" in p.parts:
            continue
        fuente = p.read_text(encoding="utf-8")
        docs = _lineas_de_docstring(fuente)
        for n, linea in enumerate(fuente.splitlines(), start=1):
            if linea.lstrip().startswith("#") or n in docs:
                continue
            if re.search(r"\bdelete\s+from\s+" + re.escape(tabla), linea, re.I):
                continue
            if patron.search(linea):
                salida.add(p.name)
    return salida


@pytest.mark.parametrize("tabla, limite", sorted(LIMITES_CON_LECTOR.items()))
def test_cada_limite_vivo_tiene_quien_lo_lea(tabla, limite):
    assert _lee_la_tabla(tabla), (
        f"`{tabla}` cuenta {limite} y **ningún archivo de producción la lee**."
        " Si el límite se mudó, la pregunta que falta es qué pasó con lo que"
        " esta tabla ya tenía adentro: una casa vieja sin lectores devuelve el"
        " límite y eso no falla, deja pasar (14.4)."
        " Si está muerta a propósito, va a LIMITES_MUERTOS con su motivo.")


def test_un_limite_declarado_muerto_no_tiene_lectores():
    """La dirección contraria: una tabla declarada muerta que alguien revivió.

    Sin esto, `LIMITES_MUERTOS` sería una lista que solo puede sobrar, y una
    tabla recableada seguiría figurando como muerta en el único lugar donde
    alguien lo va a leer.

    EL BUCLE VA ADENTRO Y NO EN UN `parametrize` (16/10/2026): con el
    diccionario vacío —que es el estado de hoy— un `parametrize` sobre una
    lista vacía **se saltea**, y un test salteado es un test que no existe con
    la apariencia de que existe (14.3). Vacío esto pasa sin verificar nada, que
    es la verdad: hoy no hay ningún límite muerto. Lo que no puede es
    desaparecer de la salida.
    """
    for tabla in sorted(LIMITES_MUERTOS):
        assert not _lee_la_tabla(tabla), (
            f"`{tabla}` figura en LIMITES_MUERTOS y hay código que la usa:"
            f" {sorted(_lee_la_tabla(tabla))}. O el límite volvió a la vida —y"
            " entonces pasa a LIMITES_CON_LECTOR— o alguien la está usando sin"
            " saber que no cuenta nada.")


def test_ninguna_entrada_de_limites_muertos_sobrevive_a_su_tabla():
    """Y la que le da dientes al caso vacío: una entrada que sigue ahí después
    de que su tabla se fue es una afirmación sobre algo que ya no está, y se
    lee como si la tabla siguiera en la base (14.3, la documentación de un
    problema propio envejece peor que la de una decisión)."""
    esquema = (RAIZ / "db" / "schema.sql").read_text(encoding="utf-8")
    sobran = [t for t in LIMITES_MUERTOS
              if not re.search(r"create table\s+" + re.escape(t) + r"\b", esquema)]
    assert not sobran, (
        f"{sobran} figuran como límites muertos y no están en el esquema: la"
        " tabla se descartó, así que la entrada no describe nada.")

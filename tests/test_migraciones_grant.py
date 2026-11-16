"""Toda migración que crea una tabla o una secuencia le da permiso al rol de la
aplicación (B357, pedido del responsable el 13/10/2026).

**EL CASO QUE LO MOTIVA ES UNA FALLA DE PRODUCCIÓN, no una prolijidad.** El
13/10/2026 a las 15:14 el bot dejó de contestar: la migración 021 creó
`edictos_busquedas` corriendo como `postgres`, la tabla quedó siendo de
`postgres`, y el rol con que corre el servicio no tenía permiso. El `insert`
levantaba `InsufficientPrivilege`, la excepción subía hasta el bucle, y el bucle
**loggeaba y seguía**: la persona escribía y no recibía nada (CLAUDE.md 14.1).

**Y NO ES EL ÚNICO QUE MIRA ESTO: `esquema.revisar_al_arrancar` YA EXISTÍA**
desde el mismo 13/10/2026 (`3ec79b2`), y mira la base de verdad en vez del
archivo, que es mejor. **Son dos MOMENTOS distintos y por eso conviven:**

| | cuándo detecta | qué pasa cuando encuentra |
|---|---|---|
| `esquema.sin_permiso`, al arrancar | **después** de aplicar la migración | en una base de prueba **no arranca**; en producción **avisa fuerte y arranca** |
| este archivo, en la suite | **antes** del commit | la migración sin grant no se puede commitear |

**El agujero que cierra este es el de la segunda celda:** en producción el
guardia avisa y deja arrancar —negarse sería peor—, así que la migración sin
permiso **igual llega**. Acá no llega. Por eso la fila B357 decía que faltaba
«la mitad que detecta» y eso era inexacto: la que faltaba es la que detecta **al
escribir la migración**, no la que detecta al arrancar.

**SON DOS MITADES Y ESTE ARCHIVO ES LA SEGUNDA.** Los *default privileges* de
producción —aplicados el 14/10/2026, `pg_default_acl` de 0 a 2— hacen que toda
tabla nueva de `postgres` le dé permiso sola, o sea que **lo vuelven
imposible**; este test **lo detecta**, que es lo que queda cuando una base nueva
se carga con otro rol o una migración corre como `admin` (medido el 14/10/2026:
hay tres propietarios de tablas en producción, `admin` 13, `expe` 10,
`postgres` 1, y los default privileges cubren solo lo que cree `postgres`).

**POR QUÉ LEE LOS LITERALES DEL ARCHIVO Y NO UNA CONSTANTE CON NOMBRE FIJO:**
medido el 14/10/2026, las migraciones no comparten una. Las nuevas usan
`SENTENCIAS`, la 004 y la 005 usan `DDL`, la 006 usa `TABLAS`, y la 002 y la 003
llevan su SQL adentro de la función. Pedirle un nombre sería mirar la forma de
una y no el hecho de todas (14.6).

**Y LOS DOCSTRINGS SE EXCLUYEN, porque son literales y no son SQL.** La primera
versión de este parser contó el `create table if not exists` del docstring de la
002 como una sentencia y reportó una tabla llamada `if`: el filtro describía el
ORIGEN —«todos los literales del archivo»— en vez de la forma de lo que busca
(14.6). Se excluyen por estructura, con `ast`, y no por heurística.

**LO QUE ESTE TEST NO PUEDE VER, Y POR ESO FALLA EN VEZ DE SALTEARLO:** una
migración que arma el nombre en tiempo de ejecución. La 006 lee `db/schema.sql`,
le saca el cuerpo a cada tabla con una expresión regular y arma
`f"create table if not exists {tabla} …"`, así que **ningún parser estático
sabe qué crea**. Ante un nombre que no puede resolver, el test se pone rojo y
pide declararla: un instrumento que ignora lo que no entiende da verde justo el
día que alguien escribe algo nuevo.
"""
import ast
import pathlib
import re

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
MIGRACIONES = RAIZ / "db" / "migraciones"

# LAS EXCEPCIONES, CON SU MOTIVO Y CON LO QUE SE MIDIÓ PARA DARLO POR BUENO.
# Son migraciones ya aplicadas cuyas tablas tienen hoy el permiso, así que
# agregarles el grant no arregla nada y tocar una migración aplicada sí tiene
# costo. Medido el 14/10/2026 en producción con el rol `expe_lectura`
# (CLAUDE.md 14.6): **24 tablas y 13 secuencias, NINGUNA sin permiso para
# `expe`**, incluida `edictos_seguimientos_id_seq`, que es la que crea la 020.
EXIMIDAS = {
    "002_topes_por_hora.py":
        "crea `topes_por_hora`; aplicada, y la tabla tiene permiso (medido "
        "14/10/2026). Su SQL vive adentro de la función, sin constante",
    "003_sedes.py":
        "crea `sedes`; aplicada, y la tabla tiene permiso (medido 14/10/2026)",
    "006_edictos_avisos.py":
        "ARMA EL NOMBRE EN TIEMPO DE EJECUCIÓN: lee `db/schema.sql` y compone "
        "`create table if not exists {tabla}`, así que ningún parser estático "
        "lo puede resolver. Sus tres tablas tienen permiso (medido 14/10/2026)",
    "020_varios_nombres_por_cuenta.py":
        "su `add column … bigserial primary key` crea "
        "`edictos_seguimientos_id_seq` sin nombrar ningún `create sequence`; "
        "aplicada, y la secuencia tiene USAGE (medido 14/10/2026)",
    "espera/018_edictos_por_iue.py":
        "nunca se aplicó y está muerta: la migración 022 descarta "
        "`edictos_iues`, y en producción esa tabla no existe (medido "
        "14/10/2026, no figura entre las 24)",
}

# Un nombre capturado que sea una de estas es el patrón fallando, no una tabla.
RESERVADAS = {"if", "not", "exists", "table", "sequence", "only", "unlogged",
              "temp", "temporary", "unique", "index", "or", "replace"}

CREA_TABLA = re.compile(
    r"create\s+(?:unlogged\s+|temp\s+|temporary\s+)?table\s+"
    r"(?:if\s+not\s+exists\s+)?([a-z_][a-z_0-9]*)", re.I)
CREA_SECUENCIA = re.compile(
    r"create\s+sequence\s+(?:if\s+not\s+exists\s+)?([a-z_][a-z_0-9]*)", re.I)
# Una columna `serial` o `bigserial` crea su secuencia SIN nombrarla:
# `<tabla>_<columna>_seq`. Es el caso de la 020 y el que un patrón de
# `create sequence` no ve.
COLUMNA_SERIAL = re.compile(r"^\s*([a-z_][a-z_0-9]*)\s+(?:big)?serial\b",
                            re.I | re.M)
AGREGA_SERIAL = re.compile(
    r"alter\s+table\s+(?:if\s+exists\s+)?([a-z_][a-z_0-9]*)[^;]*?"
    r"add\s+column\s+(?:if\s+not\s+exists\s+)?([a-z_][a-z_0-9]*)\s+"
    r"(?:big)?serial", re.I | re.S)


def migraciones():
    """Todas, incluidas las de `espera/`: una que se aplique mañana tiene que
    llevar su grant hoy, que es cuando alguien la está escribiendo."""
    return (sorted(MIGRACIONES.glob("0*.py"))
            + sorted((MIGRACIONES / "espera").glob("0*.py")))


def nombre(f):
    return (f"espera/{f.name}" if f.parent.name == "espera" else f.name)


def sql_de(f):
    """El SQL del archivo: todos sus literales de cadena MENOS los docstrings.

    Toma las partes literales de una f-string también, que es lo que deja ver
    que una migración compone el nombre en tiempo de ejecución.
    """
    arbol = ast.parse(f.read_text(encoding="utf-8"))
    docstrings = set()
    for n in ast.walk(arbol):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                          ast.ClassDef)) and n.body:
            primero = n.body[0]
            if (isinstance(primero, ast.Expr)
                    and isinstance(primero.value, ast.Constant)
                    and isinstance(primero.value.value, str)):
                docstrings.add(id(primero.value))
    return "\n".join(
        n.value for n in ast.walk(arbol)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
        and id(n) not in docstrings)


def cuerpo_entre_parentesis(sql, desde):
    """Lo que hay entre el `(` que abre la definición de la tabla y el `)` que
    lo cierra, contando paréntesis.

    **LA PRIMERA VERSIÓN CORTABA EN `\\n    "`**, que es cómo quedan escritas
    las migraciones del repo, así que **un `create table` en UNA línea le
    escondía la secuencia del `bigserial`**: el test exigía el grant de la tabla
    y no el de su secuencia, y un `insert` habría fallado igual. Y el test que
    lo cubría usaba la forma multilínea, así que no distinguía el caso roto del
    sano (CLAUDE.md 14.3). Contar paréntesis no depende de cómo esté escrito.
    """
    inicio = sql.find("(", desde)
    if inicio < 0:
        return ""
    nivel = 0
    for i in range(inicio, len(sql)):
        if sql[i] == "(":
            nivel += 1
        elif sql[i] == ")":
            nivel -= 1
            if nivel == 0:
                return sql[inicio + 1:i]
    return sql[inicio + 1:]          # sin cerrar: se devuelve lo que hay


def objetos_que_crea(sql, archivo):
    """Las tablas y secuencias que el SQL crea, con las secuencias implícitas.

    Levanta `ValueError` si captura una palabra reservada: eso no es una tabla
    rara, es el patrón fallando, y dejarlo pasar devolvería basura en silencio.
    """
    obj = set()
    for m in CREA_TABLA.finditer(sql):
        tabla = m.group(1)
        if tabla.lower() in RESERVADAS:
            raise ValueError(
                f"{archivo}: el patrón capturó «{tabla}» como nombre de tabla, "
                "así que no pudo resolver qué crea esta migración. Declarala "
                "en EXIMIDAS con su motivo, o escribile el nombre literal.")
        obj.add(tabla)
        for col in COLUMNA_SERIAL.findall(cuerpo_entre_parentesis(sql, m.end())):
            obj.add(f"{tabla}_{col}_seq")
    obj |= set(CREA_SECUENCIA.findall(sql))
    obj |= {f"{t}_{c}_seq" for t, c in AGREGA_SERIAL.findall(sql)}
    return obj


def sin_grant(sql, objetos):
    """Los que el SQL crea y ningún `grant` suyo nombra."""
    bajo = sql.lower()
    return sorted(
        o for o in objetos
        if not re.search(rf"grant[^;]{{0,400}}?\b{re.escape(o.lower())}\b",
                         bajo, re.S))


@pytest.mark.parametrize("f", migraciones(), ids=nombre)
def test_toda_migracion_que_crea_le_da_permiso_al_rol_de_la_aplicacion(f):
    """La mitad que detecta la falla del 13/10/2026 a las 15:14."""
    if nombre(f) in EXIMIDAS:
        pytest.skip(f"eximida: {EXIMIDAS[nombre(f)]}")
    sql = sql_de(f)
    objetos = objetos_que_crea(sql, nombre(f))
    if not objetos:
        return
    faltan = sin_grant(sql, objetos)
    assert not faltan, (
        f"{nombre(f)} crea {', '.join(faltan)} y ningún `grant` suyo los "
        "nombra. Una tabla creada por `postgres` no le da nada al rol con que "
        "corre el servicio: el 13/10/2026 eso dejó al bot sin contestar "
        "(CLAUDE.md 14.1). Agregá, adentro de la misma migración:\n"
        "    do $$ begin\n"
        "      if exists (select from pg_roles where rolname = 'expe') then\n"
        "        grant select, insert, update, delete on <tabla> to expe;\n"
        "        grant usage, select on sequence <tabla>_id_seq to expe;\n"
        "      end if;\n"
        "    end $$")


def test_la_lista_de_eximidas_no_crece_sin_que_se_vea():
    """Ampliar la lista de permitidos de un test de seguridad lo desactiva sin
    que se note (CLAUDE.md 14.3), así que cuántas hay está fijado acá: hoy
    cinco, y sumar una pone este test en rojo. Las cinco son migraciones ya
    aplicadas (o muertas) cuyos objetos tienen hoy el permiso, medido en
    producción; una migración NUEVA no entra a esta lista, lleva su grant.
    """
    assert len(EXIMIDAS) == 5, (
        "cambió la lista de migraciones eximidas del grant. Una migración "
        "nueva no se exime: se le escribe el grant. Si de verdad corresponde "
        "eximirla, actualizá este número y escribí el motivo medido al lado.")
    assert all(len(m) > 40 for m in EXIMIDAS.values()), \
        "cada exención lleva su motivo escrito, no una marca"


def test_el_parser_encuentra_la_secuencia_que_nadie_nombra():
    """La secuencia implícita de un `bigserial` es el caso que un patrón de
    `create sequence` no ve, y es el que crea la 020. Sin esta dirección, el
    test de arriba daría verde sobre una migración que crea una secuencia sin
    permiso (CLAUDE.md 14.3: un test que no distingue el caso roto del sano).
    """
    en_tabla = objetos_que_crea(
        '"""create table if not exists cosas (\n'
        '     id bigserial primary key,\n'
        '     x  text\n'
        '   )"""', "inventada.py")
    assert "cosas_id_seq" in en_tabla, en_tabla

    agregada = objetos_que_crea(
        "alter table cosas add column if not exists id bigserial primary key",
        "inventada.py")
    assert agregada == {"cosas_id_seq"}, agregada

    # Y EN UNA SOLA LÍNEA, que es la forma que la primera versión perdía.
    una_linea = objetos_que_crea(
        "create table if not exists cosas (id bigserial primary key, x text)",
        "inventada.py")
    assert una_linea == {"cosas", "cosas_id_seq"}, una_linea


def test_un_nombre_que_el_parser_no_resuelve_pone_el_test_en_rojo():
    """Un instrumento que ignora lo que no entiende da verde el día que alguien
    escribe algo nuevo: es la condición con la que el responsable aceptó
    `tests/cascada.py` (CLAUDE.md 14.3). Acá se ejerce con la forma real que lo
    produjo: una f-string, cuyo literal deja el `create table` sin su nombre.
    """
    with pytest.raises(ValueError, match="no pudo resolver"):
        objetos_que_crea("create table if not exists ", "inventada.py")


def test_el_docstring_no_cuenta_como_sql(tmp_path):
    """La primera versión reportó una tabla llamada `if` leyendo el docstring de
    la 002 (CLAUDE.md 14.6: el filtro describía el origen y no la forma).
    """
    f = tmp_path / "m.py"
    f.write_text('"""Es idempotente (`create table if not exists`)."""\n'
                 'SENTENCIAS = ["create table real_si (id int)"]\n',
                 encoding="utf-8")
    assert objetos_que_crea(sql_de(f), "m.py") == {"real_si"}

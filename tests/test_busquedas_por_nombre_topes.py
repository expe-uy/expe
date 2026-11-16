"""B521 (26/10/2026): EL INVARIANTE DEL RASTREO, con test.

**Toda búsqueda por nombre que devuelve resultados en el request tiene un tope global por día que no depende de la cuenta ni de la IP, además
de los de R8** (`topes.permitir_busqueda_nombre_dia`, en la base). La advertencia de la categoría 3 de B360 parte 3: la aceptabilidad de las
evasiones por cuenta se apoya en que el rastreo sea batcheado; una búsqueda por nombre en el request («resultado primero», B497) se vuelve una
cosecha sin techo si solo la acotan topes que se evaden con más cuentas o más IP.

ESTE TEST RECORRE EL CÓDIGO DE LA WEB y falla si una ruta nueva busca por nombre sin pasar por los tres topes (el de la IP, el cupo propio y el del
día). Busca llamadas a `edictos_sin_cuenta.buscar` (la lectura del archivo por nombre sin cuenta) y a `PorNombre(` / `edictos.buscar(`.
LO QUE NO CUBRE: una búsqueda por nombre escrita con otro nombre de función que este test no conozca (por eso la lista de lo permitido es explícita);
y la página del aviso (`web/app.py`, `_buscador_del_aviso`), que NO busca un nombre cualquiera: relee las coincidencias del aviso que ya hizo la tanda
para el nombre de esa cuenta, ya contado en `MAX_RASTREOS_EDICTOS_DIA`.
"""
import ast
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parent.parent
BUSQUEDAS = ("edictos_sin_cuenta.buscar", "edictos.buscar", "edictos.PorNombre")
TOPES_OBLIGATORIOS = ("topes.permitir_consulta_sin_cuenta", "topes.permitir_busqueda_nombre_dia",
                      "topes.permitir_busqueda_nombre_ip_dia", "prueba_de_trabajo.verificar")
# Lo que busca por nombre y NO es una búsqueda sin cuenta, con el motivo de por qué no necesita los topes de arriba.
PERMITIDAS = {("web/app.py", "_buscador_del_aviso"): "relee el aviso de una cuenta; la búsqueda la hizo la tanda (MAX_RASTREOS_EDICTOS_DIA)"}


def _nombre_de_llamada(nodo):
    f = nodo.func
    partes = []
    while isinstance(f, ast.Attribute):
        partes.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        partes.append(f.id)
    return ".".join(reversed(partes))


def _llamadas_propias(funcion):
    """Las llamadas del cuerpo de la función SIN bajar a las funciones que define adentro: las rutas son funciones anidadas en `crear_blueprint` / `crear_app`,
    y atribuirle a la de afuera lo que hace la de adentro mezclaría una ruta con otra."""
    pendientes, llamadas = list(funcion.body), set()
    while pendientes:
        n = pendientes.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(n, ast.Call):
            llamadas.add(_nombre_de_llamada(n))
        pendientes.extend(ast.iter_child_nodes(n))
    return llamadas


def _funciones_que_buscan():
    encontradas = []
    for archivo in sorted((RAIZ / "web").glob("*.py")):
        arbol = ast.parse(archivo.read_text(encoding="utf-8"))
        for funcion in [n for n in ast.walk(arbol) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            propias = _llamadas_propias(funcion)
            if propias & set(BUSQUEDAS):
                encontradas.append((str(archivo.relative_to(RAIZ)), funcion.name, propias))
    return encontradas


def test_hay_una_ruta_que_busca_por_nombre_y_el_test_la_ve():
    nombres = {(a, f) for a, f, _ in _funciones_que_buscan()}
    assert ("web/alta.py", "edictos_buscar_primero") in nombres, "si no ve la ruta de B497 este test no mira nada"


def test_toda_ruta_que_busca_por_nombre_pasa_por_los_topes_del_invariante():
    for archivo, funcion, llamadas in _funciones_que_buscan():
        if (archivo, funcion) in PERMITIDAS:
            continue
        faltan = [t for t in TOPES_OBLIGATORIOS if t not in llamadas]
        assert not faltan, (f"{archivo}:{funcion} busca por nombre sin pasar por {faltan}: el invariante de B521 exige un tope global por día, "
                            "y el cupo y la IP de B496, además de los de R8")


def test_lo_permitido_existe_y_sigue_buscando():
    """Una excepción que ya no existe es una puerta abierta sin nadie que la mire."""
    vivas = {(a, f) for a, f, _ in _funciones_que_buscan()}
    for clave in PERMITIDAS:
        assert clave in vivas, f"{clave} ya no busca por nombre: sacarla de PERMITIDAS"

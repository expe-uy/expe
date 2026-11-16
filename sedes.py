"""
A dónde queda una sede judicial: dirección y localidad, desde la tabla `sedes`.

La tabla la llena `scripts/cargar_sedes.py` desde el listado de autoridades del
PJ, y solo con sedes de dirección usable. Este módulo
solo lee.

Dos formas de encontrar una sede, en este orden:

1. **Por el nombre normalizado.** Es la única coincidencia segura, y es la
   menos frecuente: el web service y el PDF escriben distinto el mismo juzgado.
   Coincide pocas veces.
2. **Por la estructura**: tipo, lugar o materia, y número. Es como coinciden
   casi todas. La tabla la guarda solo cuando en todo el PDF
   esa estructura es de una única sede; si la comparten dos, queda vacía y no
   se encuentra nada.

Ante la duda, nada. Una dirección equivocada manda a alguien a un juzgado que
no es el suyo, que es peor que no dar ninguna: sin dirección la persona sigue
teniendo el nombre de la sede.
"""

from scripts import sedes_pj


def clave(nombre):
    return sedes_pj.normalizar(nombre or "")


def clave_estructura(nombre):
    """`tipo|lugar|número`, más `|variante` si la tiene, o None si el nombre no
    alcanza para decirlo.

    Sin lugar no hay estructura: "letrado número 2" sin saber de dónde son
    decenas de juzgados. LA VARIANTE separa a «Familia 1» de «Familia
    Especializado 1»: sin ella serían la misma estructura y no se encontraría
    ninguna. Sin variante, la clave es solo la estructura.
    """
    tipo, lugar, numero = sedes_pj.clasificar(nombre or "")
    if tipo == "otra" or not lugar:
        return None
    var = sedes_pj.variante(nombre)
    if var:
        return f"{tipo}|{lugar}|{'' if numero is None else numero}|{var}"
    return f"{tipo}|{lugar}|{'' if numero is None else numero}"


def direccion_con_localidad(fila):
    """La dirección con la localidad al final, si la dirección no la nombra."""
    direccion, localidad = fila["direccion"], fila.get("localidad")
    if localidad and clave(localidad) not in clave(direccion):
        return f"{direccion}, {localidad}"
    return direccion


_COLUMNAS = ("nombre", "direccion", "localidad", "telefono", "mail",
             "tipo_juzgado", "suprimida", "clave")


def datos_de(conn, sede):
    """Todo lo que la tabla tiene de la sede, o None. Mismo orden de búsqueda
    que `direccion_de`: por nombre, y después por estructura única."""
    if not sede:
        return None
    columnas = f"select {', '.join(_COLUMNAS)} from sedes where "
    fila = conn.execute(columnas + "clave = %s", (clave(sede),)).fetchone()
    estructura = clave_estructura(sede)
    if fila is None and estructura:
        fila = conn.execute(columnas + "estructura = %s", (estructura,)).fetchone()
    return dict(zip(_COLUMNAS, fila)) if fila else None


def vecinas_de(conn, fila):
    """Los nombres de las otras sedes del MISMO domicilio que no figuran
    suprimidas, para la ficha de una que sí.

    **Es un dato y no una deducción**, y la diferencia importa: lo que dice es que el listado de autoridades pone
    otra sede en esa misma dirección y ese mismo teléfono. **No dice que esa
    sede haya absorbido a la suprimida**, porque eso no lo dice ninguna de las
    dos fuentes, y por eso el texto tampoco lo dice.

    Compartir edificio es normal: hay viviendas MEVIR con tres juzgados de paz
    de sección adentro.
    """
    if not fila or not fila.get("direccion"):
        return []
    filas = conn.execute(
        "select nombre from sedes where direccion = %s "
        "and telefono is not distinct from %s and clave <> %s "
        "and not suprimida order by nombre",
        (fila["direccion"], fila.get("telefono"), fila.get("clave"))).fetchall()
    return [f[0] if not isinstance(f, dict) else f["nombre"] for f in filas]


def direccion_de(conn, sede):
    """{nombre, direccion, localidad} de la sede, o None."""
    if not sede:
        return None
    columnas = "select nombre, direccion, localidad from sedes where "
    fila = conn.execute(columnas + "clave = %s", (clave(sede),)).fetchone()
    estructura = clave_estructura(sede)
    if fila is None and estructura:
        fila = conn.execute(columnas + "estructura = %s", (estructura,)).fetchone()
    if fila is None:
        return None
    nombre, direccion, localidad = fila
    return {"nombre": nombre, "direccion": direccion, "localidad": localidad}

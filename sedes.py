"""Dirección y localidad de una sede, desde la tabla `sedes` (la llena `scripts/cargar_sedes.py`). Busca por nombre normalizado y
después por estructura (tipo, lugar o materia y número), que solo se guarda si es de una única sede. Ante la duda, nada: una
dirección equivocada es peor que ninguna.
"""

from scripts import sedes_pj


def clave(nombre):
    return sedes_pj.normalizar(nombre or "")


def clave_estructura(nombre):
    """`tipo|lugar|número[|variante]`, o None si el nombre no alcanza. Sin lugar no hay estructura, y la variante separa «Familia
    1» de «Familia Especializado 1».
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
    """Las otras sedes no suprimidas del mismo domicilio, para la ficha de una suprimida. Es un dato del listado; no dice que la
    hayan absorbido.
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

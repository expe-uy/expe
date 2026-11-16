"""
Migraciones de la base, numeradas y en orden.

NO HAY REGISTRO DE CUÁLES SE APLICARON, y es a propósito mientras todas sean
idempotentes: la 001 recalcula un hash que es función pura de la fila, así que
correrla dos veces da lo mismo que una. La primera migración que no lo sea
necesita el registro, y este comentario tiene que dejar de decir esto.
"""

import importlib.util
import pathlib


def _cargar_migracion(nombre="001_hash_normalizado"):
    """Importa una migración por nombre.

    Los archivos empiezan con dígitos, así que no son identificadores válidos
    y no se pueden importar con `import`. Se cargan por ruta.
    """
    ruta = pathlib.Path(__file__).with_name(f"{nombre}.py")
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo

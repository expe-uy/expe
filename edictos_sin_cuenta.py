"""La búsqueda de un nombre en los edictos sin cuenta, para el alta web con «resultado primero» (R8).
Lee el archivo en el momento y no guarda ni loguea nada. Muestra número, tipo y fecha de las coincidencias fuertes, no el texto
ni la IUE, que llegan con el aviso después de verificar el correo. Un archivo ilegible falla y no se lee como «no encontramos».
"""
from dataclasses import dataclass

import archivo_edictos as archivo
import edictos
import politicas
import resultado_edictos


@dataclass(frozen=True)
class Aparicion:
    """Un edicto donde el nombre aparece como una persona. Nada del texto ni de las partes (R8)."""
    edicto: int
    fecha: object
    tipo: str | None


@dataclass(frozen=True)
class Busqueda:
    apariciones: tuple
    # Si la ventana entera estaba leída: con False, «no aparece» no se puede afirmar.
    completa: bool


def buscar(conn, carpeta, apellidos, nombres, hoy):
    """Las apariciones de un nombre en la ventana de nombre, o un `ArchivoIlegible` si un derivado no se puede leer."""
    import tanda_edictos
    desde = archivo.inicio_ventana(hoy, politicas.DIAS_NOMBRE_EDICTOS)
    dias = archivo.dias(conn, desde)
    completa = archivo.ventana_cubierta(dias, hoy, politicas.DIAS_NOMBRE_EDICTOS)
    buscador = edictos.PorNombre(apellidos, nombres)
    por_edicto = {}
    for fecha in sorted((f for f, d in dias.items() if d["estado"] == archivo.LEIDA), reverse=True):
        resultado = resultado_edictos.fichas_por_precomputado(carpeta, fecha, dias[fecha]["numero"], buscador)
        if resultado is None:
            # La publicación figura leída y su derivado no se puede leer: no es «sin coincidencias».
            raise tanda_edictos.ArchivoIlegible(f"el precomputado del {fecha} no se pudo leer")
        for ficha in resultado_edictos.solo_fuertes(resultado[0]):
            actual = por_edicto.get(ficha.edicto)
            if actual is None or ficha.fecha > actual.fecha:
                por_edicto[ficha.edicto] = Aparicion(ficha.edicto, ficha.fecha, ficha.tipo)
    apariciones = sorted(por_edicto.values(), key=lambda a: a.fecha, reverse=True)
    return Busqueda(tuple(apariciones), completa)

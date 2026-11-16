"""La búsqueda de un nombre en los edictos SIN CUENTA, para el alta por web con «resultado primero».

R8: quien escribe un nombre ve si aparece en las publicaciones de la ventana,
antes de dejar su correo, con cinco frenos. El de este módulo es el más básico: **lee el archivo en el momento y no
guarda nada.** Ni el nombre, ni el resultado, ni qué publicaciones coincidieron: devuelve una tupla en memoria y se descarta.
No hay tabla, no hay caché y no hay índice de nombres. Tampoco escribe en el log: una excepción sube con su clase y quien la
agarra decide qué decir, sin el nombre (`tanda_edictos.ArchivoIlegible` ya viaja sin él).

Lo que muestra es menos que la página del aviso, a propósito: el número de edicto, su tipo y la fecha de publicación. **No el
texto ni la IUE**: son la asociación entre ese nombre y un expediente, y quien todavía no probó un correo no la ve. El detalle
llega con el aviso, después de verificar. Y solo coincidencias fuertes: una débil es «palabras cercanas», no una persona.

La lectura es la misma que la de la tanda (`leer_del_archivo`): un derivado ilegible falla fuerte y NO se devuelve como «no
encontramos»; un día que no se pudo leer se cuenta y el resultado dice que puede estar incompleto.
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

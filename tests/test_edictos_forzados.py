"""Los caminos de edictos que nadie recorrió, forzados (BACKLOG, B85).

QUÉ AGREGAN ESTOS TESTS SOBRE LOS QUE YA HAY. Los de `test_web.py` sustituyen
`resultado_edictos.publicacion` y `resultado_edictos.fichas`, así que **nunca
leen el archivo ni buscan el nombre**: prueban la pantalla dando por hecho lo de
abajo. Eso está bien para lo que prueban, y deja sin recorrer justo lo que B85
nombra: el camino entero, **con el archivo en disco y la búsqueda del nombre en
el medio**.

Acá el único borde que se sustituye es **el Poder Judicial**, que es donde viven
los tres estados de error y adonde no se le pide nada en una prueba.

LA PUBLICACIÓN ES INVENTADA ENTERA (`edictos_inventados`, R5): nada del Poder
Judicial toca el disco, y el nombre que dice el edicto no es de nadie.

LOS CUATRO CAMINOS:

1. **estado 2**, la consulta no muestra ese edicto por su número;
2. **estado 3**, no pudimos consultar;
3. **estado 4**, el límite por token;
4. **la publicación que ya rotó**: el archivo no está y se pide en vivo.
"""

import datetime
import pathlib

import pytest

import archivo_edictos
import edictos
import edictos_inventados as inventada
import resultado_edictos as mod_resultado
import textos


@pytest.fixture
def archivo(tmp_path):
    """El archivo de publicaciones, con la inventada adentro."""
    carpeta = tmp_path / "edictos"
    inventada.escribir(carpeta)
    return carpeta


def _leer(carpeta, cliente=None, permitir=None):
    return mod_resultado.publicacion(
        carpeta, inventada.PUBLICACION, inventada.FECHA, cliente, permitir)


# --- el archivo, que es lo que los otros tests dan por hecho -----------------

def test_la_publicacion_se_lee_del_archivo_y_el_nombre_aparece(archivo):
    """EL CAMINO ENTERO: del PDF en disco a la ficha, sin sustituir nada del
    medio. Es lo que los tests de la pantalla dan por hecho."""
    datos, origen = _leer(archivo)
    assert origen == mod_resultado.ARCHIVO and datos.startswith(b"%PDF")
    fichas, _ = mod_resultado.fichas(
        datos, inventada.FECHA, inventada.PUBLICACION,
        edictos.PorNombre(inventada.APELLIDOS, inventada.NOMBRES))
    assert len(fichas) == 1
    assert fichas[0].edicto == inventada.EDICTO


def test_el_nombre_del_actuario_no_llega_a_la_ficha(archivo):
    """R8: el texto de la entrada lo extraemos nosotros, así que la firma se
    corta antes de mostrarla. Acá se verifica sobre el texto que salió del PDF,
    no sobre una cadena escrita en el test."""
    datos, _ = _leer(archivo)
    fichas, _ = mod_resultado.fichas(
        datos, inventada.FECHA, inventada.PUBLICACION,
        edictos.PorNombre(inventada.APELLIDOS, inventada.NOMBRES))
    assert "Actuario" not in (fichas[0].texto or "")
    assert "Edicto Nro." not in (fichas[0].texto or "")


def test_otro_nombre_no_encuentra_nada_en_la_misma_publicacion(archivo):
    """La contracara, que es lo que hace valer al test de arriba: si cualquier
    nombre coincidiera, encontrar el propio no probaría nada."""
    datos, _ = _leer(archivo)
    fichas, _ = mod_resultado.fichas(
        datos, inventada.FECHA, inventada.PUBLICACION, edictos.PorNombre("Pérez Gómez", "Juan"))
    assert fichas == []


# --- camino 4: la publicación que ya rotó -----------------------------------

def test_si_la_publicacion_roto_se_pide_en_vivo(tmp_path):
    """El enlace vale 30 días y la ventana es más larga, así que una
    coincidencia vieja puede salir del archivo con el enlace vigente."""
    vacio = tmp_path / "edictos"
    vacio.mkdir()
    pedidos = []

    class Cliente:
        def publicacion(self, fecha):
            pedidos.append(fecha)
            return archivo_edictos.LEIDA, inventada.PUBLICACION, inventada.pdf()

    datos, origen = mod_resultado.publicacion(
        vacio, inventada.PUBLICACION, inventada.FECHA, Cliente())
    assert pedidos == [inventada.FECHA]
    assert origen != mod_resultado.ARCHIVO and datos.startswith(b"%PDF")


def test_con_otro_numero_no_se_acepta_la_publicacion_pedida_en_vivo(tmp_path):
    """Con otro número es OTRA publicación, y cuenta como que no pudimos
    consultar: mostrar los edictos de otro día sería peor que no mostrar."""
    vacio = tmp_path / "edictos"
    vacio.mkdir()

    class Cliente:
        def publicacion(self, fecha):
            return archivo_edictos.LEIDA, inventada.PUBLICACION + 1, inventada.pdf()

    datos, origen = mod_resultado.publicacion(
        vacio, inventada.PUBLICACION, inventada.FECHA, Cliente())
    assert datos is None and origen == mod_resultado.NO_DISPONIBLE


def test_el_pedido_en_vivo_pasa_por_el_tope_y_el_archivo_no(archivo, tmp_path):
    """Lo que ya está guardado no le pide nada al Poder Judicial, así que no
    puede gastar un turno del tope. Lo que se pide en vivo, sí."""
    turnos = []

    class Cliente:
        def publicacion(self, fecha):
            return archivo_edictos.LEIDA, inventada.PUBLICACION, inventada.pdf()

    _leer(archivo, Cliente(), lambda: turnos.append(1) or True)
    assert turnos == [], "leer del archivo no puede gastar un turno"

    vacio = tmp_path / "vacio"
    vacio.mkdir()
    datos, _ = mod_resultado.publicacion(
        vacio, inventada.PUBLICACION, inventada.FECHA, Cliente(),
        lambda: turnos.append(1) or False)
    assert turnos == [1] and datos is None, "sin turno no se pide en vivo"


# --- caminos 1 a 3: los tres estados de error, sobre la ficha del archivo ----
#
# Van sobre el grupo que salió del PDF inventado, no sobre uno escrito a mano:
# es lo que los hace el camino entero y no otra prueba de la pantalla.

def _grupos(carpeta):
    datos, _ = _leer(carpeta)
    fichas, _ = mod_resultado.fichas(
        datos, inventada.FECHA, inventada.PUBLICACION,
        edictos.PorNombre(inventada.APELLIDOS, inventada.NOMBRES))
    return mod_resultado.agrupar(fichas)


class ConexionQuePermite:
    """Los dos topes en verde. Lo que se fuerza acá es la consulta, no el tope;
    el tope tiene su propio camino, más abajo."""

    def __init__(self, apertura=True, consulta=True):
        self.apertura, self.consulta = apertura, consulta


@pytest.fixture
def topes_en_verde(monkeypatch):
    import topes
    monkeypatch.setattr(topes, "permitir_pregunta_edicto",
                        lambda conn, aviso_id, ahora=None: conn.apertura)
    # B137: gastar la apertura es otra función desde el 25/09/2026, y este
    # arnés usa una conexión que no es una base. El doble no decide nada: solo
    # evita que gastar toque la tabla.
    monkeypatch.setattr(topes, "gastar_pregunta_edicto",
                        lambda conn, aviso_id, ahora=None: True)
    monkeypatch.setattr(topes, "permitir_consulta",
                        lambda conn, usuario_id=None, ahora=None: not conn.consulta)
    return monkeypatch


def test_estado_2_la_consulta_no_muestra_ese_edicto(archivo, topes_en_verde):
    """La consulta contesta, y ninguno de los edictos que devuelve tiene el
    número de la entrada. NUNCA "no hay publicaciones": la publicación diaria
    dice que existe."""
    import consulta_edictos as mod_consulta

    def consultar(session, iue, numero_edicto, **kw):
        return mod_consulta.Consulta(estado=mod_consulta.SIN_RESULTADO)

    detalles, pedidos = mod_resultado.armar(
        ConexionQuePermite(), 1, _grupos(archivo), None,
        datetime.datetime(2099, 9, 2, 10, 0), consultar=consultar,
        ubicar=lambda *a, **k: None)
    assert [d.estado for d in detalles] == [mod_resultado.SIN_RESULTADO]
    assert pedidos > 0, "una consulta que contesta igual le pidió al PJ"


def test_estado_3_no_pudimos_consultar(archivo, topes_en_verde):
    """Sin respuesta, error o corte automático. La página lo dice con su texto,
    sin pedirle a la persona que revise nada."""
    import consulta_edictos as mod_consulta

    def consultar(session, iue, numero_edicto, **kw):
        return mod_consulta.Consulta(estado=mod_consulta.NO_DISPONIBLE)

    detalles, _ = mod_resultado.armar(
        ConexionQuePermite(), 1, _grupos(archivo), None,
        datetime.datetime(2099, 9, 2, 10, 0), consultar=consultar,
        ubicar=lambda *a, **k: None)
    assert [d.estado for d in detalles] == [mod_resultado.NO_CONSULTADO]


def test_estado_4_el_limite_por_token_no_le_pide_nada_al_pj(archivo, topes_en_verde):
    """Con el límite alcanzado no se consulta, y eso es lo que lo separa del
    estado 3: ahí no falló nada, esperamos a la hora siguiente. El test lo
    verifica por donde importa: que NO haya pedidos."""
    def no_deberia(*a, **k):
        raise AssertionError("con el límite alcanzado no se le pide nada al PJ")

    detalles, pedidos = mod_resultado.armar(
        ConexionQuePermite(apertura=False), 1, _grupos(archivo), None,
        datetime.datetime(2099, 9, 2, 10, 0), consultar=no_deberia,
        ubicar=no_deberia)
    assert [d.estado for d in detalles] == [mod_resultado.LIMITE]
    assert pedidos == 0
    assert detalles[0].hora is not None, "el texto dice desde qué hora se puede"


def test_los_cuatro_estados_tienen_textos_distintos():
    """14.5: un mismo texto para dos estados es la forma que ya se arregló dos
    veces. Acá son cuatro y ninguno puede compartir redacción."""
    de_cada_uno = [textos.EDICTOS_PAGINA_SIN_RESULTADO,
                   textos.EDICTOS_PAGINA_SIN_CONSULTA,
                   textos.EDICTOS_PAGINA_LIMITE,
                   textos.EDICTOS_PAGINA_MEDIOS]
    assert len(set(de_cada_uno)) == len(de_cada_uno)

"""
La carga de la tabla de sedes y la búsqueda de una dirección.

TODAS LAS LÍNEAS SON INVENTADAS (R5): la estructura del listado de autoridades
del PJ con juzgados y turnos que no existen. El PDF real no entra a los tests.

Lo que se sostiene acá, además de lo que ya sostiene `test_sedes_pj.py`:
- que solo entre lo usable, y lo dudoso quede vacío;
- que una carga con menos sedes que la anterior no sobrescriba;
- que el mismo PDF dos veces no haga nada, y una carga vacía nunca se aplique;
- que el reporte no copie las notas del PDF;
- que la búsqueda prefiera el nombre, y ante una estructura compartida no
  devuelva nada.
"""

import pathlib
from contextlib import contextmanager

import pytest

import sedes as mod_sedes
from scripts import cargar_sedes

LINEAS = [(2, "01/02/2099")] + [(1, l) for l in (
    "Flores",
    "Jdo.Ldo. Flores 97 T",
    "Calle Inventada 123",
    "Tel: 4000 0097",
    "Jdo.Ldo. Flores 97 T: jflores97@poderjudicial.gub.uy",
    "Flores",
    "Jdo.Ldo. Flores 97 T Penal",
    "Calle Inventada 321",
    "Tel: 4000 0098",
    "Jdo.Ldo. Flores 97 T Penal: jflorespenal@poderjudicial.gub.uy",
    "Flores",
    "Jdo.Ldo. Flores 96 y 99 T",
    "Calle Inventada 456",
    "Tel: 4000 0096",
    "Jdo.Ldo. Flores 96 T: jflores9699@poderjudicial.gub.uy",
    "Jdo.Ldo. Flores 99 T: jflores9699@poderjudicial.gub.uy",
    "Flores",
    "Jdo.Ldo. Flores 95 T",
    "Calle Inventada 789",
    "Tel: 4000 0095",
    "Asumió Dra. Inventada Persona",
    "Jdo.Ldo. Flores 95 T: jflores95@poderjudicial.gub.uy",
    "Jdo.Paz 98a.Sec.Flores",
    "Suprimido por Acordada 9999",
)]


def _datos(sha="a" * 64):
    from scripts import sedes_pj
    filas = sedes_pj.tabla(LINEAS)
    cargar = cargar_sedes.filas_para_cargar(filas)
    return {"sha256": sha, "fecha": cargar_sedes.fecha_del_pdf(LINEAS),
            "filas": filas, "cargar": cargar,
            "filas_sha256": cargar_sedes.huella_filas(cargar)}


def _por_nombre(datos):
    return {f["nombre"]: f for f in datos["cargar"]}


# --- qué entra ----------------------------------------------------------------

def test_solo_entran_las_sedes_con_direccion_usable():
    cargar = _por_nombre(_datos())
    assert set(cargar) == {"Jdo.Ldo. Flores 97 T", "Jdo.Ldo. Flores 97 T Penal",
                           "Jdo.Ldo. Flores 96 T", "Jdo.Ldo. Flores 99 T"}
    # la de nota "Asumió" y la suprimida no están: lo que no se puede usar no
    # está (sección 14.6)
    assert not any("95" in n or "Paz" in n for n in cargar)


def test_un_correo_compartido_no_se_carga():
    cargar = _por_nombre(_datos())
    assert cargar["Jdo.Ldo. Flores 96 T"]["mail"] is None
    assert cargar["Jdo.Ldo. Flores 99 T"]["mail"] is None
    assert cargar["Jdo.Ldo. Flores 97 T"]["mail"] == "jflores97@poderjudicial.gub.uy"


def test_una_estructura_compartida_queda_vacia_en_las_dos():
    """Dos sedes del PDF con el mismo tipo, lugar y número: elegir una sería
    mandar a alguien al juzgado equivocado."""
    cargar = _por_nombre(_datos())
    assert cargar["Jdo.Ldo. Flores 97 T"]["estructura"] is None
    assert cargar["Jdo.Ldo. Flores 97 T Penal"]["estructura"] is None
    assert cargar["Jdo.Ldo. Flores 96 T"]["estructura"] == "letrado|FLORES|96"


def test_la_fecha_sale_del_encabezado_de_la_pagina_2():
    """La página 1 no la trae: buscar solo ahí daba "no se encontró"."""
    from datetime import date
    assert _datos()["fecha"] == date(2099, 2, 1)


# --- las guardas de la carga --------------------------------------------------

class Cursor:
    def __init__(self, fila=None):
        self.fila = fila

    def fetchone(self):
        return self.fila


class ConexionCargas:
    """Imita lo que la carga le pide a Postgres: la última carga y el id nuevo."""

    def __init__(self, anterior=None):
        self.anterior = anterior
        self.ejecutado = []

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql, params=None):
        self.ejecutado.append((sql, params))
        if sql.startswith("select id, pdf_sha256"):
            return Cursor(self.anterior)
        if sql.startswith("insert into cargas_sedes"):
            return Cursor((42,))
        return Cursor()

    def escribio(self):
        return [s for s, _ in self.ejecutado
                if s.startswith(("insert", "delete"))]


def test_la_primera_carga_registra_huella_y_fecha_y_carga_todo():
    conn = ConexionCargas()
    r = cargar_sedes.aplicar(conn, _datos())
    assert r == {"resultado": "cargada", "carga_id": 42, "sedes": 4,
                 "anterior": None, "aceptada_con_menos": False}
    carga = next(p for s, p in conn.ejecutado if s.startswith("insert into cargas_sedes"))
    assert carga[1] == "a" * 64 and carga[2].year == 2099 and carga[3] == 4
    assert sum(1 for s in conn.escribio() if s.startswith("insert into sedes")) == 4


def test_con_menos_sedes_que_la_anterior_no_escribe_nada():
    conn = ConexionCargas(anterior=(7, "b" * 64, 5, "x"))
    with pytest.raises(cargar_sedes.MenosSedes):
        cargar_sedes.aplicar(conn, _datos())
    assert conn.escribio() == []


def test_con_menos_y_aceptado_a_mano_carga_y_lo_anota():
    conn = ConexionCargas(anterior=(7, "b" * 64, 5, "x"))
    r = cargar_sedes.aplicar(conn, _datos(), aceptar_menos=True)
    assert r["aceptada_con_menos"] is True
    carga = next(p for s, p in conn.ejecutado if s.startswith("insert into cargas_sedes"))
    assert carga[4] is True


def test_el_mismo_pdf_dos_veces_no_hace_nada():
    conn = ConexionCargas(anterior=(7, "a" * 64, 4, _datos()["filas_sha256"]))
    assert cargar_sedes.aplicar(conn, _datos())["resultado"] == "sin cambios"
    assert conn.escribio() == []


def test_el_mismo_pdf_con_otra_extraccion_se_vuelve_a_cargar():
    """Con solo la huella del PDF, mejorar el extractor no se podía aplicar."""
    conn = ConexionCargas(anterior=(7, "a" * 64, 4, "extraccion-vieja"))
    assert cargar_sedes.aplicar(conn, _datos())["resultado"] == "cargada"


def test_una_carga_vacia_no_se_aplica_ni_aceptando_menos():
    datos = {**_datos(), "cargar": []}
    conn = ConexionCargas()
    with pytest.raises(cargar_sedes.CargaVacia):
        cargar_sedes.aplicar(conn, datos, aceptar_menos=True)
    assert conn.ejecutado == []


# --- el reporte ---------------------------------------------------------------

def test_el_reporte_no_copia_las_notas_del_pdf():
    """Una nota "Asumió" puede traer el nombre de una persona (sección 14.6)."""
    texto = cargar_sedes.reporte(_datos())
    assert "Inventada Persona" not in texto
    assert "Jdo.Ldo. Flores 95 T · nota «Asumió» · página 1" in texto


def test_el_reporte_dice_como_se_encontraria_cada_sede_de_la_base():
    reales = ["Jdo.Ldo. Flores 97 T", "Jdo. Ldo. de Flores de 96º Turno",
              "Juzgado Inventado Sin Forma"]
    texto = cargar_sedes.reporte(_datos(), reales)
    assert "Jdo.Ldo. Flores 97 T → por nombre" in texto
    assert "Jdo. Ldo. de Flores de 96º Turno → por tipo, lugar y número" in texto
    assert "Juzgado Inventado Sin Forma → no se encuentra" in texto


def test_la_muestra_al_azar_es_la_misma_para_el_mismo_pdf():
    assert cargar_sedes.reporte(_datos("c" * 64)) == cargar_sedes.reporte(_datos("c" * 64))


def test_el_reporte_no_puede_quedar_en_el_repo_fuera_de_local():
    with pytest.raises(SystemExit):
        cargar_sedes._destino_permitido(cargar_sedes.RAIZ / "scripts")
    assert cargar_sedes._destino_permitido(cargar_sedes.RAIZ / "local" / "sedes")


# --- la búsqueda --------------------------------------------------------------

class ConexionSedes:
    def __init__(self, filas):
        self.filas = filas
        self.consultas = []

    def execute(self, sql, params):
        columna = "clave" if "clave = %s" in sql else "estructura"
        self.consultas.append(columna)
        f = next((f for f in self.filas if f[columna] == params[0]), None)
        return Cursor((f["nombre"], f["direccion"], f["localidad"]) if f else None)


def test_la_busqueda_prefiere_el_nombre_y_despues_la_estructura():
    conn = ConexionSedes(_datos()["cargar"])
    assert mod_sedes.direccion_de(conn, "Jdo.Ldo. Flores 97 T")["direccion"] == "Calle Inventada 123"
    assert conn.consultas == ["clave"]
    assert (mod_sedes.direccion_de(conn, "Jdo. Ldo. de Flores de 96º Turno")["direccion"]
            == "Calle Inventada 456")


def test_con_la_estructura_compartida_no_devuelve_nada():
    """Escrito distinto que en el PDF, y con dos candidatas: nada."""
    conn = ConexionSedes(_datos()["cargar"])
    assert mod_sedes.direccion_de(conn, "Jdo. Ldo. de Flores 97º Turno") is None


def test_un_nombre_sin_lugar_no_se_busca_por_estructura():
    conn = ConexionSedes(_datos()["cargar"])
    assert mod_sedes.direccion_de(conn, "Juzgado Inventado Sin Forma") is None
    assert conn.consultas == ["clave"]


# --- la migración -------------------------------------------------------------

def test_la_migracion_lee_el_ddl_del_esquema():
    from db.migraciones import _cargar_migracion
    ddl = _cargar_migracion("003_sedes").ddl()
    assert "create table if not exists sedes" in ddl
    assert "create table if not exists cargas_sedes" in ddl
    esquema = (pathlib.Path(mod_sedes.__file__).parent / "db/schema.sql").read_text()
    assert ddl in esquema

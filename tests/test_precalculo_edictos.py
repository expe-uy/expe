"""B383-d: lo que dice el Poder Judicial de cada edicto, precalculado por edicto.

Lo de la ruta (la página no espera, no se vuelve a consultar) está en
`tests/test_web.py`. Acá, lo que no se puede ver con un repositorio de mentira:
el esquema real, el SQL real, el tope de tiempo y el reintento nocturno.
"""

import threading
import time

import pytest

import consulta_edictos
import politicas
import precalculo_edictos as pre
import resultado_edictos
import ventanilla
from test_integracion import base  # noqa: F401  (el fixture)
from web import repositorio as repo

HOY = __import__("datetime").date(2099, 1, 20)
IUE = "999-99999/2099"
SIN_PAUSA = lambda s: None  # noqa: E731


# --- R8 y R2, sobre el esquema de verdad --------------------------------------

def test_la_tabla_no_tiene_ninguna_columna_ni_clave_que_apunte_a_una_persona(base):
    columnas = {f[0] for f in base.execute(
        "select column_name from information_schema.columns "
        "where table_name = 'edictos_pj'").fetchall()}
    # LA LISTA ENTERA Y NO UNA LISTA DE LO PROHIBIDO: una columna nueva tiene que
    # pasar por acá y decir qué es, que es lo que R8 pide de esta tabla.
    assert columnas == {"publicacion", "edicto", "pregunta", "iue", "estado",
                        "datos", "intentos", "actualizado_at"}
    claves = base.execute(
        "select count(*) from information_schema.table_constraints "
        "where table_name = 'edictos_pj' and constraint_type = 'FOREIGN KEY'"
    ).fetchone()[0]
    assert claves == 0, "ninguna clave foránea: la fila no cuelga de nadie"
    apuntan = base.execute(
        "select count(*) from information_schema.constraint_column_usage "
        "where table_name = 'edictos_pj' and constraint_name not like 'edictos_pj%'"
    ).fetchone()[0]
    assert apuntan == 0, "y ninguna otra tabla la apunta"


def test_lo_guardado_no_lleva_la_direccion_del_pdf_ni_texto_de_decreto():
    secreta = "https://pj.ejemplo.uy/credencial-que-no-se-guarda?sesion=1"
    medio = consulta_edictos.Medio("Diario Inventado", "2099-01-07", 7, "2099-01-20", 16)
    consulta = consulta_edictos.Consulta(consulta_edictos.OK, (medio,), "RUBRO",
                                         "Juzgado Inventado", "Depto", secreta)
    datos = pre.a_datos(resultado_edictos.MEDIOS, consulta)
    assert secreta not in repr(datos) and datos["pdf"] is True
    vuelta = pre.de_datos(resultado_edictos.MEDIOS, datos)
    assert vuelta.direccion_pdf and vuelta.direccion_pdf != secreta
    assert "direccion_pdf" not in repr(vuelta), "el repr no la muestra"
    assert vuelta.medios == consulta.medios and vuelta.rubro == "RUBRO"
    sede = ventanilla.Ubicacion(ventanilla.OK, "Juzgado", "Calle 1", "Ciudad", "1234")
    assert pre.de_datos(resultado_edictos.JUZGADO,
                        pre.a_datos(resultado_edictos.JUZGADO, sede)) == sede


# --- el SQL de verdad -----------------------------------------------------------

def _reservar(conn, pregunta="juzgado", tras_error=60, tras_abandono=60, dias=7):
    return repo.pj_reservar(conn, 5, 10, pregunta, IUE, tras_error, tras_abandono, dias)


def _envejecer(conn, segundos):
    conn.execute("update edictos_pj set actualizado_at = now() - %s * interval '1 second'",
                 (segundos,))


def test_una_sola_consulta_por_edicto_y_pregunta(base):
    assert _reservar(base) is True
    assert _reservar(base) is False, "dos pedidos a la vez no arrancan dos consultas"
    assert _reservar(base, "medios") is True, "otra pregunta es otra fila"
    assert repo.pj_leer(base, 5, 10, "juzgado")["estado"] == "consultando"
    assert repo.pj_leer(base, 5, 11, "juzgado") is None


def test_lo_abandonado_y_lo_caido_vuelven_a_arrancar_y_lo_vigente_no(base):
    _reservar(base)
    _envejecer(base, 61)
    assert _reservar(base) is True, "consultando hace más de un minuto: nadie la terminó"
    repo.pj_guardar(base, 5, 10, "juzgado", "error", None)
    assert _reservar(base) is False, "un error reciente no se vuelve a pedir"
    _envejecer(base, 61)
    assert _reservar(base) is True
    assert repo.pj_leer(base, 5, 10, "juzgado")["intentos"] == 3
    repo.pj_guardar(base, 5, 10, "juzgado", "ok", {"estado": "ok"})
    _envejecer(base, 3600)
    assert _reservar(base) is False, "lo vigente no se vuelve a pedir"
    _envejecer(base, 8 * 86400)
    assert _reservar(base) is True, "pasados los días de vigencia, sí"
    assert repo.pj_leer(base, 5, 10, "juzgado")["intentos"] == 1


def test_soltar_borra_solo_la_reserva_sin_consultar(base):
    _reservar(base)
    repo.pj_soltar(base, 5, 10, "juzgado")
    assert repo.pj_leer(base, 5, 10, "juzgado") is None
    _reservar(base)
    repo.pj_guardar(base, 5, 10, "juzgado", "ok", {"estado": "ok"})
    repo.pj_soltar(base, 5, 10, "juzgado")
    assert repo.pj_leer(base, 5, 10, "juzgado")["estado"] == "ok"


# --- el tope total y el reintento -----------------------------------------------

def test_un_poder_judicial_que_tarda_60_s_se_da_por_perdido_a_los_10(monkeypatch):
    """Con el tope achicado a la décima parte, el que tarda «60» se corta y se
    reintenta una vez; la consulta que se pasó queda corriendo y se descarta."""
    suelto, llamadas = threading.Event(), []

    def lenta(session, iue, numero, **kw):
        llamadas.append(1)
        suelto.wait(5)
        return consulta_edictos.Consulta(consulta_edictos.OK)

    monkeypatch.setattr(consulta_edictos, "consultar", lenta)
    pausas = []
    inicio = time.monotonic()
    try:
        resultado, intentos = pre.consultar(
            resultado_edictos.MEDIOS, None, IUE, 10, 5, dormir=pausas.append, segundos=0.2)
    finally:
        suelto.set()
    assert resultado is None and intentos == 2 and len(llamadas) == 2
    assert pausas == [politicas.SEGUNDOS_ANTES_DEL_REINTENTO_PJ]
    assert time.monotonic() - inicio < 2, "no esperó a la consulta colgada"
    assert politicas.SEGUNDOS_TOPE_CONSULTA_PJ == 10


def test_si_el_primer_intento_falla_el_segundo_contesta(monkeypatch):
    respuestas = [consulta_edictos.Consulta(consulta_edictos.NO_DISPONIBLE),
                  consulta_edictos.Consulta(consulta_edictos.SIN_RESULTADO)]
    monkeypatch.setattr(consulta_edictos, "consultar", lambda *a, **k: respuestas.pop(0))
    resultado, intentos = pre.consultar(resultado_edictos.MEDIOS, None, IUE, 10, 5,
                                        dormir=SIN_PAUSA)
    assert intentos == 2 and resultado.estado == consulta_edictos.SIN_RESULTADO
    assert pre.estado_de(resultado_edictos.MEDIOS, resultado) == pre.SIN_DATOS


def test_cada_intento_deja_una_linea_sin_nombres_ni_iue(monkeypatch, caplog):
    monkeypatch.setattr(consulta_edictos, "consultar",
                        lambda *a, **k: consulta_edictos.Consulta(consulta_edictos.OK))
    with caplog.at_level("INFO", logger="expe.precalculo_edictos"):
        pre.consultar(resultado_edictos.MEDIOS, None, IUE, 10, 5, dormir=SIN_PAUSA)
    (linea,) = [r.getMessage() for r in caplog.records]
    assert "edicto 10" in linea and "medios" in linea and " ms, " in linea
    assert IUE not in linea


# --- la corrida nocturna ----------------------------------------------------------

def test_la_noche_reintenta_los_caidos_hasta_tres_veces_y_borra_lo_vencido(base, monkeypatch):
    monkeypatch.setattr(consulta_edictos, "consultar",
                        lambda *a, **k: consulta_edictos.Consulta(consulta_edictos.NO_DISPONIBLE))
    _reservar(base, "medios")
    repo.pj_guardar(base, 5, 10, "medios", "error", None)
    # una vencida, que se va
    repo.pj_reservar(base, 6, 11, "juzgado", IUE, 0, 0, 7)
    repo.pj_guardar(base, 6, 11, "juzgado", "ok", {"estado": "ok"})
    base.execute("update edictos_pj set actualizado_at = now() - interval '30 days' "
                 "where publicacion = 6")
    reintentadas, borradas = pre.reintentar_de_noche(base, repo, None, HOY, dormir=SIN_PAUSA)
    assert (reintentadas, borradas) == (1, 1)
    assert repo.pj_leer(base, 6, 11, "juzgado") is None
    fila = repo.pj_leer(base, 5, 10, "medios")
    assert fila["estado"] == "error" and fila["intentos"] == 2
    pre.reintentar_de_noche(base, repo, None, HOY, dormir=SIN_PAUSA)
    assert repo.pj_leer(base, 5, 10, "medios")["intentos"] == 3
    reintentadas, _ = pre.reintentar_de_noche(base, repo, None, HOY, dormir=SIN_PAUSA)
    assert reintentadas == 0, "tres intentos y no más"
    assert politicas.MAX_INTENTOS_PJ == 3


def test_un_fallo_inesperado_deja_la_fila_en_error_y_no_levanta(base, monkeypatch):
    def rompe(*a, **k):
        raise RuntimeError("inesperado")

    monkeypatch.setattr(consulta_edictos, "consultar", rompe)
    _reservar(base, "medios")
    pre.completar(base, repo, None, 5, 10, "medios", IUE, HOY, dormir=SIN_PAUSA)
    assert repo.pj_leer(base, 5, 10, "medios")["estado"] == "error"

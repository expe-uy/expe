"""El parte de la noche (bandeja 23/11/2026 10:03): usuarios nuevos y activos del día, solo números, contra Postgres."""
import re
from datetime import date, datetime, time, timedelta

import actividad
import dobles
import politicas
from tests.test_integracion import base  # noqa: F401

HOY = date(2088, 3, 10)
AYER = HOY - timedelta(days=1)


def _usuario(conn, creado, telegram=None):
    momento = datetime.combine(creado, time(12, 0), tzinfo=politicas.TZ)
    uid = conn.execute("insert into usuarios (creado_at) values (%s) returning id", (momento,)).fetchone()[0]
    if telegram:
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'telegram', %s, now())",
                     (uid, telegram))
    return uid


def test_nuevos_activos_y_los_que_volvieron(base):
    nuevo = _usuario(base, HOY, telegram="7001")
    boton = _usuario(base, AYER, telegram="7002")
    enlace = _usuario(base, AYER)
    _usuario(base, AYER)  # no hizo nada
    for uid in (nuevo, boton, enlace):
        actividad.anotar(base, uid, HOY)
    datos = actividad.contar(base, HOY)
    assert datos[actividad.NUEVOS] == 1 and datos[actividad.NUEVOS_TELEGRAM] == 1 and datos[actividad.NUEVOS_WEB] == 0
    assert datos[actividad.ACTIVOS] == 3 and datos[actividad.VOLVIERON] == 2
    assert datos[actividad.ACTIVOS_7_DIAS] == 3


def test_los_siete_dias_salen_de_la_misma_columna(base):
    uid = _usuario(base, HOY - timedelta(days=20))
    actividad.anotar(base, uid, HOY - timedelta(days=6))
    assert actividad.contar(base, HOY)[actividad.ACTIVOS_7_DIAS] == 1
    assert actividad.contar(base, HOY + timedelta(days=1))[actividad.ACTIVOS_7_DIAS] == 0


def test_el_mensaje_es_solo_etiquetas_fijas_y_numeros(base):
    uid = _usuario(base, HOY, telegram="7003")
    actividad.anotar(base, uid, HOY)
    mandados = []
    actividad.correr(base, HOY, avisar=lambda m: mandados.append(m) or True)
    (mensaje,) = mandados
    plantilla = actividad.texto({k: 0 for k in actividad.contar(base, HOY)}, HOY, primera=True)
    assert re.sub(r"\d+", "N", mensaje) == re.sub(r"\d+", "N", plantilla), "algo que no es un número cambió el texto"
    assert "7003" not in mensaje and "Primera noche" in mensaje


def test_la_segunda_noche_ya_no_dice_primera(base):
    mandados = []
    actividad.correr(base, AYER, avisar=lambda m: mandados.append(m) or True)
    actividad.correr(base, HOY, avisar=lambda m: mandados.append(m) or True)
    assert "Primera noche" in mandados[0] and "Primera noche" not in mandados[1]


def test_anotar_nunca_frena_a_quien_lo_llama():
    class Rota(dobles.ConexionFalsa):
        def execute(self, *a, **k):
            raise RuntimeError("la base no contesta")
    actividad.anotar(Rota(), 5, HOY)


def test_borrar_la_cuenta_borra_el_dia(base):
    uid = _usuario(base, AYER)
    actividad.anotar(base, uid, HOY)
    base.execute("delete from usuarios where id = %s", (uid,))
    assert actividad.contar(base, HOY)[actividad.ACTIVOS] == 0


def test_el_bot_y_las_paginas_con_enlace_anotan_la_actividad():
    raiz = __import__("pathlib").Path(__file__).resolve().parents[1]
    adaptador = (raiz / "telegram" / "adaptador.py").read_text(encoding="utf-8")
    app = (raiz / "web" / "app.py").read_text(encoding="utf-8")
    assert adaptador.count("actividad.anotar(conn, usuario_id)") == 2, "el mensaje y el botón"
    assert app.count('actividad.anotar(conn, fila.get("usuario_id"))') == 2, "las páginas con enlace y la cuenta"


def test_un_mensaje_y_un_boton_en_el_bot_anotan_el_dia(base):
    from telegram import adaptador
    from tests.test_b727_vuelve_al_bot import API, _mensaje, _sin_pj, _toque
    api = API()
    adaptador.procesar(base, api, _mensaje("/start", 1), _sin_pj)
    uid = base.execute("select usuario_id from destinos where tipo = 'telegram'").fetchone()[0]
    assert base.execute("select ultima_actividad_dia from usuarios where id = %s", (uid,)).fetchone()[0] == actividad.hoy()
    base.execute("update usuarios set ultima_actividad_dia = null where id = %s", (uid,))
    adaptador.procesar(base, api, _toque("NO@x", 2), _sin_pj)
    assert base.execute("select ultima_actividad_dia from usuarios where id = %s", (uid,)).fetchone()[0] == actividad.hoy()


def test_la_corrida_recuperada_a_la_manana_cuenta_el_dia_anterior():
    noche = datetime.combine(HOY, time(23, 50), tzinfo=politicas.TZ)
    assert actividad.dia_del_parte(noche) == HOY
    assert actividad.dia_del_parte(noche + timedelta(hours=8)) == HOY, "la corrida perdida, recuperada a las 07:50"

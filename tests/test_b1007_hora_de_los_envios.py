"""B1007: cuánto espera un aviso en la cola. La migración 043, la hora que pone el sender y el guion que la mide.

Contra Postgres real: lo que se mira es qué queda en las columnas. Datos inventados (R5).
"""
import datetime
import os
import pathlib
import subprocess
import sys

import esquema
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from sender import transporte
from tests.test_integracion import DSN, IUE, _alta, base  # noqa: F401  (la fixture)
from tests.taller_marca import solo_en_el_taller

RAIZ = pathlib.Path(__file__).resolve().parents[1]
MIGRACION = "043_hora_de_los_envios"
GUION = RAIZ / "scripts" / "b1007_retardo.py"


def _encolar(conn, sus_id, dia, motivo="renovacion"):
    return conn.execute(
        "insert into envios (suscripcion_id, destino_id, fecha_lote, motivo)"
        " select %s, id, %s, %s from destinos limit 1 returning id", (sus_id, dia, motivo)).fetchone()[0]


def _mandar(conn, falla_con=None):
    transp = transporte.TransporteFalso(falla_con=falla_con)
    return [sender_envio.procesar(conn, {"email": transp}, e, "https://ej.uy", "avisos@ej.uy")
            for e in sender_repo.reclamar(conn)]


def _horas(conn, envio_id):
    return conn.execute("select estado, creado_at, enviado_at from envios where id = %s", (envio_id,)).fetchone()


def _preparar(conn):
    sus = _alta(conn)["id"]
    conn.execute("delete from envios")
    return sus


def test_el_que_sale_queda_con_su_hora_y_el_que_falla_o_reintenta_no(base):
    conn = base
    sus = _preparar(conn)
    for dia, falla, estado in (("2026-09-01", None, "enviado"),
                               ("2026-09-02", transporte.Resultado(ok=False, permanente=True, error="duro"), "fallido"),
                               ("2026-09-03", transporte.Resultado(ok=False, error="blando"), "reintentar")):
        conn.execute("update destinos set bloqueado_at = null")
        envio_id = _encolar(conn, sus, dia)
        _mandar(conn, falla)
        quedo, creado, enviado = _horas(conn, envio_id)
        assert quedo == estado
        assert creado is not None
        if estado == "enviado":
            assert enviado is not None and enviado >= creado
        else:
            assert enviado is None, f"un envío {estado} no salió: no tiene hora de salida"


def test_marcar_enviado_un_aviso_de_edictos_no_pide_la_columna_que_no_tiene(base):
    """`marcar_enviado` es de las dos colas y solo `envios` tiene `enviado_at`: contra la base de verdad, no contra un doble."""
    sender_repo.marcar_enviado(base, 999999, "p-1", tabla="edictos_avisos")


def test_la_migracion_va_y_vuelve_y_no_rellena_lo_viejo(base):
    conn = base
    sus = _preparar(conn)
    modulo = esquema._modulo(MIGRACION)
    conn.execute(modulo.REVERTIR)
    assert esquema.faltan(conn) == [MIGRACION]
    viejo = _encolar(conn, sus, "2026-09-01")
    conn.execute("update envios set estado = 'enviado' where id = %s", (viejo,))

    for _ in range(2):          # la segunda corrida no puede reventar
        r = subprocess.run([sys.executable, str(RAIZ / "db" / "migraciones" / f"{MIGRACION}.py")],
                           capture_output=True, text=True, env={**os.environ, "DATABASE_URL": DSN}, timeout=60)
        assert r.returncode == 0, r.stderr
    assert esquema.faltan(conn) == []
    assert _horas(conn, viejo)[2] is None, "lo que salió antes de la migración queda sin hora de salida"


def _correr_el_guion():
    r = subprocess.run([sys.executable, "-"], input=GUION.read_text(), capture_output=True, text=True,
                       env={**os.environ, "DATABASE_URL": DSN}, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout


@solo_en_el_taller
def test_el_guion_da_mediana_y_p90_por_motivo_en_horas_y_nada_mas(base):
    conn = base
    sus = _preparar(conn)
    assert "no hay nada que medir" in _correr_el_guion()

    t0 = datetime.datetime(2026, 9, 1, 12, tzinfo=datetime.timezone.utc)
    esperas = [("renovacion", h) for h in range(1, 11)] + [("borrar", 2)]
    for i, (motivo, horas) in enumerate(esperas):
        # La renovación tiene tope de tres por lote: cada fila va con su día.
        envio_id = _encolar(conn, sus, datetime.date(2026, 8, 1) + datetime.timedelta(days=i), motivo)
        conn.execute("update envios set estado = 'enviado', creado_at = %s, enviado_at = %s where id = %s",
                     (t0, t0 + datetime.timedelta(hours=horas), envio_id))
    _encolar(conn, sus, "2026-09-20")          # pendiente: no cuenta

    salida = _correr_el_guion()
    assert salida.splitlines() == ["| motivo | envíos | mediana (h) | p90 (h) |", "|---|---|---|---|",
                                   "| borrar | 1 | 2.00 | 2.00 |", "| renovacion | 10 | 5.50 | 9.10 |"]
    assert IUE not in salida and "prueba@ejemplo.uy" not in salida

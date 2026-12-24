"""B726, lo grave número 1: que un aviso no llegue. El cuadre de avisos (`cuadre_avisos`) recalcula desde la base lo que
el worker detectó y lo compara con lo que se encoló y salió; el vigía lo avisa al Telegram de alertas, una vez por
problema, y el resumen de las 8 suma «detectados / enviados». Sobre Postgres, con datos inventados (R5)."""
from datetime import datetime, timedelta

import pytest

import cuadre_avisos
import politicas
import vigia
from tests.test_integracion import _alta, base  # noqa: F401  (la fixture)

AHORA = datetime.now(politicas.TZ)
HOY = AHORA.date()


class ApiFalsa:
    def __init__(self, falla=False):
        self.enviados, self.falla = [], falla

    def enviar(self, chat, texto, botones=None):
        if self.falla:
            raise RuntimeError("sin canal")
        self.enviados.append(texto)
        return {"message_id": 1}


@pytest.fixture
def canal(monkeypatch):
    monkeypatch.setenv("ALERTAS_TELEGRAM_TOKEN", "t")
    monkeypatch.setenv("ALERTAS_CHAT_ID", "1")


def _seguido_desde_ayer(conn):
    """Un alta con su destino verificado hace dos días, y su expediente."""
    sus = _alta(conn)
    conn.execute("update suscripciones set optin_at = now() - interval '2 days'")
    conn.execute("update destinos set verificado_at = now() - interval '2 days'")
    exp = conn.execute("select expediente_id from suscripciones where id = %s", (sus["id"],)).fetchone()[0]
    return sus["id"], conn.execute("select id from destinos").fetchone()[0], exp


def _movimiento(conn, exp, tipo="Decreto", hace=timedelta(hours=1), historico=False, hash_="h1"):
    conn.execute("insert into movimientos (expediente_id, fecha, tipo, hash, historico, visto_at)"
                 " values (%s, %s, %s, %s, %s, %s)", (exp, HOY, tipo, hash_, historico, AHORA - hace))


def _envio(conn, sus, dest, estado="enviado", dia=None):
    return conn.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo, estado)"
                        " values (%s, %s, %s, 'movimiento', %s) returning id",
                        (sus, dest, dia or (AHORA - timedelta(hours=1)).date(), estado)).fetchone()[0]


def test_un_movimiento_sin_aviso_es_rojo(base):
    """El caso armado al que le falta un aviso."""
    sus, dest, exp = _seguido_desde_ayer(base)
    _movimiento(base, exp)
    r = cuadre_avisos.cuadre(base, AHORA)
    assert [(s, d) for s, d, _ in r["sin_encolar"]] == [(sus, dest)]
    assert "1 aviso detectado sin encolar" in cuadre_avisos.mensaje(r)


def test_con_su_envio_cuadra(base):
    sus, dest, exp = _seguido_desde_ayer(base)
    _movimiento(base, exp)
    _movimiento(base, exp, hash_="h2")
    _envio(base, sus, dest)
    r = cuadre_avisos.cuadre(base, AHORA)
    assert r == {"sin_encolar": [], "trabados": [], "edictos_trabados": []} and cuadre_avisos.mensaje(r) is None
    assert cuadre_avisos.del_dia(base, (AHORA - timedelta(hours=1)).date()) == (1, 1), "dos movimientos, un aviso del día"


@pytest.mark.parametrize("como", ["historico", "recien_visto", "suscripcion_posterior", "destino_sin_verificar", "inactiva"])
def test_lo_que_no_tenia_que_avisar_no_cuenta(base, como):
    sus, dest, exp = _seguido_desde_ayer(base)
    if como == "suscripcion_posterior":
        base.execute("update suscripciones set optin_at = now()")
    if como == "destino_sin_verificar":
        base.execute("update destinos set verificado_at = null")
    if como == "inactiva":
        base.execute("update suscripciones set activa = false")
    _movimiento(base, exp, historico=(como == "historico"),
                hace=timedelta(minutes=1) if como == "recien_visto" else timedelta(hours=1))
    assert cuadre_avisos.cuadre(base, AHORA)["sin_encolar"] == []


def test_el_nivel_que_no_lo_avisa_no_cuenta(base):
    from worker import reglas
    sus, dest, exp = _seguido_desde_ayer(base)
    nivel, tipo = next((n, t) for n in reglas.PASA for t in ("Mesa De Giro", "Pase A Despacho", "Agregado")
                       if not reglas.avisa(t, n))
    base.execute("update suscripciones set nivel = %s", (nivel,))
    _movimiento(base, exp, tipo=tipo)
    assert cuadre_avisos.cuadre(base, AHORA)["sin_encolar"] == []


def test_un_envio_fallido_o_trabado_desde_ayer_es_rojo_y_uno_de_hoy_pendiente_no(base):
    sus, dest, exp = _seguido_desde_ayer(base)
    fallido = _envio(base, sus, dest, "pendiente", HOY)
    assert cuadre_avisos.cuadre(base, AHORA)["trabados"] == []
    _envio(base, sus, dest, "reintentar", HOY - timedelta(days=1))
    base.execute("update envios set estado = 'fallido' where id = %s", (fallido,))
    r = cuadre_avisos.cuadre(base, AHORA)
    assert len(r["trabados"]) == 2 and fallido in [e for e, *_ in r["trabados"]]
    assert "2 envíos sin salir" in cuadre_avisos.mensaje(r)


def _aviso_de_edicto(conn, estado, hace_dias=0, error=None):
    """Un aviso de edicto por nombre, inventado (R5, R8): sin expediente."""
    return conn.execute(
        "insert into edictos_avisos (usuario_id, destino_id, motivo, estado, error, publicaciones, fechas,"
        " publicacion_desde, publicacion_hasta, creado_at)"
        " select usuario_id, id, 'nuevo', %s, %s, '{7}'::int[], '{2026-09-01}'::date[], 7, 7,"
        " %s::timestamptz - make_interval(days => %s) from destinos limit 1 returning id",
        (estado, error, AHORA, hace_dias)).fetchone()[0]


def test_un_aviso_de_edicto_trabado_es_rojo_y_la_alarma_no_nombra_a_nadie(base, canal, tmp_path):
    """B1290 (b1279 P1): antes el cuadre miraba solo `envios`, y un aviso de edicto que no salía no alarmaba."""
    from sender.edictos import NO_SE_MANDA_SIN_COINCIDENCIAS_IUE
    _seguido_desde_ayer(base)
    base.execute("delete from edictos_avisos")
    _aviso_de_edicto(base, "enviando")                                   # de hoy: todavía puede salir
    _aviso_de_edicto(base, "enviado", hace_dias=1)                       # salió
    _aviso_de_edicto(base, "fallido", error=NO_SE_MANDA_SIN_COINCIDENCIAS_IUE)  # se cierra así a propósito
    _aviso_de_edicto(base, "fallido", hace_dias=5)                       # fuera de la ventana
    assert cuadre_avisos.cuadre(base, AHORA)["edictos_trabados"] == []
    trabado = _aviso_de_edicto(base, "enviando", hace_dias=1)
    fallido = _aviso_de_edicto(base, "fallido", error="sin transporte de correo")
    r = cuadre_avisos.cuadre(base, AHORA)
    assert sorted(a for a, *_ in r["edictos_trabados"]) == sorted([trabado, fallido])
    assert r["trabados"] == [], "los de edictos van con su propia clave, no mezclados con los envíos"
    api = ApiFalsa()
    ruta = tmp_path / "vigia.json"
    assert vigia.pasada_cuadre(base, api, AHORA, ruta) == 0
    vigia.pasada_cuadre(base, api, AHORA, ruta)
    assert len(api.enviados) == 1 and "2 avisos de edictos sin salir" in api.enviados[0]
    assert "1-" not in api.enviados[0] and "Expediente" not in api.enviados[0], "R8: ni IUE ni nombre"
    _aviso_de_edicto(base, "reintentar", hace_dias=1)
    vigia.pasada_cuadre(base, api, AHORA, ruta)
    assert len(api.enviados) == 2, "uno nuevo vuelve a avisar"


def test_detectado_y_no_enviado_baja_el_conteo_del_resumen(base):
    sus, dest, exp = _seguido_desde_ayer(base)
    _movimiento(base, exp)
    _envio(base, sus, dest, "fallido")
    assert cuadre_avisos.del_dia(base, (AHORA - timedelta(hours=1)).date()) == (1, 0)


def test_el_vigia_avisa_una_vez_por_problema_y_otra_si_aparece_uno_nuevo(base, canal, tmp_path):
    ruta = tmp_path / "vigia.json"
    sus, dest, exp = _seguido_desde_ayer(base)
    _movimiento(base, exp)
    api = ApiFalsa()
    assert vigia.pasada_cuadre(base, api, AHORA, ruta) == 0
    assert vigia.pasada_cuadre(base, api, AHORA, ruta) == 0
    assert len(api.enviados) == 1 and "sin encolar" in api.enviados[0]
    assert "Expediente" not in api.enviados[0] and "1-" not in api.enviados[0], "nada de nadie"
    _envio(base, sus, dest, "fallido")
    vigia.pasada_cuadre(base, api, AHORA, ruta)
    assert len(api.enviados) == 2 and "sin salir" in api.enviados[1]


def test_si_la_alarma_no_sale_se_reintenta(base, canal, tmp_path):
    ruta = tmp_path / "vigia.json"
    _, _, exp = _seguido_desde_ayer(base)
    _movimiento(base, exp)
    assert vigia.pasada_cuadre(base, ApiFalsa(falla=True), AHORA, ruta) == 1
    api = ApiFalsa()
    vigia.pasada_cuadre(base, api, AHORA, ruta)
    assert len(api.enviados) == 1


def test_el_resumen_muestra_detectados_y_enviados_y_alerta_si_no_cuadran():
    from resumen import job
    from tests.test_resumen import VACIO
    assert "detectados / enviados" in job.cuerpo({**VACIO, "cuadre": (3, 3)})
    assert "ALERTA: 1 aviso(s) detectado(s) que no salieron" in job.cuerpo({**VACIO, "cuadre": (3, 2)})
    assert "ALERTA" not in job.cuerpo({**VACIO, "cuadre": (0, 0)}).split("AVISOS")[1].split("\n\n")[0]

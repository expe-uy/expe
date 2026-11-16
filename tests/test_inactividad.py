"""
Job de inactividad.

Lo que más importa acá es el orden: si avisara antes de dar de baja, una misma
corrida le mandaría a alguien un aviso y lo daría de baja el mismo día.
"""

from datetime import date, datetime, timedelta

import dobles
import politicas
from inactividad import job

HOY = date(2026, 9, 9)


class RepoFalso:
    def __init__(self, para_aviso=(), para_baja=()):
        self._aviso = [{"suscripcion_id": i, "ultimo_mov_at": date(2025, 1, 1)}
                       for i in para_aviso]
        self._baja = [{"suscripcion_id": i} for i in para_baja]
        self.llamadas = []
        self.cortes = {}

    # `limite` con su default, como el real: un doble que lo declara
    # obligatorio revienta donde el real funciona (sección 14.3).
    def candidatos_aviso(self, conn, corte_mov, corte_plazo, corte_seguir, limite=500):
        self.llamadas.append("candidatos_aviso")
        self.cortes["aviso"] = (corte_mov, corte_plazo, corte_seguir)
        return list(self._aviso)

    def candidatos_baja(self, conn, corte_mov, corte_plazo, limite=500):
        self.llamadas.append("candidatos_baja")
        self.cortes["baja"] = (corte_mov, corte_plazo)
        return list(self._baja)

    def destinos_de(self, conn, suscripcion_id):
        return [{"id": 10}]

    def encolar_aviso(self, conn, suscripcion_id, destino_id, fecha_lote):
        self.llamadas.append(("encolar", suscripcion_id, fecha_lote))
        return True

    def dar_de_baja(self, conn, suscripcion_id):
        self.llamadas.append(("baja", suscripcion_id))


def correr(monkeypatch, **kwargs):
    repo = RepoFalso(**kwargs)
    monkeypatch.setattr(job, "repo", repo)
    conn = dobles.ConexionFalsa()
    return repo, conn, job.correr(conn, HOY)


# --- fechas -----------------------------------------------------------------

def test_restar_meses_no_desborda_el_dia():
    """El 31 de marzo menos un mes es fin de febrero, no una fecha inválida."""
    assert job.restar_meses(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert job.restar_meses(date(2024, 3, 31), 1) == date(2024, 2, 29)
    assert job.restar_meses(date(2026, 12, 31), 14) == date(2025, 10, 31)


def test_los_cortes_salen_de_politicas(monkeypatch):
    repo, _, _ = correr(monkeypatch)
    corte_mov, corte_plazo, corte_seguir = repo.cortes["aviso"]
    assert corte_mov == job.restar_meses(HOY, politicas.MESES_INACTIVIDAD)
    assert corte_plazo == HOY - timedelta(days=politicas.DIAS_HASTA_BAJA)
    # el corte de "contestó que sí" se compara contra la misma ventana
    assert corte_seguir.date() == corte_mov


# --- el orden ---------------------------------------------------------------

def test_las_bajas_van_antes_que_los_avisos(monkeypatch):
    """Una avisada hace más de 30 días es candidata a las dos cosas. Si el
    aviso fuera primero, saldría un aviso el mismo día de la baja."""
    repo, _, _ = correr(monkeypatch, para_aviso=[1], para_baja=[2])
    assert repo.llamadas.index("candidatos_baja") < repo.llamadas.index("candidatos_aviso")


def test_da_de_baja_y_lo_cuenta(monkeypatch):
    repo, conn, total = correr(monkeypatch, para_baja=[2, 3])
    assert total["bajas"] == 2
    assert ("baja", 2) in repo.llamadas and ("baja", 3) in repo.llamadas
    assert dobles.contadas(conn) == ["bajas_inactividad"]


def test_sin_bajas_no_cuenta_cero(monkeypatch):
    _, conn, total = correr(monkeypatch)
    assert total["bajas"] == 0
    assert dobles.contadas(conn) == []


# --- los avisos -------------------------------------------------------------

def test_encola_con_la_fecha_de_hoy(monkeypatch):
    repo, _, total = correr(monkeypatch, para_aviso=[1])
    assert total["avisos"] == 1
    assert ("encolar", 1, HOY) in repo.llamadas


def test_no_manda_nada_por_su_cuenta(monkeypatch):
    """Encola y listo. El sender manda: si el proveedor falla, se reintenta el
    envío sin volver a correr este job."""
    repo, _, _ = correr(monkeypatch, para_aviso=[1])
    assert all("enviar" not in str(l) for l in repo.llamadas)


def test_una_suscripcion_sin_destinos_entregables_no_encola(monkeypatch):
    repo = RepoFalso(para_aviso=[1])
    repo.destinos_de = lambda conn, sid: []
    monkeypatch.setattr(job, "repo", repo)
    assert job.correr(dobles.ConexionFalsa(), HOY)["avisos"] == 0

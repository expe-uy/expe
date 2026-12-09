"""B741 (bandeja, chat de decisiones, 23/11/2026 21:55): con el Poder Judicial inventado prendido, el worker del banco
consultó dos expedientes reales que el banco ya seguía, el inventado contestó «NO SE ENCUENTRA» y quedaron dos avisos de
desaparición encolados. Y `avanzar` no hacía que el worker mirara el escenario: le tocaba recién dos horas después del alta.

Ahora una IUE que no es de los escenarios se saltea sin tocar nada, y `avanzar` deja el expediente listo para el próximo
chequeo. Los datos son inventados enteros (R5)."""
import pytest

import pj_inventado as p
from tests.test_integracion import DSN, IUE, _alta, base  # noqa: F401  (la fixture)
from worker import chequeo


@pytest.fixture
def inventado(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPE_PJ_INVENTADO_ESTADO", str(tmp_path / "estado.json"))
    monkeypatch.setenv(p.VARIABLE, "1")
    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setenv("BASE_URL", "http://127.0.0.1:5003")


class SesionQueExplota:
    def post(self, *a, **k):
        raise AssertionError("salió a la red")


def test_un_expediente_que_no_es_de_los_escenarios_se_saltea_sin_avisar_nada(base, inventado):
    assert not p.conoce(IUE), "la IUE del test de integración no es de ningún escenario"
    _alta(base)
    base.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day', estado = 'DATOS DEL EXPEDIENTE'")
    antes = base.execute("select estado, estado_avisado_at, ultimo_chequeo_at from expedientes").fetchone()
    total = chequeo.correr(base, SesionQueExplota(), 10, 0)
    assert total.get("fuera_del_inventado") == 1
    assert base.execute("select count(*) from envios where motivo in ('desaparicion', 'reserva')").fetchone()[0] == 0
    assert base.execute("select estado, estado_avisado_at, ultimo_chequeo_at from expedientes").fetchone() == antes


def test_sin_el_inventado_el_mismo_expediente_se_consulta(base, monkeypatch, caplog):
    monkeypatch.delenv(p.VARIABLE, raising=False)
    _alta(base)
    base.execute("update expedientes set ultimo_chequeo_at = now() - interval '1 day'")
    total = chequeo.correr(base, SesionQueExplota(), 10, 0)
    assert "fuera_del_inventado" not in total
    assert "salió a la red" in caplog.text, "intentó consultar al Poder Judicial (la sesión de juguete lo frena)"


def test_avanzar_deja_el_escenario_listo_para_el_proximo_chequeo(base, inventado, capsys):
    iue = p.escenarios()["audiencia"]["iue"]
    _alta(base)
    base.execute("update expedientes set iue = %s, iue_original = %s, ultimo_chequeo_at = now(), ultimo_fallo_at = now()",
                 (iue, iue))
    assert p.main(["avanzar", "audiencia"]) == 0
    assert "listo para el próximo chequeo del worker (1 expediente)" in capsys.readouterr().out
    assert base.execute("select ultimo_chequeo_at, ultimo_fallo_at from expedientes").fetchone() == (None, None)
    from worker import repositorio
    assert [e["iue"] for e in repositorio.expedientes_a_chequear(base, 10)] == [iue]


def test_listo_prepara_el_chequeo_sin_avanzar_un_escenario_que_ya_esta_al_final(base, inventado, capsys):
    """El caso del banco a las 21:43: `audiencia` ya estaba en su último paso, y `avanzar` de nuevo da error."""
    iue = p.escenarios()["audiencia"]["iue"]
    p.avanzar("audiencia")
    _alta(base)
    base.execute("update expedientes set iue = %s, iue_original = %s, ultimo_chequeo_at = now()", (iue, iue))
    with pytest.raises(ValueError):
        p.avanzar("audiencia")
    assert p.main(["listo", "audiencia"]) == 0
    assert base.execute("select ultimo_chequeo_at from expedientes").fetchone()[0] is None
    assert p.leer_estado()["audiencia"]["paso"] == 1, "no cambia el paso"

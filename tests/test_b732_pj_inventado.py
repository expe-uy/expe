"""B732: el Poder Judicial inventado del banco. Lo que importa primero es el punto 4 de la fila: que no pueda prenderse en
producción (con la base o el `BASE_URL` de producción se niega y lo dice, falla cerrado y no sale a la red) y que sin la
variable el módulo ni se importa. Después, que los escenarios digan lo que prometen."""
import datetime
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))

import audiencia_decreto as ad  # noqa: E402
import pj_inventado as p  # noqa: E402
import verificar  # noqa: E402
from scripts import consulta_expedientes as pj  # noqa: E402
from worker import chequeo  # noqa: E402

BANCO = {"DATABASE_URL": "postgresql:///expe_banco_prueba", "BASE_URL": "http://192.168.1.5:5003"}


@pytest.fixture
def banco(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPE_PJ_INVENTADO_ESTADO", str(tmp_path / "estado.json"))
    monkeypatch.setenv(p.VARIABLE, "1")
    for k, v in BANCO.items():
        monkeypatch.setenv(k, v)
    return monkeypatch


class SesionQueExplota:
    def post(self, *a, **k):
        raise AssertionError("salió a la red")


# --- el punto 4: producción ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("entorno", [
    {"DATABASE_URL": "postgresql:///expe", "BASE_URL": "http://127.0.0.1:5003"},                      # la base de producción
    {"DATABASE_URL": "postgresql:///expe?host=/var/run/postgresql", "BASE_URL": "http://127.0.0.1"},  # la del servidor
    {"DATABASE_URL": "", "BASE_URL": "http://127.0.0.1"},                                               # sin base
    {"DATABASE_URL": "postgresql:///expe_banco_prueba", "BASE_URL": "https://expe.com.uy"},            # el dominio
    {"DATABASE_URL": "postgresql:///expe_banco_prueba", "BASE_URL": "http://" + ".".join(["8"] * 4)},  # una IP pública (por partes: B969)
    {"DATABASE_URL": "postgresql:///expe_banco_prueba", "BASE_URL": ""},                                # sin BASE_URL
    {"DATABASE_URL": "postgresql:///expe", "BASE_URL": "http://mac.local:5003"},                      # .local, base real
    {"DATABASE_URL": "postgresql:///expe_banco_prueba", "BASE_URL": "https://local.expe.com.uy"},      # no termina en .local
])
def test_fuera_del_banco_se_niega_y_dice_por_que(entorno):
    motivo = p.motivo_de_negarse(entorno)
    assert motivo and p.VARIABLE in motivo
    with pytest.raises(p.Negado):
        p.exigir(entorno)


def test_en_el_banco_corre():
    assert p.motivo_de_negarse(BANCO) is None
    assert p.motivo_de_negarse({**BANCO, "BASE_URL": "http://localhost:5003"}) is None
    # B961: el banco usa el nombre Bonjour de la Mac en vez de la IP del día.
    assert p.motivo_de_negarse({**BANCO, "BASE_URL": "http://fedes-mac.local:5003"}) is None


def test_negado_post_soap_no_contesta_ni_sale_a_la_red(banco):
    banco.setenv("DATABASE_URL", "postgresql:///expe")
    with pytest.raises(p.Negado):
        pj.post_soap(SesionQueExplota(), pj.EP_IUE, pj.SOAP_IUE.format(iue="1-10003/2099"), pj.ACTION_IUE)


def test_con_la_variable_post_soap_contesta_el_inventado_y_no_sale(banco):
    datos = pj.consultar_iue(SesionQueExplota(), pj.EP_IUE, "1-10001/2099")
    assert datos["estado"] == p.ESTADO_ENCONTRADO and datos["movimientos"]


def test_sin_la_variable_post_soap_va_a_la_sesion(monkeypatch):
    monkeypatch.delenv(p.VARIABLE, raising=False)

    class Sesion:
        llamado = False

        def post(self, url, **k):
            Sesion.llamado = True

            class R:
                content = b"<Envelope><Body><texto_decreto>x</texto_decreto></Body></Envelope>"

                def raise_for_status(self):
                    pass
            return R()
    pj.post_soap(Sesion(), pj.EP_DECRETO, "<x/>", pj.ACTION_DECRETO)
    assert Sesion.llamado


def test_un_proceso_que_arranca_con_la_variable_fuera_del_banco_no_arranca(banco):
    banco.setenv("BASE_URL", "https://expe.com.uy")
    with pytest.raises(SystemExit) as e:
        chequeo.identificar_user_agent()
    assert p.VARIABLE in str(e.value)


def test_sin_la_variable_ningun_proceso_importa_el_modulo():
    codigo = ("import os, sys; os.environ.pop('EXPE_PJ_INVENTADO', None); sys.path.insert(0, 'scripts');"
              "import scripts.consulta_expedientes, worker.chequeo, web.app, telegram.adaptador, sender.envio;"
              "worker.chequeo.identificar_user_agent();"
              "print('pj_inventado' in sys.modules, 'escenarios_pj' in sys.modules)")
    r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True, text=True,
                       env={k: v for k, v in __import__("os").environ.items() if k != p.VARIABLE})
    assert r.returncode == 0, r.stderr[-800:]
    assert r.stdout.split() == ["False", "False"]


# --- los escenarios ---------------------------------------------------------------------------------------------------

def test_todas_las_iue_son_inventadas_y_distintas():
    iues = [e["iue"] for e in p.escenarios().values()]
    assert len(set(iues)) == len(iues) and all(verificar.inventada(i) for i in iues)


def _audiencia_al_avanzar(nombre, ahora):
    e = p.escenarios()[nombre]
    p.avanzar(nombre, ahora=ahora)
    movs, _ = p.movimientos(e, ahora)
    return ad.extraer(p.texto_de_decreto(e, movs[0]["decreto"]), ahora.date())


def test_la_audiencia_cae_dentro_de_ocho_dias_a_las_diez_y_media(banco):
    ahora = datetime.datetime(2026, 11, 23, 9, 0)
    a = _audiencia_al_avanzar("audiencia", ahora)
    assert a.fecha == datetime.date(2026, 12, 1) and a.hora == datetime.time(10, 30)


def test_dos_fechas_no_ofrecen_nada_y_sin_hora_la_deja_vacia(banco):
    ahora = datetime.datetime(2026, 11, 23, 9, 0)
    assert _audiencia_al_avanzar("dos_fechas", ahora) is None
    a = _audiencia_al_avanzar("sin_hora", ahora)
    assert a.fecha == datetime.date(2026, 12, 1) and a.hora is None


def test_la_prorroga_reemplaza_y_el_recordatorio_cae_en_una_hora_y_cinco(banco):
    ahora = datetime.datetime(2026, 11, 23, 9, 0)
    _audiencia_al_avanzar("audiencia_prorrogada", ahora)
    a = _audiencia_al_avanzar("audiencia_prorrogada", ahora)
    assert a.reemplaza and a.fecha == datetime.date(2026, 12, 8)
    r = _audiencia_al_avanzar("recordatorio_ya", ahora)
    assert (r.fecha, r.hora) == (datetime.date(2026, 11, 23), datetime.time(10, 5))


def test_la_fecha_de_un_movimiento_no_se_corre_de_un_dia_al_otro(banco):
    e = p.escenarios()["quieto"]
    hoy, _ = p.movimientos(e, datetime.datetime(2026, 11, 23, 9, 0))
    manana, _ = p.movimientos(e, datetime.datetime(2026, 11, 24, 9, 0))
    assert hoy == manana, "relativa a hoy, el worker vería un movimiento nuevo cada día"


def test_avanzar_suma_movimientos_y_el_quieto_no_avanza(banco):
    e = p.escenarios()["movimiento_nuevo"]
    antes = len(p.movimientos(e)[0])
    p.avanzar("movimiento_nuevo")
    assert len(p.movimientos(e)[0]) == antes + 1
    with pytest.raises(ValueError):
        p.avanzar("quieto")


def test_un_numero_que_no_es_de_ningun_escenario_no_se_encuentra(banco):
    datos = pj.consultar_iue(SesionQueExplota(), pj.EP_IUE, "1-99999/2099")
    assert datos["estado"] == p.ESTADO_NO_ENCONTRADO


def test_desaparece_y_pasa_a_reserva_contestan_su_estado_despues_de_avanzar(banco):
    """B733, tanda 2: el aviso de desaparición y el de reserva necesitan un expediente que primero se vea y después no.
    Los estados son los que el worker reconoce (`worker/reglas.py`)."""
    from worker import reglas
    for nombre, estado in (("desaparece", reglas.ESTADO_NO_ESTA), ("pasa_a_reserva", reglas.ESTADO_RESERVA)):
        iue = p.escenarios()[nombre]["iue"]
        assert pj.consultar_iue(SesionQueExplota(), pj.EP_IUE, iue)["estado"] == p.ESTADO_ENCONTRADO
        p.avanzar(nombre)
        datos = pj.consultar_iue(SesionQueExplota(), pj.EP_IUE, iue)
        assert datos["estado"] == estado and not datos.get("movimientos")

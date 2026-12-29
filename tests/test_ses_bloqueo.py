"""Rebote y queja de SES de punta a punta: el evento firmado entra por `/ses/eventos`, el SQL bloquea el destino y el aviso
siguiente no se intenta. No se ve que el tema de producción esté suscripto.
"""
import json

from flask import Flask

from tests.test_integracion import _alta, base, worker_repo  # noqa: F401 (la fixture)
from tests.test_ses import OTRA_CLAVE, PEM, TEMA, firmar, notificacion, rebote
from web import ses

SIMULADOR_REBOTE = "bounce@simulator.amazonses.com"
SIMULADOR_QUEJA = "complaint@simulator.amazonses.com"


class _Sin:
    """La conexión de la prueba, sin cerrarla al salir del `with`."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *a):
        return False


def _post(conn):
    app = Flask(__name__)
    app.register_blueprint(ses.crear_blueprint(
        lambda: _Sin(conn), TEMA, obtener_certificado=lambda url: PEM))
    cliente = app.test_client()
    return lambda datos: cliente.post(
        "/ses/eventos", data=json.dumps(datos),
        content_type="text/plain; charset=UTF-8")


def _preparar(conn, direccion):
    _alta(conn)
    conn.execute("update destinos set valor = %s", (direccion,))
    exp = conn.execute("select id from expedientes").fetchone()[0]
    assert len(worker_repo.destinos_a_avisar(conn, exp)) == 1, "antes del evento se avisa"
    return exp


def test_un_rebote_permanente_corta_los_avisos_siguientes(base):
    exp = _preparar(base, SIMULADOR_REBOTE)
    r = _post(base)(notificacion(rebote(direccion=SIMULADOR_REBOTE)))
    assert r.status_code == 200
    assert worker_repo.destinos_a_avisar(base, exp) == []


def test_una_queja_corta_los_avisos_siguientes(base):
    exp = _preparar(base, SIMULADOR_QUEJA)
    queja = {"notificationType": "Complaint",
             "complaint": {"complainedRecipients": [{"emailAddress": SIMULADOR_QUEJA}]}}
    assert _post(base)(notificacion(queja)).status_code == 200
    assert worker_repo.destinos_a_avisar(base, exp) == []


def test_un_rebote_transitorio_no_corta_nada(base):
    exp = _preparar(base, SIMULADOR_REBOTE)
    r = _post(base)(notificacion(rebote("Transient", SIMULADOR_REBOTE)))
    assert r.status_code == 200
    assert len(worker_repo.destinos_a_avisar(base, exp)) == 1


def test_un_evento_con_firma_ajena_no_corta_nada(base):
    exp = _preparar(base, SIMULADOR_REBOTE)
    falso = firmar({"Type": "Notification", "MessageId": "m", "TopicArn": TEMA,
                    "Message": json.dumps(rebote(direccion=SIMULADOR_REBOTE)),
                    "Timestamp": "2026-09-13T12:00:00.000Z"}, clave=OTRA_CLAVE)
    assert _post(base)(falso).status_code == 403
    assert len(worker_repo.destinos_a_avisar(base, exp)) == 1

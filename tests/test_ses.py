"""
Rebotes y quejas de SES por SNS (`web/ses.py`).

Es un POST público que bloquea direcciones de mail, así que la mitad de estos
tests son sobre lo que NO tiene que hacer: aceptar un tema ajeno, una firma
falsa, un certificado de otro host, o visitar una URL que no sea de AWS.

Las firmas se generan acá con una clave propia, y el certificado se inyecta.
LO QUE ESO NO PRUEBA es que el texto firmado sea el que arma SNS de verdad: si
los dos lados usaran la misma función, un error en ella pasaría igual. Por eso
`test_el_texto_firmado_es_el_de_la_documentacion` lo compara contra el
formato escrito a mano. La prueba real es la primera confirmación de
suscripción que mande AWS.
"""

import base64
import datetime
import json

import pytest
from flask import Flask

from web import ses

TEMA = "arn:aws:sns:sa-east-1:123456789012:expe-ses"
CERT_URL = "https://sns.sa-east-1.amazonaws.com/SimpleNotificationService-prueba.pem"


def _clave_y_pem():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre)
            .public_key(clave.public_key()).serial_number(1)
            .not_valid_before(ahora - datetime.timedelta(days=1))
            .not_valid_after(ahora + datetime.timedelta(days=1))
            .sign(clave, hashes.SHA256()))
    return clave, cert.public_bytes(serialization.Encoding.PEM)


CLAVE, PEM = _clave_y_pem()
OTRA_CLAVE, _ = _clave_y_pem()


def firmar(datos, clave=CLAVE):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    datos = {"SignatureVersion": "2", "SigningCertURL": CERT_URL, **datos}
    firma = clave.sign(ses.texto_firmado(datos), padding.PKCS1v15(), hashes.SHA256())
    return {**datos, "Signature": base64.b64encode(firma).decode()}


def notificacion(evento, **extra):
    return firmar({"Type": "Notification", "MessageId": "m-1", "TopicArn": TEMA,
                   "Message": json.dumps(evento),
                   "Timestamp": "2026-09-13T12:00:00.000Z", **extra})


def rebote(tipo="Permanent", direccion="Persona@Ejemplo.uy"):
    return {"notificationType": "Bounce", "mail": {"messageId": "x"},
            "bounce": {"bounceType": tipo,
                       "bouncedRecipients": [{"emailAddress": direccion}]}}


@pytest.fixture
def montar(monkeypatch):
    def _montar(tema=TEMA):
        bloqueadas, confirmadas, certs_pedidos = [], [], []

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(ses.sender_repo, "bloquear_por_direccion",
                            lambda conn, d: bloqueadas.append(d) or 1)
        # La conexión de mentira no tiene `execute`: el conteo del resumen (B1292) lo prueba `test_b1292_destino_bloqueado`.
        monkeypatch.setattr(ses.metricas, "contar", lambda *a, **k: None)

        def obtener(url):
            certs_pedidos.append(url)
            return PEM

        app = Flask(__name__)
        app.register_blueprint(ses.crear_blueprint(
            lambda: Conn(), tema, obtener_certificado=obtener,
            confirmar=confirmadas.append))
        cliente = app.test_client()

        def post(datos):
            return cliente.post("/ses/eventos", data=json.dumps(datos),
                                content_type="text/plain; charset=UTF-8")
        return post, bloqueadas, confirmadas, certs_pedidos
    return _montar


def test_el_texto_firmado_es_el_de_la_documentacion():
    """SI ESTO ESTÁ MAL, NINGÚN EVENTO REAL VERIFICA, y no se ve hasta el primer
    rebote de verdad: todos contestan 403 y los rebotes se pierden igual que
    antes. Se compara contra el formato de la documentación de SNS escrito a
    mano, no contra la función que firma los otros tests."""
    datos = {"Type": "Notification", "MessageId": "id", "TopicArn": "tema",
             "Subject": "asunto", "Message": "cuerpo", "Timestamp": "ts",
             "SignatureVersion": "2", "Signature": "x", "SigningCertURL": "u"}
    assert ses.texto_firmado(datos) == (
        b"Message\ncuerpo\nMessageId\nid\nSubject\nasunto\n"
        b"Timestamp\nts\nTopicArn\ntema\nType\nNotification\n")

    sin_asunto = {k: v for k, v in datos.items() if k != "Subject"}
    assert b"Subject" not in ses.texto_firmado(sin_asunto), (
        "sin Subject el campo no va: con él vacío la firma no verifica")

    confirmacion = {"Type": "SubscriptionConfirmation", "MessageId": "id",
                    "Token": "tok", "TopicArn": "tema", "Message": "m",
                    "SubscribeURL": "url", "Timestamp": "ts"}
    assert ses.texto_firmado(confirmacion) == (
        b"Message\nm\nMessageId\nid\nSubscribeURL\nurl\n"
        b"Timestamp\nts\nToken\ntok\nTopicArn\ntema\nType\nSubscriptionConfirmation\n")


def test_un_rebote_permanente_bloquea_la_direccion(montar):
    post, bloqueadas, *_ = montar()
    assert post(notificacion(rebote())).status_code == 200
    assert bloqueadas == ["persona@ejemplo.uy"]


def test_una_queja_bloquea_la_direccion(montar):
    """Quien marcó el aviso como spam no quiere más avisos, y SES suspende la
    cuenta si seguimos mandándole."""
    post, bloqueadas, *_ = montar()
    queja = {"notificationType": "Complaint",
             "complaint": {"complainedRecipients": [{"emailAddress": "a@ej.uy"}]}}
    assert post(notificacion(queja)).status_code == 200
    assert bloqueadas == ["a@ej.uy"]


def test_un_rebote_transitorio_no_bloquea(montar):
    """Una casilla llena hoy no es una dirección muerta: eso lo cubren los
    reintentos. Bloquearla dejaría a alguien sin avisos por un mal día."""
    post, bloqueadas, *_ = montar()
    assert post(notificacion(rebote("Transient"))).status_code == 200
    assert bloqueadas == []


def test_una_firma_alterada_no_bloquea_nada(montar):
    """Sin esto, cualquiera que descubra la URL bloquea la dirección de otro
    con un JSON inventado: esa persona deja de recibir avisos de su juicio y
    no se entera."""
    post, bloqueadas, *_ = montar()
    datos = notificacion(rebote(direccion="nadie@ej.uy"))
    datos["Message"] = json.dumps(rebote(direccion="victima@ej.uy"))
    assert post(datos).status_code == 403
    assert bloqueadas == []


def test_una_firma_de_otra_clave_no_bloquea_nada(montar):
    post, bloqueadas, *_ = montar()
    datos = firmar({"Type": "Notification", "MessageId": "m", "TopicArn": TEMA,
                    "Message": json.dumps(rebote()), "Timestamp": "t"},
                   clave=OTRA_CLAVE)
    assert post(datos).status_code == 403
    assert bloqueadas == []


def test_un_tema_ajeno_se_rechaza_sin_bajar_certificados(montar):
    post, bloqueadas, _, certs = montar()
    datos = notificacion(rebote(), TopicArn="arn:aws:sns:us-east-1:999:otro")
    assert post(datos).status_code == 403
    assert bloqueadas == [] and certs == []


def test_un_certificado_de_otro_host_no_se_baja(montar):
    """El certificado lo elige quien manda el mensaje. Si se bajara de
    cualquier lado, el atacante firma con su propia clave y aloja su propio
    certificado."""
    post, bloqueadas, _, certs = montar()
    for url in ("https://sns.sa-east-1.amazonaws.com.atacante.uy/c.pem",
                "http://sns.sa-east-1.amazonaws.com/c.pem",
                "https://atacante.uy/sns.sa-east-1.amazonaws.com.pem"):
        datos = notificacion(rebote(), SigningCertURL=url)
        assert post(datos).status_code == 403, url
    assert certs == [] and bloqueadas == []


def test_la_suscripcion_se_confirma_solo_contra_aws(montar):
    """Confirmar es visitar la URL que trae el mensaje. Sin restringir el host,
    el endpoint haría pedidos a cualquier lado desde nuestro servidor."""
    post, _, confirmadas, _ = montar()
    base = {"Type": "SubscriptionConfirmation", "MessageId": "c", "Token": "t",
            "TopicArn": TEMA, "Message": "confirmá", "Timestamp": "ts"}

    buena = "https://sns.sa-east-1.amazonaws.com/?Action=ConfirmSubscription&Token=t"
    assert post(firmar({**base, "SubscribeURL": buena})).status_code == 200
    assert confirmadas == [buena]

    mala = "https://atacante.uy/confirmar"
    assert post(firmar({**base, "SubscribeURL": mala})).status_code == 403
    assert confirmadas == [buena]


def test_sin_tema_configurado_no_procesa_nada(montar):
    """Sin `SES_SNS_TOPIC_ARN` no hay contra qué validar el tema. Aceptar
    igual sería aceptar cualquier tema firmado por AWS, de cualquier cuenta."""
    post, bloqueadas, *_ = montar(tema="")
    assert post(notificacion(rebote())).status_code == 503
    assert bloqueadas == []

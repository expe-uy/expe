"""
Rebotes y quejas de SES, que llegan DESPUÉS de mandar, por SNS.

Por qué existe. SES tiene dos maneras de decir que un mail no sirve. Una es
rechazarlo en el momento, y eso ya lo maneja `sender/transporte.py`: el
destino se bloquea y no se reintenta. La otra es aceptarlo y avisar minutos u
horas después que rebotó, o que la persona lo marcó como spam. Esa llega por
SNS, a este endpoint.

Sin esto seguimos mandando a direcciones muertas y a gente que se quejó, y
SES mide eso: con una tasa de rebotes o quejas alta suspende la cuenta, y ahí
dejan de salir los avisos de todos.

Qué hace. Un rebote PERMANENTE o una queja bloquean el destino de esa
dirección. Un rebote transitorio no: la casilla llena de hoy no es una
dirección muerta, y eso ya lo cubren los reintentos.

Se bloquea POR DIRECCIÓN y no por `envios.proveedor_id`, porque el mail de
verificación del alta no pasa por la cola y no tiene ese id.

Cómo se defiende, porque es un POST público:

1. Solo acepta el tema de SNS configurado (`SES_SNS_TOPIC_ARN`). Sin tema
   configurado no procesa nada, contesta 503 y lo dice en el log.
2. Verifica la firma de SNS con el certificado de AWS, y el certificado solo
   se baja de `https://sns.<región>.amazonaws.com/`. Sin eso, cualquiera que
   descubra la URL bloquea la dirección de otro con un JSON inventado.
3. La confirmación de la suscripción solo visita URLs de ese mismo host: si
   no, el endpoint serviría para hacerle pedidos a cualquier lado desde
   nuestro servidor.

No loggea direcciones de mail: cuántas llegaron y cuántos destinos se
bloquearon, que alcanza para diagnosticar.
"""

import base64
import json
import logging
import re
from datetime import datetime
from email.utils import parseaddr
from urllib.parse import urlparse

import requests
from flask import Blueprint, abort, request

import metricas
import politicas
from sender import repositorio as sender_repo

log = logging.getLogger("web.ses")

HOST_SNS = re.compile(r"^sns\.[a-z0-9-]+\.amazonaws\.com$")
LARGO_MAXIMO = 256 * 1024  # El máximo de un mensaje de SNS
TIMEOUT = 10

# Qué campos entran en el texto firmado, y en qué orden. Sale de la
# documentación de SNS ("Verifying the signatures of Amazon SNS messages"). Un
# campo que falta, sobra o cambia de lugar hace que ninguna firma real
# verifique, y eso no se ve hasta que llega el primer rebote de verdad: por
# eso el test compara contra el texto escrito a mano, no contra esta función.
CAMPOS_FIRMADOS = {
    "Notification": ("Message", "MessageId", "Subject", "Timestamp",
                     "TopicArn", "Type"),
    "SubscriptionConfirmation": ("Message", "MessageId", "SubscribeURL",
                                 "Timestamp", "Token", "TopicArn", "Type"),
    "UnsubscribeConfirmation": ("Message", "MessageId", "SubscribeURL",
                                "Timestamp", "Token", "TopicArn", "Type"),
}

_certificados = {}


def url_de_sns(url):
    p = urlparse(url or "")
    return p.scheme == "https" and bool(HOST_SNS.match(p.hostname or ""))


def texto_firmado(datos):
    campos = CAMPOS_FIRMADOS.get(datos.get("Type"))
    if campos is None:
        return None
    return "".join(f"{c}\n{datos[c]}\n" for c in campos
                   if datos.get(c) is not None).encode()


def certificado_de_aws(url):
    """El PEM, bajado una vez por URL. Quien llama ya validó el host."""
    if url not in _certificados:
        r = requests.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        _certificados[url] = r.content
    return _certificados[url]


def firma_valida(datos, obtener_certificado):
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    url = datos.get("SigningCertURL")
    if not url_de_sns(url) or not urlparse(url).path.endswith(".pem"):
        return False
    algoritmo = {"1": hashes.SHA1, "2": hashes.SHA256}.get(
        str(datos.get("SignatureVersion")))
    texto = texto_firmado(datos)
    if algoritmo is None or texto is None:
        return False
    try:
        firma = base64.b64decode(datos.get("Signature") or "", validate=True)
        pem = obtener_certificado(url)
        x509.load_pem_x509_certificate(pem).public_key().verify(
            firma, texto, padding.PKCS1v15(), algoritmo())
    except InvalidSignature:
        return False
    except Exception as e:  # Certificado ilegible o red
        log.warning("no se pudo verificar la firma de SNS: %s", type(e).__name__)
        return False
    return True


def direcciones_a_bloquear(evento):
    """(tipo, direcciones). Solo rebote permanente y queja bloquean."""
    tipo = evento.get("notificationType") or evento.get("eventType")
    if tipo == "Bounce":
        rebote = evento.get("bounce") or {}
        if rebote.get("bounceType") != "Permanent":
            return tipo, []
        destinatarios = rebote.get("bouncedRecipients") or []
    elif tipo == "Complaint":
        destinatarios = (evento.get("complaint") or {}).get("complainedRecipients") or []
    else:
        return tipo, []
    direcciones = []
    for d in destinatarios:
        direccion = parseaddr((d or {}).get("emailAddress") or "")[1].strip().lower()
        if direccion:
            direcciones.append(direccion)
    return tipo, direcciones


def crear_blueprint(conectar, tema, obtener_certificado=certificado_de_aws,
                    confirmar=None):
    bp = Blueprint("ses", __name__)

    def _confirmar(url):
        requests.get(url, timeout=TIMEOUT).raise_for_status()

    confirmar = confirmar or _confirmar

    @bp.post("/ses/eventos")
    def eventos():
        if not tema:
            log.error("llegó un evento de SNS y no hay SES_SNS_TOPIC_ARN: "
                      "no se procesa ningún rebote ni queja")
            abort(503)
        if (request.content_length or 0) > LARGO_MAXIMO:
            abort(413)
        try:
            datos = json.loads(request.get_data(as_text=True))
        except ValueError:
            abort(400)
        if not isinstance(datos, dict):
            abort(400)
        # El tema antes que la firma: no se baja ningún certificado por
        # mensajes de temas que no son el nuestro.
        if datos.get("TopicArn") != tema:
            log.warning("evento de SNS de un tema que no es el configurado")
            abort(403)
        if not firma_valida(datos, obtener_certificado):
            log.warning("evento de SNS con firma inválida")
            abort(403)

        tipo = datos.get("Type")
        if tipo == "SubscriptionConfirmation":
            url = datos.get("SubscribeURL")
            if not url_de_sns(url):
                abort(403)
            try:
                confirmar(url)
            except Exception as e:
                log.error("no se pudo confirmar la suscripción de SNS: %s",
                          type(e).__name__)
                abort(502)
            log.info("suscripción de SNS confirmada")
            return "", 200
        if tipo != "Notification":
            return "", 200

        try:
            evento = json.loads(datos.get("Message") or "")
        except ValueError:
            return "", 200  # Firmado por nuestro tema, pero no es de SES
        if not isinstance(evento, dict):
            return "", 200
        clase, direcciones = direcciones_a_bloquear(evento)
        if direcciones:
            with conectar() as conn:
                bloqueados = sum(sender_repo.bloquear_por_direccion(conn, d)
                                 for d in direcciones)
                # El resumen del día muestra cuántos llegaron: solo el número, nunca la dirección.
                clave = metricas.SES_QUEJAS_SNS if clase == "Complaint" else metricas.SES_REBOTES_SNS
                metricas.contar(conn, datetime.now(politicas.TZ).date(), clave, len(direcciones))
            log.warning("%s de SES: %d dirección(es), %d destino(s) bloqueado(s)",
                        clase, len(direcciones), bloqueados)
        return "", 200

    return bp

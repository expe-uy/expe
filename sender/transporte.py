"""
Cómo sale un mail. El sender no conoce al proveedor.

Cuatro implementaciones: `TransporteFalso` para tests y `--dry-run`,
`TransporteSES` para el correo de producción, `TransporteTelegram` para el
chat y `TransporteSinConfigurar`, que frena en vez de mandar. El desarrollo
corre contra la falsa, para no mandarle nada a nadie mientras se prueba.
"""

from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

import textos
from sender import html_correo


@dataclass(frozen=True)
class Resultado:
    ok: bool
    proveedor_id: str = ""
    error: str = ""
    # Permanente = no reintentar: fallaría igual. Un rebote blando no: la
    # casilla llena de hoy se vacía mañana.
    permanente: bool = False
    # Bloquea = LA PERSONA no puede recibir por este destino, y se bloquea.
    # Es otra cosa que permanente: si fueran lo mismo, un 400 de Telegram por un
    # mensaje nuestro mal armado, un canal sin configurar o una credencial de SES
    # bloquearían el chat o la casilla de cada persona, para siempre y sin aviso.
    # Solo lo marca lo que es de la persona: el 403 de Telegram (bloqueó el
    # bot) y el destinatario rechazado por SMTP. El rebote de SES llega por SNS
    # y bloquea por su lado (`web/ses.py`).
    bloquea: bool = False


def de(remitente):
    """El «De:» con el nombre del producto delante de la dirección: quien recibe un correo sobre un expediente
    judicial tiene que ver quién se lo manda antes de abrirlo, y la dirección
    sola no lo dice.

    El nombre sale de `textos.NOMBRE`, que es el mismo que dice el pie: dos
    copias serían dos nombres en cuanto alguien toque uno. Y se arma
    sobre la dirección PARSEADA, así que un `REMITENTE` que ya traiga nombre
    no queda con dos.
    """
    return formataddr((textos.NOMBRE, parseaddr(remitente)[1]))


class Mensaje(EmailMessage):
    """Un correo que viaja en DOS PARTES (texto y HTML), pero que sigue contestando
    `get_content` con el TEXTO: es lo que lee el resto del código y de las pruebas, y la parte de
    texto es la fuente. Sin esto, cada lector tendría que saber de partes."""

    def get_content(self, *args, **kwargs):
        if self.is_multipart():
            return self.get_body(preferencelist=("plain",)).get_content(*args, **kwargs)
        return super().get_content(*args, **kwargs)


def _con_las_dos_partes(msg, texto, asunto):
    """Texto primero (la fuente), HTML como alternativa: `multipart/alternative`."""
    msg.set_content(texto)
    msg.add_alternative(html_correo.a_html(texto, asunto), subtype="html")
    # Sin el idioma declarado, Gmail ofrece traducir del inglés. Va después de armar las partes: antes, `Content-*` se
    # borra o se muda a la parte de texto.
    msg["Content-Language"] = "es"
    return msg


def con_marca(asunto):
    """El asunto con quién escribe adelante. No suma nada del expediente (R1)."""
    return asunto if asunto.lower().startswith("expe: ") else f"expe: {asunto}"


def armar_mensaje(remitente, destinatario, asunto, texto, link_baja):
    """Arma el MIME. Las cabeceras de baja van acá y no en cada transporte,
    porque son parte del mensaje y no del canal."""
    msg = Mensaje()
    msg["From"] = de(remitente)
    msg["To"] = destinatario
    msg["Subject"] = con_marca(asunto)
    # Requisito de hecho de Gmail y pesa en entregabilidad.
    # One-Click exige que la URL de baja acepte POST, no solo GET.
    msg["List-Unsubscribe"] = f"<{link_baja}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    return _con_las_dos_partes(msg, texto, asunto)


def armar_mensaje_simple(remitente, destinatario, asunto, texto):
    """Sin cabeceras de baja: para mails que no son avisos a un usuario, como
    la verificación del alta y el resumen a administración. No hay de qué
    darse de baja."""
    msg = Mensaje()
    msg["From"] = de(remitente)
    msg["To"] = destinatario
    msg["Subject"] = con_marca(asunto)
    return _con_las_dos_partes(msg, texto, asunto)


@dataclass
class TransporteFalso:
    """No manda nada. Guarda lo que se le pidió mandar."""

    enviados: list = field(default_factory=list)
    falla_con: Resultado = None

    def enviar(self, mensaje):
        if self.falla_con is not None:
            return self.falla_con
        self.enviados.append(mensaje)
        return Resultado(ok=True, proveedor_id=f"falso-{len(self.enviados)}")


@dataclass
class TransporteSES:
    """Amazon SES en sa-east-1.

    Se manda raw para conservar las cabeceras de baja, que `send_email` no deja
    poner.

    Un timeout de lectura vuelve como falla blanda y se reintenta aunque SES
    pudo haber aceptado el correo: «al menos una vez».

    Por acá llega solo el rechazo en el momento. El rebote o la queja que SES
    avisa después llega por SNS a `web/ses.py`, que bloquea el destino por
    dirección.
    """

    region: str = "sa-east-1"
    cliente: object = None

    def __post_init__(self):
        # El cliente se arma al construir, no al mandar: un error de
        # configuración al mandar se ve como rebote blando y se come los cuatro
        # reintentos de cada mail, en silencio. Por lo mismo las credenciales se
        # chequean acá: `boto3.client` construye igual sin credenciales y
        # revienta recién al mandar, con `NoCredentialsError`.
        # `get_credentials` resuelve la cadena entera —variables de entorno,
        # perfil, rol de instancia— sin pegarle a la red.
        if self.cliente is None:
            import boto3
            sesion = boto3.Session()
            if sesion.get_credentials() is None:
                raise RuntimeError(
                    "SES sin credenciales: boto3 no encontró ninguna en el "
                    "entorno, el perfil ni el rol. El transporte no se arma.")
            self.cliente = sesion.client("ses", region_name=self.region)

    def enviar(self, mensaje):
        try:
            r = self.cliente.send_raw_email(RawMessage={"Data": mensaje.as_bytes()})
        except Exception as e:
            nombre = type(e).__name__
            # Una dirección que SES rechaza de plano no mejora reintentando.
            # Un problema de credenciales NO es un rebote: reintentarlo
            # cuatro veces quema la fila y no arregla nada. Debería morir al
            # construir; esto es la red por si aparece a mitad de una corrida
            # (una sesión que expira, un rol que se revoca).
            permanente = nombre in ("MessageRejected",
                                    "MailFromDomainNotVerifiedException",
                                    "NoCredentialsError",
                                    "PartialCredentialsError",
                                    "UnrecognizedClientException")
            # Solo el código de SES, nunca su mensaje: el de `MessageRejected` nombra las direcciones que no pasaron la verificación y `envios.error` es una columna.
            return Resultado(ok=False, error=nombre, permanente=permanente)
        return Resultado(ok=True, proveedor_id=r.get("MessageId", ""))


@dataclass
class TransporteSinConfigurar:
    """El canal no está configurado, y cada intento lo dice.

    NO es un transporte falso de test: falla siempre, y falla PERMANENTE, así
    que no se come los reintentos. Existe para que un canal sin credenciales
    se vea como "estos envíos fallaron y por qué" en el resumen diario, en vez
    de tumbar el proceso entero o, peor, aceptar en silencio.
    """

    motivo: str = "canal sin configurar"

    def enviar(self, mensaje):
        return Resultado(ok=False, error=self.motivo, permanente=True)


@dataclass
class TransporteTelegram:
    """Manda por el Bot API. Misma interfaz que los de mail: devuelve
    `Resultado`, así el sender no sabe por qué canal salió."""

    api: object = None
    token: str = ""
    al_degradar: object = None
    # Cada reintento por corte de red, para que la intermitencia se vea antes
    # de que alguien se quede sin un aviso.
    al_reintentar: object = None

    def __post_init__(self):
        if self.api is None:
            from telegram.api import API  # Import acá: el sender de mail no
            self.api = API(self.token, al_degradar=self.al_degradar,
                           al_reintentar=self.al_reintentar)

    def enviar(self, mensaje):
        """`mensaje` es (chat_id, texto, botones)."""
        from telegram.api import TelegramError

        chat_id, texto, botones = mensaje
        try:
            r = self.api.enviar(chat_id, texto, botones)
        except TelegramError as e:
            # 403 "bot was blocked by the user" es el rebote duro de este
            # canal: no se reintenta y el destino queda bloqueado.
            return Resultado(ok=False, error=str(e), permanente=e.permanente,
                             bloquea=e.bloqueado)
        except Exception as e:
            # Solo el nombre de la clase: `envios.error` es una columna, y una
            # excepción de red trae el token del bot dentro de la URL. Guardar
            # el mensaje entero es persistir la credencial en la base.
            return Resultado(ok=False, error=type(e).__name__)
        return Resultado(ok=True, proveedor_id=str(r.get("message_id", "")))

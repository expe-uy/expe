"""
La consulta pública de edictos por IUE (`veredictos2`), para la página del
resultado (R8, extensión).

CÓMO SE HABLA CON ELLA: la página, un POST de formulario
común con el evento `W0006E'CONSULTAR'.`, y el PDF en un tercer pedido. Sin
`X-GXAUTH-TOKEN` ni ajax.

De la respuesta se lee por nombre, y nada más (R8, extensión, "Qué entra"):
- La tabla por medio: para cada medio, su nombre y la fecha y el número de la
  primera y la última publicación;
- Del edicto: el rubro (qué clase de edicto es), la sede y su departamento;
- La dirección del PDF, que solo se acepta en el servidor donde se capturó.
Ni el RUT, el documento ni la razón social del diario, ni las claves del
documento firmado y de la constancia, ni el historial de auditoría, ni la IUE de
la respuesta.

La dirección del PDF es una credencial: con ella se baja el documento. No va al
log, ni a la base, ni a la persona: la página baja el PDF y lo entrega.

La IUE no va al log: es la de un edicto encontrado por nombre (R8, extensión).
Nunca lanza.

El edicto se elige por el número de la entrada que coincidió, y eso funciona
contra datos reales, aunque **no lo garantiza el Poder Judicial**: si la numeración cambiara, esas consultas
caerían en `SIN_RESULTADO`, que es el lado seguro.

SIN RESULTADOS, con una IUE que no existe: la lista de
edictos vuelve vacía, el error vacío y la dirección del PDF vacía. Eso es
`SIN_RESULTADO`. **Lo que no cubre:** un estado roto de GeneXus también contesta
cero filas, y con lo que contesta no se distinguen. Una IUE con más de
un edicto (la tabla por medio es un solo objeto y no se sabe de cuál es) y un
expediente en reserva no se vieron: son `NO_DISPONIBLE`.
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import genexus
import pdf_acotado
import politicas
import textos
from scripts import consulta_expedientes as pj

log = logging.getLogger("consulta_edictos")

URL = "https://edictos.poderjudicial.gub.uy/edictos/servlet/edictos.frontend.veredictos2"
EVENTO = "W0006E'CONSULTAR'."
CAMPO_IUE = "W0006vEDICTOIUEFILTRO"
GRILLA = "36"
TABLA = "W0006vSDT_EDICTOPUBLICACION"
EDICTOS = "W0006vSDT_HISTORIALEDICTOOUT"
DIRECCION_PDF = "W0006vURLEDICTO"
SERVIDOR_PDF = "sigesartools.poderjudicial.gub.uy"

OK, SIN_RESULTADO, NO_DISPONIBLE = "ok", "sin_resultado", "no_disponible"

# Los medios, en el orden en que se muestran: el prefijo de sus campos, el nombre
# fijo si lo tiene, y el campo del nombre si es un diario.
MEDIOS = (("PJ", textos.EDICTOS_MEDIO_PJ, None),
          ("IMPO", textos.EDICTOS_MEDIO_IMPO, None),
          ("DIARIO", None, "EdiPubDIARIONomFantasia"),
          ("2doDIARIO", None, "EdiPub2doDIARIONomFantasia"))

_IUE = re.compile(r"\d{1,4}-\d{1,6}/\d{4}")


@dataclass(frozen=True)
class Medio:
    emisor: str
    primera_fecha: str
    primera_numero: object
    ultima_fecha: str
    ultima_numero: object


@dataclass(frozen=True)
class Consulta:
    estado: str
    medios: tuple = ()
    rubro: str = ""
    sede: str = ""
    departamento: str = ""
    # Fuera del repr: una traza o un print de la consulta no la muestra.
    direccion_pdf: str | None = field(default=None, repr=False)


def _json(valor):
    if isinstance(valor, str):
        try:
            return json.loads(valor)
        except ValueError:
            return None
    return valor


def _texto(datos, clave):
    valor = datos.get(clave)
    return valor.strip() if isinstance(valor, str) else ""


def _fecha(datos, clave):
    """GeneXus escribe la fecha vacía con ceros."""
    valor = _texto(datos, clave)
    return "" if not valor or valor.startswith("0000") else valor


def _numero(datos, clave):
    valor = datos.get(clave)
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        return None
    return valor


def medios_de(tabla):
    """Los medios con alguna fecha, leídos por nombre."""
    salida = []
    for prefijo, nombre, campo_nombre in MEDIOS:
        base = f"EdiPub{prefijo}"
        primera, ultima = _fecha(tabla, f"{base}FchPubInicio"), _fecha(tabla, f"{base}FchPubFin")
        if not primera and not ultima:
            continue
        emisor = nombre or _texto(tabla, campo_nombre) or textos.EDICTOS_MEDIO_DIARIO
        salida.append(Medio(emisor, primera, _numero(tabla, f"{base}NroPubInicio"),
                            ultima, _numero(tabla, f"{base}NroPubFin")))
    return tuple(salida)


def _direccion_pdf(valor):
    if not isinstance(valor, str) or not valor.strip():
        return None
    partes = urlsplit(valor.strip())
    if partes.scheme != "https" or partes.hostname != SERVIDOR_PDF:
        return None
    return valor.strip()


def interpretar(estado, numero_edicto):
    """El estado de la respuesta para el edicto de ese número. Lo que no tiene
    una forma vista es `NO_DISPONIBLE`, y su contenido no se loggea."""
    if not isinstance(estado, dict):
        log.warning("edictos por número de expediente: la respuesta no trajo estado")
        return Consulta(NO_DISPONIBLE)
    edictos, tabla = _json(estado.get(EDICTOS)), _json(estado.get(TABLA))
    if (not isinstance(edictos, list) or not isinstance(tabla, dict)
            or not all(isinstance(e, dict) for e in edictos)):
        log.warning("edictos por número de expediente: respuesta sin la forma verificada")
        return Consulta(NO_DISPONIBLE)
    if not edictos:
        # La forma sin resultados: lista vacía y sin error ni PDF.
        if _texto(estado, "W0006vERROR") or _direccion_pdf(estado.get(DIRECCION_PDF)):
            return Consulta(NO_DISPONIBLE)
        return Consulta(SIN_RESULTADO)
    elegidos = [e for e in edictos if numero_edicto is not None
                and _numero(e, "EdictoId") == numero_edicto]
    if not elegidos:
        return Consulta(SIN_RESULTADO)
    if len(edictos) != 1:
        log.warning("edictos por número de expediente: más de un edicto, forma no vista")
        return Consulta(NO_DISPONIBLE)
    medios, direccion = medios_de(tabla), _direccion_pdf(estado.get(DIRECCION_PDF))
    if not medios and direccion is None:
        return Consulta(NO_DISPONIBLE)
    edicto = elegidos[0]
    return Consulta(OK, medios, _texto(edicto, "EdictoTipoDocRubroDesc"),
                    _texto(edicto, "EdictoSedeNombre"),
                    _texto(edicto, "EdictoSedeOficinaDeptoNombre"), direccion)


def _encabezados():
    return {"User-Agent": pj.HEADERS_BASE["User-Agent"]}


def consultar(session, iue, numero_edicto, timeout=None,
              pausa=politicas.SEGUNDOS_PAUSA_PAGINA_EDICTO, dormir=time.sleep):
    """Dos pedidos: la página y el evento. Nunca lanza."""
    iue = (iue or "").strip()
    if not _IUE.fullmatch(iue):
        log.warning("edictos por número de expediente: número con forma no reconocida")
        return Consulta(NO_DISPONIBLE)
    try:
        pagina = session.get(URL, headers=_encabezados(), timeout=timeout)
        estado = genexus.estado_de(pagina.text)
        if estado is None:
            log.warning("edictos por número de expediente: la página no trajo estado")
            return Consulta(NO_DISPONIBLE)
        datos = genexus.formulario(pagina.text)
        datos[CAMPO_IUE] = iue
        datos["GXState"] = json.dumps(dict(estado, _EventName=EVENTO, _EventGridId=GRILLA,
                                           _EventRowId=""), separators=(",", ":"))
        dormir(pausa)
        respuesta = session.post(URL, data=datos, timeout=timeout,
                                 headers=dict(_encabezados(), Referer=URL))
        if getattr(respuesta, "status_code", 200) != 200:
            log.warning("edictos por número de expediente: contestó %s", respuesta.status_code)
            return Consulta(NO_DISPONIBLE)
        return interpretar(genexus.estado_de(respuesta.text), numero_edicto)
    except Exception as e:
        # Solo la clase: el mensaje de una excepción de red trae la dirección y lo pedido.
        log.warning("edictos por número de expediente no disponible: %s", type(e).__name__)
        return Consulta(NO_DISPONIBLE)


def bajar_pdf(session, consulta, timeout=None, pausa=politicas.SEGUNDOS_PAUSA_PAGINA_EDICTO,
              dormir=time.sleep):
    """Los bytes del PDF del edicto, enteros y sin tocar, o None. Nunca lanza."""
    if consulta.estado != OK or not consulta.direccion_pdf:
        return None
    try:
        dormir(pausa)
        # CON TECHO: `stream=True` y `contenido_acotado`; lo que pasa el tope es «no se pudo bajar» (el `except` de abajo
        # loguea la clase).
        r = session.get(consulta.direccion_pdf, headers=_encabezados(), timeout=timeout, stream=True)
        contenido = pdf_acotado.contenido_acotado(r) if r.status_code == 200 else b""
        if r.status_code != 200 or not contenido.startswith(b"%PDF"):
            log.warning("el PDF del edicto no llegó como PDF")
            return None
        return contenido
    except Exception as e:
        log.warning("el PDF del edicto no se pudo bajar: %s", type(e).__name__)
        return None

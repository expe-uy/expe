"""Los montos en UR de una explicación, también en pesos.

La cuenta la hace este código con el valor del mes que publica el Banco Central; al modelo no se le pregunta. Al BCU solo se
le pide la cotización de la UR: no viaja nada de nadie. Sin el valor del mes, el texto queda como estaba.
"""
import logging
import re
import time
from decimal import ROUND_HALF_UP, Decimal

import requests

import textos
from fechas import MESES

log = logging.getLogger("ur")

URL = "https://cotizaciones.bcu.gub.uy/wscotizaciones/servlet/awsbcucotizaciones"
TOPE_SEGUNDOS = 5
REINTENTO_SEGUNDOS = 600      # si el BCU no contesta, no se le vuelve a pedir en este rato

_PEDIDO = """<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:cot="Cotiza">\
<soapenv:Body><cot:wsbcucotizaciones.Execute><cot:Entrada><cot:Moneda><cot:item>9900</cot:item></cot:Moneda>\
<cot:FechaDesde>{desde}</cot:FechaDesde><cot:FechaHasta>{hasta}</cot:FechaHasta><cot:Grupo>0</cot:Grupo>\
</cot:Entrada></cot:wsbcucotizaciones.Execute></soapenv:Body></soapenv:Envelope>"""
_DATO = re.compile(r"<Fecha>(\d{4}-\d{2})-\d{2}</Fecha>\s*<Moneda>9900</Moneda>.*?<TCC>(\d+(?:\.\d+)?)</TCC>", re.S)

_NUMERO = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
_UNIDAD = r"(?:U\.\s?R\.|UR\b|[Uu]nidades [Rr]eajustables|[Uu]nidad [Rr]eajustable)"
# «15 UR» o «UR 15», con la aclaración de la sigla si la trae, para que el importe quede después de ella.
_MONTO = re.compile(rf"(?<![\w.,/])(?:(?P<antes>{_NUMERO})\s*{_UNIDAD}|{_UNIDAD}\s*(?P<despues>{_NUMERO})(?![\w/]|[.,]\d))"
                    r"(?:\s*\((?:[Uu]nidad(?:es)? [Rr]eajustables?|U\.?R\.?)\))?")

_del_mes = {}                 # (año, mes) -> Decimal
_fallo = 0.0


def _leer(respuesta, mes):
    """El valor de la UR del mes `AAAA-MM` en la respuesta del BCU, o None."""
    valores = [Decimal(v) for m, v in _DATO.findall(respuesta) if m == mes]
    return valores[-1] if valores and valores[-1] > 0 else None


def valor_del_mes(hoy):
    """La UR del mes de `hoy`, pedida al BCU una vez por mes. None si no se puede saber; nunca lanza."""
    global _fallo
    clave = (hoy.year, hoy.month)
    if clave in _del_mes:
        return _del_mes[clave]
    if _fallo and time.monotonic() - _fallo < REINTENTO_SEGUNDOS:
        return None
    try:
        r = requests.post(URL, data=_PEDIDO.format(desde=hoy.replace(day=1).isoformat(), hasta=hoy.isoformat()).encode(),
                          headers={"Content-Type": "text/xml; charset=utf-8",
                                   "SOAPAction": "Cotizaaction/AWSBCUCOTIZACIONES.Execute"}, timeout=TOPE_SEGUNDOS)
        r.raise_for_status()
        valor = _leer(r.text, f"{hoy:%Y-%m}")
    except Exception as e:
        log.warning("ur: el BCU no contestó (%s)", type(e).__name__)
        valor = None
    if valor is None:
        _fallo = time.monotonic()
        return None
    _del_mes[clave], _fallo = valor, 0.0
    return valor


def _cantidad(numero):
    """«1.500,50» y «1,5» a Decimal. Un punto seguido de tres cifras separa miles."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", numero):
        numero = numero.replace(".", "")
    return Decimal(numero.replace(",", "."))


def _pesos(importe, decimales=0):
    """A la uruguaya: punto de miles y coma decimal."""
    return f"{importe.quantize(Decimal(1).scaleb(-decimales), ROUND_HALF_UP):,}".translate(str.maketrans(",.", ".,"))


def con_pesos(texto, hoy, valor_de=valor_del_mes):
    """`texto` con «($ …)» detrás de cada monto en UR y, al final, con qué valor se hizo la cuenta."""
    if not _MONTO.search(texto):
        return texto
    valor = valor_de(hoy)
    if valor is None:
        return texto

    def _sumar(m):
        cantidad = _cantidad(m["antes"] or m["despues"])
        # El espacio no separable evita que el signo quede solo al final de un renglón.
        return f"{m.group()} ($\u00a0{_pesos(cantidad * valor)})"

    nota = textos.UR_VALOR_DEL_MES.format(mes=MESES[hoy.month - 1], anio=hoy.year, valor=_pesos(valor, 2))
    return f"{_MONTO.sub(_sumar, texto)}\n{nota}"

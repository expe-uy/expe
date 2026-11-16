"""
La consulta de edictos por IUE: la tabla por medio, el rubro, la sede y el PDF,
y nada más de la respuesta. Todos los datos son inventados (R5); la respuesta de
ejemplo trae claves, RUT, razón social y auditoría justamente para verificar que
no salen.
"""

import html
import json
import logging

import pytest

import consulta_edictos as ce
import textos

IUE = "999-99999/2099"
NUMERO = 13
DIRECCION = "https://sigesartools.poderjudicial.gub.uy/getPDFCEVU.php?id=ID-INVENTADO-SECRETO"
SECRETOS = ("CLAVE-FIRMA-INVENTADA", "CLAVE-CONSTANCIA-INVENTADA", "RAZON SOCIAL INVENTADA",
            "USUARIO-AUDITORIA-INVENTADO", "ID-INVENTADO-SECRETO", "98765432")

TABLA = {
    "EdiPubPJFchPubInicio": "2099-01-05", "EdiPubPJNroPubInicio": 101,
    "EdiPubPJFchPubFin": "2099-01-18", "EdiPubPJNroPubFin": 110,
    "EdiPubIMPOFchPubInicio": "2099-01-06", "EdiPubIMPONroPubInicio": 3001,
    "EdiPubIMPOFchPubFin": "2099-01-19", "EdiPubIMPONroPubFin": 3010,
    "EdiPubDIARIOFchPubInicio": "2099-01-07", "EdiPubDIARIONroPubInicio": 7,
    "EdiPubDIARIOFchPubFin": "2099-01-20", "EdiPubDIARIONroPubFin": 16,
    "EdiPubDIARIONomFantasia": "Diario Inventado de Ejemplo",
    "EdiPubDIARIORazonSocial": "RAZON SOCIAL INVENTADA", "EdiPubDIARIORut": 98765432,
    "EdiPub2doDIARIOFchPubInicio": "0000-00-00", "EdiPub2doDIARIONroPubInicio": 0,
    "EdiPubEdictoConstanciaClaveSig": "CLAVE-CONSTANCIA-INVENTADA",
    "EdiPubEdictoIUE": IUE,
}
EDICTO = {
    "EdictoId": NUMERO, "EdictoTipoDocRubroDesc": "RUBRO INVENTADO DE EJEMPLO",
    "EdictoDocFirmadoClave": "CLAVE-FIRMA-INVENTADA", "EdictoIUE": IUE,
    "EdictoSedeNombre": "Juzgado Letrado de Villa Inventada de 2º Turno",
    "EdictoSedeOficinaDeptoNombre": "Departamento Inventado",
    "Historial": [{"AuditoriaEvento": "USUARIO-AUDITORIA-INVENTADO"}],
}
# La forma capturada el 15/09/2026 con la IUE inventada: la lista vacía, la
# tabla con sus campos en cero, sin error y sin PDF.
TABLA_VACIA = {"EdiPubId": 0, "EdiPubPJFchPubInicio": "0000-00-00", "EdiPubPJNroPubInicio": 0,
               "EdiPubDIARIONomFantasia": "", "EdiPubEdictoIUE": ""}


def _estado(edictos=(EDICTO,), tabla=TABLA, direccion=DIRECCION, error="", como_texto=False):
    lista, t = list(edictos), tabla
    if como_texto:
        lista, t = json.dumps(lista), json.dumps(t)
    return {ce.EDICTOS: lista, ce.TABLA: t, ce.DIRECCION_PDF: direccion, "W0006vERROR": error}


def _pagina(estado):
    valor = html.escape(json.dumps(estado), quote=False)
    return (f"<form><input type=\"text\" name=\"{ce.CAMPO_IUE}\" value=\"\">"
            f"<input type=\"hidden\" name=\"GXState\" value='{valor}'>"
            f"<input type=\"button\" name=\"W0006BTNCONSULTAR\" value=\"Consultar\"></form>")


class Respuesta:
    def __init__(self, text="", status_code=200, content=b""):
        self.text, self.status_code, self.content = text, status_code, content


class Sesion:
    def __init__(self, estado=None, falla=None, pdf=b"%PDF-1.4 inventado"):
        self.estado, self.falla, self.pdf = estado, falla, pdf
        self.enviado, self.pedidos = None, []

    def get(self, url, **kw):
        self.pedidos.append(url)
        if self.falla:
            raise self.falla
        if url == ce.URL:
            return Respuesta(_pagina({"GX_AJAX_KEY": "0" * 32}))
        return Respuesta(content=self.pdf)

    def post(self, url, data=None, **kw):
        self.pedidos.append(url)
        self.enviado = data
        return Respuesta(_pagina(self.estado))


def _consultar(sesion, iue=IUE, numero=NUMERO):
    return ce.consultar(sesion, iue, numero, dormir=lambda s: None)


@pytest.mark.parametrize("como_texto", [False, True])
def test_trae_la_tabla_por_medio_el_rubro_la_sede_y_el_pdf(como_texto):
    c = _consultar(Sesion(_estado(como_texto=como_texto)))
    assert c.estado == ce.OK
    assert [m.emisor for m in c.medios] == [textos.EDICTOS_MEDIO_PJ, textos.EDICTOS_MEDIO_IMPO,
                                            "Diario Inventado de Ejemplo"]
    pj = c.medios[0]
    assert (pj.primera_fecha, pj.primera_numero, pj.ultima_fecha, pj.ultima_numero) == \
        ("2099-01-05", 101, "2099-01-18", 110)
    assert c.rubro == "RUBRO INVENTADO DE EJEMPLO"
    assert c.sede == EDICTO["EdictoSedeNombre"] and c.departamento == "Departamento Inventado"
    assert c.direccion_pdf == DIRECCION


def test_el_pedido_es_el_evento_consultar_con_la_iue():
    pausas = []
    s = Sesion(_estado())
    ce.consultar(s, IUE, NUMERO, dormir=pausas.append)
    assert s.enviado[ce.CAMPO_IUE] == IUE
    enviado = json.loads(s.enviado["GXState"])
    assert (enviado["_EventName"], enviado["_EventGridId"]) == (ce.EVENTO, ce.GRILLA)
    assert len(pausas) == 1 and s.pedidos == [ce.URL, ce.URL]


def test_nada_mas_de_la_respuesta_sale_ni_se_loggea(caplog):
    """Ni claves, ni RUT, ni razón social, ni auditoría; y la IUE y la dirección
    del PDF no van al log, tampoco cuando algo falla. La dirección del PDF es una
    credencial: tampoco sale en el repr."""
    caplog.set_level(logging.DEBUG)
    c = _consultar(Sesion(_estado()))
    for secreto in SECRETOS:
        assert secreto not in repr(c)
    salida = {m.emisor for m in c.medios} | {c.rubro, c.sede, c.departamento}
    assert not any(secreto in valor for secreto in SECRETOS for valor in salida)
    _consultar(Sesion(falla=OSError(f"fallo pidiendo {DIRECCION} para {IUE}")))
    _consultar(Sesion(_estado(edictos=(EDICTO, dict(EDICTO, EdictoId=14)))))
    ce.bajar_pdf(Sesion(falla=OSError(f"fallo pidiendo {DIRECCION}")), c, dormir=lambda s: None)
    assert IUE not in caplog.text and "ID-INVENTADO-SECRETO" not in caplog.text


def test_la_forma_capturada_sin_resultados_es_sin_resultado():
    estado = _estado(edictos=(), tabla=TABLA_VACIA, direccion="")
    assert _consultar(Sesion(estado)).estado == ce.SIN_RESULTADO


def test_si_ningun_edicto_tiene_el_numero_de_la_entrada_es_sin_resultado():
    """Supuesto sin verificar: el número de la publicación diaria es el `EdictoId`."""
    assert _consultar(Sesion(_estado()), numero=99).estado == ce.SIN_RESULTADO
    assert _consultar(Sesion(_estado()), numero=None).estado == ce.SIN_RESULTADO


@pytest.mark.parametrize("estado", [
    _estado(edictos=(EDICTO, dict(EDICTO, EdictoId=14))),
    _estado(edictos=(), error="un error inventado"),
    _estado(edictos=(), direccion=DIRECCION),
    _estado(tabla=None),
    {ce.TABLA: TABLA},
    {},
    None,
])
def test_sin_una_forma_vista_no_esta_disponible(estado):
    """Varios edictos, una lista vacía con error o con PDF, o una forma rota: no
    se vio, así que no se afirma nada sobre lo que muestra el Poder Judicial."""
    assert _consultar(Sesion(estado)).estado == ce.NO_DISPONIBLE


@pytest.mark.parametrize("direccion", [
    "https://otro.servidor.inventado/getPDFCEVU.php?id=1",
    "http://sigesartools.poderjudicial.gub.uy/getPDFCEVU.php?id=1",
    "",
])
def test_el_pdf_solo_se_acepta_en_su_servidor(direccion):
    c = _consultar(Sesion(_estado(direccion=direccion)))
    assert c.estado == ce.OK and c.direccion_pdf is None
    sin_tabla = _consultar(Sesion(_estado(direccion=direccion, tabla={})))
    assert sin_tabla.estado == ce.NO_DISPONIBLE


def test_el_pdf_llega_entero_o_no_llega():
    c = _consultar(Sesion(_estado()))
    assert ce.bajar_pdf(Sesion(pdf=b"%PDF-1.4 inventado"), c, dormir=lambda s: None) == \
        b"%PDF-1.4 inventado"
    assert ce.bajar_pdf(Sesion(pdf=b"<html>error</html>"), c, dormir=lambda s: None) is None
    assert ce.bajar_pdf(Sesion(), ce.Consulta(ce.NO_DISPONIBLE), dormir=lambda s: None) is None


def test_un_numero_mal_formado_no_pide_nada():
    s = Sesion(_estado())
    assert _consultar(s, "no es un número").estado == ce.NO_DISPONIBLE
    assert s.pedidos == []


# --- el contrato del que depende la página ----------------------------------

def test_consultar_NUNCA_LANZA_aunque_la_sesion_reviente():
    """"Nunca lanza" estaba afirmado en el docstring y NO LO EJERCÍA NADIE
    (16/09/2026), y de ese contrato depende la página entera.

    `resultado_edictos.armar` no atrapa nada: llama a `consultar` y sigue. Si
    algún día un `except Exception` se "simplifica" para ver mejor un error, lo
    que se cae no es la consulta, **es la página**, y justo cuando el Poder
    Judicial ya falló: el camino de "no pudimos consultar" reventando
    exactamente cuando hace falta.

    Apareció forzando el estado 3 contra la base de prueba, por el camino
    opuesto: el arnés usó un doble que LANZABA, o sea un comportamiento que la
    función real no tiene (14.3, el doble que inventa una conducta). El sistema
    estaba bien; lo que faltaba era esto.

    Y EL OTRO BORDE YA LO TENÍA: `ventanilla` cubre el mismo contrato en
    `test_una_falla_de_red_no_lanza_ni_loggea_lo_pedido`. La búsqueda que dijo
    que no lo tenía ninguno fue un falso negativo propio —buscaba "no lanza" y
    el nombre dice "no_lanza"— y lo destapó mutar el `except`, no leer. Es la
    herramienta que no encuentra diciendo algo sobre la herramienta (14.3).
    """
    class SesionQueRevienta:
        def get(self, *a, **k):
            raise TimeoutError("el Poder Judicial no contestó")

        def post(self, *a, **k):
            raise TimeoutError("el Poder Judicial no contestó")

    consulta = ce.consultar(
        SesionQueRevienta(), "999-99999/2099", 12345, dormir=lambda _: None)
    assert consulta.estado == ce.NO_DISPONIBLE


def test_bajar_pdf_NUNCA_LANZA_aunque_la_sesion_reviente():
    """Lo mismo para el documento firmado, que declara el mismo contrato."""
    class SesionQueRevienta:
        def get(self, *a, **k):
            raise TimeoutError("el Poder Judicial no contestó")

    consulta = ce.Consulta(
        ce.OK, direccion_pdf="https://ej.uy/x.pdf")
    assert ce.bajar_pdf(
        SesionQueRevienta(), consulta, dormir=lambda _: None) is None

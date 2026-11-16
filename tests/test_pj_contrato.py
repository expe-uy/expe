"""
El contrato con los web services del Poder Judicial: los nombres de los
parámetros que mandamos.

UN PARÁMETRO CON EL NOMBRE EQUIVOCADO NO FALLA: SE IGNORA (sección 14.3). Si
el servicio no reconoce `nro_decreto`, podría devolver algo plausible, como el
primer decreto, y mostraríamos una resolución que no es la que avisamos. Se
verificó el 14/09/2026 contra los WSDL y con un expediente propio de 17
decretos: tres números distintos devolvieron tres textos distintos.

La parte estática corre siempre. La que va contra el WSDL real corre solo con
`EXPE_CONTRATO_PJ=si`, para no pegarle al PJ en cada corrida de la suite; si se
saltea, `conftest.py` lo muestra.
"""

import os
import re

import pytest

from scripts import consulta_expedientes as pj

# Los nombres que piden los WSDL, verificados el 14/09/2026.
PARAMETROS = {"consultaIUE": ("iue",), "consultaDecreto": ("iue", "nro_decreto")}


def _parametros_de(plantilla, operacion):
    cuerpo = plantilla.split(f"<urn:{operacion}")[1].split(f"</urn:{operacion}>")[0]
    return tuple(re.findall(r'<(\w+) xsi:type="xsd:string">', cuerpo))


def test_las_plantillas_mandan_los_parametros_con_el_nombre_del_wsdl():
    assert _parametros_de(pj.SOAP_IUE, "consultaIUE") == PARAMETROS["consultaIUE"]
    assert _parametros_de(pj.SOAP_DECRETO, "consultaDecreto") == PARAMETROS["consultaDecreto"]
    # Como texto, no como número: un decreto con ceros a la izquierda o con
    # otro formato tiene que llegar tal cual.
    assert '<nro_decreto xsi:type="xsd:string">{decreto}</nro_decreto>' in pj.SOAP_DECRETO


@pytest.mark.skipif(os.environ.get("EXPE_CONTRATO_PJ") != "si",
                    reason="contra el WSDL real del PJ: correr con EXPE_CONTRATO_PJ=si")
@pytest.mark.parametrize("url, operacion", [(pj.EP_IUE + "?wsdl", "consultaIUE"),
                                           (pj.EP_DECRETO + "?wsdl", "consultaDecreto")])
def test_el_wsdl_real_sigue_pidiendo_esos_nombres(url, operacion):
    import requests
    ua = os.environ.get("PJ_USER_AGENT", "ExpeUY/0.1 (+https://expe.com.uy; contacto@expe.com.uy)")
    xml = requests.get(url, timeout=20, headers={"User-Agent": ua}).text
    bloque = xml.split(f'<message name="{operacion}Request">')[1].split("</message>")[0]
    assert tuple(re.findall(r'part name="(\w+)"', bloque)) == PARAMETROS[operacion]


def test_los_tres_procesos_que_le_piden_al_pj_se_identifican(monkeypatch):
    """Hasta el 14/09/2026 solo el worker lo hacía: la web y el bot salían como
    "consulta-expedientes/1.0" (sección 4)."""
    import inspect
    from worker import chequeo
    from telegram import adaptador
    from web import app as mod_app
    from sender import transporte

    monkeypatch.setitem(pj.HEADERS_BASE, "User-Agent", "consulta-expedientes/1.0")
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: None)
    mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(),
                      transporte=transporte.TransporteFalso(),
                      remitente="avisos@ej.uy", base_url="https://ej.uy")
    assert pj.HEADERS_BASE["User-Agent"] == chequeo.USER_AGENT
    assert chequeo.USER_AGENT.startswith("ExpeUY/")
    assert "identificar_user_agent()" in inspect.getsource(adaptador.main)
    assert "identificar_user_agent()" in inspect.getsource(chequeo.main)

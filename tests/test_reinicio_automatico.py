"""B437 (04/11/2026): el reinicio automático de la instancia, SIN AWS: la lógica pura, la prueba de «contesta» con respuestas falsas, el manejador con clientes de mentira, y la política IAM como dato.
La función no la importa nada de `expe`: se carga por su ruta."""
import importlib.util
import io
import json
import pathlib
import urllib.error

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CARPETA = RAIZ / "despliegue" / "aws" / "reinicio_automatico"
_spec = importlib.util.spec_from_file_location("reinicio_automatico", CARPETA / "lambda_function.py")
fn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fn)

HORA = 3600


def _estado(fallas=0, ultimo=None):
    return {"fallas": fallas, "ultimo_reinicio": ultimo}


# --- decidir: la lógica pura -------------------------------------------------------------------------------------------------------------

def test_con_menos_de_tres_fallas_no_se_hace_nada():
    estado, accion = fn.decidir(_estado(0), False, 1000)
    assert (estado["fallas"], accion) == (1, None)
    estado, accion = fn.decidir(estado, False, 1300)
    assert (estado["fallas"], accion) == (2, None)


def test_a_la_tercera_falla_seguida_se_reinicia_y_las_fallas_vuelven_a_cero():
    estado, accion = fn.decidir(_estado(2), False, 5000)
    assert accion == fn.REINICIAR
    assert estado == {"fallas": 0, "ultimo_reinicio": 5000}


def test_una_respuesta_entre_dos_fallas_corta_la_racha():
    estado, _ = fn.decidir(_estado(2), True, 100)
    assert estado["fallas"] == 0
    _, accion = fn.decidir(estado, False, 400)
    assert accion is None


def test_como_mucho_un_reinicio_por_hora():
    estado = _estado(2, ultimo=10_000)
    estado, accion = fn.decidir(estado, False, 10_000 + HORA - 1)
    assert accion == fn.SIN_REINICIAR and estado["ultimo_reinicio"] == 10_000
    estado, accion = fn.decidir(estado, False, 10_000 + HORA - 2)      # la cuarta falla, todavía dentro de la hora: el aviso no se repite
    assert accion is None
    # y al cumplirse la hora el reinicio vuelve a poder hacerse
    estado, accion = fn.decidir(_estado(2, ultimo=10_000), False, 10_000 + HORA)
    assert accion == fn.REINICIAR


def test_la_recuperacion_se_avisa_solo_si_hubo_aviso_de_falla():
    _, accion = fn.decidir(_estado(1), True, 0)
    assert accion is None
    _, accion = fn.decidir(_estado(fn.UMBRAL_FALLAS), True, 0)
    assert accion == fn.RECUPERADA


def test_los_valores_son_los_que_pidio_el_responsable():
    assert fn.UMBRAL_FALLAS == 3 and fn.ESPERA_ENTRE_REINICIOS == 3600


# --- web_responde: qué cuenta como «contesta» --------------------------------------------------------------------------------------------

class _Respuesta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _abrir_con(cuerpo=None, error=None, codigo=None):
    def abrir(pedido, timeout=None):
        if error:
            raise error
        if codigo:
            raise urllib.error.HTTPError(pedido.full_url, codigo, "x", {}, io.BytesIO(cuerpo))
        return _Respuesta(cuerpo)
    return abrir


def test_un_json_con_al_dia_contesta_aunque_sea_503():
    assert fn.web_responde("https://ejemplo.invalido/salud", abrir=_abrir_con(b'{"al_dia": true}')) is True
    # 503 con JSON: el proceso dice que corre código viejo (un despliegue a medias), no que la web esté caída
    assert fn.web_responde("https://ejemplo.invalido/salud", abrir=_abrir_con(b'{"al_dia": false}', codigo=503)) is True


def test_la_pagina_de_error_del_proxy_no_cuenta_como_respuesta():
    assert fn.web_responde("https://ejemplo.invalido/salud", abrir=_abrir_con(b"<html>502 Bad Gateway</html>", codigo=502)) is False


def test_sin_conexion_o_con_tiempo_agotado_no_contesta_y_no_levanta():
    assert fn.web_responde("https://ejemplo.invalido/salud", abrir=_abrir_con(error=TimeoutError())) is False
    assert fn.web_responde("https://ejemplo.invalido/salud", abrir=_abrir_con(error=urllib.error.URLError("no hay"))) is False


def test_un_json_sin_al_dia_no_es_la_salud_de_expe():
    assert fn.web_responde("https://ejemplo.invalido/salud", abrir=_abrir_con(b'{"otra": 1}')) is False


# --- el manejador, con clientes de mentira -----------------------------------------------------------------------------------------------

class _Ssm:
    def __init__(self, valor=None):
        self.valor, self.puestos = valor, []

    def get_parameter(self, Name):
        if self.valor is None:
            raise RuntimeError("ParameterNotFound")
        return {"Parameter": {"Value": self.valor}}

    def put_parameter(self, **kw):
        self.valor = kw["Value"]
        self.puestos.append(kw)


class _Lightsail:
    def __init__(self):
        self.reinicios = []

    def reboot_instance(self, instanceName):
        self.reinicios.append(instanceName)


class _Sns:
    def __init__(self, falla=False):
        self.mensajes, self.falla = [], falla

    def publish(self, **kw):
        if self.falla:
            raise RuntimeError("sin permiso")
        self.mensajes.append(kw)


@pytest.fixture
def entorno(monkeypatch):
    for k, v in {"URL_SALUD": "https://ejemplo.invalido/salud", "NOMBRE_INSTANCIA": "instancia-de-prueba",
                 "TEMA_AVISO": "tema-de-prueba", "PARAMETRO_ESTADO": "/prueba/estado"}.items():
        monkeypatch.setenv(k, v)


def _correr(ssm, lightsail, sns, ahora, contesta=False):
    abrir = _abrir_con(b'{"al_dia": true}') if contesta else _abrir_con(error=TimeoutError())
    return fn.lambda_handler(ssm=ssm, lightsail=lightsail, sns=sns, abrir=abrir, ahora=ahora)


def test_tres_corridas_sin_respuesta_reinician_una_vez_y_avisan(entorno):
    ssm, ls, sns = _Ssm(), _Lightsail(), _Sns()
    assert [_correr(ssm, ls, sns, t) for t in (1000, 1300, 1600)] == [None, None, fn.REINICIAR]
    assert ls.reinicios == ["instancia-de-prueba"]
    assert len(sns.mensajes) == 1 and "se reinició" in sns.mensajes[0]["Subject"]
    assert json.loads(ssm.valor) == {"fallas": 0, "ultimo_reinicio": 1600}


def test_dentro_de_la_hora_no_se_reinicia_otra_vez_y_se_avisa_una_sola_vez(entorno):
    ssm, ls, sns = _Ssm(json.dumps(_estado(0, ultimo=1600))), _Lightsail(), _Sns()
    acciones = [_correr(ssm, ls, sns, t) for t in (1900, 2200, 2500, 2800)]
    assert acciones == [None, None, fn.SIN_REINICIAR, None]
    assert ls.reinicios == []
    assert [m["Subject"] for m in sns.mensajes] == ["expe: la web no contesta y NO se reinicia"]


def test_si_el_aviso_falla_el_reinicio_igual_se_hizo(entorno):
    ssm, ls = _Ssm(json.dumps(_estado(2))), _Lightsail()
    assert _correr(ssm, ls, _Sns(falla=True), 5000) == fn.REINICIAR
    assert ls.reinicios == ["instancia-de-prueba"]


def test_el_estado_ilegible_se_trata_como_vacio(entorno):
    assert fn.leer_estado(_Ssm("no es json"), "/x") == {}
    assert fn.leer_estado(_Ssm(), "/x") == {}


def test_con_la_web_contestando_no_se_toca_nada_salvo_el_estado(entorno):
    ssm, ls, sns = _Ssm(json.dumps(_estado(1))), _Lightsail(), _Sns()
    assert _correr(ssm, ls, sns, 100, contesta=True) is None
    assert ls.reinicios == [] and sns.mensajes == []
    assert json.loads(ssm.valor)["fallas"] == 0


# --- la política IAM: dato, limitada y sin nada real ---------------------------------------------------------------------------------------

_spec_pol = importlib.util.spec_from_file_location("politica_iam", CARPETA / "politica_iam.py")
pol = importlib.util.module_from_spec(_spec_pol)
_spec_pol.loader.exec_module(pol)


def _politica():
    return pol.POLITICA


def test_la_politica_solo_permite_lo_que_la_funcion_usa():
    permitido = set()
    for s in _politica()["Statement"]:
        assert s["Effect"] == "Allow"
        acciones = s["Action"] if isinstance(s["Action"], list) else [s["Action"]]
        permitido |= set(acciones)
    assert permitido == {"lightsail:RebootInstance", "ssm:GetParameter", "ssm:PutParameter", "sns:Publish",
                         "logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"}


def test_la_politica_no_tiene_comodines_en_las_acciones_ni_en_los_recursos_de_la_instancia():
    for s in _politica()["Statement"]:
        acciones = s["Action"] if isinstance(s["Action"], list) else [s["Action"]]
        assert not any("*" in a for a in acciones), s["Sid"]
    reinicio = next(s for s in _politica()["Statement"] if s["Action"] == "lightsail:RebootInstance")
    assert "*" not in reinicio["Resource"] and reinicio["Resource"].endswith("Instance/${ID_INSTANCIA}")


def test_en_el_repo_no_hay_ningun_identificador_ni_clave_real():
    """Todo lo de la cuenta entra como `${VARIABLE}` o como variable de entorno: ninguna cuenta de 12 dígitos, ni clave de acceso, ni ARN armado."""
    import re
    for archivo in CARPETA.glob("*.py"):
        t = archivo.read_text(encoding="utf-8")
        assert not re.search(r"\b\d{12}\b", t), archivo.name
        assert not re.search(r"AKIA[0-9A-Z]{12,}|aws_secret_access_key", t, re.I), archivo.name
    arns = re.findall(r'arn:aws:[^"]+', json.dumps(_politica()))
    assert arns and all("${" in a for a in arns), arns


def test_la_politica_se_arma_con_las_variables_y_falla_si_falta_una():
    valores = {v: "x" + v.lower() for v in pol.VARIABLES}
    texto = pol.armar(valores)
    assert "${" not in texto and json.loads(texto)["Statement"]
    assert "arn:aws:lightsail:xregion:xcuenta:Instance/xid_instancia" in texto
    valores.pop("CUENTA")
    with pytest.raises(KeyError):
        pol.armar(valores)

"""B562 (28/10/2026): una falla de envío de SES se cuenta aparte y el resumen la muestra, con aviso desde un umbral.

SES simulado que devuelve error (un `Resultado` no ok, como el que arma `TransporteSES.enviar` ante cualquier excepción de la API).
LO QUE NO CUBRE: la API real de SES, ni el valor del umbral (`SES_FALLAS_API_ALERTA_DIA`, sin medir); y los rebotes, que llegan después por SNS.
"""
import dobles
import metricas
import politicas
from resumen import job
from sender import envio, transporte

from test_envio import BASE, DATOS_BASE, REMITENTE, RepoFalso, mov
from test_resumen import SANOS, datos
from datetime import date


def _procesar(monkeypatch, transp, canal="email"):
    repo = RepoFalso(dict(DATOS_BASE, destino_tipo=canal), [mov(date(2026, 9, 3), "Decreto", "5/2026")], ())
    monkeypatch.setattr(envio, "repo", repo)
    conn = dobles.ConexionFalsa()
    res = envio.procesar(conn, {"email": transp, "telegram": transp}, {"id": 99, "intentos": 0}, BASE, REMITENTE)
    return conn, res


def test_un_error_de_ses_sube_el_contador(monkeypatch):
    falla = transporte.TransporteFalso(falla_con=transporte.Resultado(ok=False, error="ThrottlingException: x"))
    conn, res = _procesar(monkeypatch, falla)
    assert res == "reintentar"
    assert dobles.contadas(conn).count(metricas.SES_FALLAS_API) == 1


def test_un_envio_bueno_o_de_telegram_no_lo_sube(monkeypatch):
    conn, _ = _procesar(monkeypatch, transporte.TransporteFalso())
    assert metricas.SES_FALLAS_API not in dobles.contadas(conn)
    falla = transporte.TransporteFalso(falla_con=transporte.Resultado(ok=False, error="429"))
    conn, _ = _procesar(monkeypatch, falla, canal="telegram")
    assert metricas.SES_FALLAS_API not in dobles.contadas(conn)


def test_el_resumen_muestra_la_linea_y_alerta_desde_el_umbral():
    pocas = job.cuerpo(datos(**{**SANOS, "conteos": {metricas.SES_FALLAS_API: politicas.SES_FALLAS_API_ALERTA_DIA - 1}}))
    assert "correo: envíos que SES no aceptó" in pocas and "ALERTA: SES no aceptó" not in pocas
    muchas = job.cuerpo(datos(**{**SANOS, "conteos": {metricas.SES_FALLAS_API: politicas.SES_FALLAS_API_ALERTA_DIA}}))
    assert f"ALERTA: SES no aceptó {politicas.SES_FALLAS_API_ALERTA_DIA} envíos" in muchas

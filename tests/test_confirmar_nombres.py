"""La pregunta anual de un nombre buscado: nada se borra sin haber avisado, y el mensaje no lleva el nombre buscado."""
from datetime import datetime, timedelta

import politicas
from sender import confirmar_nombres
from sender.transporte import Resultado, TransporteFalso
from tests.test_integracion import base  # noqa: F401  (fixture)
from web import repositorio as web_repo

HOY = datetime(2027, 3, 10, 12, 0, tzinfo=politicas.TZ)
BASE_URL, REMITENTE = "https://ej.uy", "avisos@ej.uy"


def _sembrar(conn, activado=HOY - timedelta(days=366)):
    usuario = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, 'email', 'p@ej.uy', %s)", (usuario, HOY))
    seg = conn.execute("insert into edictos_seguimientos (usuario_id, apellidos, nombres, alias, activado_at)"
                       " values (%s, 'Inventado', 'Ana', 'mi abuela', %s) returning id", (usuario, activado)).fetchone()[0]
    return seg


def _correr(conn, ahora, falla=None):
    correo = TransporteFalso(falla_con=falla)
    total = confirmar_nombres.correr(conn, {"email": correo}, BASE_URL, REMITENTE, ahora=ahora)
    return total, correo.enviados


def _fila(conn, seg):
    return conn.execute("select preguntas, confirmar_token from edictos_seguimientos where id = %s", (seg,)).fetchone()


def test_pregunta_dos_veces_y_recien_despues_borra(base):  # noqa: F811
    seg = _sembrar(base)
    total, uno = _correr(base, HOY)
    assert total == {"preguntado": 1}
    token = _fila(base, seg)[1]
    assert _correr(base, HOY + timedelta(days=29))[0] == {}, "antes de los 30 días no se insiste"
    total, dos = _correr(base, HOY + timedelta(days=30))
    assert total == {"preguntado": 1} and _fila(base, seg) == (2, token), "el enlace de la primera sigue sirviendo"
    total, fin = _correr(base, HOY + timedelta(days=60))
    assert total == {"borrado": 1} and _fila(base, seg) is None
    for msg in uno + dos + fin:
        cuerpo = msg.get_content()
        assert "mi abuela" in cuerpo and "Inventado" not in cuerpo and "mi abuela" not in msg["Subject"]
    assert f"/ev/{token}" in uno[0].get_content() and f"/ev/{token}" in dos[0].get_content() and "/ev/" not in fin[0].get_content()


def test_si_el_envio_falla_no_avanza_ni_borra_y_reintenta_al_otro_dia(base):  # noqa: F811
    seg = _sembrar(base)
    falla = Resultado(ok=False, error="caído")
    assert _correr(base, HOY, falla)[0] == {"reintentar": 1}
    assert _correr(base, HOY + timedelta(hours=1))[0] == {}, "un intento por día"
    assert _fila(base, seg)[0] == 0
    assert _correr(base, HOY + timedelta(days=1))[0] == {"preguntado": 1}


def test_de_noche_y_antes_del_anio_no_manda(base):  # noqa: F811
    _sembrar(base, activado=HOY - timedelta(days=300))
    assert _correr(base, HOY)[0] == {}
    assert _correr(base, HOY.replace(hour=3) + timedelta(days=100))[0] == {}


def test_contestar_que_si_abre_otro_anio(base):  # noqa: F811
    seg = _sembrar(base)
    _correr(base, HOY)
    token = _fila(base, seg)[1]
    assert web_repo.nombre_a_confirmar(base, token) == "mi abuela"
    assert web_repo.confirmar_nombre(base, token) and not web_repo.confirmar_nombre(base, token)
    assert _fila(base, seg) == (0, None)

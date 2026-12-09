"""B745 (hallazgo de B733, 24/11/2026): «Mandame un enlace nuevo» con un enlace de expediente que no vino de un aviso daba
«Algo falló de nuestro lado». El token no tiene envío, así que no tiene lote, y la renovación insertaba `fecha_lote` nula.
Esos enlaces son los de la cuenta, Telegram, el alta y el recordatorio de audiencia. Sobre Postgres, con datos inventados (R5)."""
import re
from datetime import datetime, timedelta

import politicas
import textos
from sender import repositorio as sender_repo
from tests.test_integracion import HOY, IUE, _alta, _web_real, base  # noqa: F401  (la fixture)


def _vencido(conn, sus, envio_id=None):
    return sender_repo.crear_token(conn, sus, "vista", datetime.now(politicas.TZ) - timedelta(days=1), envio_id)


def test_un_enlace_sin_aviso_vencido_pide_uno_nuevo_y_llega(base, monkeypatch):
    sus = _alta(base)
    token = _vencido(base, sus["id"])
    cliente = _web_real(monkeypatch)
    r = cliente.post(f"/v/{token}/renovar")
    assert r.status_code == 200 and textos.RENOVACION_PEDIDA_TITULO in r.get_data(as_text=True)
    assert len(cliente.transporte.enviados) == 1, "el enlace nuevo sale en el acto, por correo"
    cuerpo = cliente.transporte.enviados[0].get_body(preferencelist=("plain",)).get_content()
    nuevo = re.search(r"https://ej\.uy/v/([\w-]+)", cuerpo).group(1)
    assert nuevo != token
    fila = base.execute("select envio_id, vence_at > now() from tokens where token = %s", (nuevo,)).fetchone()
    assert fila == (None, True), "sin aviso atado, como el vencido, y vigente"
    pagina = cliente.get(f"/v/{nuevo}")
    assert pagina.status_code == 200 and IUE in pagina.get_data(as_text=True)


def test_un_enlace_de_un_aviso_sigue_abriendo_su_lote(base, monkeypatch):
    sus = _alta(base)
    destino = base.execute("select id from destinos").fetchone()[0]
    aviso = base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo, estado)"
                         " values (%s, %s, %s, 'movimiento', 'enviado') returning id", (sus["id"], destino, HOY)).fetchone()[0]
    token = _vencido(base, sus["id"], aviso)
    cliente = _web_real(monkeypatch)
    cliente.post(f"/v/{token}/renovar")
    cuerpo = cliente.transporte.enviados[0].get_body(preferencelist=("plain",)).get_content()
    nuevo = re.search(r"https://ej\.uy/v/([\w-]+)", cuerpo).group(1)
    lote = base.execute("select e.fecha_lote, e.motivo from tokens t join envios e on e.id = t.envio_id where t.token = %s",
                        (nuevo,)).fetchone()
    assert lote == (HOY, "renovacion"), "atado a la renovación del mismo lote, que abre lo que abría el aviso"


def test_hubo_aviso_del_lote_no_cuenta_las_renovaciones(base):
    sus = _alta(base)
    destino = base.execute("select id from destinos").fetchone()[0]
    base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo) values (%s, %s, %s, 'renovacion')",
                 (sus["id"], destino, HOY))
    assert not sender_repo.hubo_aviso_del_lote(base, sus["id"], HOY)
    base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo) values (%s, %s, %s, 'movimiento')",
                 (sus["id"], destino, HOY))
    assert sender_repo.hubo_aviso_del_lote(base, sus["id"], HOY)

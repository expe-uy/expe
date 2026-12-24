"""B1176: el aviso a todas las cuentas sale también por correo, como promete la pregunta frecuente."""
import datetime

import pytest

import textos
from sender import transporte
from tests.test_avisar_cierre import TEXTO, _usuario, avisar_cierre, base  # noqa: F401  (fixture)
from sender.transporte import con_marca

ASUNTO = "asunto de prueba"
REMITENTE = "avisos@example.com"


def _correo(conn, direccion, **cuenta):
    uid = _usuario(conn, direccion, **cuenta)
    conn.execute("update destinos set tipo = 'email' where usuario_id = %s", (uid,))


def _mundo(conn):
    _usuario(conn, "111", suscripcion=True)
    _correo(conn, "activa@example.com", suscripcion=True)
    _correo(conn, "nombre@example.com", seguimiento=False)
    _correo(conn, "baja@example.com", suscripcion=False)
    _correo(conn, "rebotada@example.com", suscripcion=True, bloqueado=True)
    _correo(conn, "sinverificar@example.com", suscripcion=True, verificado=False)


def _avisar(conn, tg, correo, **kw):
    kw = {"en_seco": False, "dormir": lambda s: None, "asunto": ASUNTO, "remitente": REMITENTE, **kw}
    return avisar_cierre.avisar(conn, tg, TEXTO, correo=correo, **kw)


def test_sale_por_los_dos_canales(base):  # noqa: F811
    _mundo(base)
    tg, correo = transporte.TransporteFalso(), transporte.TransporteFalso()
    conteo = _avisar(base, tg, correo)
    assert [m[0] for m in tg.enviados] == ["111"]
    assert [m["To"] for m in correo.enviados] == ["activa@example.com", "nombre@example.com"]
    for m in correo.enviados:
        assert m["Subject"] == con_marca(ASUNTO)
        assert m.get_content().strip() == f"{TEXTO}\n\n{textos.CORREO_DEJAR_DE_RECIBIR}\n\n{textos.FIRMA_CORREO}".strip()
    assert conteo["enviados"] == 3 and conteo["por_correo"] == conteo["enviados_por_correo"] == 2


def test_en_seco_cuenta_los_de_correo(base):  # noqa: F811
    _mundo(base)
    conteo = _avisar(base, None, None, en_seco=True, remitente=None)
    assert conteo["destinatarios"] == 3 and conteo["por_correo"] == 2 and conteo["enviados"] == 0


def test_sin_transporte_de_correo_no_manda_nada(base):  # noqa: F811
    _mundo(base)
    tg = transporte.TransporteFalso()
    with pytest.raises(ValueError):
        _avisar(base, tg, None)
    assert tg.enviados == []


HOY = datetime.date(2026, 12, 7)
CUERPO = ("Este correo es sobre los términos de uso de expe, no sobre tu expediente.\n\n"
          "Vamos a cambiar la redacción de los términos de uso. Rige desde el 14 de diciembre de 2026.\n\n"
          f"{textos.TERMINOS_CORREO_LEGAL}\n\n"
          "Lo que cambia, con el texto de antes y el de ahora, está acá:\nhttps://expe.com.uy/terminos/cambios\n\n"
          "Nunca te vamos a pedir contraseñas, tu cédula ni pagos.\n\n"
          "¿Dudas? Escribinos a hola@expe.com.uy")


def _cambio(conn, tg, correo):
    return avisar_cierre.avisar_cambio_de_terminos(conn, tg, HOY, en_seco=False, dormir=lambda s: None,
                                                   correo=correo, remitente=REMITENTE)


def test_una_cuenta_solo_de_correo_recibe_el_cambio_de_terminos(base):  # noqa: F811
    _correo(base, "solo@example.com", suscripcion=True)
    correo = transporte.TransporteFalso()
    conteo = _cambio(base, transporte.TransporteFalso(), correo)
    [m] = correo.enviados
    assert m["To"] == "solo@example.com" and m["Subject"] == con_marca(textos.TERMINOS_CORREO_ASUNTO)
    plano = m.get_body(("plain",)).get_content()
    assert plano.strip() == f"{CUERPO}\n\n{textos.CORREO_DEJAR_DE_RECIBIR}\n\n{textos.FIRMA_CORREO}".strip()
    assert 'href="https://expe.com.uy/terminos/cambios"' in m.get_body(("html",)).get_content()
    assert conteo["enviados_por_correo"] == 1 and avisar_cierre.metricas.terminos_rigen_desde(base)


@pytest.mark.parametrize("caido", ["correo", "telegram"])
def test_si_un_canal_entero_falla_no_empieza_a_regir(base, caido):  # noqa: F811
    _mundo(base)
    mal = transporte.TransporteFalso(falla_con=transporte.Resultado(ok=False, error="Throttling"))
    bien = transporte.TransporteFalso()
    _cambio(base, mal if caido == "telegram" else bien, mal if caido == "correo" else bien)
    assert bien.enviados and avisar_cierre.metricas.terminos_rigen_desde(base) is None


def test_solo_a_con_el_cambio_de_terminos_no_manda_nada(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(avisar_cierre.mod_transporte, "TransporteSES", lambda: pytest.fail("no se manda"))
    assert avisar_cierre.main(["--cambio-de-terminos", "--solo-a", "una@example.com", "--enviar"]) == 1


def _main(conn, monkeypatch, tmp_path, correo, *extra):
    import psycopg

    class Prestada:
        def __enter__(self):
            return conn

        def __exit__(self, *a):
            return False

    archivo = tmp_path / "aviso.txt"
    archivo.write_text(TEXTO, encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL", "postgresql:///prestada")
    monkeypatch.setenv("TELEGRAM_TOKEN", "x")
    monkeypatch.setenv("REMITENTE", REMITENTE)
    monkeypatch.setattr(psycopg, "connect", lambda url: Prestada())
    monkeypatch.setattr(avisar_cierre.mod_transporte, "TransporteTelegram", lambda token: transporte.TransporteFalso())
    monkeypatch.setattr(avisar_cierre.mod_transporte, "TransporteSES", lambda: correo)
    monkeypatch.setattr(avisar_cierre.politicas, "SEGUNDOS_ENTRE_MENSAJES", {"telegram": 0})
    return avisar_cierre.main(["--texto-archivo", str(archivo), "--enviar", *extra])


def test_el_comando_manda_el_correo_y_un_fallo_se_ve_en_la_salida(base, monkeypatch, tmp_path):  # noqa: F811
    _mundo(base)
    correo = transporte.TransporteFalso()
    assert _main(base, monkeypatch, tmp_path, correo, "--asunto", ASUNTO) == 0
    assert len(correo.enviados) == 2
    caido = transporte.TransporteFalso(falla_con=transporte.Resultado(ok=False, error="Throttling"))
    assert _main(base, monkeypatch, tmp_path, caido, "--asunto", ASUNTO) == 1


def test_el_comando_sin_asunto_no_manda(base, monkeypatch, tmp_path):  # noqa: F811
    _mundo(base)
    correo = transporte.TransporteFalso()
    assert _main(base, monkeypatch, tmp_path, correo) == 1
    assert correo.enviados == []

"""
`--dry-run` no puede tocar la cola.

El bug que originó este test: el ensayo usaba el transporte falso pero el
repositorio real, así que no mandaba mails pero igual reclamaba filas, creaba
tokens y las marcaba enviadas. Visto desde afuera, "no manda mails" y "no
manda mails pero igual quema la cola" se ven exactamente iguales.

La conexión falsa de acá tiene la semántica mínima que hace falta para
distinguirlos: en autocommit las escrituras se aplican, y sin autocommit
quedan pendientes hasta un commit que en dry-run nunca llega.
"""

import sys
from datetime import date

import pytest

from sender import envio

COLA_INICIAL = {99: {"estado": "pendiente", "intentos": 0}}


class ConexionFalsa:
    def __init__(self, autocommit=False):
        self.autocommit = autocommit
        self.disco = {"envios": {k: dict(v) for k, v in COLA_INICIAL.items()},
                      "tokens": [], "destinos_sellados": []}
        self._pendientes = []

    def escribir(self, op):
        if self.autocommit:
            op(self.disco)
        else:
            self._pendientes.append(op)

    def commit(self):
        for op in self._pendientes:
            op(self.disco)
        self._pendientes.clear()

    def rollback(self):
        self._pendientes.clear()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if not self.autocommit and exc_type is None:
            self.commit()
        return False


class RepoSobreConexion:
    """Repositorio falso que escribe a través de la conexión, para que el
    rollback tenga algo real que revertir."""

    DATOS = dict(fecha_lote=date(2026, 9, 8), motivo="movimiento",
                 suscripcion_id=1, alias="divorcio", nivel="CLAVE",
                 expediente_id=7, ultimo_mov_at=date(2026, 1, 8),
                 usuario_id=5,
                 destino_id=10, destino_tipo="email",
                 destino_valor="persona@ejemplo.uy", ultimo_msg_at=None, bloqueado_at=None)

    def reclamar(self, conn, limite=50):
        tomados = [dict(fila, id=eid) for eid, fila in conn.disco["envios"].items()
                   if fila["estado"] == "pendiente"][:limite]
        for t in tomados:
            conn.escribir(lambda d, i=t["id"]: d["envios"][i].update(estado="enviando"))
        return tomados

    def datos(self, conn, envio_id):
        return dict(self.DATOS, id=envio_id)

    def movimientos_del_lote(self, conn, expediente_id, fecha_lote, tz, optin_at=None):
        return [{"fecha": date(2026, 9, 3), "tipo": "Decreto", "decreto": "5/2026"}]

    def crear_token(self, conn, suscripcion_id, tipo, vence_at, envio_id=None):
        conn.escribir(lambda d: d["tokens"].append((suscripcion_id, tipo)))
        return f"tok-{tipo}"

    def token_de_baja(self, conn, suscripcion_id):
        for sid, tipo in conn.disco["tokens"]:
            if tipo == "baja":
                return "tok-baja"
        return self.crear_token(conn, suscripcion_id, "baja", None)

    def token_de_cuenta(self, conn, usuario_id, vence_at, minimo_dias):
        return "tok-cuenta"

    def marcar_enviado(self, conn, envio_id, proveedor_id, tabla="envios"):
        conn.escribir(lambda d: d["envios"][envio_id].update(
            estado="enviado", proveedor_id=proveedor_id))

    def marcar_fallido(self, conn, envio_id, error, tabla="envios"):
        conn.escribir(lambda d: d["envios"][envio_id].update(estado="fallido"))

    def marcar_reintento(self, conn, envio_id, error, espera, tabla="envios"):
        conn.escribir(lambda d: d["envios"][envio_id].update(estado="reintentar"))

    def marcar_descartado(self, conn, envio_id, detalle):
        conn.escribir(lambda d: d["envios"][envio_id].update(estado="descartado"))

    def marcar_ultimo_mensaje(self, conn, destino_id):
        conn.escribir(lambda d: d["destinos_sellados"].append(destino_id))

    def bloquear_destino(self, conn, destino_id):
        pass


@pytest.fixture
def correr_main(monkeypatch):
    def correr(argv):
        conexiones = []

        def connect_falso(dsn, autocommit=False):
            c = ConexionFalsa(autocommit)
            conexiones.append(c)
            return c

        monkeypatch.setattr(envio.psycopg, "connect", connect_falso)
        # sin esto, la rama sin --dry-run arma un TransporteSES real
        monkeypatch.setattr(envio.transporte, "TransporteSES",
                            envio.transporte.TransporteFalso)
        monkeypatch.setattr(envio, "repo", RepoSobreConexion())
        # B596 (H10): los avisos de edictos y los recordatorios que fallan hacen salir al sender con 1. Estos tests miran la COLA de expedientes con una conexión que no sirve para
        # esas dos tandas (no tiene `cursor` ni `execute`), que antes fallaban en silencio: no son lo que se ensaya acá.
        monkeypatch.setattr(envio.sender_edictos, "correr", lambda *a, **k: {})
        monkeypatch.setattr(envio.sender_recordatorios, "correr", lambda *a, **k: {})
        monkeypatch.setattr(envio.sender_confirmar, "correr", lambda *a, **k: {})
        monkeypatch.setenv("DATABASE_URL", "postgresql://falso")
        monkeypatch.setenv("BASE_URL", "https://ej.uy")
        monkeypatch.setenv("REMITENTE", "avisos@ej.uy")
        monkeypatch.setattr(sys, "argv", argv)
        assert envio.main() == 0
        return conexiones[0]

    return correr


def test_dry_run_deja_la_cola_identica(correr_main):
    conn = correr_main(["envio", "--dry-run"])
    assert conn.disco["envios"] == COLA_INICIAL
    assert conn.disco["tokens"] == []


def test_dry_run_no_abre_la_conexion_en_autocommit(correr_main):
    """Si va en autocommit, cada escritura se aplica sola y el rollback del
    final no revierte nada."""
    assert correr_main(["envio", "--dry-run"]).autocommit is False


def test_sin_dry_run_la_cola_si_cambia(correr_main):
    """Contraprueba. Sin esto, un repositorio falso que no escribiera nada
    haría pasar los tests de arriba por la razón equivocada."""
    conn = correr_main(["envio"])
    assert conn.disco["envios"][99]["estado"] == "enviado"
    assert ("baja" in [t for _, t in conn.disco["tokens"]])
    assert ("vista" in [t for _, t in conn.disco["tokens"]])

"""B624 M16: los cuatro teclados que ponían dos botones en una fila pasan a uno por fila.

Con la fuente agrandada en un teléfono angosto Telegram corta el rótulo con «…» si van de a dos, y lo destructivo («Dejar de seguir», «Sí, dejá de seguirlo») no
puede quedar pegado a su vecino (14.6). Los cuatro: «Sí, seguí este expediente | No estoy seguro», «Sí, dejá de seguirlo | No, dejalo como está»,
«Ver movimientos | Dejar de seguir» y «Menos avisos | Dejar de seguir»."""
from datetime import datetime

import dobles
import politicas
import textos
from bot import sesion
from sender import envio
import telegram.adaptador as ad


def _repo_con_estado(estado, confirmacion=None):
    class Repo:
        def estado(self, conn, usuario_id):
            return {"eligiendo": estado, "eligiendo_id": 9 if estado == sesion.EXPEDIENTE_FICHA else None,
                    "confirmacion": confirmacion, "confirmacion_id": 9 if confirmacion else None,
                    "confirmacion_at": datetime.now(politicas.TZ) if confirmacion else None,
                    "iue_pendiente": None, "actualizado_at": datetime.now(politicas.TZ), "eligiendo_arg": None}

        def suscripciones(self, conn, usuario_id):
            return [{"id": 9, "alias": "expediente 1"}]
    return Repo()


def test_los_cuatro_teclados_llevan_un_boton_por_fila(monkeypatch):
    # 1. el reconocimiento del alta
    monkeypatch.setattr(ad, "bot_repo", _repo_con_estado(sesion.RECONOCE))
    b = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    assert [f[0]["text"] for f in b] == [textos.BOTON_RECONOZCO, textos.BOTON_NO_SEGURO] and all(len(f) == 1 for f in b)
    # 2. la confirmación de la baja
    monkeypatch.setattr(ad, "bot_repo", _repo_con_estado(None, confirmacion="baja"))
    b = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    assert [f[0]["text"] for f in b] == [textos.BOTON_BAJA_SI, textos.BOTON_BAJA_NO] and all(len(f) == 1 for f in b)
    # 3. la ficha del expediente
    monkeypatch.setattr(ad, "bot_repo", _repo_con_estado(sesion.EXPEDIENTE_FICHA))
    b = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    assert [f[0]["text"] for f in b] == [textos.BOTON_EXPEDIENTE_MOVIMIENTOS, textos.BOTON_MENOS,
                                         textos.BOTON_EXPEDIENTE_BAJA] and all(len(f) == 1 for f in b)
    # 4. el aviso de movimiento
    armado = envio.Armado("a", "c", "https://ej.uy/b/t", link_vista="https://ej.uy/v/t")
    b = envio.botones_de_aviso(armado, 7)
    assert [f[0]["text"] for f in b] == [textos.BOTON_VER_DETALLE, textos.CORREO_BOTON_VER_MOVIMIENTOS, textos.BOTON_MENOS, textos.BOTON_BAJA] and all(len(f) == 1 for f in b)

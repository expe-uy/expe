"""B591 (31/10/2026): las puertas del alta le pasan a `alta` las filas que consultaron, enteras.

Sin eso, el alta de un expediente que otra persona ya seguía no puede ver lo nuevo. Dobles; la parte contra Postgres está en `test_b591_alta_compartida.py`.
Todo número de expediente es inventado (R5)."""
from datetime import datetime

import politicas
from bot import sesion
from test_bot import RepoFalso, responder

HOY = datetime.now(politicas.TZ).date()
FILAS = [("fecha-1", "Decreto", "11/2026"), ("fecha-2", "Decreto", "88/2026")]


def test_b591_la_puerta_del_bot_pasa_lo_consultado():
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    consultar = lambda iue: {"estado": "DATOS DEL EXPEDIENTE", "sede": "Jdo.Ldo. Ejemplo 2ºT",
                             "ultimo_mov_at": HOY, "movimientos": FILAS}
    responder(repo, "sí", consultar=consultar)
    alta = next(h for h in repo.hecho if h[0] == "alta")
    assert alta[5] == list(FILAS)

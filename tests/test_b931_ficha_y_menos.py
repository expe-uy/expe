"""B931 (auditoría de Telegram, bandeja 26/11/2026 14:00).

1. La ficha del expediente en el bot decía solo «Último movimiento: 23/11/2026», y la usuaria preguntó qué pasó ese
   día. Ahora dice si ese día hubo una resolución, dónde está (la línea del alta) y qué es cada oficina que nombra,
   con la misma selección del aviso (B758: sin las que hablan de un plazo).
2. El botón «Menos avisos» se aplicaba de un toque y sin decir qué se deja de recibir. Ahora pregunta, con «Sí, menos
   avisos» / «No», diciendo que las resoluciones del juez siguen llegando.
"""
from datetime import date, datetime

import dobles

import politicas
import textos
from bot import comandos, sesion
from tests.test_bot import RepoFalso, responder, sus, ws


def _ficha(movs, **extra):
    repo = RepoFalso(activas=[sus(5, "divorcio", **extra)], movs=movs)
    r = responder(repo, "VER_EXPEDIENTE", suscripcion_id=5)
    return " ".join(str(r).split()), repo


def _sin_etiquetas(texto):
    import re
    return re.sub(r"</?[bui]>", "", texto)


def _mov(dia, tipo, decreto=None):
    return {"fecha": dia, "tipo": tipo, "decreto": decreto}


# --- 1. la ficha --------------------------------------------------------------

def test_la_ficha_dice_donde_esta_y_que_es_esa_oficina():
    r, _ = _ficha([_mov(date(2026, 11, 23), "Oficina Actuaria")])
    plano = _sin_etiquetas(r)
    assert "Está en Oficina actuaria desde el 23/11/2026." in plano, plano
    assert "Oficina actuaria: es la oficina administrativa del juzgado" in plano, plano
    # La fecha sola, que no decía nada, ya no va cuando hay qué decir.
    assert "Último movimiento: 23/11/2026" not in plano, plano


def test_la_ficha_dice_si_ese_dia_hubo_una_resolucion_sin_su_texto():
    r, _ = _ficha([_mov(date(2026, 11, 23), "Oficina Actuaria"), _mov(date(2026, 11, 23), "Decreto", "123/2026")])
    plano = _sin_etiquetas(r)
    assert "El 23/11/2026 el juzgado dictó una resolución." in plano, plano
    assert f"tocá «{textos.BOTON_EXPEDIENTE_MOVIMIENTOS}»" in plano, plano
    # R2: el número del decreto no sale; el texto no se guarda.
    assert "123/2026" not in plano, plano


def test_con_dos_resoluciones_el_plural():
    r, _ = _ficha([_mov(date(2026, 11, 23), "Decreto", "1/2026"), _mov(date(2026, 11, 23), "Decreto", "2/2026")])
    assert "dictó 2 resoluciones" in _sin_etiquetas(r)


def test_una_oficina_que_habla_de_un_plazo_no_se_explica_en_la_ficha():
    r, _ = _ficha([_mov(date(2026, 11, 23), "Casillero Término")])
    plano = _sin_etiquetas(r)
    assert "Casillero término" in plano, plano
    assert "Casillero término:" not in plano and "plazo" not in plano, plano


def test_una_oficina_fuera_del_diccionario_se_nombra_sin_explicacion():
    r, _ = _ficha([_mov(date(2026, 11, 23), "Mesa Inventada Del Banco")])
    plano = _sin_etiquetas(r)
    assert "Mesa inventada del banco" in plano and "Mesa inventada del banco:" not in plano, plano


def test_sin_movimientos_en_la_base_queda_la_fecha_sola():
    r, _ = _ficha([])
    assert "Último movimiento: 03/09/2026." in _sin_etiquetas(r), r


def test_abrir_la_ficha_no_le_pide_nada_al_poder_judicial():
    llamadas = []
    repo = RepoFalso(activas=[sus(5, "divorcio")], movs=[_mov(date(2026, 11, 23), "Oficina Actuaria")])
    responder(repo, "VER_EXPEDIENTE", suscripcion_id=5, consultar=lambda iue: llamadas.append(iue))
    assert llamadas == []


# --- 2. «Menos avisos» pregunta antes -------------------------------------------

def _menos_por_boton(repo, sid=5):
    return sesion.responder(dobles.ConexionFalsa(), repo, 1, "MENOS", ws(), suscripcion_id=sid)


def test_el_boton_pregunta_antes_y_dice_que_las_resoluciones_siguen_llegando():
    repo = RepoFalso(activas=[sus(5, "divorcio")])
    r = str(_menos_por_boton(repo))
    assert not any(h[0] == "nivel" for h in repo.hecho), "el primer toque no cambia nada"
    assert "resoluciones del juez" in r and "«divorcio»" in r and "¿Querés recibir menos avisos?" in r, r
    assert repo._estado["confirmacion"] == "menos" and repo._estado["confirmacion_id"] == 5


def test_el_si_del_boton_cambia_el_nivel_con_el_recibo():
    repo = RepoFalso(activas=[sus(5, "divorcio")])
    _menos_por_boton(repo)
    r = str(_menos_por_boton(repo))
    assert ("nivel", 5, comandos.MENOS) in repo.hecho
    assert "Con /mas volvés a recibir todo." in r


def test_un_si_escrito_tambien_confirma():
    repo = RepoFalso(activas=[sus(5, "divorcio")])
    _menos_por_boton(repo)
    responder(repo, "si")
    assert ("nivel", 5, comandos.MENOS) in repo.hecho


def test_el_no_cancela_sin_cambiar_nada():
    repo = RepoFalso(activas=[sus(5, "divorcio")])
    _menos_por_boton(repo)
    r = responder(repo, "no")
    assert not any(h[0] == "nivel" for h in repo.hecho)
    assert r == textos.BOT_MENOS_CANCELADO.format(alias="divorcio")


def test_la_pregunta_de_un_expediente_no_la_dispara_el_boton_de_otro():
    repo = RepoFalso(activas=[sus(5, "divorcio"), sus(6, "laboral")])
    _menos_por_boton(repo, 5)
    r = str(_menos_por_boton(repo, 6))
    assert not any(h[0] == "nivel" for h in repo.hecho), repo.hecho
    assert "«laboral»" in r and repo._estado["confirmacion_id"] == 6


def test_una_pregunta_vencida_vuelve_a_preguntar():
    from datetime import timedelta
    viejo = datetime.now(politicas.TZ) - timedelta(minutes=politicas.MINUTOS_CONFIRMACION + 1)
    repo = RepoFalso(activas=[sus(5, "divorcio")], confirmacion="menos", confirmacion_id=5, confirmacion_at=viejo)
    _menos_por_boton(repo)
    assert not any(h[0] == "nivel" for h in repo.hecho)


def test_escrito_menos_no_pregunta():
    """`/menos` escrito es la persona eligiendo el comando: cambia, con el recibo que muestra la vuelta."""
    repo = RepoFalso(activas=[sus(9, "divorcio")])
    responder(repo, "MENOS")
    assert ("nivel", 9, comandos.MENOS) in repo.hecho


def test_mas_por_boton_sigue_siendo_un_toque():
    repo = RepoFalso(activas=[sus(5, "divorcio", nivel="MENOS")])
    sesion.responder(dobles.ConexionFalsa(), repo, 1, "MAS", ws(), suscripcion_id=5)
    assert ("nivel", 5, comandos.MAS) in repo.hecho


def test_los_botones_de_la_pregunta(monkeypatch):
    import telegram.adaptador as ad
    estado = {"eligiendo": None, "eligiendo_id": None, "confirmacion": "menos", "confirmacion_id": 5,
              "confirmacion_at": datetime.now(politicas.TZ), "iue_pendiente": None, "eligiendo_arg": None,
              "actualizado_at": datetime.now(politicas.TZ)}

    class Repo:
        def estado(self, conn, usuario_id):
            return estado

        def suscripciones(self, conn, usuario_id):
            return [sus(5, "divorcio")]

    monkeypatch.setattr(ad, "bot_repo", Repo())
    botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    etiquetas = [b["text"] for fila in botones for b in fila]
    datos = [b["callback_data"] for fila in botones for b in fila]
    assert etiquetas == [textos.BOTON_MENOS_SI, textos.BOTON_MENOS_NO]
    assert datos[0] == "MENOS:5" and datos[1].startswith("NO@")
